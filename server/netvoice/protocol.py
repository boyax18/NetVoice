"""NetVoice protocol 2 constants and codecs. Normative spec: protocol/README.md.

Protocol 2 (NetVoice 1.5.0) carries the unchanged length-prefixed JSON control frames inside TLS and
protects every UDP datagram with AES-256-GCM (see ``voicecrypto``). Protocol 1 survives here only so the
server can recognise an old app and answer it with ``unsupported_protocol``.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from typing import Any

PROTOCOL_VERSION = 2
LEGACY_PROTOCOL_VERSION = 1  # plaintext protocol of server 1.3.0 and apps up to 1.4.0
TCP_PORT = 6000  # default control port (changed from 5000 on 2026-12-09)
UDP_PORT = 6001  # default voice port (changed from 5001 on 2026-12-09)

# TCP framing
MAX_CLIENT_FRAME = 8192
MAX_SERVER_FRAME = 65536
LENGTH_PREFIX = struct.Struct(">I")

# Timing (milliseconds unless noted)
TLS_HANDSHAKE_TIMEOUT_S = 10.0  # TCP accept -> completed TLS handshake
HELLO_TIMEOUT_S = 10.0  # completed TLS handshake -> hello
HEARTBEAT_INTERVAL_MS = 5000
HEARTBEAT_TIMEOUT_MS = 15000
DEFAULT_MAX_TALK_MS = 60000
INVITE_TIMEOUT_MS = 30000  # unanswered direct-call invitations expire after this

# Audio format
SAMPLE_RATE = 16000
CHANNELS = 1
FRAME_MS = 20
FRAME_SAMPLES = 320
FRAME_BYTES = 640
AUDIO_FORMAT = {
    "encoding": "pcm_s16le",
    "sample_rate": SAMPLE_RATE,
    "channels": CHANNELS,
    "frame_ms": FRAME_MS,
    "frame_bytes": FRAME_BYTES,
}

# UDP packets (protocol 2): 16-byte cleartext header, authenticated as AES-GCM associated data,
# followed by the ciphertext of the inner plaintext and a 16-byte tag.
UDP_MAGIC = 0x4E56
UDP_VERSION = 2
PT_REGISTER = 1
PT_REGISTER_ACK = 2
PT_AUDIO = 3
PT_CHALLENGE = 4  # server -> client: a new address must prove it can read this connection's datagrams (§4.2)
PT_RESPONSE = 5  # client -> server: the challenge returned from the challenged address
HEADER = struct.Struct(">HBBIQ")  # magic, version, type, key_id, packet_number
HEADER_SIZE = HEADER.size  # 16
TAG_SIZE = 16
AUDIO_INNER = struct.Struct(">IIIH")  # speaker client_id, session_id, burst_id, sequence; then PCM
ACK_INNER = struct.Struct(">Q")  # packet number of the acknowledged REGISTER
CHALLENGE_BYTES = 16
CHALLENGE_INNER = struct.Struct(f">Q{CHALLENGE_BYTES}s")  # packet number of the REGISTER, random challenge
CHALLENGE_TIMEOUT_MS = 5000  # a challenge must be answered within one keepalive interval
INNER_SIZES = {PT_REGISTER: 0, PT_REGISTER_ACK: ACK_INNER.size, PT_AUDIO: AUDIO_INNER.size + FRAME_BYTES,
               PT_CHALLENGE: CHALLENGE_INNER.size, PT_RESPONSE: CHALLENGE_BYTES}
DATAGRAM_SIZES = {ptype: HEADER_SIZE + size + TAG_SIZE for ptype, size in INNER_SIZES.items()}  # 32, 40, 686, 56, 48
UDP_RECV_BUFFER = 2048
UINT32_MAX = 0xFFFFFFFF

USERNAME_MAX = 24
USERNAME_PUNCTUATION = frozenset(" ._-")


class PacketError(ValueError):
    """A UDP datagram is rejected. ``reason`` matches test vectors and server statistics."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class FrameError(ValueError):
    """A TCP frame length is outside the permitted range (fatal)."""


class MessageError(ValueError):
    """A TCP frame body is not a valid protocol message (non-fatal)."""


@dataclass(frozen=True, slots=True)
class Header:
    type: int
    key_id: int
    packet_number: int


@dataclass(frozen=True, slots=True)
class Packet:
    """A decrypted AUDIO datagram (speaker, session, burst, sequence and PCM)."""

    type: int
    client_id: int
    session_id: int
    burst_id: int
    sequence: int
    payload: bytes


def encode_header(ptype: int, key_id: int, packet_number: int) -> bytes:
    return HEADER.pack(UDP_MAGIC, UDP_VERSION, ptype, key_id, packet_number)


def decode_header(data: bytes) -> Header:
    """Check the cleartext layout of a protocol-2 datagram (before any decryption)."""
    if len(data) < HEADER_SIZE:
        raise PacketError("truncated")
    magic, version, ptype, key_id, packet_number = HEADER.unpack_from(data)
    if magic != UDP_MAGIC:
        raise PacketError("bad_magic")
    if version != UDP_VERSION:
        raise PacketError("bad_version")
    expected = DATAGRAM_SIZES.get(ptype)
    if expected is None:
        raise PacketError("bad_type")
    if len(data) != expected:
        raise PacketError("bad_length")
    return Header(ptype, key_id, packet_number)


def encode_audio_inner(client_id: int, session_id: int, burst_id: int, sequence: int, pcm: bytes) -> bytes:
    if len(pcm) != FRAME_BYTES:
        raise ValueError(f"audio frames are {FRAME_BYTES} bytes")
    return AUDIO_INNER.pack(client_id, session_id, burst_id, sequence) + pcm


def decode_audio_inner(inner: bytes) -> Packet:
    if len(inner) != INNER_SIZES[PT_AUDIO]:
        raise PacketError("bad_length")
    client_id, session_id, burst_id, sequence = AUDIO_INNER.unpack_from(inner)
    return Packet(PT_AUDIO, client_id, session_id, burst_id, sequence, bytes(inner[AUDIO_INNER.size:]))


def encode_frame(message: dict[str, Any], max_size: int = MAX_SERVER_FRAME) -> bytes:
    body = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if not 1 <= len(body) <= max_size:
        raise FrameError(f"frame of {len(body)} bytes exceeds {max_size}")
    return LENGTH_PREFIX.pack(len(body)) + body


def check_frame_length(length: int, max_size: int) -> None:
    if not 1 <= length <= max_size:
        raise FrameError(f"invalid frame length {length}")


class FrameDecoder:
    """Incremental decoder that tolerates arbitrary partial reads."""

    def __init__(self, max_size: int) -> None:
        self._max = max_size
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self._buffer.extend(data)
        bodies: list[bytes] = []
        while len(self._buffer) >= LENGTH_PREFIX.size:
            (length,) = LENGTH_PREFIX.unpack_from(self._buffer)
            check_frame_length(length, self._max)
            end = LENGTH_PREFIX.size + length
            if len(self._buffer) < end:
                break
            bodies.append(bytes(self._buffer[LENGTH_PREFIX.size:end]))
            del self._buffer[:end]
        return bodies


def parse_body(body: bytes) -> dict[str, Any]:
    try:
        message = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise MessageError("body is not UTF-8 JSON") from exc
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise MessageError("body is not an object with a string 'type'")
    return message


# Required/optional fields of client -> server messages.
_UINT = "uint"
CLIENT_MESSAGES: dict[str, tuple[dict[str, str], dict[str, str]]] = {
    "hello": ({"protocol": _UINT, "username": "str"}, {"resume_token": "str", "client": "str"}),
    "ping": ({"t": _UINT}, {}),
    "join": ({"session_id": _UINT}, {}),
    "call": ({"user_id": _UINT}, {}),  # invite a user to a direct session (needs acceptance)
    "call_accept": ({"invite_id": _UINT}, {}),
    "call_decline": ({"invite_id": _UINT}, {}),
    "call_cancel": ({"invite_id": _UINT}, {}),
    "leave": ({}, {}),
    "talk_request": ({"session_id": _UINT}, {}),
    "talk_release": ({"session_id": _UINT, "burst_id": _UINT}, {}),
    "bye": ({}, {}),
    "voice_keys_ack": ({"epoch": _UINT}, {}),  # confirms a voice_keys rekey (protocol 2)
}


def _field_ok(value: Any, kind: str) -> bool:
    if kind == _UINT:
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= UINT32_MAX
    return isinstance(value, str)


def validate_client_message(message: dict[str, Any]) -> dict[str, Any]:
    spec = CLIENT_MESSAGES.get(message["type"])
    if spec is None:
        raise MessageError(f"unknown message type {message['type']!r}")
    required, optional = spec
    for name, kind in required.items():
        if name not in message or not _field_ok(message[name], kind):
            raise MessageError(f"{message['type']}.{name} missing or invalid")
    for name, kind in optional.items():
        if name in message and message[name] is not None and not _field_ok(message[name], kind):
            raise MessageError(f"{message['type']}.{name} invalid")
    return message


def normalize_username(raw: str) -> str | None:
    """Return the trimmed username if valid per spec §2.4, else None."""
    name = raw.strip()
    if not 1 <= len(name) <= USERNAME_MAX:
        return None
    if all(ch.isalnum() or ch in USERNAME_PUNCTUATION for ch in name):
        return name
    return None


def username_key(name: str) -> str:
    return name.casefold()
