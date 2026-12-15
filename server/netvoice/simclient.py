"""Blocking simulated NetVoice client for automated tests and manual phone tests.

Simulated clients exercise the real server over real sockets, but they are NOT
physical devices; results obtained with them are labelled [auto].

Protocol 2: the control connection is TLS, verified against the NetVoice Communication CA with the
server's IP address checked against the certificate; voice datagrams are sealed with the keys from
``welcome`` (``voicecrypto``). There is no plaintext mode.
"""

from __future__ import annotations

import queue
import socket
import ssl
import struct
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from .protocol import (
    ACK_INNER,
    CHALLENGE_INNER,
    FRAME_BYTES,
    MAX_CLIENT_FRAME,
    MAX_SERVER_FRAME,
    PROTOCOL_VERSION,
    PT_AUDIO,
    PT_CHALLENGE,
    PT_REGISTER,
    PT_REGISTER_ACK,
    PT_RESPONSE,
    TCP_PORT,
    UDP_RECV_BUFFER,
    FrameDecoder,
    Packet,
    PacketError,
    decode_audio_inner,
    decode_header,
    encode_audio_inner,
    encode_frame,
    parse_body,
)
from .security import TLS12_CIPHERS
from .voicecrypto import KeyMaterial, ReceiveKey, SendKey

SILENCE = bytes(FRAME_BYTES)
RELEASE_SETTLE_S = 0.1  # pause between the last frame and talk_release (see SimClient.talk)


def client_context(ca_file: str | Path, maximum_version: ssl.TLSVersion | None = None) -> ssl.SSLContext:
    """TLS client settings matching the Android app: only the NetVoice CA, IP identity check, TLS 1.2+."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # verify_mode=CERT_REQUIRED, check_hostname=True
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if maximum_version is not None:
        context.maximum_version = maximum_version
    context.set_ciphers(TLS12_CIPHERS)
    context.load_verify_locations(cafile=str(ca_file))
    return context


class SimClient:
    def __init__(self, host: str = "127.0.0.1", tcp_port: int = TCP_PORT, timeout: float = 5.0,
                 heartbeat_s: float | None = None, *, source_host: str | None = None,
                 ca_file: str | Path | None = None, context: ssl.SSLContext | None = None,
                 server_hostname: str | None = None, session: ssl.SSLSession | None = None) -> None:
        if context is None:
            if ca_file is None:
                raise ValueError("a CA file or TLS context is required (protocol 2 has no plaintext mode)")
            context = client_context(ca_file)
        self.host = host
        self.source_host = source_host
        raw = socket.create_connection((host, tcp_port), timeout=timeout,
                                       source_address=(source_host, 0) if source_host else None)
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            # The server's IP address is the identity that its certificate must name.
            self.sock = context.wrap_socket(raw, server_hostname=server_hostname or host, session=session)
        except BaseException:
            raw.close()
            raise
        self.sock.settimeout(None)
        self.tls_version = self.sock.version()
        self._decoder = FrameDecoder(MAX_SERVER_FRAME)
        self._inbox: list[dict[str, Any]] = []
        self._cond = threading.Condition()
        self._send_lock = threading.Lock()
        self.closed = threading.Event()
        self.welcome: dict[str, Any] | None = None
        self.udp: socket.socket | None = None
        self._acks: queue.Queue[int] = queue.Queue()  # acknowledged REGISTER packet numbers
        self.audio: queue.Queue[tuple[Packet, float]] = queue.Queue()
        self._key_lock = threading.Lock()
        self.up_key: SendKey | None = None
        self.down_keys: dict[int, ReceiveKey] = {}  # current and recently replaced downlink keys
        self.epoch = 0
        self.udp_rejected = 0
        self.answer_challenges = True  # tests switch this off to act as an address that cannot answer
        self.challenges: queue.Queue[tuple[int, bytes]] = queue.Queue()  # (REGISTER echoed, challenge) received
        self._heartbeat_s = heartbeat_s
        threading.Thread(target=self._read_tcp, daemon=True).start()

    # ---------------------------------------------------------------- TCP
    def _read_tcp(self) -> None:
        try:
            while True:
                data = self.sock.recv(65536)
                if not data:
                    break
                for body in self._decoder.feed(data):
                    message = parse_body(body)
                    if message.get("type") == "voice_keys":
                        self._rekey(message)
                    with self._cond:
                        self._inbox.append(message)
                        self._cond.notify_all()
        except (OSError, ValueError):
            pass
        finally:
            self.closed.set()
            with self._cond:
                self._cond.notify_all()

    def send(self, message: dict[str, Any]) -> None:
        self.send_raw(encode_frame(message, MAX_CLIENT_FRAME))

    def send_raw(self, data: bytes) -> None:
        with self._send_lock:
            self.sock.sendall(data)

    def expect(self, mtype: str, where: Callable[[dict[str, Any]], bool] | None = None,
               timeout: float = 3.0) -> dict[str, Any]:
        """Remove and return the first received message of ``mtype`` matching ``where``."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for index, message in enumerate(self._inbox):
                    if message["type"] == mtype and (where is None or where(message)):
                        return self._inbox.pop(index)
                remaining = deadline - time.monotonic()
                if remaining <= 0 or (self.closed.is_set() and not self._inbox):
                    types = [m["type"] for m in self._inbox]
                    raise AssertionError(f"no {mtype!r} message within {timeout}s; inbox={types}")
                self._cond.wait(remaining)

    def latest(self, mtype: str, timeout: float = 1.0) -> dict[str, Any]:
        """Wait briefly for traffic to settle and return the newest ``mtype`` message, discarding older ones."""
        first = self.expect(mtype, timeout=timeout)
        time.sleep(0.15)
        with self._cond:
            newer = [m for m in self._inbox if m["type"] == mtype]
            self._inbox = [m for m in self._inbox if m["type"] != mtype]
        return newer[-1] if newer else first

    def clear(self) -> None:
        with self._cond:
            self._inbox.clear()

    def has(self, mtype: str) -> bool:
        with self._cond:
            return any(m["type"] == mtype for m in self._inbox)

    def _install_keys(self, voice: dict[str, Any]) -> None:
        up = KeyMaterial.parse(voice["up"])
        down = KeyMaterial.parse(voice["down"])
        with self._key_lock:
            self.up_key = SendKey(up)
            self.down_keys[down.key_id] = ReceiveKey(down)
            while len(self.down_keys) > 2:  # keep the previous downlink key for in-flight datagrams
                self.down_keys.pop(next(iter(self.down_keys)))
            self.epoch = int(voice["epoch"])

    def _rekey(self, message: dict[str, Any]) -> None:
        self._install_keys(message["voice"])
        try:
            self.send({"type": "voice_keys_ack", "epoch": self.epoch})
        except OSError:
            pass

    def hello(self, username: str, resume_token: str | None = None,
              protocol: int = PROTOCOL_VERSION) -> dict[str, Any]:
        message: dict[str, Any] = {"type": "hello", "protocol": protocol, "username": username,
                                   "client": "netvoice-simclient"}
        if resume_token:
            message["resume_token"] = resume_token
        self.send(message)
        deadline = time.monotonic() + 3.0
        with self._cond:
            while not self._inbox:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or self.closed.is_set():
                    raise AssertionError("no reply to hello")
                self._cond.wait(remaining)
            reply = self._inbox.pop(0)
        if reply["type"] == "welcome":
            self.welcome = reply
            self._install_keys(reply["voice"])
            if self._heartbeat_s:
                threading.Thread(target=self._heartbeat, daemon=True).start()
        return reply

    def _heartbeat(self) -> None:
        while not self.closed.wait(self._heartbeat_s):
            try:
                self.send({"type": "ping", "t": int(time.monotonic() * 1000) & 0xFFFFFFFF})
            except OSError:
                return

    @property
    def client_id(self) -> int:
        assert self.welcome is not None
        return int(self.welcome["client_id"])

    # ---------------------------------------------------------------- UDP
    def open_udp(self) -> None:
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind((self.source_host or "0.0.0.0", 0))
        threading.Thread(target=self._read_udp, daemon=True).start()

    def _read_udp(self) -> None:
        assert self.udp is not None
        try:
            while True:
                data, source = self.udp.recvfrom(UDP_RECV_BUFFER)
                arrived = time.monotonic()
                try:
                    if source != self.udp_address:
                        raise PacketError("wrong_source")
                    header = decode_header(data)
                    with self._key_lock:
                        key = self.down_keys.get(header.key_id)
                        if key is None:
                            raise PacketError("unknown_key")
                        inner = key.open(data, header.packet_number)
                    if header.type == PT_REGISTER_ACK:
                        self._acks.put(ACK_INNER.unpack(inner)[0])
                    elif header.type == PT_CHALLENGE:
                        echoed, value = CHALLENGE_INNER.unpack(inner)
                        self.challenges.put((echoed, value))
                        if self.answer_challenges:  # from this socket, so the challenged address answers
                            self.sendto(self.seal(PT_RESPONSE, value))
                    elif header.type == PT_AUDIO:
                        self.audio.put((decode_audio_inner(inner), arrived))
                    else:
                        raise PacketError("bad_type")
                except PacketError:
                    self.udp_rejected += 1
        except OSError:
            pass

    @property
    def udp_address(self) -> tuple[str, int]:
        assert self.welcome is not None
        return (self.host, int(self.welcome["udp_port"]))

    def sendto(self, data: bytes) -> None:
        assert self.udp is not None
        self.udp.sendto(data, self.udp_address)

    def seal(self, ptype: int, inner: bytes) -> bytes:
        with self._key_lock:
            assert self.up_key is not None
            return self.up_key.seal(ptype, inner)

    def register_udp(self, timeout: float = 2.0) -> bool:
        if self.udp is None:
            self.open_udp()
        assert self.welcome is not None
        deadline = time.monotonic() + timeout
        first_number: int | None = None
        while time.monotonic() < deadline:
            data = self.seal(PT_REGISTER, b"")
            if first_number is None:
                first_number = int.from_bytes(data[8:16], "big")
            self.sendto(data)
            try:
                if self._acks.get(timeout=0.3) >= first_number:  # an ACK for this attempt's REGISTERs
                    return True
            except queue.Empty:
                pass
        return False

    def send_audio(self, session_id: int, burst_id: int, sequence: int, pcm: bytes = SILENCE,
                   client_id: int | None = None) -> None:
        cid = self.client_id if client_id is None else client_id
        self.sendto(self.seal(PT_AUDIO, encode_audio_inner(cid, session_id, burst_id, sequence & 0xFFFF, pcm)))

    def recv_audio(self, timeout: float = 0.5) -> Packet | None:
        try:
            return self.audio.get(timeout=timeout)[0]
        except queue.Empty:
            return None

    def collect_audio(self, duration: float) -> list[tuple[Packet, float]]:
        end = time.monotonic() + duration
        packets: list[tuple[Packet, float]] = []
        while (remaining := end - time.monotonic()) > 0:
            try:
                packets.append(self.audio.get(timeout=remaining))
            except queue.Empty:
                break
        return packets

    # ------------------------------------------------------------ helpers
    def join(self, session_id: int) -> dict[str, Any]:
        self.send({"type": "join", "session_id": session_id})
        return self.expect("session", lambda m: m["session"] is not None and m["session"]["id"] == session_id)

    def request_talk(self, session_id: int) -> dict[str, Any]:
        self.send({"type": "talk_request", "session_id": session_id})
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            for mtype in ("talk_granted", "talk_denied"):
                with self._cond:
                    for index, message in enumerate(self._inbox):
                        if message["type"] == mtype and message["session_id"] == session_id:
                            return self._inbox.pop(index)
            time.sleep(0.01)
        raise AssertionError("no talk_granted/talk_denied")

    def talk(self, session_id: int, frames: Iterable[bytes], pace: bool = True,
             settle: float = RELEASE_SETTLE_S) -> dict[str, Any]:
        """Request the floor, send frames at 50 packets/s, and release. Returns the grant or denial.

        The release waits ``settle`` seconds after the last frame. TCP and UDP are separate paths, so a release sent at
        once can reach the server before the last datagram, which is then dropped as no longer from the speaker
        (protocol/README.md §4.3, I-04). Pass ``settle=0`` to send the release immediately.
        """
        reply = self.request_talk(session_id)
        if reply["type"] != "talk_granted":
            return reply
        burst = reply["burst_id"]
        start = time.monotonic()
        for seq, frame in enumerate(frames):
            if pace:
                delay = start + seq * 0.02 - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
            self.send_audio(session_id, burst, seq, frame)
        if settle > 0:
            time.sleep(settle)
        self.send({"type": "talk_release", "session_id": session_id, "burst_id": burst})
        return reply

    def close(self, graceful: bool = True) -> None:
        if graceful and not self.closed.is_set():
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
        self.closed.set()


def tone_frames(seconds: float, frequency: float = 440.0, amplitude: int = 8000) -> list[bytes]:
    import math

    frames: list[bytes] = []
    total = int(seconds * 50)
    n = 0
    for _ in range(total):
        samples = []
        for _ in range(FRAME_BYTES // 2):
            samples.append(int(amplitude * math.sin(2 * math.pi * frequency * n / 16000)))
            n += 1
        frames.append(struct.pack("<320h", *samples))
    return frames


def frame_rms_dbfs(pcm: bytes) -> float:
    import math

    count = len(pcm) // 2
    if count == 0:
        return float("-inf")
    samples = struct.unpack(f"<{count}h", pcm[: count * 2])
    mean_square = sum(s * s for s in samples) / count
    return 20 * math.log10(math.sqrt(mean_square) / 32768) if mean_square else float("-inf")
