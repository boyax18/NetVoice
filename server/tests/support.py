"""Shared test helpers. Importing this module makes the ``netvoice`` package importable.

All certificates and keys used by the tests are disposable: they are generated at run time into a temporary
directory (``TestPki``) and deleted when the test process exits. No key material is committed.
"""

from __future__ import annotations

import asyncio
import atexit
import datetime as dt
import json
import shutil
import sys
import tempfile
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

SERVER_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = SERVER_DIR.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from netvoice import pki  # noqa: E402
from netvoice.hub import Client, Hub, HubConfig  # noqa: E402
from netvoice.protocol import (  # noqa: E402
    ACK_INNER,
    CHALLENGE_INNER,
    PROTOCOL_VERSION,
    PT_AUDIO,
    PT_CHALLENGE,
    PT_REGISTER,
    PT_REGISTER_ACK,
    PT_RESPONSE,
    Packet,
    decode_audio_inner,
    decode_header,
    encode_audio_inner,
)
from netvoice.security import server_context  # noqa: E402
from netvoice.server import NetVoiceServer, ServerConfig  # noqa: E402
from netvoice.simclient import SimClient  # noqa: E402
from netvoice.voicecrypto import KeyMaterial, ReceiveKey, SendKey  # noqa: E402

VECTORS = json.loads((REPO_DIR / "protocol" / "test_vectors.json").read_text(encoding="utf-8"))


class TestPki:
    """Disposable CAs and server certificates for loopback tests."""

    def __init__(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="netvoice-test-pki-"))
        atexit.register(shutil.rmtree, self.dir, True)
        now = pki.utc_now()
        self.ca_key = pki.new_key()
        self.ca_cert = pki.build_ca(self.ca_key, "NetVoice TEST CA")
        self.ca = self._write("ca.pem", pki.cert_pem(self.ca_cert))
        other_key = pki.new_key()
        self.other_ca = self._write("other-ca.pem", pki.cert_pem(pki.build_ca(other_key, "Untrusted TEST CA")))
        self.server = self.issue("server", ["127.0.0.1"])
        self.wrong_ip = self.issue("wrong-ip", ["192.0.2.1"])
        self.expired = self.issue("expired", ["127.0.0.1"], not_before=now - dt.timedelta(days=30), days=10)
        self.not_yet_valid = self.issue("future", ["127.0.0.1"], not_before=now + dt.timedelta(days=2), days=10)
        self.client_auth_only = self.issue("client-auth", ["127.0.0.1"], server_auth=False)
        self.untrusted = self._issue_with(other_key, "untrusted", ["127.0.0.1"])

    def _write(self, name: str, data: bytes) -> Path:
        path = self.dir / name
        path.write_bytes(data)
        if name.endswith(".key"):
            path.chmod(0o600)  # on Linux the server refuses a private key that other users can read
        return path

    def _issue_with(self, ca_key: Any, name: str, ips: list[str], **options: Any) -> tuple[Path, Path]:
        ca_cert = self.ca_cert if ca_key is self.ca_key else pki.build_ca(ca_key, "Untrusted TEST CA")
        key = pki.new_key()
        cert = pki.build_server_certificate(ca_key, ca_cert, key.public_key(), pki.parse_ips(ips), **options)
        return self._write(f"{name}.pem", pki.cert_pem(cert)), self._write(f"{name}.key", pki.key_pem(key))

    def issue(self, name: str, ips: list[str], **options: Any) -> tuple[Path, Path]:
        return self._issue_with(self.ca_key, name, ips, **options)

    def context(self, which: tuple[Path, Path] | None = None):
        cert, key = which or self.server
        return server_context(cert, key)


PKI = TestPki()


def body(**message: Any) -> bytes:
    return json.dumps(message).encode("utf-8")


class ClientKeys:
    """The client half of one connection's voice keys, as a phone would hold them."""

    def __init__(self, voice: dict[str, Any]) -> None:
        self.down: dict[int, ReceiveKey] = {}
        self.install(voice)

    def install(self, voice: dict[str, Any]) -> None:
        self.epoch = voice["epoch"]
        self.up_material = KeyMaterial.parse(voice["up"])
        self.up = SendKey(self.up_material)
        down = KeyMaterial.parse(voice["down"])
        self.down[down.key_id] = ReceiveKey(down)

    def open(self, data: bytes) -> tuple[int, bytes]:
        header = decode_header(data)
        return header.type, self.down[header.key_id].open(data, header.packet_number)


class HubHarness:
    """Drives a Hub with a fake clock and records every effect."""

    def __init__(self, **config: Any) -> None:
        self.now = 1000.0
        self.sent: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self.closed: list[int] = []
        self.datagrams: list[tuple[bytes, Any]] = []
        self.keys: dict[int, ClientKeys] = {}
        self.hub = Hub(HubConfig(**config), self._send, self._close, self._sendto, lambda: self.now)
        self._ports = 40000

    def _send(self, client: Client, message: dict[str, Any]) -> None:
        self.sent[client.id].append(message)
        if message["type"] == "welcome":
            self.keys[client.id] = ClientKeys(message["voice"])
        elif message["type"] == "voice_keys":
            self.keys[client.id].install(message["voice"])

    def _close(self, client: Client) -> None:
        self.closed.append(client.id)

    def _sendto(self, data: bytes, addr: Any) -> None:
        self.datagrams.append((data, addr))

    def connect(self, name: str, resume_token: str | None = None, udp: bool = True) -> Client:
        message: dict[str, Any] = {"type": "hello", "protocol": PROTOCOL_VERSION, "username": name}
        if resume_token:
            message["resume_token"] = resume_token
        client, error = self.hub.hello(object(), json.dumps(message).encode())
        assert client is not None, error
        if udp:
            self.register(client)
        return client

    def sealed_register(self, client: Client) -> bytes:
        return self.keys[client.id].up.seal(PT_REGISTER, b"")

    def register(self, client: Client, addr: Any = None) -> Any:
        """Register ``addr`` as a phone would: REGISTER, then answer the server's challenge from ``addr``."""
        if addr is None:
            self._ports += 1
            addr = ("10.0.0.%d" % (client.id % 250 + 1), self._ports)
        self.hub.datagram(self.sealed_register(client), addr)
        challenge = self.challenge_to(client, addr)
        if challenge is not None:
            self.hub.datagram(self.sealed_response(client, challenge[1]), addr)
        return addr

    def challenge_to(self, client: Client, addr: Any) -> tuple[int, bytes] | None:
        """The (echoed REGISTER, challenge) of the last CHALLENGE sent to ``addr`` for ``client``, if any."""
        for data, to in reversed(self.datagrams):
            if to == addr and decode_header(data).type == PT_CHALLENGE:
                ptype, inner = self.keys[client.id].open(data)
                return CHALLENGE_INNER.unpack(inner)
        return None

    def sealed_response(self, client: Client, value: bytes) -> bytes:
        return self.keys[client.id].up.seal(PT_RESPONSE, value)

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

    def sealed_audio(self, client: Client, session_id: int, burst_id: int, seq: int, pcm: bytes = bytes(640),
                     speaker_id: int | None = None) -> bytes:
        inner = encode_audio_inner(client.id if speaker_id is None else speaker_id, session_id, burst_id, seq, pcm)
        return self.keys[client.id].up.seal(PT_AUDIO, inner)

    def audio(self, client: Client, session_id: int, burst_id: int, seq: int, addr: Any = None) -> None:
        self.hub.datagram(self.sealed_audio(client, session_id, burst_id, seq),
                          addr if addr is not None else client.udp_addr)

    def audio_recipients(self) -> list[Any]:
        return [addr for _, addr in self.datagrams]

    def received(self, client: Client) -> list[tuple[int, bytes]]:
        """Decrypt every datagram sent to ``client``'s endpoint with that client's keys."""
        return [self.keys[client.id].open(data) for data, addr in self.datagrams if addr == client.udp_addr]

    def received_audio(self, client: Client) -> list[Packet]:
        return [decode_audio_inner(inner) for ptype, inner in self.received(client) if ptype == PT_AUDIO]

    def received_acks(self, client: Client) -> list[int]:
        """REGISTER_ACKs sent to ``client``'s endpoint (other datagrams are left unopened)."""
        return [ACK_INNER.unpack(self.keys[client.id].open(data)[1])[0] for data, addr in self.datagrams
                if addr == client.udp_addr and decode_header(data).type == PT_REGISTER_ACK]


class ServerThread:
    """Runs a real NetVoiceServer on loopback with ephemeral ports in a background event loop."""

    def __init__(self, tls: tuple[Path, Path] | None = None, **hub_config: Any) -> None:
        self.loop = asyncio.new_event_loop()
        self.server = NetVoiceServer(ServerConfig(host="127.0.0.1", tcp_port=0, udp_port=0,
                                                  hub=HubConfig(**hub_config), tls=PKI.context(tls)))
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

    def client(self, **options: Any) -> SimClient:
        options.setdefault("ca_file", PKI.ca)
        return SimClient("127.0.0.1", self.tcp_port, **options)

    @property
    def tcp_port(self) -> int:
        return self.server.tcp_port

    @property
    def stats(self) -> dict[str, int]:
        return self.call(lambda: dict(self.server.hub.stats))
