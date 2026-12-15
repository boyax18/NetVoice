"""Simulated NetVoice client for testing with phones (results are [auto]/simulated, not physical).

Protocol 2 (NetVoice 1.5.0): the connection is TLS and the server must present a certificate issued by the
NetVoice Communication CA that names the --server IP address. --ca defaults to the committed public CA
certificate (release/trust/netvoice-comm-ca.pem); pass a development CA for local tests. Run it with the
server's virtual environment (python -m pip install --require-hashes -r server/requirements.txt).

Examples (repository root):

  # Join group 1 and record whatever a phone says for 30 s
  python server\\sim_client.py --server 192.168.1.10 --name Laptop --group 1 --listen 30 --record phone.wav

  # Join group 1 and send a 3-second 440 Hz tone to the phone
  python server\\sim_client.py --server 192.168.1.10 --name Laptop --group 1 --talk-tone 3

  # Invite the user "Ana" to a private call (she must accept on her phone), then listen
  python server\\sim_client.py --server 192.168.1.10 --name Laptop --call Ana --listen 30

  # Stay in group 1, accept the first private-call invitation (or --answer decline), then listen
  python server\\sim_client.py --server 192.168.1.10 --name Laptop --group 1 --answer accept --listen 30
"""

from __future__ import annotations

import argparse
import ssl
import statistics
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from netvoice.protocol import FRAME_BYTES, SAMPLE_RATE, TCP_PORT  # noqa: E402
from netvoice.simclient import SimClient, frame_rms_dbfs, tone_frames  # noqa: E402

DEFAULT_CA = Path(__file__).resolve().parents[1] / "release" / "trust" / "netvoice-comm-ca.pem"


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


def place_call(client: SimClient, user_id: int, timeout: float) -> dict | None:
    """Invite a user and wait for the answer. Returns the direct session, or None if it did not open."""
    client.send({"type": "call", "user_id": user_id})
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            message = client.expect("session", lambda m: m["reason"] == "call" and m["session"], timeout=0.2)
            return message["session"]
        except AssertionError:
            pass
        for kind in ("error", "invite_closed", "invite"):
            if not client.has(kind):
                continue
            message = client.expect(kind, timeout=1.0)
            if kind == "invite":
                print(f"invitation {message['invite_id']} sent to {message['peer_name']}, "
                      f"waiting up to {message['timeout_ms'] / 1000:.0f} s for an answer", flush=True)
            elif kind == "error":
                print(f"call refused: {message['code']} ({message['message']})")
                return None
            elif message["reason"] != "accepted":
                print(f"invitation {message['reason']}")
                return None
    print("no answer")
    return None


def answer_call(client: SimClient, answer: str, timeout: float) -> dict | None:
    """Wait for an incoming invitation and accept or decline it. Returns the direct session if accepted."""
    try:
        invite = client.expect("invite", lambda m: m["direction"] == "incoming", timeout=timeout)
    except AssertionError:
        print(f"no invitation within {timeout:.0f} s")
        return None
    print(f"invitation {invite['invite_id']} from {invite['peer_name']}: {answer}", flush=True)
    client.send({"type": f"call_{answer}", "invite_id": invite["invite_id"]})
    closed = client.expect("invite_closed", lambda m: m["invite_id"] == invite["invite_id"], timeout=5)
    print(f"invitation {closed['reason']}")
    if closed["reason"] != "accepted":
        return None
    return client.expect("session", lambda m: m["reason"] == "call" and m["session"], timeout=5)["session"]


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
    parser.add_argument("--ca", type=Path, default=DEFAULT_CA,
                        help="trusted NetVoice Communication CA certificate (PEM)")
    parser.add_argument("--name", default="Simulator")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--group", type=int, help="group session id to join")
    target.add_argument("--call", help="username to call directly")
    parser.add_argument("--wait", type=float, default=60.0,
                        help="seconds to wait for the --call user to connect and answer, or for an invitation with --answer")
    parser.add_argument("--answer", choices=("accept", "decline"),
                        help="answer the first incoming private-call invitation (use with --group)")
    parser.add_argument("--talk-tone", type=float, default=0.0, help="send a 440 Hz tone for this many seconds")
    parser.add_argument("--repeat", type=int, default=1, help="number of tone bursts")
    parser.add_argument("--listen", type=float, default=0.0, help="seconds to receive audio")
    parser.add_argument("--record", help="write received audio to this WAV file")
    args = parser.parse_args(argv)

    if not args.ca.is_file():
        print(f"CA certificate not found: {args.ca}. Pass --ca with the NetVoice Communication CA certificate.")
        return 2
    try:
        client = SimClient(args.server, args.tcp_port, heartbeat_s=5.0, ca_file=args.ca)
    except ssl.SSLCertVerificationError as exc:
        print(f"server identity verification failed: {exc.verify_message}. Nothing was sent.")
        return 1
    except ssl.SSLError as exc:
        print(f"secure connection could not be established ({exc.reason or exc}); "
              "the server may be an older version without encryption. Nothing was sent.")
        return 1
    print(f"secure connection: {client.tls_version}, server identity verified for {args.server}")
    reply = client.hello(args.name)
    if reply["type"] != "welcome":
        print(f"rejected: {reply}")
        return 1
    print(f"server: {reply['server']}")
    print(f"connected as {reply['username']} (client {reply['client_id']}), floor={reply['floor_scope']}")
    if not client.register_udp(timeout=5.0):
        print("UDP registration failed: no REGISTER_ACK from the server's voice port. Check UDP reachability.")
        return 1
    print("UDP voice endpoint registered")

    session_id = None
    if args.group is not None:
        session_id = client.join(args.group)["session"]["id"]
        print(f"joined group session {session_id}")
    elif args.call:
        user_id = wait_for_user(client, args.call, args.wait)
        session = place_call(client, user_id, args.wait)
        if session is None:
            client.close()
            return 1
        session_id = session["id"]
        print(f"direct session {session_id}: {session['name']}")
    if args.answer:
        session = answer_call(client, args.answer, args.wait)
        if session is not None:
            session_id = session["id"]
            print(f"direct session {session_id}: {session['name']}")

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
