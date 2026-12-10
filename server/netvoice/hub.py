"""Server-authoritative NetVoice state: users, sessions, speaking floor, voice relay.

The Hub performs no I/O. The transport layer supplies three callbacks:

* ``send(client, message)``   – queue a control message to a client.
* ``close(client)``          – close a client's TCP connection.
* ``sendto(data, address)``  – send a UDP datagram.

and a monotonic clock (seconds). This makes every rule in protocol/README.md
testable deterministically without sockets.
"""

from __future__ import annotations

import hmac
import logging
import secrets
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

from . import __version__
from .protocol import (
    AUDIO_FORMAT,
    HEARTBEAT_INTERVAL_MS,
    HEARTBEAT_TIMEOUT_MS,
    INVITE_TIMEOUT_MS,
    PROTOCOL_VERSION,
    PT_AUDIO,
    PT_REGISTER,
    PT_REGISTER_ACK,
    UDP_PORT,
    MessageError,
    PacketError,
    decode_packet,
    encode_packet,
    normalize_username,
    parse_body,
    username_key,
    validate_client_message,
)

log = logging.getLogger("netvoice.hub")

DIRECT_SESSION_BASE = 1000
MAX_INVALID_MESSAGES = 20
CONTROL_RATE = 20.0
CONTROL_BURST = 40.0
AUDIO_RATE = 60.0
AUDIO_BURST = 25.0
REPLAY_WINDOW = 64

Address = tuple[Any, ...]


class TokenBucket:
    def __init__(self, rate: float, capacity: float, now: float) -> None:
        self.rate = rate
        self.capacity = capacity
        self.tokens = capacity
        self.stamp = now

    def take(self, now: float) -> bool:
        self.tokens = min(self.capacity, self.tokens + max(0.0, now - self.stamp) * self.rate)
        self.stamp = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False


class ReplayWindow:
    """Sliding anti-replay window over uint16 sequence numbers within one burst."""

    def __init__(self, size: int = REPLAY_WINDOW) -> None:
        self.size = size
        self.mask = (1 << size) - 1
        self.high = -1
        self.bits = 0

    def accept(self, seq: int) -> bool:
        if self.high < 0:
            self.high, self.bits = seq, 1
            return True
        if seq > self.high:
            shift = seq - self.high
            self.bits = ((self.bits << shift) | 1) & self.mask if shift < self.size else 1
            self.high = seq
            return True
        offset = self.high - seq
        if offset >= self.size or (self.bits >> offset) & 1:
            return False
        self.bits |= 1 << offset
        return True


@dataclass(eq=False)
class Client:
    id: int
    name: str
    conn: Any
    session_token: str
    udp_token: bytes
    connected_at: float
    last_seen: float
    control_bucket: TokenBucket
    audio_bucket: TokenBucket
    udp_addr: Address | None = None
    session: "Session | None" = None
    invitation: "Invitation | None" = None  # the one pending invitation this client sent or received
    return_group: "Session | None" = None  # group to go back to when the current direct session ends
    invalid_messages: int = 0
    open: bool = True

    @property
    def key(self) -> str:
        return username_key(self.name)


@dataclass(eq=False)
class Session:
    id: int
    kind: str  # "group" or "direct"
    name: str
    members: dict[int, Client] = field(default_factory=dict)
    speaker: Client | None = None
    burst_id: int = 0
    granted_at: float = 0.0
    window: ReplayWindow = field(default_factory=ReplayWindow)
    switching: Invitation | None = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "members": [{"id": m.id, "name": m.name} for m in self.members.values()],
            "speaker_id": self.speaker.id if self.speaker else None,
            "speaker_name": self.speaker.name if self.speaker else None,
            "burst_id": self.burst_id if self.speaker else None,
        }


@dataclass(eq=False)
class Invitation:
    """A pending request from ``caller`` to open a direct session with ``callee``."""

    id: int
    caller: Client
    callee: Client
    expires_at: float
    sources: tuple[Session | None, Session | None] | None = None

    def peer_of(self, client: Client) -> Client:
        return self.caller if client is self.callee else self.callee


@dataclass
class HubConfig:
    groups: tuple[str, ...] = ("General", "Staff", "Trainees")
    floor_scope: str = "session"  # or "global"
    max_talk_ms: int = 60000
    max_clients: int = 64
    udp_port: int = UDP_PORT
    heartbeat_timeout_ms: int = HEARTBEAT_TIMEOUT_MS
    invite_timeout_ms: int = INVITE_TIMEOUT_MS
    switch_timeout_ms: int = 60_000


class Hub:
    def __init__(
        self,
        config: HubConfig,
        send: Callable[[Client, dict[str, Any]], None],
        close: Callable[[Client], None],
        sendto: Callable[[bytes, Address], None],
        clock: Callable[[], float],
    ) -> None:
        if config.floor_scope not in ("session", "global"):
            raise ValueError("floor_scope must be 'session' or 'global'")
        self.config = config
        self._send = send
        self._close = close
        self._sendto = sendto
        self._clock = clock
        self.clients: dict[int, Client] = {}
        self.sessions: dict[int, Session] = {}
        self.invitations: dict[int, Invitation] = {}
        self.stats: Counter[str] = Counter()
        self._next_client_id = 1
        self._next_direct_id = DIRECT_SESSION_BASE
        self._next_burst_id = 1
        self._next_invite_id = 1
        self._touched: dict[int, str] = {}
        self._dirty: set[int] = set()
        self._roster_dirty = False
        for index, name in enumerate(config.groups, start=1):
            self.sessions[index] = Session(index, "group", name)

    # ------------------------------------------------------------------ TCP
    def hello(self, conn: Any, body: bytes) -> tuple[Client | None, dict[str, Any] | None]:
        """Handle the first frame of a connection. Returns (client, None) or (None, error)."""
        try:
            message = parse_body(body)
            if message["type"] != "hello":
                return None, _error("hello_required", "first message must be hello", True)
            validate_client_message(message)
        except MessageError as exc:
            return None, _error("hello_required", str(exc), True)
        if message["protocol"] != PROTOCOL_VERSION:
            return None, _error("unsupported_protocol", f"server speaks protocol {PROTOCOL_VERSION}", True)
        name = normalize_username(message["username"])
        if name is None:
            return None, _error("invalid_username", "1-24 letters, digits, spaces, '.', '_' or '-'", True)
        existing = self._find_by_name(name)
        if existing is not None:
            token = message.get("resume_token")
            if isinstance(token, str) and hmac.compare_digest(token, existing.session_token):
                log.info("client %s (%s) replaced by reconnection", existing.id, existing.name)
                self.stats["reconnect_replaced"] += 1
                self.drop(existing, bye="replaced")
            else:
                return None, _error("username_taken", f"'{name}' is already connected", True)
        if len(self.clients) >= self.config.max_clients:
            return None, _error("server_full", "maximum number of users reached", True)

        now = self._clock()
        client = Client(
            id=self._next_client_id,
            name=name,
            conn=conn,
            session_token=secrets.token_hex(16),
            udp_token=secrets.token_bytes(8),
            connected_at=now,
            last_seen=now,
            control_bucket=TokenBucket(CONTROL_RATE, CONTROL_BURST, now),
            audio_bucket=TokenBucket(AUDIO_RATE, AUDIO_BURST, now),
        )
        self._next_client_id += 1
        self.clients[client.id] = client
        self.stats["clients_accepted"] += 1
        log.info("client %s connected as %r", client.id, client.name)
        self._send(client, {
            "type": "welcome",
            "protocol": PROTOCOL_VERSION,
            "server": f"netvoice-server/{__version__}",
            "client_id": client.id,
            "username": client.name,
            "session_token": client.session_token,
            "udp_port": self.config.udp_port,
            "udp_token": client.udp_token.hex(),
            "heartbeat_interval_ms": HEARTBEAT_INTERVAL_MS,
            "heartbeat_timeout_ms": self.config.heartbeat_timeout_ms,
            "max_talk_ms": self.config.max_talk_ms,
            "floor_scope": self.config.floor_scope,
            "audio": dict(AUDIO_FORMAT),
        })
        self._roster_dirty = True
        self._flush()
        return client, None

    def frame(self, client: Client, body: bytes) -> None:
        """Handle a frame from a registered client."""
        if not client.open:
            return
        now = self._clock()
        client.last_seen = now
        if not client.control_bucket.take(now):
            self.stats["control_rate_limited"] += 1
            self.drop(client, bye="rate_limited")
            return
        try:
            message = validate_client_message(parse_body(body))
        except MessageError as exc:
            self._invalid(client, str(exc))
            return
        handler = getattr(self, "_on_" + message["type"])
        self._expire_invitations(now)
        handler(client, message)
        self._finish_switches()
        self._flush()

    def drop(self, client: Client, bye: str | None = None) -> None:
        """Disconnect a client and release everything it holds. Idempotent."""
        if not client.open:
            return
        if bye is not None:
            self._send(client, {"type": "bye", "reason": bye})
        client.open = False
        if client.invitation is not None:
            self._close_invitation(client.invitation, "disconnected")
        self._leave(client, to_lobby=False)
        self.clients.pop(client.id, None)
        client.udp_addr = None
        self._roster_dirty = True
        self.stats["clients_dropped"] += 1
        log.info("client %s (%s) disconnected%s", client.id, client.name, f" ({bye})" if bye else "")
        self._close(client)
        if bye not in ("shutdown", "timeout"):
            self._finish_switches()
        self._flush()

    def tick(self) -> None:
        """Enforce heartbeat and talk-duration timeouts. Call a few times per second."""
        now = self._clock()
        self._expire_invitations(now)
        timeout_s = self.config.heartbeat_timeout_ms / 1000.0
        for client in list(self.clients.values()):
            if now - client.last_seen > timeout_s:
                self.stats["heartbeat_timeouts"] += 1
                self.drop(client, bye="timeout")
        max_talk_s = self.config.max_talk_ms / 1000.0
        for session in list(self.sessions.values()):
            speaker = session.speaker
            if speaker is not None and now - session.granted_at >= max_talk_s:
                self._send(speaker, {
                    "type": "talk_revoked", "session_id": session.id,
                    "burst_id": session.burst_id, "reason": "timeout",
                })
                self.stats["talk_timeouts"] += 1
                log.info("talk burst %s in session %s timed out", session.burst_id, session.id)
                self._end_burst(session)
        self._finish_switches()
        self._flush()

    def shutdown(self) -> None:
        for client in list(self.clients.values()):
            self.drop(client, bye="shutdown")

    # ------------------------------------------------------------- handlers
    def _on_hello(self, client: Client, message: dict[str, Any]) -> None:
        self._send(client, _error("already_registered", "hello already accepted", False))

    def _on_ping(self, client: Client, message: dict[str, Any]) -> None:
        self._send(client, {"type": "pong", "t": message["t"]})

    def _on_bye(self, client: Client, message: dict[str, Any]) -> None:
        self.drop(client)

    def _on_leave(self, client: Client, message: dict[str, Any]) -> None:
        session = client.session
        if session is None:
            return
        invitation = client.invitation
        if session.kind == "direct":
            if session.speaker is not None:
                self._send(client, _error("speaking", _speaking_message(session.speaker, client), False))
                return
            if invitation is not None:
                self._close_invitation(invitation, "session_changed")
            back = client.return_group
            self._leave(client, to_lobby=False)
            self._return(client, back)
        else:
            if invitation is not None:
                reason = "callee_idle" if invitation.callee is client else "session_changed"
                self._close_invitation(invitation, reason)
            self._leave(client, to_lobby=True)

    def _on_join(self, client: Client, message: dict[str, Any]) -> None:
        session = self.sessions.get(message["session_id"])
        if session is None:
            self._send(client, _error("unknown_session", "no such session", False))
            return
        if session.kind != "group":
            self._send(client, _error("not_a_group", "direct sessions are joined by call", False))
            return
        if client.session is not None and client.session.kind == "direct":
            self._send(client, _error("already_in_call", "end your private call first", False))
            return
        if client.session is session:
            self._touched[client.id] = "joined"
            return
        invitation = client.invitation
        if invitation is not None and (client.session is None or invitation.sources is not None):
            self._close_invitation(invitation, "session_changed")
        self._leave(client, to_lobby=False)
        self._enter(client, session, "joined")

    def _on_call(self, client: Client, message: dict[str, Any]) -> None:
        """Start a call to an idle user, or invite a user in a group or private session."""
        peer = self.clients.get(message["user_id"])
        if peer is None:
            self._send(client, _error("unknown_user", "user is not connected", False))
            return
        if peer is client:
            self._send(client, _error("self_call", "cannot call yourself", False))
            return
        current = client.session
        if current is not None and current.kind == "direct" and peer.session is current:
            self._touched[client.id] = "call"  # already in a call with this peer
            return
        pending = client.invitation
        if pending is not None:
            if pending.peer_of(client) is peer:
                self._send(client, self._invite_message(pending, client))
            else:
                self._refuse(client, peer, "invite_pending", "answer or cancel your current invitation first")
            return
        if peer.invitation is not None:
            self._refuse(client, peer, "peer_busy", f"{peer.name} is answering another invitation")
            return
        if peer.session is None:
            if current is not None and current.switching is not None:
                self._refuse(client, peer, "switch_pending", "a private call switch is already waiting")
            elif current is not None and current.speaker is not None:
                self._refuse(client, peer, "speaking", _speaking_message(current.speaker, client))
            else:
                self._start_call(client, peer)
            return
        invitation = Invitation(self._next_invite_id, client, peer,
                                self._clock() + self.config.invite_timeout_ms / 1000.0)
        self._next_invite_id += 1
        self.invitations[invitation.id] = invitation
        client.invitation = peer.invitation = invitation
        self.stats["invites_sent"] += 1
        log.info("invitation %s: %s -> %s", invitation.id, client.name, peer.name)
        self._send(client, self._invite_message(invitation, client))
        self._send(peer, self._invite_message(invitation, peer))

    def _on_call_accept(self, client: Client, message: dict[str, Any]) -> None:
        invitation = self._own_invitation(client, message["invite_id"], as_callee=True)
        if invitation is None or invitation.sources is not None:
            return
        caller, callee = invitation.caller, invitation.callee
        sources = caller.session, callee.session
        sessions = {session for session in sources if session is not None}
        if any(session.switching is not None for session in sessions):
            self._refuse(client, caller, "switch_pending", "an affected session is already waiting to switch")
            return
        if not any(session.speaker is not None for session in sessions):
            self._close_invitation(invitation, "accepted")
            self._start_call(caller, callee)
            return
        invitation.sources = sources
        invitation.expires_at = self._clock() + self.config.switch_timeout_ms / 1000.0
        for session in sessions:
            session.switching = invitation
        for party in (caller, callee):
            self._send(party, self._invite_message(invitation, party))

    def _on_call_decline(self, client: Client, message: dict[str, Any]) -> None:
        invitation = self._own_invitation(client, message["invite_id"], as_callee=True)
        if invitation is not None and invitation.sources is None:
            self._close_invitation(invitation, "declined")

    def _on_call_cancel(self, client: Client, message: dict[str, Any]) -> None:
        invitation = self._own_invitation(client, message["invite_id"], as_callee=False)
        if invitation is not None:
            self._close_invitation(invitation, "cancelled")

    def _on_talk_request(self, client: Client, message: dict[str, Any]) -> None:
        session = client.session
        sid = message["session_id"]
        if session is None or session.id != sid:
            self._deny(client, sid, "not_member", None)
            return
        if session.speaker is client:
            self._grant_message(client, session)  # idempotent re-grant
            return
        if session.speaker is not None:
            self._deny(client, sid, "busy", session.speaker.id)
            return
        if session.switching is not None:
            self._deny(client, sid, "switch_pending", None)
            return
        if self.config.floor_scope == "global":
            other = next((s for s in self.sessions.values() if s.speaker is not None), None)
            if other is not None:
                self._deny(client, sid, "global_busy", other.speaker.id if other.speaker else None)
                return
        if client.udp_addr is None:
            self._deny(client, sid, "udp_not_registered", None)
            return
        session.speaker = client
        session.burst_id = self._next_burst_id
        self._next_burst_id += 1
        session.granted_at = self._clock()
        session.window = ReplayWindow()
        self.stats["talk_granted"] += 1
        log.info("session %s: %s granted burst %s", session.id, client.name, session.burst_id)
        self._grant_message(client, session)
        self._dirty.add(session.id)
        self._roster_dirty = True

    def _on_talk_release(self, client: Client, message: dict[str, Any]) -> None:
        session = client.session
        if (
            session is not None
            and session.id == message["session_id"]
            and session.speaker is client
            and session.burst_id == message["burst_id"]
        ):
            log.info("session %s: %s released burst %s", session.id, client.name, session.burst_id)
            self._end_burst(session)
        else:
            self.stats["stale_release"] += 1

    # -------------------------------------------------------------- helpers
    def _grant_message(self, client: Client, session: Session) -> None:
        self._send(client, {
            "type": "talk_granted", "session_id": session.id,
            "burst_id": session.burst_id, "max_ms": self.config.max_talk_ms,
        })

    def _deny(self, client: Client, session_id: int, reason: str, speaker_id: int | None) -> None:
        self.stats[f"talk_denied_{reason}"] += 1
        self._send(client, {
            "type": "talk_denied", "session_id": session_id, "reason": reason, "speaker_id": speaker_id,
        })

    def _end_burst(self, session: Session) -> None:
        session.speaker = None
        session.burst_id = 0
        self._dirty.add(session.id)
        self._roster_dirty = True

    def _refuse(self, client: Client, peer: Client, code: str, text: str) -> None:
        """Log why a call request or acceptance was refused."""
        self.stats[f"invite_refused_{code}"] += 1
        log.info("call request %s -> %s refused: %s", client.name, peer.name, code)
        self._send(client, _error(code, text, False))

    def _own_invitation(self, client: Client, invite_id: int, as_callee: bool) -> Invitation | None:
        invitation = client.invitation
        if invitation is None or invitation.id != invite_id or (invitation.callee is client) != as_callee:
            self.stats["invite_refused_unknown_invite"] += 1
            self._send(client, _error("unknown_invite", "this invitation is no longer pending", False))
            return None
        return invitation

    def _invite_message(self, invitation: Invitation, to: Client) -> dict[str, Any]:
        peer = invitation.peer_of(to)
        remaining = max(0, round((invitation.expires_at - self._clock()) * 1000))
        return {
            "type": "invite_waiting" if invitation.sources is not None else "invite",
            "invite_id": invitation.id,
            "direction": "incoming" if to is invitation.callee else "outgoing",
            "peer_id": peer.id, "peer_name": peer.name, "timeout_ms": remaining,
        }

    def _close_invitation(self, invitation: Invitation, reason: str) -> None:
        if self.invitations.pop(invitation.id, None) is None:
            return
        for session in invitation.sources or ():
            if session is not None and session.switching is invitation:
                session.switching = None
        self.stats[f"invites_{reason}"] += 1
        log.info("invitation %s %s", invitation.id, reason)
        for party in (invitation.caller, invitation.callee):
            if party.invitation is invitation:
                party.invitation = None
            if party.open:
                peer = invitation.peer_of(party)
                self._send(party, {
                    "type": "invite_closed", "invite_id": invitation.id, "reason": reason,
                    "peer_id": peer.id, "peer_name": peer.name,
                })

    def _expire_invitations(self, now: float) -> None:
        for invitation in list(self.invitations.values()):
            if now >= invitation.expires_at:
                reason = "expired" if invitation.sources is None else "switch_timeout"
                self._close_invitation(invitation, reason)

    def _finish_switches(self) -> None:
        for invitation in list(self.invitations.values()):
            sources = invitation.sources
            if sources is None or invitation.id not in self.invitations:
                continue
            caller, callee = invitation.caller, invitation.callee
            if self._clock() >= invitation.expires_at:
                self._close_invitation(invitation, "switch_timeout")
            elif not caller.open or not callee.open or sources != (caller.session, callee.session):
                self._close_invitation(invitation, "session_changed")
            elif all(session is None or session.speaker is None for session in sources):
                self._close_invitation(invitation, "accepted")
                self._start_call(caller, callee)

    def _start_call(self, caller: Client, callee: Client) -> None:
        for party in (caller, callee):
            current = party.session
            group = party.return_group if current is not None and current.kind == "direct" else current
            self._leave(party, to_lobby=False)
            party.return_group = group
        session = Session(self._next_direct_id, "direct", f"{caller.name} ↔ {callee.name}")
        self._next_direct_id += 1
        self.sessions[session.id] = session
        self.stats["direct_sessions"] += 1
        log.info("direct session %s: %s -> %s", session.id, caller.name, callee.name)
        self._enter(caller, session, "call")
        self._enter(callee, session, "call")

    def _return(self, client: Client, group: Session | None) -> None:
        """Restore the user's previous group or leave them idle in the lobby."""
        client.return_group = None
        if group is not None and self.sessions.get(group.id) is group and client.open:
            log.info("client %s (%s) returned to %s", client.id, client.name, group.name)
            self._enter(client, group, "call_ended")
        else:
            self._touched[client.id] = "call_ended"

    def _enter(self, client: Client, session: Session, reason: str) -> None:
        assert client.session is None
        if session.kind == "group":
            client.return_group = None
        session.members[client.id] = client
        client.session = session
        self._touched[client.id] = reason
        self._dirty.add(session.id)
        self._roster_dirty = True

    def _leave(self, client: Client, to_lobby: bool) -> None:
        session = client.session
        if session is None:
            return
        if session.speaker is client:
            self._end_burst(session)
        session.members.pop(client.id, None)
        session_members = list(session.members.values())
        client.session = None
        self._roster_dirty = True
        if to_lobby:
            self._touched[client.id] = "left"
        if session.kind == "direct":
            client.return_group = None
            session.members.clear()
            self.sessions.pop(session.id, None)
            log.info("direct session %s closed", session.id)
            for other in session_members:
                if other.invitation is not None:
                    self._close_invitation(other.invitation, "session_changed")
                other.session = None
                self._return(other, other.return_group)
        else:
            self._dirty.add(session.id)

    def _invalid(self, client: Client, detail: str) -> None:
        client.invalid_messages += 1
        self.stats["invalid_messages"] += 1
        if client.invalid_messages > MAX_INVALID_MESSAGES:
            self.drop(client, bye="protocol_error")
        else:
            self._send(client, _error("invalid_message", detail, False))

    def _find_by_name(self, name: str) -> Client | None:
        key = username_key(name)
        return next((c for c in self.clients.values() if c.key == key), None)

    def roster(self) -> dict[str, Any]:
        return {
            "type": "roster",
            "users": [
                {
                    "id": c.id,
                    "name": c.name,
                    "session_id": c.session.id if c.session else None,
                    "speaking": c.session is not None and c.session.speaker is c,
                }
                for c in self.clients.values()
            ],
            "groups": [
                {
                    "id": s.id,
                    "name": s.name,
                    "member_count": len(s.members),
                    "speaker_id": s.speaker.id if s.speaker else None,
                }
                for s in self.sessions.values()
                if s.kind == "group"
            ],
        }

    def _flush(self) -> None:
        notified: set[int] = set()
        snapshots: dict[int, dict[str, Any]] = {}

        def snap(session: Session) -> dict[str, Any]:
            if session.id not in snapshots:
                snapshots[session.id] = session.snapshot()
            return snapshots[session.id]

        touched, self._touched = self._touched, {}
        dirty, self._dirty = self._dirty, set()
        for client_id, reason in touched.items():
            client = self.clients.get(client_id)
            if client is None or not client.open:
                continue
            payload = snap(client.session) if client.session else None
            self._send(client, {"type": "session", "reason": reason, "session": payload})
            notified.add(client_id)
        for session_id in dirty:
            session = self.sessions.get(session_id)
            if session is None:
                continue
            for member in session.members.values():
                if member.id not in notified and member.open:
                    self._send(member, {"type": "session", "reason": "updated", "session": snap(session)})
        if self._roster_dirty:
            self._roster_dirty = False
            roster = self.roster()
            for client in self.clients.values():
                if client.open:
                    self._send(client, roster)

    # ------------------------------------------------------------------ UDP
    def datagram(self, data: bytes, addr: Address) -> None:
        try:
            packet = decode_packet(data)
        except PacketError as exc:
            self.stats[f"udp_invalid_{exc.reason}"] += 1
            return
        if packet.type == PT_REGISTER:
            self._register(packet, addr)
        elif packet.type == PT_AUDIO:
            self._relay(packet, data, addr)
        else:
            self.stats["udp_unexpected_type"] += 1

    def _register(self, packet: Any, addr: Address) -> None:
        client = self.clients.get(packet.client_id)
        if client is None or not client.open or not hmac.compare_digest(packet.payload, client.udp_token):
            self.stats["udp_register_rejected"] += 1
            return
        if client.udp_addr != addr:
            log.info("client %s (%s) voice endpoint %s:%s", client.id, client.name, addr[0], addr[1])
            client.udp_addr = addr
            self.stats["udp_registered"] += 1
        self._sendto(encode_packet(PT_REGISTER_ACK, client.id, sequence=packet.sequence), addr)

    def _relay(self, packet: Any, data: bytes, addr: Address) -> None:
        client = self.clients.get(packet.client_id)
        if client is None or client.udp_addr is None or client.udp_addr != addr:
            self.stats["audio_drop_unregistered"] += 1
            return
        session = client.session
        if session is None or session.id != packet.session_id:
            self.stats["audio_drop_wrong_session"] += 1
            return
        if session.speaker is not client:
            self.stats["audio_drop_not_speaker"] += 1
            return
        if session.burst_id != packet.burst_id:
            self.stats["audio_drop_stale_burst"] += 1
            return
        if not session.window.accept(packet.sequence):
            self.stats["audio_drop_replay"] += 1
            return
        if not client.audio_bucket.take(self._clock()):
            self.stats["audio_drop_rate_limited"] += 1
            return
        self.stats["audio_accepted"] += 1
        for member in session.members.values():
            if member is not client and member.udp_addr is not None:
                self._sendto(data, member.udp_addr)
                self.stats["audio_forwarded"] += 1


def _error(code: str, message: str, fatal: bool) -> dict[str, Any]:
    return {"type": "error", "code": code, "message": message, "fatal": fatal}


def _speaking_message(speaker: Client, recipient: Client) -> str:
    if speaker is recipient:
        return "Finish speaking first"
    return f"{speaker.name} is speaking; try again when they finish"
