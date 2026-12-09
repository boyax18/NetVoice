"""Simulated NetVoice client for testing with phones (results are [auto]/simulated, not physical).

Examples (repository root):

  # Join group 1 and record whatever a phone says for 30 s
  python server\\sim_client.py --server 192.168.1.10 --name Laptop --group 1 --listen 30 --record phone.wav

  # Join group 1 and send a 3-second 440 Hz tone to the phone
  python server\\sim_client.py --server 192.168.1.10 --name Laptop --group 1 --talk-tone 3

  # Call the user "Ana" directly and listen
  python server\\sim_client.py --server 192.168.1.10 --name Laptop --call Ana --listen 30
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from netvoice.protocol import FRAME_BYTES, SAMPLE_RATE, TCP_PORT  # noqa: E402
from netvoice.simclient import SimClient, frame_rms_dbfs, tone_frames  # noqa: E402


def wait_for_user(client: SimClient, name: str, timeout: float) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            roster = client.expect("roster", timeout=max(0.1, deadline - time.monotonic()))
        except AssertionError:
            break
        for user in roster["users"]:
            if user["name"].casefold() == name.casefold() and user["id"] != client.client_id:
                return int(user["id"])
    raise SystemExit(f"user {name!r} did not appear within {timeout:.0f}s")


def summarize(packets: list) -> tuple[bytes, list[str]]:
    """Group packets by burst, report statistics, and build PCM with gaps filled by silence."""
    bursts: dict[int, list] = {}
    for packet, arrival in packets:
        bursts.setdefault(packet.burst_id, []).append((packet, arrival))
    lines: list[str] = []
    pcm = bytearray()
    for burst_id, items in bursts.items():
        seqs = [p.sequence for p, _ in items]
        unique = sorted(set(seqs))
        expected = unique[-1] - unique[0] + 1
        reordered = sum(1 for a, b in zip(seqs, seqs[1:]) if b < a)
        arrivals = [t for _, t in items]
        gaps = [(b - a) * 1000 for a, b in zip(arrivals, arrivals[1:])]
        jitter = statistics.pstdev(gaps) if len(gaps) > 1 else 0.0
        frames = {p.sequence: p.payload for p, _ in items}
        audio = b"".join(frames.get(s, bytes(FRAME_BYTES)) for s in range(unique[0], unique[-1] + 1))
        pcm.extend(audio)
        loudest = max(frame_rms_dbfs(p.payload) for p, _ in items)
        lines.append(
            f"burst {burst_id} from client {items[0][0].client_id}: {len(unique)}/{expected} frames "
            f"({expected * 20 / 1000:.2f} s), missing {expected - len(unique)}, duplicates {len(seqs) - len(unique)}, "
            f"reordered {reordered}, inter-arrival jitter {jitter:.1f} ms, overall RMS {frame_rms_dbfs(audio):.1f} dBFS, "
            f"loudest frame {loudest:.1f} dBFS"
        )
    return bytes(pcm), lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NetVoice simulated client")
    parser.add_argument("--server", required=True, help="server IPv4 address")
    parser.add_argument("--tcp-port", type=int, default=TCP_PORT, help=f"server control port (default {TCP_PORT})")
    parser.add_argument("--name", default="Simulator")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--group", type=int, help="group session id to join")
    target.add_argument("--call", help="username to call directly")
    parser.add_argument("--wait", type=float, default=60.0, help="seconds to wait for --call user to connect")
    parser.add_argument("--talk-tone", type=float, default=0.0, help="send a 440 Hz tone for this many seconds")
    parser.add_argument("--repeat", type=int, default=1, help="number of tone bursts")
    parser.add_argument("--listen", type=float, default=0.0, help="seconds to receive audio")
    parser.add_argument("--record", help="write received audio to this WAV file")
    args = parser.parse_args(argv)

    client = SimClient(args.server, args.tcp_port, heartbeat_s=5.0)
    reply = client.hello(args.name)
    if reply["type"] != "welcome":
        print(f"rejected: {reply}")
        return 1
    print(f"connected as {reply['username']} (client {reply['client_id']}), floor={reply['floor_scope']}")
    if not client.register_udp(timeout=5.0):
        print("UDP registration failed: no REGISTER_ACK (check firewall/UDP port)")
        return 1
    print("UDP voice endpoint registered")

    session_id = None
    if args.group is not None:
        session_id = client.join(args.group)["session"]["id"]
        print(f"joined group session {session_id}")
    elif args.call:
        user_id = wait_for_user(client, args.call, args.wait)
        client.send({"type": "call", "user_id": user_id})
        message = client.expect("session", lambda m: m["reason"] == "call" and m["session"], timeout=5)
        session_id = message["session"]["id"]
        print(f"direct session {session_id}: {message['session']['name']}")

    if args.talk_tone > 0 and session_id is not None:
        for index in range(args.repeat):
            result = client.talk(session_id, tone_frames(args.talk_tone))
            print(f"tone burst {index + 1}: {result['type']} {result.get('burst_id', result.get('reason'))}")
            time.sleep(1.0)

    if args.listen > 0:
        print(f"listening for {args.listen:.0f} s ...", flush=True)
        packets = client.collect_audio(args.listen)
        if not packets:
            print("no audio received")
        else:
            pcm, lines = summarize(packets)
            print("\n".join(lines))
            if args.record:
                with wave.open(args.record, "wb") as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(SAMPLE_RATE)
                    wav.writeframes(pcm)
                print(f"wrote {args.record} ({len(pcm) / (SAMPLE_RATE * 2):.2f} s)")
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
