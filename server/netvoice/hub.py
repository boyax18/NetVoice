"""Server-authoritative NetVoice state: users, sessions, speaking floor, voice relay.

The Hub performs no I/O. The transport layer supplies three callbacks:

* ``send(client, message)``   – queue a control message to a client.
* ``close(client)``          – close a client's TCP connection.
* ``sendto(data, address)``  – send a UDP datagram.

and a monotonic clock (seconds). This makes every rule in protocol/README.md
testable deterministically without sockets. Control frames reach the Hub already decrypted by TLS
(``server.py``); UDP datagrams arrive sealed and are opened and re-sealed here (``voicecrypto``).
Keys and tokens are never logged.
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
    ACK_INNER,
    AUDIO_FORMAT,
    CHALLENGE_BYTES,
    CHALLENGE_INNER,
    CHALLENGE_TIMEOUT_MS,
    HEARTBEAT_INTERVAL_MS,
    HEARTBEAT_TIMEOUT_MS,
    INVITE_TIMEOUT_MS,
    PROTOCOL_VERSION,
    PT_AUDIO,
    PT_CHALLENGE,
    PT_REGISTER,
    PT_REGISTER_ACK,
    PT_RESPONSE,
    UDP_PORT,
    MessageError,
    PacketError,
    decode_audio_inner,
    decode_header,
    normalize_username,
    parse_body,
    username_key,
    validate_client_message,
)
from .voicecrypto import PACKET_LIMIT, REKEY_AFTER_PACKETS, ReceiveKey, VoiceKeys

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


@dataclass(frozen=True, slots=True)
class EndpointChallenge:
    """A pending validation of a new voice address (protocol/README.md §4.2)."""

    addr: Address
    value: bytes
    register_number: int  # the REGISTER that started it; the final REGISTER_ACK echoes it
    expires_at: float


def _challenged(client: "Client") -> tuple[Address, ...]:
    """The addresses that currently have an outstanding challenge for ``client``."""
    return tuple(pending.addr for pending in (client.udp_challenge, client.udp_probe) if pending is not None)


@dataclass(eq=False)
class Client:
    id: int
    name: str
    conn: Any
    session_token: str
    voice: VoiceKeys  # current key epoch
    connected_at: float
    last_seen: float
    control_bucket: TokenBucket
    audio_bucket: TokenBucket
    udp_addr: Address | None = None  # validated voice endpoint
    udp_challenge: EndpointChallenge | None = None  # the one new address being validated
    udp_probe: EndpointChallenge | None = None  # the validated endpoint, probed while a new address is validated
    session: "Session | None" = None
    invitation: "Invitation | None" = None  # the one pending invitation this client sent or received
    return_group: "Session | None" = None  # group to go back to when the current direct session ends
    invalid_messages: int = 0
    open: bool = True
    voice_next: VoiceKeys | None = None  # rekey sent; downlink switches when the client acknowledges it
    retired_up: list[tuple[ReceiveKey, float]] = field(default_factory=list)  # old uplink keys until expiry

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
    rekey_after_packets: int = REKEY_AFTER_PACKETS
    packet_limit: int = PACKET_LIMIT
    key_grace_ms: int = 10_000  # how long a replaced uplink key still opens in-flight datagrams
    challenge_timeout_ms: int = CHALLENGE_TIMEOUT_MS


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
        self._uplink: dict[int, tuple[Client, ReceiveKey]] = {}  # uplink key id -> owner and key
        self._key_ids: set[int] = set()  # every live key id, both directions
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
            voice=self._new_keys(0),
            connected_at=now,
            last_seen=now,
            control_bucket=TokenBucket(CONTROL_RATE, CONTROL_BURST, now),
            audio_bucket=TokenBucket(AUDIO_RATE, AUDIO_BURST, now),
        )
        self._next_client_id += 1
        self.clients[client.id] = client
        self._uplink[client.voice.up.key_id] = (client, client.voice.up)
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
            "voice": client.voice.export(),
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
        client.udp_challenge = None
        client.udp_probe = None
        self._forget_keys(client)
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
        self._expire_retired_keys(now)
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

    def _on_voice_keys_ack(self, client: Client, message: dict[str, Any]) -> None:
        pending = client.voice_next
        if pending is None or message["epoch"] != pending.epoch:
            self.stats["voice_keys_ack_stale"] += 1
            return
        old = client.voice
        client.voice, client.voice_next = pending, None
        # The old downlink key is never used again. The old uplink key opens in-flight datagrams for a grace period.
        self._key_ids.discard(old.down.key_id)
        client.retired_up.append((old.up, self._clock() + self.config.key_grace_ms / 1000.0))
        self.stats["voice_rekeyed"] += 1
        log.info("client %s voice keys now at epoch %s", client.id, pending.epoch)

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

    # ------------------------------------------------------------------ keys
    def _new_key_id(self) -> int:
        while True:
            key_id = secrets.randbits(32)
            if key_id and key_id not in self._key_ids:
                self._key_ids.add(key_id)
                return key_id

    def _new_keys(self, epoch: int) -> VoiceKeys:
        return VoiceKeys.generate(epoch, self._new_key_id, self.config.packet_limit)

    def _forget_keys(self, client: Client) -> None:
        """Invalidate every key of a closed connection: its datagrams are then dropped as unknown."""
        epochs = [client.voice] + ([client.voice_next] if client.voice_next is not None else [])
        retired = [key for key, _ in client.retired_up]
        for key in [keys.up for keys in epochs] + retired:
            self._uplink.pop(key.key_id, None)
        for key_id in [keys.up.key_id for keys in epochs] + [keys.down.key_id for keys in epochs] + \
                [key.key_id for key in retired]:
            self._key_ids.discard(key_id)
        client.voice_next = None
        client.retired_up.clear()

    def _expire_retired_keys(self, now: float) -> None:
        for client in self.clients.values():
            if client.retired_up and any(until <= now for _, until in client.retired_up):
                keep = []
                for key, until in client.retired_up:
                    if until <= now:
                        self._uplink.pop(key.key_id, None)
                        self._key_ids.discard(key.key_id)
                    else:
                        keep.append((key, until))
                client.retired_up = keep

    def _maybe_rekey(self, client: Client) -> None:
        """Start a new key epoch once a key in either direction has carried ``rekey_after_packets``."""
        if client.voice_next is not None or not client.open:
            return
        pending = self._new_keys(client.voice.epoch + 1)
        client.voice_next = pending
        self._uplink[pending.up.key_id] = (client, pending.up)
        self.stats["voice_rekey_started"] += 1
        self._send(client, {"type": "voice_keys", "voice": pending.export()})

    def _seal_to(self, client: Client, ptype: int, inner: bytes) -> bytes | None:
        key = client.voice.down
        if key.exhausted:
            self.stats["udp_send_key_exhausted"] += 1
            self.drop(client, bye="protocol_error")  # the client never confirmed the rekey
            return None
        data = key.seal(ptype, inner)
        if key.next_packet_number >= self.config.rekey_after_packets:
            self._maybe_rekey(client)
        return data

    # ------------------------------------------------------------------ UDP
    def datagram(self, data: bytes, addr: Address) -> None:
        try:
            header = decode_header(data)
        except PacketError as exc:
            self.stats[f"udp_invalid_{exc.reason}"] += 1
            return
        if header.type in (PT_REGISTER_ACK, PT_CHALLENGE):  # these only travel to clients
            self.stats["udp_unexpected_type"] += 1
            return
        entry = self._uplink.get(header.key_id)
        if entry is None:
            self.stats["udp_unknown_key"] += 1
            return
        client, key = entry
        if not client.open:
            self.stats["udp_unknown_key"] += 1
            return
        if header.type == PT_RESPONSE and addr not in _challenged(client):
            # Checked before decryption, so a copy sent from another address cannot use up the packet number of
            # the genuine response from a challenged address.
            self.stats["udp_response_unexpected"] += 1
            return
        try:
            inner = key.open(data, header.packet_number)
        except PacketError as exc:
            self.stats[f"udp_{exc.reason}"] += 1
            return
        if key is client.voice.up and header.packet_number + 1 >= self.config.rekey_after_packets:
            self._maybe_rekey(client)  # late datagrams under a retired key must not start another epoch
        if header.type == PT_REGISTER:
            self._register(client, header.packet_number, addr)
        elif header.type == PT_RESPONSE:
            self._validate(client, inner, addr)
        else:
            self._relay(client, inner, addr)
        self._flush()

    def _register(self, client: Client, packet_number: int, addr: Address) -> None:
        """Acknowledge a REGISTER from the validated endpoint; challenge one from any other address.

        An authentic REGISTER proves that its sender holds the uplink key, but not that it arrived from the
        phone's address: a copy forwarded first from elsewhere carries the same proof. So the endpoint moves only
        after the new address answers a fresh challenge that only the downlink key opens (RFC 9000 §8.2 path
        validation), and voice keeps going to the validated endpoint until then. That endpoint is probed at the
        same time (RFC 9000 §9.3.3): if the phone still answers there, the endpoint stays, or returns, there.
        """
        if addr == client.udp_addr:
            ack = self._seal_to(client, PT_REGISTER_ACK, ACK_INNER.pack(packet_number))
            if ack is not None:
                self._sendto(ack, addr)
            return
        now = self._clock()
        client.udp_challenge = self._challenge(client, addr, packet_number, now)
        probe = client.udp_probe
        if client.udp_addr is not None and (probe is None or now > probe.expires_at):
            client.udp_probe = self._challenge(client, client.udp_addr, packet_number, now)

    def _challenge(self, client: Client, addr: Address, packet_number: int, now: float) -> EndpointChallenge | None:
        value = secrets.token_bytes(CHALLENGE_BYTES)
        sealed = self._seal_to(client, PT_CHALLENGE, CHALLENGE_INNER.pack(packet_number, value))
        if sealed is None:
            return None
        self.stats["udp_challenge_sent"] += 1
        self._sendto(sealed, addr)
        return EndpointChallenge(addr, value, packet_number, now + self.config.challenge_timeout_ms / 1000.0)

    def _validate(self, client: Client, inner: bytes, addr: Address) -> None:
        """Act on a challenge returned under the uplink key from the address it was sent to."""
        now = self._clock()

        def answers(pending: EndpointChallenge | None) -> bool:
            return (pending is not None and pending.addr == addr and now <= pending.expires_at
                    and hmac.compare_digest(inner, pending.value))

        probe, candidate = client.udp_probe, client.udp_challenge
        if answers(probe):
            # The phone is still reachable at its validated endpoint, so the new address was a copy or a detour:
            # keep (or return to) the validated endpoint and abandon the candidate.
            assert probe is not None
            client.udp_probe = client.udp_challenge = None
            self.stats["udp_endpoint_kept"] += 1
            self._set_endpoint(client, addr)
            self._ack(client, probe.register_number, addr)
        elif answers(candidate):
            assert candidate is not None
            client.udp_challenge = None  # a pending probe stays: if the old endpoint answers, voice returns there
            self._set_endpoint(client, addr)
            self._ack(client, candidate.register_number, addr)
        else:
            self.stats["udp_challenge_failed"] += 1

    def _set_endpoint(self, client: Client, addr: Address) -> None:
        if client.udp_addr != addr:
            log.info("client %s (%s) voice endpoint %s:%s", client.id, client.name, addr[0], addr[1])
            client.udp_addr = addr
            self.stats["udp_registered"] += 1

    def _ack(self, client: Client, register_number: int, addr: Address) -> None:
        ack = self._seal_to(client, PT_REGISTER_ACK, ACK_INNER.pack(register_number))
        if ack is not None:
            self._sendto(ack, addr)

    def _relay(self, client: Client, inner: bytes, addr: Address) -> None:
        packet = decode_audio_inner(inner)
        if packet.client_id != client.id:
            self.stats["audio_drop_wrong_sender"] += 1
            return
        if client.udp_addr is None or client.udp_addr != addr:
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
        for member in list(session.members.values()):
            if member is not client and member.udp_addr is not None and member.open:
                sealed = self._seal_to(member, PT_AUDIO, inner)
                if sealed is not None:
                    self._sendto(sealed, member.udp_addr)
                    self.stats["audio_forwarded"] += 1


def _error(code: str, message: str, fatal: bool) -> dict[str, Any]:
    return {"type": "error", "code": code, "message": message, "fatal": fatal}


def _speaking_message(speaker: Client, recipient: Client) -> str:
    if speaker is recipient:
        return "Finish speaking first"
    return f"{speaker.name} is speaking; try again when they finish"
