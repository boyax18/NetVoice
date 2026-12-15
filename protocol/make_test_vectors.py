"""Regenerate protocol/test_vectors.json from the layouts in protocol/README.md (protocol 2).

The vectors are built with ``struct``, ``json`` and pyca/cryptography's AES-GCM directly, independently of
the server and Android implementations that are tested against them. The AEAD key and IV below are fixed,
public TEST values: they protect nothing and are never used by a server or app. Run from the repository
root with the server's virtual environment:

    python protocol/make_test_vectors.py
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = 0x4E56
VERSION = 2
HEADER = struct.Struct(">HBBIQ")  # 16 bytes, network byte order
AUDIO_INNER = struct.Struct(">IIIH")
TEST_KEY = bytes(range(32))  # public test value
TEST_IV = bytes.fromhex("a0a1a2a3a4a5a6a7a8a9aaab")  # public test value
TEST_KEY_ID = 0x01020304


def header(ptype: int, key_id: int, packet_number: int) -> bytes:
    return HEADER.pack(MAGIC, VERSION, ptype, key_id, packet_number)


def nonce(iv: bytes, packet_number: int) -> bytes:
    return (int.from_bytes(iv, "big") ^ packet_number).to_bytes(12, "big")


def seal(ptype: int, packet_number: int, inner: bytes, key: bytes = TEST_KEY, key_id: int = TEST_KEY_ID) -> bytes:
    aad = header(ptype, key_id, packet_number)
    return aad + AESGCM(key).encrypt(nonce(TEST_IV, packet_number), inner, aad)


def tcp_frame(obj: dict) -> bytes:
    body = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return struct.pack(">I", len(body)) + body


def flip(data: bytes, index: int) -> bytes:
    return data[:index] + bytes([data[index] ^ 0x01]) + data[index + 1:]


def main() -> None:
    pcm = b"".join(struct.pack("<h", i * 100 - 16000) for i in range(320))
    audio_inner = AUDIO_INNER.pack(7, 1, 42, 3) + pcm
    audio = seal(3, 7, audio_inner)
    register = seal(1, 0, b"")
    challenge_value = bytes(range(0xA0, 0xB0))  # a public test value; real challenges are random
    challenge_inner = struct.pack(">Q", 0) + challenge_value
    response = seal(5, 2, challenge_value)
    vectors = {
        "description": "NetVoice protocol 2 test vectors; see protocol/README.md. The AEAD key is a public test value; "
                       "the certificate's private key was discarded.",
        "tcp_frames": [
            {"name": "ping", "object": {"type": "ping", "t": 12345}},
            {"name": "hello_utf8", "object": {"type": "hello", "protocol": 2, "username": "Ana María"}},
        ],
        "aead": {
            "cipher": "AES-256-GCM",
            "key_hex": TEST_KEY.hex(),
            "iv_hex": TEST_IV.hex(),
            "key_id": TEST_KEY_ID,
            "nonces": [
                {"packet_number": n, "nonce_hex": nonce(TEST_IV, n).hex()}
                for n in (0, 1, 7, 0xFFFFFFFF, (1 << 23) - 1, (1 << 64) - 1)
            ],
            "valid": [
                {"name": "register", "type": 1, "packet_number": 0, "inner_hex": "", "hex": register.hex()},
                {"name": "register_ack", "type": 2, "packet_number": 5, "inner_hex": struct.pack(">Q", 0).hex(),
                 "hex": seal(2, 5, struct.pack(">Q", 0)).hex()},
                {"name": "audio", "type": 3, "packet_number": 7,
                 "client_id": 7, "session_id": 1, "burst_id": 42, "sequence": 3,
                 "payload_rule": "320 int16 little-endian samples, sample[i] = i*100 - 16000",
                 "inner_hex": audio_inner.hex(), "hex": audio.hex()},
                {"name": "audio_max_fields", "type": 3, "packet_number": (1 << 23) - 1,
                 "client_id": 0xFFFFFFFF, "session_id": 0xFFFFFFFF, "burst_id": 0xFFFFFFFF, "sequence": 0xFFFF,
                 "inner_hex": (AUDIO_INNER.pack(0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFF) + pcm).hex(),
                 "hex": seal(3, (1 << 23) - 1, AUDIO_INNER.pack(0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFF) + pcm).hex()},
                {"name": "challenge", "type": 4, "packet_number": 6, "echoed_register": 0,
                 "challenge_hex": challenge_value.hex(), "inner_hex": challenge_inner.hex(),
                 "hex": seal(4, 6, challenge_inner).hex()},
                {"name": "response", "type": 5, "packet_number": 2, "challenge_hex": challenge_value.hex(),
                 "inner_hex": challenge_value.hex(), "hex": response.hex()},
            ],
            "unauthentic": [
                {"name": "tag_modified", "hex": flip(audio, len(audio) - 1).hex()},
                {"name": "ciphertext_modified", "hex": flip(audio, 40).hex()},
                {"name": "header_type_and_size_kept_packet_number_modified",
                 "hex": (header(3, TEST_KEY_ID, 8) + audio[16:]).hex()},
                {"name": "wrong_key", "hex": seal(3, 7, audio_inner, key=bytes(32)).hex()},
                {"name": "register_tag_modified", "hex": flip(register, 20).hex()},
                {"name": "response_challenge_modified", "hex": flip(response, 20).hex()},
            ],
        },
        "udp_invalid": [
            {"name": "empty", "reason": "truncated", "hex": ""},
            {"name": "short_header", "reason": "truncated", "hex": register[:15].hex()},
            {"name": "bad_magic", "reason": "bad_magic", "hex": (b"XX" + register[2:]).hex()},
            {"name": "protocol1_register", "reason": "bad_version",
             "hex": (struct.pack(">HBBIIIHH", MAGIC, 1, 1, 7, 0, 0, 1, 8) + bytes.fromhex("0123456789abcdef")).hex()},
            {"name": "unknown_type", "reason": "bad_type", "hex": (header(9, TEST_KEY_ID, 0) + bytes(16)).hex()},
            {"name": "audio_truncated", "reason": "bad_length", "hex": audio[:-1].hex()},
            {"name": "audio_extended", "reason": "bad_length", "hex": (audio + b"\x00").hex()},
            {"name": "register_with_payload", "reason": "bad_length", "hex": seal(1, 0, b"\x00").hex()},
            {"name": "response_truncated", "reason": "bad_length", "hex": response[:-1].hex()},
        ],
        "sizes": {"register": 32, "register_ack": 40, "audio": 686, "challenge": 56, "response": 48, "header": 16,
                  "tag": 16},
    }
    for frame in vectors["tcp_frames"]:
        frame["hex"] = tcp_frame(frame["object"]).hex()
    out = Path(__file__).with_name("test_vectors.json")
    # The withdrawn-key vector was made once from a certificate whose private key was discarded, so it cannot be
    # regenerated here: carry it forward unchanged.
    previous = json.loads(out.read_text(encoding="utf-8"))
    vectors["withdrawn_key"] = previous["withdrawn_key"]
    out.write_text(json.dumps(vectors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
