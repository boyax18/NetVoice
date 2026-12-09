"""Regenerate protocol/test_vectors.json from the layouts in protocol/README.md.

This script deliberately uses only ``struct`` and ``json`` so the vectors are
independent of the server and Android implementations that are tested
against them. Run from the repository root:

    python protocol/make_test_vectors.py
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

MAGIC = 0x4E56
VERSION = 1
HEADER = struct.Struct(">HBBIIIHH")  # 20 bytes, network byte order


def udp(ptype: int, client_id: int, session_id: int, burst_id: int, seq: int, payload: bytes) -> bytes:
    return HEADER.pack(MAGIC, VERSION, ptype, client_id, session_id, burst_id, seq, len(payload)) + payload


def tcp_frame(obj: dict) -> bytes:
    body = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return struct.pack(">I", len(body)) + body


def main() -> None:
    pcm = b"".join(struct.pack("<h", i * 100 - 16000) for i in range(320))
    token = bytes.fromhex("0123456789abcdef")
    vectors = {
        "description": "NetVoice protocol v1 test vectors; see protocol/README.md",
        "tcp_frames": [
            {"name": "ping", "object": {"type": "ping", "t": 12345}},
            {"name": "hello_utf8", "object": {"type": "hello", "protocol": 1, "username": "Ana María"}},
        ],
        "udp_valid": [
            {
                "name": "register",
                "type": 1, "client_id": 7, "session_id": 0, "burst_id": 0, "sequence": 1,
                "payload_hex": token.hex(),
                "hex": udp(1, 7, 0, 0, 1, token).hex(),
            },
            {
                "name": "register_ack",
                "type": 2, "client_id": 7, "session_id": 0, "burst_id": 0, "sequence": 1,
                "payload_hex": "",
                "hex": udp(2, 7, 0, 0, 1, b"").hex(),
            },
            {
                "name": "audio",
                "type": 3, "client_id": 7, "session_id": 1, "burst_id": 42, "sequence": 3,
                "payload_rule": "320 int16 little-endian samples, sample[i] = i*100 - 16000",
                "payload_hex": pcm.hex(),
                "hex": udp(3, 7, 1, 42, 3, pcm).hex(),
            },
            {
                "name": "audio_max_fields",
                "type": 3, "client_id": 4294967295, "session_id": 4294967295, "burst_id": 4294967295, "sequence": 65535,
                "payload_hex": pcm.hex(),
                "hex": udp(3, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFF, pcm).hex(),
            },
        ],
        "udp_invalid": [
            {"name": "empty", "reason": "truncated", "hex": ""},
            {"name": "short_header", "reason": "truncated", "hex": udp(2, 7, 0, 0, 1, b"")[:19].hex()},
            {"name": "bad_magic", "reason": "bad_magic",
             "hex": (b"XX" + udp(2, 7, 0, 0, 1, b"")[2:]).hex()},
            {"name": "bad_version", "reason": "bad_version",
             "hex": HEADER.pack(MAGIC, 2, 2, 7, 0, 0, 1, 0).hex()},
            {"name": "unknown_type", "reason": "bad_type",
             "hex": HEADER.pack(MAGIC, VERSION, 9, 7, 0, 0, 1, 0).hex()},
            {"name": "length_mismatch", "reason": "bad_length",
             "hex": (HEADER.pack(MAGIC, VERSION, 3, 7, 1, 42, 3, 640) + pcm[:600]).hex()},
            {"name": "audio_wrong_size", "reason": "bad_length",
             "hex": udp(3, 7, 1, 42, 3, pcm[:638]).hex()},
            {"name": "register_wrong_size", "reason": "bad_length",
             "hex": udp(1, 7, 0, 0, 1, token[:4]).hex()},
        ],
    }
    for frame in vectors["tcp_frames"]:
        frame["hex"] = tcp_frame(frame["object"]).hex()
    out = Path(__file__).with_name("test_vectors.json")
    out.write_text(json.dumps(vectors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
