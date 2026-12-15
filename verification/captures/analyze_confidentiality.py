r"""Independent confidentiality analysis of NetVoice packet captures (verifier-owned).

Usage:
    python verification/captures/analyze_confidentiality.py --before before-v1.4.0.pcapng
        --after after-02352b9.pcapng --keylog-capture keylog-run.pcapng --keylog keylog-run.tls-keys.txt
        --out <dir>

Every capture is read with the display filter ``tcp.port == 6000 or udp.port == 6001``. Unreadable bytes alone
are not treated as proof of encryption; the analysis also:
  1. searches every reassembled TCP stream and UDP payload for known plaintext (JSON keys, usernames, tokens);
  2. tests the audio position of every voice datagram for the 440 Hz test tone (Goertzel power ratio);
  3. for the key-logged capture, decrypts TLS with tshark and the clients' key log, takes the voice keys from
     the decrypted welcome messages, decrypts every captured UDP datagram with AES-256-GCM and compares the
     recovered PCM with the exact tone that was sent (positive control), and repeats it without the key log,
     with a wrong key and with a flipped bit (negative controls);
  4. checks that no (direction, key id, packet number) repeats (nonce uniqueness) and measures sizes.
Voice keys are used in memory only and never written to the results.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from cryptography.exceptions import InvalidTag  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402
from nv2client import AUDIO, AUDIO_INNER, HEADER, REGISTER, REGISTER_ACK, b64, nonce, tone_frames  # noqa: E402

TSHARK = r"C:\Program Files\Wireshark\tshark.exe"
DISPLAY_FILTER = "tcp.port == 6000 or udp.port == 6001"
DECODE_TLS = ["-d", "tcp.port==6000,tls"]  # Wireshark assigns TCP 6000 to X11 by default
V1 = struct.Struct(">HBBIIIHH")  # protocol 1 (NetVoice <= 1.4.0) UDP header, protocol/README.md at v1.4.0
FIELDS = ["frame.number", "frame.time_relative", "frame.len", "tcp.stream", "tcp.srcport", "tcp.dstport",
          "tcp.seq", "tcp.payload", "udp.srcport", "udp.dstport", "udp.payload"]
MARKERS = [b'"type":', b'"hello"', b'"welcome"', b'"username":', b'"session_token":', b'"udp_token":',
           b'"resume_token":', b'"roster"', b'"talk_granted"', b'"invite"', b'"voice":', b'"key":']
NAMES = ["Ana", "Ben", "Cara", "Dan", "Eve", "Kira", "Lumo", "Mira"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tshark(*args: str) -> str:
    return subprocess.run([TSHARK, *args], capture_output=True, text=True, check=True, encoding="utf-8").stdout


def packets(capture: Path) -> list[dict[str, str]]:
    fields = sum((["-e", f] for f in FIELDS), [])
    out = tshark("-r", str(capture), "-Y", DISPLAY_FILTER, "-T", "fields", "-E", "separator=/t",
                 "-E", "occurrence=f", *fields)
    rows = []
    for line in out.splitlines():
        cols = line.split("\t") + [""] * len(FIELDS)
        rows.append(dict(zip(FIELDS, cols)))
    return rows


def hexbytes(text: str) -> bytes:
    return bytes.fromhex(text.replace(":", ""))


def tcp_streams(rows: list[dict[str, str]]) -> dict[tuple[int, int, int], bytes]:
    """Reassemble each direction of each TCP stream by sequence number (retransmitted overlap removed)."""
    parts: dict[tuple[int, int, int], dict[int, bytes]] = collections.defaultdict(dict)
    for r in rows:
        if r["tcp.stream"] and r["tcp.payload"]:
            key = (int(r["tcp.stream"]), int(r["tcp.srcport"]), int(r["tcp.dstport"]))
            parts[key].setdefault(int(r["tcp.seq"]), hexbytes(r["tcp.payload"]))
    streams = {}
    for key, segments in parts.items():
        data, end = bytearray(), None
        for seq in sorted(segments):
            chunk = segments[seq]
            if end is not None and seq < end:
                chunk = chunk[end - seq:]
            data += chunk
            end = seq + len(segments[seq]) if end is None else max(end, seq + len(segments[seq]))
        streams[key] = bytes(data)
    return streams


def udp_datagrams(rows: list[dict[str, str]]) -> list[tuple[int, int, bytes]]:
    return [(int(r["udp.srcport"]), int(r["udp.dstport"]), hexbytes(r["udp.payload"]))
            for r in rows if r["udp.payload"]]


def json_frames(data: bytes) -> list[dict]:
    out = []
    while len(data) >= 4:
        (n,) = struct.unpack(">I", data[:4])
        if not 1 <= n <= 65536 or len(data) < 4 + n:
            break
        try:
            out.append(json.loads(data[4:4 + n]))
        except ValueError:
            break
        data = data[4 + n:]
    return out


def tone_ratio(pcm: bytes, freq: float = 440.0, rate: int = 16000) -> float:
    """Share of the frame's power at ``freq`` (Goertzel): about 1 for the tone, about 2/320 for random bytes."""
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm[:len(pcm) // 2 * 2])
    coeff = 2 * math.cos(2 * math.pi * freq / rate)
    s1 = s2 = 0.0
    for x in samples:
        s1, s2 = x + coeff * s1 - s2, s1
    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
    energy = sum(x * x for x in samples)
    return power / (energy * len(samples) / 2) if energy else 0.0


def exposure(streams: dict, datagrams: list) -> dict:
    blobs = list(streams.values()) + [d for _, _, d in datagrams]
    joined = b"\x00".join(blobs)
    return {
        "json_markers": {m.decode(): joined.count(m) for m in MARKERS},
        "usernames_quoted": {n: joined.count(f'"{n}"'.encode()) for n in NAMES},
        "usernames_anywhere": {n: joined.count(n.encode()) for n in NAMES},
    }


def size_profile(rows: list[dict[str, str]], datagrams: list) -> dict:
    tcp_payload = sum(len(r["tcp.payload"].replace(":", "")) // 2 for r in rows if r["tcp.payload"])
    sizes = collections.Counter(len(d) for _, _, d in datagrams)
    return {"frames": len(rows), "bytes_on_wire": sum(int(r["frame.len"]) for r in rows),
            "tcp_payload_bytes": tcp_payload, "udp_payload_bytes": sum(len(d) for _, _, d in datagrams),
            "udp_datagrams": len(datagrams), "udp_sizes": dict(sorted(sizes.items()))}


def tls_summary(capture: Path) -> list[dict]:
    out = tshark("-r", str(capture), *DECODE_TLS, "-Y", "tls.handshake.type == 2", "-T", "fields", "-E", "separator=/t",
                 "-e", "tcp.stream", "-e", "tls.handshake.version", "-e", "tls.handshake.extensions.supported_version",
                 "-e", "tls.handshake.ciphersuite")
    result = []
    for line in out.splitlines():
        stream, legacy, supported, suite = (line.split("\t") + ["", "", "", ""])[:4]
        version = "TLS 1.3" if "0x0304" in supported else "TLS 1.2" if "0x0303" in legacy else legacy
        result.append({"stream": int(stream), "version": version, "cipher_suite": suite})
    certs = tshark("-r", str(capture), *DECODE_TLS, "-Y", "tls.handshake.type == 11", "-T", "fields", "-e", "tcp.stream")
    visible = sorted({int(s) for s in certs.split()})
    for r in result:
        r["certificate_visible_in_clear"] = r["stream"] in visible
    return result


def protocol1_report(capture: Path) -> dict:
    rows = packets(capture)
    streams, datagrams = tcp_streams(rows), udp_datagrams(rows)
    messages = collections.Counter()
    tokens = 0
    for (_, _, dport), data in streams.items():
        for m in json_frames(data):
            messages[m.get("type")] += 1
            tokens += "udp_token" in m or "session_token" in m
    audio = [d for _, _, d in datagrams if len(d) >= 20 and V1.unpack_from(d)[2] == 3]
    readable = [V1.unpack_from(d) for d in audio]
    tone = [tone_ratio(d[20:]) for d in audio]
    return {
        "sha256": sha256(capture), "sizes": size_profile(rows, datagrams), "exposure": exposure(streams, datagrams),
        "readable_control_messages": dict(messages), "messages_carrying_tokens": tokens,
        "audio_datagrams": len(audio),
        "audio_with_440hz_tone_in_clear": sum(r > 0.5 for r in tone),
        "audio_headers_readable": {"speakers": sorted({h[3] for h in readable}),
                                   "sessions": sorted({h[4] for h in readable}),
                                   "bursts": sorted({h[5] for h in readable})},
    }


def protocol2_report(capture: Path) -> dict:
    rows = packets(capture)
    streams, datagrams = tcp_streams(rows), udp_datagrams(rows)
    first_bytes = collections.Counter(data[:1].hex() for (_, _, dport), data in streams.items() if dport == 6000)
    headers = [HEADER.unpack_from(d) + (sport, dport, len(d)) for sport, dport, d in datagrams if len(d) >= 16]
    audio = [d for _, _, d in datagrams if len(d) == 686]
    tone = [tone_ratio(d[16 + AUDIO_INNER.size:16 + AUDIO_INNER.size + 640]) for d in audio]
    nonces = [("up" if dport == 6001 else "down", kid, pn) for _, _, _, kid, pn, sport, dport, _ in headers]
    return {
        "sha256": sha256(capture), "sizes": size_profile(rows, datagrams), "exposure": exposure(streams, datagrams),
        "client_streams_first_byte": dict(first_bytes),
        "json_frames_parsable_without_keys": sum(len(json_frames(d)) for d in streams.values()),
        "tls": tls_summary(capture),
        "udp_versions": dict(collections.Counter(h[1] for h in headers)),
        "udp_types": dict(collections.Counter(h[2] for h in headers)),
        "audio_datagrams": len(audio),
        "audio_with_440hz_tone_at_pcm_position": sum(r > 0.5 for r in tone),
        "max_tone_ratio_at_pcm_position": round(max(tone), 4) if tone else None,
        "distinct_key_ids": {"up": len({k for d, k, _ in nonces if d == "up"}),
                             "down": len({k for d, k, _ in nonces if d == "down"})},
        "nonce_pairs": len(nonces), "nonce_pairs_repeated": len(nonces) - len(set(nonces)),
    }


def follow_tls(capture: Path, stream: int, keylog: Path | None) -> tuple[bytes, bytes]:
    args = ["-r", str(capture), *DECODE_TLS]
    if keylog is not None:
        args += ["-o", f"tls.keylog_file:{keylog}"]
    out = tshark(*args, "-q", "-z", f"follow,tls,raw,{stream}")
    first, second = bytearray(), bytearray()
    body = False
    for line in out.splitlines():
        if line.startswith("Node 1:"):
            body = True
            continue
        if not body or line.startswith("====") or not line.strip():
            continue
        (second if line.startswith("\t") else first).extend(bytes.fromhex(line.strip()))
    return bytes(first), bytes(second)


def keylog_report(capture: Path, keylog: Path, sent_tone: list[bytes]) -> dict:
    rows = packets(capture)
    streams, datagrams = tcp_streams(rows), udp_datagrams(rows)
    # "follow,tls" numbers TLS streams (tls.stream) from 0; they differ from tcp.stream when a TCP connection
    # carried no TLS (the scenario's port probe), so walk one more index than there are TCP streams.
    welcomes, hellos, no_key_bytes = [], [], 0
    for sid in range(len({k[0] for k in streams}) + 1):
        first, second = follow_tls(capture, sid, keylog)
        if not first and not second:
            continue
        a, b = json_frames(first), json_frames(second)
        client, server = (a, b) if any(m.get("type") == "hello" for m in a) else (b, a)
        hellos += [m["username"] for m in client if m.get("type") == "hello"]
        welcomes += [m for m in server if m.get("type") == "welcome"]
        plain = follow_tls(capture, sid, None)
        no_key_bytes += len(plain[0]) + len(plain[1])
    up = {w["voice"]["up"]["key_id"]: (w["username"], w["voice"]["up"]) for w in welcomes}
    down = {w["voice"]["down"]["key_id"]: (w["username"], w["voice"]["down"]) for w in welcomes}

    def open_with(material: dict, data: bytes) -> bytes:
        return AESGCM(b64(material["key"])).decrypt(nonce(b64(material["iv"]), HEADER.unpack_from(data)[4]),
                                                    data[16:], data[:16])

    opened = collections.Counter()
    failures = 0
    tone_exact: dict[str, int] = collections.Counter()
    audio_frames: dict[str, list[tuple[int, bytes]]] = collections.defaultdict(list)
    for sport, dport, data in datagrams:
        _, _, ptype, kid, pn = HEADER.unpack_from(data)
        table, direction = (up, "up") if dport == 6001 else (down, "down")
        if kid not in table:
            failures += 1
            continue
        name, material = table[kid]
        try:
            inner = open_with(material, data)
        except InvalidTag:
            failures += 1
            continue
        opened[f"{direction}:{name}:{ {REGISTER: 'REGISTER', REGISTER_ACK: 'ACK', AUDIO: 'AUDIO'}[ptype]}"] += 1
        if ptype == AUDIO:
            speaker, session, burst, seq = AUDIO_INNER.unpack(inner[:AUDIO_INNER.size])
            pcm = inner[AUDIO_INNER.size:]
            audio_frames[f"{direction}:{name}"].append((seq, pcm))
            tone_exact[f"{direction}:{name}"] += seq < len(sent_tone) and pcm == sent_tone[seq]

    kira_up = [d for _, dport, d in datagrams if dport == 6001 and len(d) == 686]
    lumo_down_key = next(m for _, (n, m) in down.items() if n == "Lumo")
    kira_up_key = next(m for _, (n, m) in up.items() if n == "Kira")
    wrong_key_opened = 0
    for d in kira_up:
        try:
            open_with(lumo_down_key, d)
            wrong_key_opened += 1
        except InvalidTag:
            pass
    tampered_opened = 0
    for d in kira_up:
        flipped = d[:200] + bytes([d[200] ^ 0x01]) + d[201:]
        try:
            open_with(kira_up_key, flipped)
            tampered_opened += 1
        except InvalidTag:
            pass
    return {
        "sha256": sha256(capture), "keylog_sha256": sha256(keylog),
        "tls": tls_summary(capture),
        "exposure_without_keys": exposure(streams, datagrams),
        "decrypted_tls_bytes_without_keylog": no_key_bytes,
        "hellos_recovered_with_keylog": hellos,
        "welcomes_recovered_with_keylog": [w["username"] for w in welcomes],
        "voice_keys_recovered": {"up_key_ids": len(up), "down_key_ids": len(down),
                                 "cipher": sorted({w["voice"]["cipher"] for w in welcomes})},
        "udp_opened_with_recovered_keys": dict(sorted(opened.items())),
        "udp_not_opened": failures,
        "audio_frames_recovered": {k: len(v) for k, v in audio_frames.items()},
        "audio_frames_equal_to_sent_tone": dict(tone_exact),
        "negative_controls": {
            "kira_uplink_audio_tested": len(kira_up),
            "opened_with_wrong_key (Lumo downlink)": wrong_key_opened,
            "opened_after_flipping_one_ciphertext_bit": tampered_opened,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--keylog-capture", type=Path, required=True)
    parser.add_argument("--keylog", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    report = {
        "display_filter": DISPLAY_FILTER,
        "tshark": tshark("--version").splitlines()[0],
        "before_protocol1_v1.4.0": protocol1_report(args.before),
        "after_protocol2_official_scenario": protocol2_report(args.after),
        "after_protocol2_keylog_run": protocol2_report(args.keylog_capture),
        "keylog_decryption": keylog_report(args.keylog_capture, args.keylog, tone_frames(440, 50)),
    }
    text = json.dumps(report, indent=2, ensure_ascii=False)
    (args.out / "capture-analysis.json").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
