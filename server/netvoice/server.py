"""asyncio TCP/UDP transport for the NetVoice Hub."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from .hub import Address, Client, Hub, HubConfig
from .protocol import (
    HELLO_TIMEOUT_S,
    LENGTH_PREFIX,
    MAX_CLIENT_FRAME,
    TCP_PORT,
    UDP_PORT,
    FrameError,
    check_frame_length,
    encode_frame,
)

log = logging.getLogger("netvoice.server")

MAX_WRITE_BUFFER = 256 * 1024
TICK_S = 0.25
EXTRA_PENDING_CONNECTIONS = 16


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    tcp_port: int = TCP_PORT
    udp_port: int = UDP_PORT
    hub: HubConfig | None = None
    stats_interval_s: float = 0.0


class _Connection:
    def __init__(self, writer: asyncio.StreamWriter) -> None:
        self.writer = writer
        self.closing = False

    def send(self, message: dict[str, Any]) -> bool:
        if self.closing or self.writer.transport.is_closing():
            return True  # peer already gone; cleanup happens in the read loop
        self.writer.write(encode_frame(message))
        return self.writer.transport.get_write_buffer_size() <= MAX_WRITE_BUFFER

    def close(self) -> None:
        if not self.closing:
            self.closing = True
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
            log.warning("refusing connection from %s: too many connections", peer)
            conn.close()
            return
        self._pending += 1
        try:
            try:
                body = await asyncio.wait_for(_read_frame(reader), HELLO_TIMEOUT_S)
            finally:
                self._pending -= 1
            client, error = self.hub.hello(conn, body)
            if client is None:
                conn.send(error or {})
                log.info("rejected %s: %s", peer, (error or {}).get("code"))
                return
            log.info("client %s address %s", client.id, peer)
            while client.open:
                body = await _read_frame(reader)
                self.hub.frame(client, body)
        except FrameError as exc:
            self.hub.stats["frame_errors"] += 1
            conn.send({"type": "error", "code": "frame_too_large", "message": str(exc), "fatal": True})
        except asyncio.TimeoutError:
            self.hub.stats["hello_timeouts"] += 1
            log.info("hello timeout from %s", peer)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            if client is not None:
                self.hub.drop(client)
            conn.close()

    def _spawn_current(self) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)


async def _read_frame(reader: asyncio.StreamReader) -> bytes:
    header = await reader.readexactly(LENGTH_PREFIX.size)
    (length,) = LENGTH_PREFIX.unpack(header)
    check_frame_length(length, MAX_CLIENT_FRAME)
    return await reader.readexactly(length)
