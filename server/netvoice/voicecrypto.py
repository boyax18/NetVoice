"""Protocol-2 UDP voice protection (SECURITY_ARCHITECTURE.md section 6.2).

Each datagram is sealed with AES-256-GCM (RFC 5116) through pyca/cryptography. The 16-byte cleartext header
is the associated data, so its type, key id and packet number are authenticated. The 96-bit nonce is the
key's IV XOR the 64-bit packet number (the TLS 1.3 construction, RFC 8446 section 5.3). Keys are random per
connection and direction and never stored, and a sender never reuses a packet number under one key, so no
(key, nonce) pair repeats. No cryptographic primitive is implemented here.
"""

from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass
from typing import Any, Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .protocol import HEADER_SIZE, PacketError, encode_header

CIPHER_NAME = "AES-256-GCM"
KEY_BYTES = 32
IV_BYTES = 12
# RFC 9001 section 6.6 limits AES-GCM to 2^23 packets per key for confidentiality. NetVoice rekeys at half of
# that and never sends or accepts a packet number at or above the limit.
REKEY_AFTER_PACKETS = 1 << 22
PACKET_LIMIT = 1 << 23
REPLAY_WINDOW_PACKETS = 128


def make_nonce(iv: bytes, packet_number: int) -> bytes:
    return (int.from_bytes(iv, "big") ^ packet_number).to_bytes(IV_BYTES, "big")


class PacketWindow:
    """Sliding anti-replay window over 64-bit packet numbers (accept each number at most once)."""

    def __init__(self, size: int = REPLAY_WINDOW_PACKETS) -> None:
        self.size = size
        self.highest = -1
        self.bits = 0  # bit i set = highest - i already accepted

    def fresh(self, packet_number: int) -> bool:
        if packet_number > self.highest:
            return True
        offset = self.highest - packet_number
        return offset < self.size and not (self.bits >> offset) & 1

    def mark(self, packet_number: int) -> None:
        if packet_number > self.highest:
            shift = packet_number - self.highest
            self.bits = ((self.bits << shift) | 1) & ((1 << self.size) - 1) if shift < self.size else 1
            self.highest = packet_number
        else:
            self.bits |= 1 << (self.highest - packet_number)


@dataclass
class KeyMaterial:
    key_id: int
    key: bytes
    iv: bytes

    @classmethod
    def generate(cls, key_id: int) -> "KeyMaterial":
        return cls(key_id, secrets.token_bytes(KEY_BYTES), secrets.token_bytes(IV_BYTES))

    def export(self) -> dict[str, Any]:
        """JSON form sent to the client inside TLS only. Never log it."""
        return {"key_id": self.key_id, "key": base64.b64encode(self.key).decode("ascii"),
                "iv": base64.b64encode(self.iv).decode("ascii")}

    @classmethod
    def parse(cls, value: Any) -> "KeyMaterial":
        if not isinstance(value, dict):
            raise ValueError("key material must be an object")
        key_id = value.get("key_id")
        if not isinstance(key_id, int) or isinstance(key_id, bool) or not 0 < key_id <= 0xFFFFFFFF:
            raise ValueError("invalid key_id")
        key = base64.b64decode(value.get("key", ""), validate=True)
        iv = base64.b64decode(value.get("iv", ""), validate=True)
        if len(key) != KEY_BYTES or len(iv) != IV_BYTES:
            raise ValueError("invalid key or iv length")
        return cls(key_id, key, iv)

    def __repr__(self) -> str:  # keep secrets out of logs and tracebacks
        return f"KeyMaterial(key_id={self.key_id})"


class SendKey:
    """Seals datagrams for one direction; the packet number starts at 0 and only increases."""

    def __init__(self, material: KeyMaterial, limit: int = PACKET_LIMIT) -> None:
        self.key_id = material.key_id
        self._iv = material.iv
        self._aead = AESGCM(material.key)
        self._limit = limit
        self.next_packet_number = 0

    @property
    def exhausted(self) -> bool:
        return self.next_packet_number >= self._limit

    def seal(self, ptype: int, inner: bytes) -> bytes:
        if self.exhausted:
            raise PacketError("key_exhausted")
        packet_number = self.next_packet_number
        self.next_packet_number += 1
        header = encode_header(ptype, self.key_id, packet_number)
        return header + self._aead.encrypt(make_nonce(self._iv, packet_number), inner, header)


class ReceiveKey:
    """Opens datagrams for one direction: replay check, authentication, then window update."""

    def __init__(self, material: KeyMaterial, limit: int = PACKET_LIMIT) -> None:
        self.key_id = material.key_id
        self._iv = material.iv
        self._aead = AESGCM(material.key)
        self._limit = limit
        self.window = PacketWindow()

    def open(self, data: bytes, packet_number: int) -> bytes:
        """Return the inner plaintext of a datagram whose header was checked by ``decode_header``."""
        if packet_number >= self._limit:
            raise PacketError("key_exhausted")
        if not self.window.fresh(packet_number):
            raise PacketError("replay")
        header = bytes(data[:HEADER_SIZE])
        try:
            inner = self._aead.decrypt(make_nonce(self._iv, packet_number), bytes(data[HEADER_SIZE:]), header)
        except InvalidTag:
            raise PacketError("auth_failed") from None
        self.window.mark(packet_number)
        return inner


@dataclass(eq=False)
class VoiceKeys:
    """One key epoch of a client's voice link: uplink (client -> server) and downlink (server -> client)."""

    epoch: int
    up_material: KeyMaterial
    down_material: KeyMaterial
    up: ReceiveKey
    down: SendKey

    @classmethod
    def generate(cls, epoch: int, new_key_id: Callable[[], int], limit: int = PACKET_LIMIT) -> "VoiceKeys":
        up = KeyMaterial.generate(new_key_id())
        down = KeyMaterial.generate(new_key_id())
        return cls(epoch, up, down, ReceiveKey(up, limit), SendKey(down, limit))

    def export(self) -> dict[str, Any]:
        return {"cipher": CIPHER_NAME, "epoch": self.epoch, "up": self.up_material.export(),
                "down": self.down_material.export()}

    def __repr__(self) -> str:
        return f"VoiceKeys(epoch={self.epoch}, up={self.up_material.key_id}, down={self.down_material.key_id})"
