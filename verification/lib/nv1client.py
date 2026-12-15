"""Minimal NetVoice protocol-1 (plaintext, NetVoice <= 1.4.0) client for baseline measurements (verifier-owned).

Written from protocol/README.md at v1.4.0: 4-byte big-endian length + JSON control frames over plain TCP, and UDP
datagrams with the 20-byte header magic, version 1, type, client_id, session_id, burst_id, sequence,
payload_length. REGISTER carries the 8-byte udp_token from welcome. Used only to measure the 1.4.0 baseline.
"""

from __future__ import annotations

import json
import socket
import struct
import threading
import time
from typing import Any, Callable

V1 = struct.Struct(">HBBIIIHH")
MAGIC, VERSION = 0x4E56, 1
REGISTER, REGISTER_ACK, AUDIO = 1, 2, 3


class Datagram:
    __slots__ = ("data", "source", "at")

    def __init__(self, data: bytes, source: tuple[str, int], at: float) -> None:
        self.data, self.source, self.at = data, source, at


class Client1:
    def __init__(self, host: str, tcp_port: int, timeout: float = 5.0) -> None:
        self.host, self.tcp_port = host, tcp_port
        self._cond = threading.Condition()
        self.closed = threading.Event()
        self.inbox: list[dict[str, Any]] = []
        self.datagrams: list[Datagram] = []
        t0 = time.perf_counter()
        self.sock = socket.create_connection((host, tcp_port), timeout=timeout)
        self.tcp_connect_s = time.perf_counter() - t0
        self.handshake_s = self.tcp_connect_s  # no TLS in protocol 1
        self.sock.settimeout(None)
        self._send_lock = threading.Lock()
        self.welcome: dict[str, Any] | None = None
        self.udp: socket.socket | None = None
        self._reg_seq = 0
        threading.Thread(target=self._read_tcp, daemon=True).start()

    def _recv_exact(self, count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            chunk = self.sock.recv(count - len(data))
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
        except (OSError, ConnectionError, ValueError):
            pass
        finally:
            self.closed.set()
            with self._cond:
                self._cond.notify_all()

    def send(self, message: dict[str, Any]) -> None:
        body = json.dumps(message, separators=(",", ":")).encode()
        with self._send_lock:
            self.sock.sendall(struct.pack(">I", len(body)) + body)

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

    def hello(self, username: str, heartbeat: bool = True) -> dict[str, Any] | None:
        self.send({"type": "hello", "protocol": 1, "username": username, "client": "netvoice-verifier"})
        reply = None
        deadline = time.monotonic() + 3
        while reply is None and time.monotonic() < deadline:
            reply = self.expect("welcome", timeout=0.1) or self.expect("error", timeout=0.1)
        if reply and reply["type"] == "welcome":
            self.welcome = reply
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
        return int(self.welcome["client_id"])

    def open_udp(self) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind((self.host, 0))
        if hasattr(socket, "SIO_UDP_CONNRESET"):
            sock.ioctl(socket.SIO_UDP_CONNRESET, False)
        threading.Thread(target=self._read_udp, args=(sock,), daemon=True).start()
        self.udp = sock
        return sock

    def _read_udp(self, sock: socket.socket) -> None:
        while True:
            try:
                data, source = sock.recvfrom(4096)
            except OSError:
                if sock.fileno() == -1:
                    return
                continue
            at = time.perf_counter()
            with self._cond:
                self.datagrams.append(Datagram(data, source, at))
                self._cond.notify_all()

    def sendto(self, data: bytes) -> None:
        self.udp.sendto(data, (self.host, int(self.welcome["udp_port"])))

    def register(self, timeout: float = 2.0) -> bool:
        seq = self._reg_seq = (self._reg_seq + 1) & 0xFFFF
        token = bytes.fromhex(self.welcome["udp_token"])
        self.sendto(V1.pack(MAGIC, VERSION, REGISTER, self.client_id, 0, 0, seq, len(token)) + token)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._cond:
                for d in self.datagrams:
                    if len(d.data) == 20:
                        h = V1.unpack_from(d.data)
                        if h[2] == REGISTER_ACK and h[6] == seq:
                            return True
                self._cond.wait(0.05)
        return False

    def audio(self, session_id: int, burst_id: int, sequence: int, pcm: bytes) -> bytes:
        return V1.pack(MAGIC, VERSION, AUDIO, self.client_id, session_id, burst_id, sequence, len(pcm)) + pcm

    @staticmethod
    def parse_audio(data: bytes) -> tuple[int, int, int, int, bytes] | None:
        if len(data) < 20:
            return None
        _, version, ptype, speaker, session, burst, seq, length = V1.unpack_from(data)
        if version != VERSION or ptype != AUDIO or length != len(data) - 20:
            return None
        return speaker, session, burst, seq, data[20:]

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
