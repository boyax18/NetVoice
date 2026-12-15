r"""Encrypted (protocol 2) loopback capture with a TLS key log, for the decryption proof (verifier-owned).

Usage:
    python verification/captures/capture_keylog.py --server-dir <worktree>\server --certs <dir> --out <dir>

Binds the server under test to 127.0.0.1:6000/6001 and captures only "tcp port 6000 or udp port 6001" on the
Npcap loopback adapter, so nothing but this scenario is recorded. Two clients (Kira speaks, Lumo listens)
use TLS 1.3 and one client (Mira) uses TLS 1.2. Kira sends 50 frames of a known 440 Hz tone to General.
Only the clients' TLS secrets are logged (disposable test session); voice keys are never written to disk.
The capture and key log stay out of Git; record their SHA-256 values instead.
"""

from __future__ import annotations

import argparse
import json
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from nv2client import Client, tls_context, tone_frames  # noqa: E402

TSHARK = r"C:\Program Files\Wireshark\tshark.exe"


def wait_port(port: int, timeout: float = 20.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise SystemExit(f"port {port} not open")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-dir", type=Path, required=True)
    parser.add_argument("--certs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    pcap, keylog = args.out / "keylog-run.pcapng", args.out / "keylog-run.tls-keys.txt"
    keylog.unlink(missing_ok=True)
    ca = str(args.certs / "dev-ca.pem")

    cap = subprocess.Popen([TSHARK, "-i", r"\Device\NPF_Loopback", "-f", "tcp port 6000 or udp port 6001",
                            "-w", str(pcap), "-a", "duration:15"], stderr=subprocess.PIPE, text=True)
    line = ""
    while "Capturing on" not in line:
        line = cap.stderr.readline()
        if not line and cap.poll() is not None:
            raise SystemExit("tshark failed to start")
    with open(args.out / "keylog-run.server.log", "w", encoding="utf-8") as log:
        server = subprocess.Popen([args.python, "-B", str(args.server_dir / "main.py"), "--host", "127.0.0.1",
                                   "--tls-cert", str(args.certs / "server.pem"),
                                   "--tls-key", str(args.certs / "server.key"), "--stats-interval", "0"],
                                  stdout=log, stderr=subprocess.STDOUT, cwd=args.server_dir)
        try:
            wait_port(6000)
            kira = Client("127.0.0.1", 6000, tls_context(ca, keylog=str(keylog)))
            lumo = Client("127.0.0.1", 6000, tls_context(ca, keylog=str(keylog)))
            mira = Client("127.0.0.1", 6000, tls_context(ca, maximum=ssl.TLSVersion.TLSv1_2, keylog=str(keylog)))
            for c, name in ((kira, "Kira"), (lumo, "Lumo"), (mira, "Mira")):
                assert c.hello(name)["type"] == "welcome"
                c.open_udp()
                assert c.register(), name
            for c in (kira, lumo):
                c.send({"type": "join", "session_id": 1})
                assert c.expect("session", lambda m: m["session"] and m["session"]["id"] == 1, 3)
            kira.send({"type": "talk_request", "session_id": 1})
            grant = kira.expect("talk_granted", timeout=3)
            frames = tone_frames(440, 50)
            for seq, pcm in enumerate(frames):
                kira.sendto(kira.audio(1, grant["burst_id"], seq, pcm))
                time.sleep(0.02)
            time.sleep(0.5)
            kira.send({"type": "talk_release", "session_id": 1, "burst_id": grant["burst_id"]})
            received = [inner[14:] for _, _, inner in lumo.audio_frames()]
            summary = {
                "server_dir": str(args.server_dir),
                "clients": {"Kira": [kira.version, kira.cipher[0]], "Lumo": [lumo.version, lumo.cipher[0]],
                            "Mira": [mira.version, mira.cipher[0]]},
                "tone": {"freq_hz": 440, "frames": 50, "amplitude": 8000, "burst_id": grant["burst_id"]},
                "lumo_received_frames": len(received),
                "lumo_received_exact_tone": received == frames,
            }
            time.sleep(0.5)
            for c in (kira, lumo, mira):
                c.close()
            time.sleep(0.5)
        finally:
            server.terminate()
            server.wait(timeout=10)
    cap.wait(timeout=60)
    (args.out / "keylog-run.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print("capture", pcap, pcap.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
