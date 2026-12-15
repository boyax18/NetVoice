r"""Loopback-only NetVoice capture scenario (ENC-13 before-and-after evidence).

Usage:
    python protocol/capture/capture_scenario.py REPO OUT.pcapng SERVER.log [--ca CA.pem] [-- server args...]

Protocol 1 (baseline, server 1.3.0 checkout): no --ca and no server arguments.
Protocol 2 (1.5.0): run with the server's virtual-environment Python, pass the development CA with --ca and
the matching certificate after "--", for example
    .venv\Scripts\python protocol\capture\capture_scenario.py . after.pcapng server.log
        --ca .netvoice-dev\dev-ca.pem -- --tls-cert .netvoice-dev\server.pem --tls-key .netvoice-dev\server.key

Binds the server to 127.0.0.1 only and captures only TCP 6000 / UDP 6001 on the Npcap loopback
adapter, so no other network traffic is recorded. Simulated clients: two group listeners, one group
speaker (2 s, 440 Hz tone) and an invitation-based private call with a 1 s burst.
Packet captures are kept out of Git (.gitignore); record their SHA-256 in TEST_REPORT.md instead.
"""
import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("repo", type=Path)
parser.add_argument("out", type=Path)
parser.add_argument("server_log", type=Path)
parser.add_argument("--ca", help="CA certificate for the simulated clients (protocol 2)")
parser.add_argument("server_args", nargs=argparse.REMAINDER)
options = parser.parse_args()
repo, out, server_log = options.repo, options.out, options.server_log
extra = [a for a in options.server_args if a != "--"]
TSHARK = r"C:\Program Files\Wireshark\tshark.exe"
PY = sys.executable


def wait_port(port: int, timeout: float = 15.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise SystemExit(f"port {port} not open")


SIM_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}  # session names contain "\u2194"


def sim(*args: str) -> subprocess.Popen:
    trust = ["--ca", options.ca] if options.ca else []
    return subprocess.Popen([PY, str(repo / "server" / "sim_client.py"), "--server", "127.0.0.1", *trust, *args],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            env=SIM_ENV)


cap = subprocess.Popen([TSHARK, "-i", r"\Device\NPF_Loopback", "-f", "tcp port 6000 or udp port 6001",
                        "-w", str(out), "-a", "duration:45"], stderr=subprocess.PIPE, text=True)
line = ""
while "Capturing on" not in line:
    line = cap.stderr.readline()
    if not line and cap.poll() is not None:
        raise SystemExit("tshark failed to start")
with server_log.open("w", encoding="utf-8") as log:
    server = subprocess.Popen([PY, str(repo / "server" / "main.py"), "--host", "127.0.0.1", "--stats-interval", "0",
                               *extra], stdout=log, stderr=subprocess.STDOUT)
    try:
        wait_port(6000)
        listeners = [sim("--name", "Ana", "--group", "1", "--listen", "12"),
                     sim("--name", "Ben", "--group", "1", "--listen", "12")]
        time.sleep(2)
        speaker = sim("--name", "Cara", "--group", "1", "--talk-tone", "2")
        callee = sim("--name", "Dan", "--group", "2", "--answer", "accept", "--wait", "20", "--listen", "14")
        time.sleep(2)
        caller = sim("--name", "Eve", "--call", "Dan", "--wait", "20", "--talk-tone", "1")
        results = {}
        for name, proc in [("Ana", listeners[0]), ("Ben", listeners[1]), ("Cara", speaker), ("Dan", callee),
                           ("Eve", caller)]:
            output, _ = proc.communicate(timeout=60)
            results[name] = (proc.returncode, output.strip().splitlines()[-3:])
        for name, (code, tail) in results.items():
            print(name, "exit", code, "|", " / ".join(tail))
    finally:
        server.terminate()
        server.wait(timeout=10)
cap.wait(timeout=60)
print("capture", out, out.stat().st_size, "bytes")
