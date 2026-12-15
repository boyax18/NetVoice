"""asyncio TCP/UDP transport for the NetVoice Hub.

Every control connection is TLS (protocol 2). The first byte decides how a new connection is handled:
``0x16`` starts a TLS handshake; ``0x00`` is the length prefix of a protocol-1 frame from an app up to 1.4.0,
which receives one plaintext ``unsupported_protocol`` error and is closed (no plaintext session ever starts);
anything else is closed. TLS runs through ``ssl.MemoryBIO`` so the byte read for this check is fed into the
handshake, and the same code works on every asyncio event loop (including the Windows Proactor loop).
"""

from __future__ import annotations

import asyncio
import logging
import ssl
import time
from dataclasses import dataclass
from typing import Any

from .hub import Address, Client, Hub, HubConfig
from .protocol import (
    HELLO_TIMEOUT_S,
    LEGACY_PROTOCOL_VERSION,
    LENGTH_PREFIX,
    MAX_CLIENT_FRAME,
    PROTOCOL_VERSION,
    TCP_PORT,
    TLS_HANDSHAKE_TIMEOUT_S,
    UDP_PORT,
    FrameError,
    check_frame_length,
    encode_frame,
)

log = logging.getLogger("netvoice.server")

MAX_WRITE_BUFFER = 256 * 1024
TICK_S = 0.25
EXTRA_PENDING_CONNECTIONS = 16
READ_CHUNK = 16384
TLS_RECORD_HANDSHAKE = 0x16  # first byte of a TLS ClientHello record
LEGACY_FIRST_BYTE = 0x00  # protocol-1 frames are at most 8 192 bytes, so their length starts with 0x00
LEGACY_LINGER_S = 1.0  # after the notice, wait this long for the old app to close first (bounded)
LEGACY_NOTICE = {
    "type": "error", "code": "unsupported_protocol", "fatal": True,
    "message": f"This server requires NetVoice 1.5.0 or later (encrypted protocol {PROTOCOL_VERSION}). "
               "Update the app in Settings > Application Updates.",
}


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    tcp_port: int = TCP_PORT
    udp_port: int = UDP_PORT
    hub: HubConfig | None = None
    stats_interval_s: float = 0.0
    tls: ssl.SSLContext | None = None  # required; see security.server_context()


class _TlsStream:
    """Server side of one TLS connection over an asyncio stream, driven through memory BIOs."""

    def __init__(self, context: ssl.SSLContext, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader = reader
        self._writer = writer
        self._incoming = ssl.MemoryBIO()
        self._outgoing = ssl.MemoryBIO()
        self.tls = context.wrap_bio(self._incoming, self._outgoing, server_side=True)

    def feed(self, data: bytes) -> None:
        self._incoming.write(data)

    def _flush(self) -> None:
        data = self._outgoing.read()
        if data and not self._writer.transport.is_closing():
            self._writer.write(data)

    async def _fill(self) -> None:
        data = await self._reader.read(READ_CHUNK)
        if not data:
            raise asyncio.IncompleteReadError(b"", None)
        self._incoming.write(data)

    async def handshake(self) -> None:
        while True:
            try:
                self.tls.do_handshake()
                self._flush()
                return
            except ssl.SSLWantReadError:
                self._flush()
                await self._fill()
            except ssl.SSLError:
                self._flush()  # deliver the alert that explains the failure
                raise

    async def readexactly(self, count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            try:
                chunk = self.tls.read(count - len(data))
            except ssl.SSLWantReadError:
                self._flush()
                await self._fill()
                continue
            except (ssl.SSLZeroReturnError, ssl.SSLEOFError):
                raise asyncio.IncompleteReadError(bytes(data), count) from None
            if not chunk:
                raise asyncio.IncompleteReadError(bytes(data), count)
            data += chunk
        self._flush()  # TLS 1.3 can answer records (for example a key update) while reading
        return bytes(data)

    def write(self, data: bytes) -> None:
        self.tls.write(data)
        self._flush()

    def close(self) -> None:
        try:
            self.tls.unwrap()  # queue close_notify; the peer's reply is not awaited
        except (ssl.SSLError, ValueError):
            pass
        self._flush()


class _Connection:
    def __init__(self, writer: asyncio.StreamWriter) -> None:
        self.writer = writer
        self.stream: _TlsStream | None = None
        self.closing = False

    def send(self, message: dict[str, Any]) -> bool:
        if self.closing or self.writer.transport.is_closing() or self.stream is None:
            return True  # peer already gone; cleanup happens in the read loop
        try:
            self.stream.write(encode_frame(message))
        except ssl.SSLError:
            return True  # the TLS session failed; the read loop ends the connection
        return self.writer.transport.get_write_buffer_size() <= MAX_WRITE_BUFFER

    def close(self) -> None:
        if not self.closing:
            self.closing = True
            if self.stream is not None and not self.writer.transport.is_closing():
                self.stream.close()
            self.writer.close()


class _UdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, server: "NetVoiceServer") -> None:
        self.server = server

    def datagram_received(self, data: bytes, addr: Address) -> None:
        self.server.hub.datagram(data, addr)

    def error_received(self, exc: Exception) -> None:  # e.g. ICMP port unreachable on Windows
        self.server.hub.stats["udp_socket_errors"] += 1
        log.debug("UDP socket error: %s", exc)


class NetVoiceServer:
    def __init__(self, config: ServerConfig) -> None:
        if config.tls is None:
            raise ValueError("NetVoice 1.5.0 requires a TLS server context (no plaintext mode)")
        self.config = config
        hub_config = config.hub or HubConfig()
        self._udp: asyncio.DatagramTransport | None = None
        self._tcp: asyncio.base_events.Server | None = None
        self._tasks: set[asyncio.Task[Any]] = set()
        self._pending = 0
        self.hub = Hub(hub_config, self._send, self._close, self._sendto, time.monotonic)

    # Hub callbacks -----------------------------------------------------
    def _send(self, client: Client, message: dict[str, Any]) -> None:
        conn: _Connection = client.conn
        if not conn.send(message) and client.open:
            self.hub.stats["slow_consumer_drops"] += 1
            log.warning("client %s exceeded the write buffer; disconnecting", client.id)
            asyncio.get_running_loop().call_soon(self.hub.drop, client)

    def _close(self, client: Client) -> None:
        client.conn.close()

    def _sendto(self, data: bytes, addr: Address) -> None:
        if self._udp is not None:
            self._udp.sendto(data, addr)

    # Lifecycle ---------------------------------------------------------
    @property
    def bound_host(self) -> str:
        assert self._udp is not None
        return self._udp.get_extra_info("sockname")[0]

    @property
    def tcp_port(self) -> int:
        assert self._tcp is not None
        return self._tcp.sockets[0].getsockname()[1]

    @property
    def udp_port(self) -> int:
        assert self._udp is not None
        return self._udp.get_extra_info("sockname")[1]

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._udp, _ = await loop.create_datagram_endpoint(
            lambda: _UdpProtocol(self), local_addr=(self.config.host, self.config.udp_port)
        )
        # Welcome messages must advertise the actual bound UDP port (matters when port 0 is used in tests).
        self.hub.config.udp_port = self.udp_port
        self._tcp = await asyncio.start_server(self._handle, self.config.host, self.config.tcp_port)
        self._spawn(self._tick_loop())
        if self.config.stats_interval_s > 0:
            self._spawn(self._stats_loop())
        log.info("listening on TCP %s:%s and UDP %s:%s", self.config.host, self.tcp_port,
                 self.config.host, self.udp_port)

    async def close(self) -> None:
        self.hub.shutdown()
        if self._tcp is not None:
            self._tcp.close()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._udp is not None:
            self._udp.close()
        if self._tcp is not None:
            await self._tcp.wait_closed()

    def _spawn(self, coro: Any) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            self.hub.tick()

    async def _stats_loop(self) -> None:
        while True:
            await asyncio.sleep(self.config.stats_interval_s)
            log.info("users=%d stats=%s", len(self.hub.clients), dict(sorted(self.hub.stats.items())))

    # Connections -------------------------------------------------------
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._spawn_current()
        conn = _Connection(writer)
        peer = writer.get_extra_info("peername")
        client: Client | None = None
        limit = self.hub.config.max_clients + EXTRA_PENDING_CONNECTIONS
        if len(self.hub.clients) + self._pending >= limit:
            self.hub.stats["connections_refused_busy"] += 1
            log.warning("refusing connection from %s: too many connections", peer)
            conn.close()
            return
        self._pending += 1
        stage = "tls_handshake"
        try:
            try:
                stream = await asyncio.wait_for(self._secure(reader, writer, conn), TLS_HANDSHAKE_TIMEOUT_S)
                if stream is None:
                    return
                stage = "hello"
                body = await asyncio.wait_for(_read_frame(stream), HELLO_TIMEOUT_S)
            finally:
                self._pending -= 1
            client, error = self.hub.hello(conn, body)
            if client is None:
                conn.send(error or {})
                log.info("rejected %s: %s", peer, (error or {}).get("code"))
                return
            log.info("client %s address %s (%s)", client.id, peer, stream.tls.version())
            stage = "control"
            while client.open:
                body = await _read_frame(stream)
                self.hub.frame(client, body)
        except FrameError as exc:
            self.hub.stats["frame_errors"] += 1
            conn.send({"type": "error", "code": "frame_too_large", "message": str(exc), "fatal": True})
        except asyncio.TimeoutError:
            self.hub.stats[f"{stage}_timeouts"] += 1
            log.info("%s timeout from %s", stage.replace("_", " "), peer)
        except ssl.SSLError as exc:
            self.hub.stats[f"{stage}_failed"] += 1
            log.info("TLS failure from %s: %s", peer, exc.reason or type(exc).__name__)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            if client is not None:
                self.hub.drop(client)
            conn.close()

    async def _secure(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                      conn: _Connection) -> _TlsStream | None:
        """Classify the connection by its first byte and complete the TLS handshake. None = closed."""
        first = await reader.readexactly(1)
        if first[0] == LEGACY_FIRST_BYTE:
            # An app speaking plaintext protocol 1. Tell it to update; never continue in plaintext.
            self.hub.stats["legacy_protocol_rejected"] += 1
            log.info("protocol %s connection from %s refused: update required",
                     LEGACY_PROTOCOL_VERSION, writer.get_extra_info("peername"))
            writer.write(encode_frame(LEGACY_NOTICE))
            await writer.drain()
            await _linger(reader, writer)
            return None
        if first[0] != TLS_RECORD_HANDSHAKE:
            self.hub.stats["tcp_not_tls"] += 1
            return None
        assert self.config.tls is not None
        stream = _TlsStream(self.config.tls, reader, writer)
        stream.feed(first)
        await stream.handshake()
        conn.stream = stream
        return stream

    def _spawn_current(self) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)


async def _linger(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Half-close, then discard input until the peer closes or LEGACY_LINGER_S passes.

    Closing a socket that still holds unread input makes the TCP stack send a reset, which can destroy the notice
    before the old app reads it. The wait is bounded by time and by bytes, so a peer cannot hold the slot.
    """
    try:
        if writer.can_write_eof():
            writer.write_eof()
        remaining = MAX_CLIENT_FRAME
        async with asyncio.timeout(LEGACY_LINGER_S):
            while remaining > 0 and (data := await reader.read(remaining)):
                remaining -= len(data)
    except (TimeoutError, ConnectionError, OSError):
        pass


async def _read_frame(reader: _TlsStream) -> bytes:
    header = await reader.readexactly(LENGTH_PREFIX.size)
    (length,) = LENGTH_PREFIX.unpack(header)
    check_frame_length(length, MAX_CLIENT_FRAME)
    return await reader.readexactly(length)
