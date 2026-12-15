r"""Loopback-only NetVoice capture scenario (ENC-13 before-and-after evidence).

Usage:
    python protocol/capture/capture_scenario.py [--ca CA.pem] REPO OUT.pcapng SERVER.log [-- server args...]

Everything after "--" goes to the server unchanged; every option before it, in any order, belongs to this script.
Protocol 1 (baseline, server 1.3.0 checkout): no --ca and no server arguments.
Protocol 2 (1.5.0): run with the server's virtual-environment Python, pass the development CA with --ca and
the matching certificate after "--", for example
    .venv\Scripts\python protocol\capture\capture_scenario.py . after.pcapng server.log
        --ca .netvoice-dev\dev-ca.pem -- --tls-cert .netvoice-dev\server.pem --tls-key .netvoice-dev\server.key

Binds the server to 127.0.0.1 only and captures only TCP 6000 / UDP 6001 on the Npcap loopback
adapter, so no other network traffic is recorded. Refuses to start while anything already listens on
127.0.0.1:6000, so another server's traffic is never captured. If the scenario fails, tshark is stopped at once
and the incomplete capture is deleted, so nothing that runs afterwards on 6000/6001 is recorded.
Simulated clients: two group listeners, one group speaker (2 s, 440 Hz tone) and an invitation-based private
call with a 1 s burst.
Packet captures are kept out of Git (.gitignore); record their SHA-256 in TEST_REPORT.md instead.
"""
import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

TSHARK = r"C:\Program Files\Wireshark\tshark.exe"
PY = sys.executable
SIM_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}  # session names contain "\u2194"


def parse_arguments(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    """Split at the first "--": the script's own options before it, the server's arguments after it."""
    if "--" in argv:
        split = argv.index("--")
        own, server_args = argv[:split], argv[split + 1:]
    else:
        own, server_args = argv, []
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("server_log", type=Path)
    parser.add_argument("--ca", help="CA certificate for the simulated clients (protocol 2)")
    return parser.parse_args(own), server_args


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_port(port: int, server: subprocess.Popen, timeout: float = 15.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        if server.poll() is not None:
            raise SystemExit(f"the server exited with code {server.returncode} before opening port {port}; "
                             "see the server log")
        if port_open(port):
            return
        time.sleep(0.2)
    raise SystemExit(f"port {port} not open")


def run_scenario(repo: Path, ca: str | None) -> None:
    def sim(*args: str) -> subprocess.Popen:
        trust = ["--ca", ca] if ca else []
        return subprocess.Popen([PY, str(repo / "server" / "sim_client.py"), "--server", "127.0.0.1", *trust,
                                 *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", env=SIM_ENV)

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


def main(argv: list[str]) -> None:
    options, server_args = parse_arguments(argv)
    if port_open(6000):
        raise SystemExit("something already listens on 127.0.0.1:6000; stop it first so that only this "
                         "scenario's traffic is captured")
    cap = subprocess.Popen([TSHARK, "-i", r"\Device\NPF_Loopback", "-f", "tcp port 6000 or udp port 6001",
                            "-w", str(options.out), "-a", "duration:45"], stderr=subprocess.PIPE, text=True)
    completed = False
    try:
        line = ""
        while "Capturing on" not in line:
            line = cap.stderr.readline()
            if not line and cap.poll() is not None:
                raise SystemExit("tshark failed to start")
        with options.server_log.open("w", encoding="utf-8") as log:
            server = subprocess.Popen([PY, str(options.repo / "server" / "main.py"), "--host", "127.0.0.1",
                                       "--stats-interval", "0", *server_args], stdout=log, stderr=subprocess.STDOUT)
            try:
                wait_port(6000, server)
                run_scenario(options.repo, options.ca)
            finally:
                server.terminate()
                server.wait(timeout=10)
        completed = True
    finally:
        if not completed:
            # Stop now instead of after 45 s, so whatever uses 6000/6001 next is not recorded.
            cap.terminate()
            cap.wait(timeout=10)
            discard_capture(options.out)
    cap.wait(timeout=60)
    print("capture", options.out, options.out.stat().st_size, "bytes")


def discard_capture(out: Path, attempts: int = 25, pause: float = 0.2) -> None:
    """Delete an incomplete capture without hiding the scenario's own error.

    On Windows tshark records through a dumpcap child that can hold the file for a moment after tshark is
    terminated, so deletion is retried for about 5 s. If the file still cannot be deleted, say so plainly.
    """
    for _ in range(attempts):
        try:
            out.unlink(missing_ok=True)
        except PermissionError:
            time.sleep(pause)
            continue
        print("scenario failed: capture stopped and", out, "deleted", file=sys.stderr)
        return
    print("scenario failed: capture stopped, but", out, "could not be deleted because another process still "
          "holds it. It is incomplete: delete it and do not use it as evidence", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
