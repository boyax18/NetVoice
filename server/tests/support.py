"""Shared test helpers. Importing this module makes the ``netvoice`` package importable."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

SERVER_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = SERVER_DIR.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from netvoice.hub import Client, Hub, HubConfig  # noqa: E402
from netvoice.protocol import PT_AUDIO, PT_REGISTER, encode_packet  # noqa: E402
from netvoice.server import NetVoiceServer, ServerConfig  # noqa: E402

VECTORS = json.loads((REPO_DIR / "protocol" / "test_vectors.json").read_text(encoding="utf-8"))


def body(**message: Any) -> bytes:
    return json.dumps(message).encode("utf-8")


class HubHarness:
    """Drives a Hub with a fake clock and records every effect."""

    def __init__(self, **config: Any) -> None:
        self.now = 1000.0
        self.sent: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self.closed: list[int] = []
        self.datagrams: list[tuple[bytes, Any]] = []
        self.hub = Hub(HubConfig(**config), self._send, self._close, self._sendto, lambda: self.now)
        self._ports = 40000

    def _send(self, client: Client, message: dict[str, Any]) -> None:
        self.sent[client.id].append(message)

    def _close(self, client: Client) -> None:
        self.closed.append(client.id)

    def _sendto(self, data: bytes, addr: Any) -> None:
        self.datagrams.append((data, addr))

    def connect(self, name: str, resume_token: str | None = None, udp: bool = True) -> Client:
        message: dict[str, Any] = {"type": "hello", "protocol": 1, "username": name}
        if resume_token:
            message["resume_token"] = resume_token
        client, error = self.hub.hello(object(), json.dumps(message).encode())
        assert client is not None, error
        if udp:
            self.register(client)
        return client

    def register(self, client: Client, addr: Any = None) -> Any:
        if addr is None:
            self._ports += 1
            addr = ("10.0.0.%d" % (client.id % 250 + 1), self._ports)
        self.hub.datagram(encode_packet(PT_REGISTER, client.id, payload=client.udp_token), addr)
        return addr

    def frame(self, client: Client, **message: Any) -> None:
        self.hub.frame(client, body(**message))

    def invite(self, caller: Client, callee: Client) -> int:
        """Send a direct-call invitation and return its id (asserts that it is pending)."""
        self.frame(caller, type="call", user_id=callee.id)
        invite = self.last(callee, "invite")
        assert invite["direction"] == "incoming" and invite["peer_id"] == caller.id, invite
        return invite["invite_id"]

    def open_call(self, caller: Client, callee: Client) -> int:
        """Open a direct session, accepting an invitation if the callee is in a group."""
        if callee.session is None:
            self.frame(caller, type="call", user_id=callee.id)
        else:
            self.frame(callee, type="call_accept", invite_id=self.invite(caller, callee))
        assert caller.session is not None and caller.session.kind == "direct", "call not opened"
        return caller.session.id

    def messages(self, client: Client, mtype: str) -> list[dict[str, Any]]:
        return [m for m in self.sent[client.id] if m["type"] == mtype]

    def last(self, client: Client, mtype: str) -> dict[str, Any]:
        found = self.messages(client, mtype)
        assert found, f"client {client.id} received no {mtype}"
        return found[-1]

    def clear(self) -> None:
        self.sent.clear()
        self.datagrams.clear()

    def audio(self, client: Client, session_id: int, burst_id: int, seq: int, addr: Any = None) -> None:
        self.hub.datagram(encode_packet(PT_AUDIO, client.id, session_id, burst_id, seq, bytes(640)),
                          addr if addr is not None else client.udp_addr)

    def audio_recipients(self) -> list[Any]:
        return [addr for _, addr in self.datagrams]


class ServerThread:
    """Runs a real NetVoiceServer on loopback with ephemeral ports in a background event loop."""

    def __init__(self, **hub_config: Any) -> None:
        self.loop = asyncio.new_event_loop()
        self.server = NetVoiceServer(ServerConfig(host="127.0.0.1", tcp_port=0, udp_port=0,
                                                  hub=HubConfig(**hub_config)))
        self._thread = threading.Thread(target=self.loop.run_forever, daemon=True)

    def __enter__(self) -> "ServerThread":
        self._thread.start()
        asyncio.run_coroutine_threadsafe(self.server.start(), self.loop).result(5)
        return self

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    def stop(self) -> None:
        if self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.server.close(), self.loop).result(5)
            self.loop.call_soon_threadsafe(self.loop.stop)
            self._thread.join(5)
        if not self.loop.is_running() and not self.loop.is_closed():
            self.loop.close()

    def call(self, fn: Any, *args: Any) -> Any:
        """Run ``fn`` on the server loop and return its result."""
        async def runner() -> Any:
            return fn(*args)
        return asyncio.run_coroutine_threadsafe(runner(), self.loop).result(5)

    @property
    def tcp_port(self) -> int:
        return self.server.tcp_port

    @property
    def stats(self) -> dict[str, int]:
        return self.call(lambda: dict(self.server.hub.stats))
