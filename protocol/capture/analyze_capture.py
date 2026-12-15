"""Report what an ordinary packet capture of NetVoice traffic exposes (ENC-13).

Usage:
    python protocol/capture/analyze_capture.py CAPTURE.pcapng [--tshark PATH]

The capture should contain only NetVoice traffic (TCP 6000 / UDP 6001), for example one made by
capture_scenario.py on the loopback adapter. The report does not prove that traffic is secure:
it shows whether control messages, credentials and voice are *readable* without keys.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import struct
import subprocess
from pathlib import Path

DEFAULT_TSHARK = r"C:\Program Files\Wireshark\tshark.exe"
V1_HEADER = struct.Struct(">HBBIIIHH")
SENSITIVE_MARKERS = [b'"type":', b'"username":', b'"session_token":', b'"udp_token":', b'"resume_token":',
                     b'"roster"', b'"talk_granted"', b'"invite"']
TONE_HZ = 440.0
SAMPLE_RATE = 16000


def tshark_rows(tshark: str, capture: Path) -> list[list[str]]:
    fields = ["frame.number", "frame.time_relative", "ip.src", "ip.dst", "tcp.stream", "tcp.srcport", "tcp.dstport",
              "udp.srcport", "udp.dstport", "data.data"]
    command = [tshark, "-r", str(capture), "-d", "tcp.port==6000,data", "-d", "udp.port==6001,data",
               "-Y", "data", "-T", "fields", "-E", "separator=\t"]
    for field in fields:
        command += ["-e", field]
    output = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    return [line.split("\t") for line in output.splitlines() if line.strip()]


def tls_summary(tshark: str, capture: Path) -> list[str]:
    command = [tshark, "-r", str(capture), "-d", "tcp.port==6000,tls", "-Y", "tls.handshake.type", "-T", "fields",
               "-E", "separator=\t", "-e", "tls.handshake.type", "-e", "tls.handshake.version",
               "-e", "tls.handshake.extensions.supported_version", "-e", "tls.handshake.ciphersuite"]
    output = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    counter = collections.Counter(line.strip() for line in output.splitlines() if line.strip())
    return [f"  {count} x {line}" for line, count in counter.most_common()]


def goertzel_ratio(pcm: bytes) -> float:
    """Fraction of signal power at 440 Hz if the bytes are read as PCM s16le (1.0 = pure tone)."""
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm[: len(pcm) // 2 * 2])
    n = len(samples)
    total = sum(s * s for s in samples)
    if total == 0:
        return 0.0
    w = 2 * math.pi * TONE_HZ / SAMPLE_RATE  # exact frequency (generalized Goertzel); random bytes give about 2/n
    coeff = 2 * math.cos(w)
    s1 = s2 = 0.0
    for sample in samples:
        s0 = sample + coeff * s1 - s2
        s2, s1 = s1, s0
    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
    return min(1.0, 2 * power / (n * total))


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = collections.Counter(data)
    return -sum(c / len(data) * math.log2(c / len(data)) for c in counts.values())


def frames_v1(stream: bytes) -> tuple[list[dict], int]:
    """Parse length-prefixed JSON frames. Returns (messages, unparsed_bytes)."""
    messages: list[dict] = []
    offset = 0
    while offset + 4 <= len(stream):
        (length,) = struct.unpack_from(">I", stream, offset)
        if not 1 <= length <= 65536 or offset + 4 + length > len(stream):
            break
        try:
            message = json.loads(stream[offset + 4: offset + 4 + length].decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            break
        if not isinstance(message, dict):
            break
        messages.append(message)
        offset += 4 + length
    return messages, len(stream) - offset


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("capture", type=Path)
    parser.add_argument("--tshark", default=DEFAULT_TSHARK)
    args = parser.parse_args()
    rows = tshark_rows(args.tshark, args.capture)
    tcp_streams: dict[tuple[str, str], bytearray] = collections.defaultdict(bytearray)
    udp_payloads: list[tuple[str, bytes]] = []
    for row in rows:
        row += [""] * (10 - len(row))
        _, _, src, dst, stream, sport, dport, usport, udport, data = row
        payload = bytes.fromhex(data.replace(":", ""))
        if stream:
            direction = "c2s" if dport == "6000" else "s2c"
            tcp_streams[(stream, direction)].extend(payload)
        elif usport or udport:
            udp_payloads.append(("c2s" if udport == "6001" else "s2c", payload))

    digest = hashlib.sha256(args.capture.read_bytes()).hexdigest()
    print(f"capture: {args.capture.name}")
    print(f"sha256:  {digest}")
    print(f"size:    {args.capture.stat().st_size} bytes")
    print()
    all_tcp = b"".join(tcp_streams.values())
    print(f"TCP 6000: {len({s for s, _ in tcp_streams})} connections, {len(all_tcp)} payload bytes")
    message_types: collections.Counter[str] = collections.Counter()
    unparsed = 0
    exposed: dict[str, set[str]] = collections.defaultdict(set)
    for (_, _), data in tcp_streams.items():
        messages, rest = frames_v1(bytes(data))
        unparsed += rest
        for message in messages:
            message_types[str(message.get("type"))] += 1
            for key in ("username", "session_token", "udp_token", "resume_token"):
                if isinstance(message.get(key), str):
                    exposed[key].add(message[key])
    print(f"  readable protocol-1 JSON messages: {sum(message_types.values())}; bytes not parseable as JSON frames: {unparsed}")
    if message_types:
        print("  message types: " + ", ".join(f"{t}={n}" for t, n in sorted(message_types.items())))
    for key, values in sorted(exposed.items()):
        print(f"  readable {key} values: {len(values)} (e.g. {sorted(values)[0][:12]}...)")
    print("  plaintext marker hits in TCP payloads: " + ", ".join(
        f"{m.decode()}={all_tcp.count(m)}" for m in SENSITIVE_MARKERS))
    print(f"  byte entropy of TCP payload: {entropy(all_tcp):.3f} bits/byte")
    tls = tls_summary(args.tshark, args.capture)
    print("  TLS handshake messages (type, record version, supported_version, cipher suite):")
    print("\n".join(tls) if tls else "  none")
    print()

    print(f"UDP 6001: {len(udp_payloads)} datagrams")
    sizes = collections.Counter((direction, len(p)) for direction, p in udp_payloads)
    print("  sizes: " + ", ".join(f"{d} {size} B x{n}" for (d, size), n in sorted(sizes.items())))
    v1 = collections.Counter()
    tokens_on_wire: set[str] = set()
    tone_ratios = []
    for direction, payload in udp_payloads:
        if len(payload) >= 20:
            magic, version, ptype, *_ = V1_HEADER.unpack_from(payload)
            if magic == 0x4E56:
                v1[(version, ptype)] += 1
                if version == 1 and ptype == 1 and len(payload) == 28:
                    tokens_on_wire.add(payload[20:].hex())
        if len(payload) >= 660:
            # Read the bytes after the first 20 as if they were PCM (true for protocol 1 AUDIO).
            tone_ratios.append(goertzel_ratio(payload[20:660]))
    print("  NV magic by (version, type): " + ", ".join(f"v{v}/t{t}={n}" for (v, t), n in sorted(v1.items())))
    udp_tokens = exposed.get("udp_token", set())
    print(f"  REGISTER tokens readable on the wire: {len(tokens_on_wire)}; "
          f"matching udp_token values read from TCP: {len(tokens_on_wire & udp_tokens)}")
    if tone_ratios:
        recovered = sum(1 for r in tone_ratios if r > 0.5)
        print(f"  audio-sized datagrams: {len(tone_ratios)}; 440 Hz test tone recoverable as plain PCM "
              f"in {recovered} ({100 * recovered / len(tone_ratios):.1f}%); median tone-power ratio "
              f"{sorted(tone_ratios)[len(tone_ratios) // 2]:.4f}")
        body = b"".join(p[20:] for _, p in udp_payloads if len(p) >= 660)
        print(f"  byte entropy of audio-sized datagram bodies: {entropy(body):.3f} bits/byte")


if __name__ == "__main__":
    main()
