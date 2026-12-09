"""Blocking simulated NetVoice client for automated tests and manual phone tests.

Simulated clients exercise the real server over real sockets, but they are NOT
physical devices; results obtained with them are labelled [auto].
"""

from __future__ import annotations

import queue
import socket
import struct
import threading
import time
from typing import Any, Callable, Iterable

from .protocol import (
    FRAME_BYTES,
    MAX_CLIENT_FRAME,
    MAX_SERVER_FRAME,
    PT_AUDIO,
    PT_REGISTER,
    PT_REGISTER_ACK,
    TCP_PORT,
    UDP_RECV_BUFFER,
    FrameDecoder,
    Packet,
    PacketError,
    decode_packet,
    encode_frame,
    encode_packet,
    parse_body,
)

SILENCE = bytes(FRAME_BYTES)


class SimClient:
    def __init__(self, host: str = "127.0.0.1", tcp_port: int = TCP_PORT, timeout: float = 5.0,
                 heartbeat_s: float | None = None, *, source_host: str | None = None) -> None:
        self.host = host
        self.source_host = source_host
        self.sock = socket.create_connection((host, tcp_port), timeout=timeout,
                                             source_address=(source_host, 0) if source_host else None)
        self.sock.settimeout(None)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._decoder = FrameDecoder(MAX_SERVER_FRAME)
        self._inbox: list[dict[str, Any]] = []
        self._cond = threading.Condition()
        self._send_lock = threading.Lock()
        self.closed = threading.Event()
        self.welcome: dict[str, Any] | None = None
        self.udp: socket.socket | None = None
        self._acks: queue.Queue[Packet] = queue.Queue()
        self.audio: queue.Queue[tuple[Packet, float]] = queue.Queue()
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

    def hello(self, username: str, resume_token: str | None = None, protocol: int = 1) -> dict[str, Any]:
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
                data, _ = self.udp.recvfrom(UDP_RECV_BUFFER)
                try:
                    packet = decode_packet(data)
                except PacketError:
                    continue
                if packet.type == PT_REGISTER_ACK:
                    self._acks.put(packet)
                elif packet.type == PT_AUDIO:
                    self.audio.put((packet, time.monotonic()))
        except OSError:
            pass

    @property
    def udp_address(self) -> tuple[str, int]:
        assert self.welcome is not None
        return (self.host, int(self.welcome["udp_port"]))

    def sendto(self, data: bytes) -> None:
        assert self.udp is not None
        self.udp.sendto(data, self.udp_address)

    def register_udp(self, timeout: float = 2.0) -> bool:
        if self.udp is None:
            self.open_udp()
        assert self.welcome is not None
        token = bytes.fromhex(self.welcome["udp_token"])
        deadline = time.monotonic() + timeout
        seq = 0
        while time.monotonic() < deadline:
            self.sendto(encode_packet(PT_REGISTER, self.client_id, sequence=seq, payload=token))
            try:
                ack = self._acks.get(timeout=0.3)
                if ack.client_id == self.client_id:
                    return True
            except queue.Empty:
                seq += 1
        return False

    def send_audio(self, session_id: int, burst_id: int, sequence: int, pcm: bytes = SILENCE,
                   client_id: int | None = None) -> None:
        cid = self.client_id if client_id is None else client_id
        self.sendto(encode_packet(PT_AUDIO, cid, session_id, burst_id, sequence & 0xFFFF, pcm))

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

    def talk(self, session_id: int, frames: Iterable[bytes], pace: bool = True) -> dict[str, Any]:
        """Request the floor, send frames at 50 packets/s, and release. Returns the grant or denial."""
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
