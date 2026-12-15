"""Independent NetVoice protocol-2 test client (verifier-owned; not derived from server/netvoice/simclient.py).

Written from protocol/README.md and documentation/SECURITY_ARCHITECTURE.md section 6 only, so that a defect
shared by the server and its own simulator is not masked. Uses Python ``ssl`` for TLS and pyca/cryptography
AES-GCM for UDP, exactly as the approved design names them; no cryptographic primitive is implemented here.
"""

from __future__ import annotations

import base64
import json
import socket
import ssl
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HEADER = struct.Struct(">HBBIQ")  # magic, version, type, key_id, packet_number (protocol/README.md)
MAGIC, VERSION = 0x4E56, 2
REGISTER, REGISTER_ACK, AUDIO, CHALLENGE, RESPONSE = 1, 2, 3, 4, 5
AUDIO_INNER = struct.Struct(">IIIH")  # speaker client_id, session_id, burst_id, sequence
ACK_INNER = struct.Struct(">Q")
CHALLENGE_INNER = struct.Struct(">Q16s")  # REGISTER packet number it answers, 16 challenge bytes (§4.2, 0f9df04+)
RECENT_REGISTERS = 8  # a CHALLENGE must echo one of the client's last 8 REGISTER packet numbers (§4.2 rule 4)
FRAME_BYTES = 640
TAG = 16
READ_POLL_S = 0.01  # the reader holds the TLS lock at most this long, so senders are never blocked for long


def b64(text: str) -> bytes:
    return base64.b64decode(text, validate=True)


def tone_frames(freq: float, frames: int, amplitude: int = 8000) -> list[bytes]:
    """Deterministic 16 kHz mono s16le tone split into 640-byte (20 ms) frames: a known plaintext."""
    import math
    out = []
    for f in range(frames):
        samples = [int(amplitude * math.sin(2 * math.pi * freq * (f * 320 + i) / 16000)) for i in range(320)]
        out.append(struct.pack("<320h", *samples))
    return out


def nonce(iv: bytes, packet_number: int) -> bytes:
    """RFC 8446 section 5.3: IV XOR the left-padded packet number."""
    return (int.from_bytes(iv, "big") ^ packet_number).to_bytes(12, "big")


class Key:
    """One direction's AES-256-GCM key as delivered in welcome/voice_keys."""

    def __init__(self, material: dict[str, Any]) -> None:
        self.key_id = int(material["key_id"])
        self.key = b64(material["key"])
        self.iv = b64(material["iv"])
        assert len(self.key) == 32 and len(self.iv) == 12, "unexpected key or IV length"
        self.aead = AESGCM(self.key)
        self.next_pn = 0
        self._pn_lock = threading.Lock()  # RESPONSEs are sealed on the UDP reader thread

    def seal(self, ptype: int, inner: bytes, pn: int | None = None) -> bytes:
        if pn is None:
            with self._pn_lock:
                pn, self.next_pn = self.next_pn, self.next_pn + 1
        header = HEADER.pack(MAGIC, VERSION, ptype, self.key_id, pn)
        return header + self.aead.encrypt(nonce(self.iv, pn), inner, header)

    def open(self, data: bytes) -> tuple[int, int, bytes]:
        """Returns (type, packet_number, inner). Raises InvalidTag on any authentication failure."""
        _, _, ptype, key_id, pn = HEADER.unpack_from(data)
        if key_id != self.key_id:
            raise InvalidTag("key id mismatch")
        return ptype, pn, self.aead.decrypt(nonce(self.iv, pn), bytes(data[HEADER.size:]), bytes(data[:HEADER.size]))


def tls_context(ca_file: str, minimum: ssl.TLSVersion | None = ssl.TLSVersion.TLSv1_2,
                maximum: ssl.TLSVersion | None = None, ciphers: str | None = None,
                keylog: str | None = None) -> ssl.SSLContext:
    """A client context that trusts only ``ca_file`` and checks the IP identity (as the app must)."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # CERT_REQUIRED + check_hostname
    if ciphers:
        context.set_ciphers(ciphers)
    if minimum is not None:
        context.minimum_version = minimum
    if maximum is not None:
        context.maximum_version = maximum
    context.load_verify_locations(cafile=ca_file)
    if keylog:
        context.keylog_filename = keylog
    return context


@dataclass
class Datagram:
    data: bytes
    source: tuple[str, int]
    at: float
    sock: socket.socket | None = None  # the local socket it arrived on


@dataclass(eq=False)  # identity semantics: clients are used as dict keys
class Client:
    host: str
    tcp_port: int
    context: ssl.SSLContext
    server_hostname: str | None = None
    session: ssl.SSLSession | None = None
    timeout: float = 5.0
    inbox: list[dict[str, Any]] = field(default_factory=list)
    datagrams: list[Datagram] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._cond = threading.Condition()
        self.closed = threading.Event()
        t0 = time.perf_counter()
        raw = socket.create_connection((self.host, self.tcp_port), timeout=self.timeout)
        self.tcp_connect_s = time.perf_counter() - t0
        self.sock = self.context.wrap_socket(raw, server_hostname=self.server_hostname or self.host,
                                             session=self.session)
        self.handshake_s = time.perf_counter() - t0
        # OpenSSL does not support one SSL object being used by two threads at once (a reader blocked in recv
        # while another thread sends). Every TLS read and write therefore holds this lock, and reads poll.
        self._io = threading.Lock()
        self.sock.settimeout(READ_POLL_S)
        self.version = self.sock.version()
        self.cipher = self.sock.cipher()
        self.welcome: dict[str, Any] | None = None
        self.up: Key | None = None
        self.down: Key | None = None
        self.udp: socket.socket | None = None
        # Endpoint validation (protocol/README.md §4.2 from 0f9df04): answer an authentic CHALLENGE that echoes one
        # of the last RECENT_REGISTERS REGISTER packet numbers, from the socket it arrived on. Attack tests turn
        # auto_respond off and answer (or forward) challenges themselves.
        self.auto_respond = True
        self.recent_registers: list[int] = []
        self.answered: list[tuple[int, bytes, int]] = []  # (echoed REGISTER pn, challenge bytes, RESPONSE pn)
        threading.Thread(target=self._read_tcp, daemon=True).start()

    # ------------------------------------------------------------- TCP (TLS)
    def _recv_exact(self, count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            with self._io:
                try:
                    chunk = self.sock.recv(count - len(data))
                except (socket.timeout, ssl.SSLWantReadError):
                    chunk = None
            if chunk is None:
                time.sleep(0)  # let a waiting sender take the lock
                continue
            if not chunk:
                raise ConnectionError("closed")
            data += chunk
        return bytes(data)

    def _read_tcp(self) -> None:
        try:
            while True:
                (length,) = struct.unpack(">I", self._recv_exact(4))
                message = json.loads(self._recv_exact(length))
                with self._cond:
                    self.inbox.append(message)
                    self._cond.notify_all()
        except (OSError, ConnectionError, ValueError, ssl.SSLError):
            pass
        finally:
            self.closed.set()
            with self._cond:
                self._cond.notify_all()

    def send_raw(self, data: bytes) -> None:
        with self._io:
            self.sock.settimeout(self.timeout)
            try:
                self.sock.sendall(data)
            finally:
                self.sock.settimeout(READ_POLL_S)

    def send(self, message: dict[str, Any]) -> None:
        body = json.dumps(message, separators=(",", ":")).encode()
        self.send_raw(struct.pack(">I", len(body)) + body)

    def expect(self, mtype: str, where: Callable[[dict[str, Any]], bool] | None = None,
               timeout: float = 3.0) -> dict[str, Any] | None:
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for i, m in enumerate(self.inbox):
                    if m.get("type") == mtype and (where is None or where(m)):
                        return self.inbox.pop(i)
                remaining = deadline - time.monotonic()
                if remaining <= 0 or (self.closed.is_set() and not self.inbox):
                    return None
                self._cond.wait(min(remaining, 0.1))

    def hello(self, username: str, protocol: int = 2, resume_token: str | None = None,
              heartbeat: bool = True) -> dict[str, Any] | None:
        message: dict[str, Any] = {"type": "hello", "protocol": protocol, "username": username,
                                   "client": "netvoice-verifier"}
        if resume_token:
            message["resume_token"] = resume_token
        self.send(message)
        reply = None
        deadline = time.monotonic() + 3
        while reply is None and time.monotonic() < deadline:
            reply = self.expect("welcome", timeout=0.1) or self.expect("error", timeout=0.1)
        if reply and reply["type"] == "welcome":
            self.welcome = reply
            self.up = Key(reply["voice"]["up"])
            self.down = Key(reply["voice"]["down"])
            if heartbeat:
                threading.Thread(target=self._heartbeat, daemon=True).start()
        return reply

    def _heartbeat(self) -> None:
        while not self.closed.wait(4.0):
            try:
                self.send({"type": "ping", "t": int(time.monotonic() * 1000) & 0xFFFFFFFF})
            except OSError:
                return

    @property
    def client_id(self) -> int:
        assert self.welcome is not None
        return int(self.welcome["client_id"])

    # ------------------------------------------------------------- UDP
    def open_udp(self) -> socket.socket:
        sock = self.new_udp_socket()
        self.udp = sock
        return sock

    def new_udp_socket(self) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind((self.host, 0))
        if hasattr(socket, "SIO_UDP_CONNRESET"):  # Windows: ignore ICMP port-unreachable resets
            sock.ioctl(socket.SIO_UDP_CONNRESET, False)
        threading.Thread(target=self._read_udp, args=(sock,), daemon=True).start()
        return sock

    def _read_udp(self, sock: socket.socket) -> None:
        while True:
            try:
                data, source = sock.recvfrom(4096)
            except OSError:
                if sock.fileno() == -1:
                    return
                continue
            d = Datagram(data, source, time.perf_counter(), sock)
            with self._cond:
                self.datagrams.append(d)
                self._cond.notify_all()
            if self.auto_respond:
                self.answer_challenge(d)

    def server_udp(self) -> tuple[str, int]:
        assert self.welcome is not None
        return self.host, int(self.welcome["udp_port"])

    def open_challenge(self, d: Datagram) -> tuple[int, bytes] | None:
        """(echoed REGISTER pn, challenge bytes) if ``d`` is a CHALLENGE this client must accept (§4.2 rule 4)."""
        if self.down is None or d.source != self.server_udp():
            return None
        opened = self.try_open(d.data)
        if not opened or opened[0] != CHALLENGE or len(opened[2]) != CHALLENGE_INNER.size:
            return None
        echoed, challenge = CHALLENGE_INNER.unpack(opened[2])
        return (echoed, challenge) if echoed in self.recent_registers else None

    def response(self, challenge: bytes) -> bytes:
        assert self.up is not None
        return self.up.seal(RESPONSE, challenge)

    def answer_challenge(self, d: Datagram) -> bool:
        got = self.open_challenge(d)
        if got is None or any(a[1] == got[1] for a in self.answered):
            return False
        data = self.response(got[1])
        self.answered.append((got[0], got[1], HEADER.unpack_from(data)[4]))
        (d.sock or self.udp).sendto(data, self.server_udp())
        return True

    def challenges(self, since: int = 0) -> list[tuple[Datagram, int, bytes]]:
        """Every authentic CHALLENGE received (from index ``since`` of ``datagrams``)."""
        out = []
        with self._cond:
            items = list(self.datagrams[since:])
        for d in items:
            opened = self.try_open(d.data)
            if opened and opened[0] == CHALLENGE and len(opened[2]) == CHALLENGE_INNER.size:
                out.append((d,) + CHALLENGE_INNER.unpack(opened[2]))
        return out

    def sendto(self, data: bytes, sock: socket.socket | None = None) -> None:
        assert self.welcome is not None
        (sock or self.udp).sendto(data, (self.host, int(self.welcome["udp_port"])))

    def seal_register(self) -> tuple[int, bytes]:
        """A fresh REGISTER, remembered so that a CHALLENGE echoing it is accepted."""
        assert self.up is not None
        data = self.up.seal(REGISTER, b"")
        pn = HEADER.unpack_from(data)[4]
        self.recent_registers = (self.recent_registers + [pn])[-RECENT_REGISTERS:]
        return pn, data

    def register(self, sock: socket.socket | None = None, timeout: float = 2.0) -> bool:
        """Send an authenticated REGISTER and wait for a REGISTER_ACK that echoes its packet number. With a server
        that validates endpoints (§4.2), the reader thread answers the CHALLENGE in between."""
        pn, data = self.seal_register()
        self.sendto(data, sock)
        return self.wait_ack(pn, timeout) is not None

    def wait_ack(self, pn: int, timeout: float = 2.0) -> Datagram | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._cond:
                for d in self.datagrams:
                    opened = self.try_open(d.data)
                    if opened and opened[0] == REGISTER_ACK and ACK_INNER.unpack(opened[2])[0] == pn:
                        return d
                self._cond.wait(0.05)
        return None

    def try_open(self, data: bytes) -> tuple[int, int, bytes] | None:
        assert self.down is not None
        try:
            return self.down.open(data)
        except (InvalidTag, struct.error, ValueError):
            return None

    def audio(self, session_id: int, burst_id: int, sequence: int, pcm: bytes, speaker: int | None = None,
              pn: int | None = None) -> bytes:
        assert self.up is not None
        inner = AUDIO_INNER.pack(self.client_id if speaker is None else speaker, session_id, burst_id,
                                 sequence) + pcm
        return self.up.seal(AUDIO, inner, pn)

    def audio_frames(self) -> list[tuple[Datagram, int, bytes]]:
        """(datagram, packet_number, inner) of every received AUDIO datagram that authenticates."""
        out = []
        with self._cond:
            for d in self.datagrams:
                opened = self.try_open(d.data)
                if opened and opened[0] == AUDIO:
                    out.append((d, opened[1], opened[2]))
        return out

    def close(self) -> None:
        try:
            self.send({"type": "bye"})
        except OSError:
            pass
        for sock in (self.sock, self.udp):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
