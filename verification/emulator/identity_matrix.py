r"""Server identity and compatibility on the emulator (verifier-owned).

Usage (emulator-5590 running; loopback 6000/6001 free; nothing else serving them):
    set NV_WORK=<evidence dir> & set NV_APKS=<dir with nv150-*.apk>
    python identity_matrix.py --pki <test pki> --server <wt-1.5.0>\server --old-server <wt-1.3.0>\server
        [--published-apk <netvoice-1.4.0.apk>] [--cases all|name,name]

Each "swap" case first connects the app to the genuine 1.5.0 server (k2 certificate), then replaces the server
with a bad endpoint on the same ports and lets the app reconnect by itself. It counts the app's attempts for
WATCH_S seconds, records the screen, presses Connect once, and counts again. A correct app stops after one
attempt, shows the specific message and sends no byte after a failed identity check (rogue_tls.py logs any).
"fresh" cases only press Connect against the endpoint.
"""

from __future__ import annotations

import argparse
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import drive  # noqa: E402  (needs NV_WORK, NV_APKS)

WATCH_S = 30
PY = sys.executable


INNER_TCP = 6100  # real servers listen here; a counting forwarder owns 127.0.0.1:6000


class Forwarder:
    """Counts every TCP connection to 127.0.0.1:6000 and relays it to the server on INNER_TCP."""

    def __init__(self) -> None:
        self.count = 0
        self.listener = socket.create_server(("127.0.0.1", 6000))
        self.listener.settimeout(0.5)
        self.running = True
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while self.running:
            try:
                a, _ = self.listener.accept()
            except (socket.timeout, OSError):
                continue
            self.count += 1
            try:
                b = socket.create_connection(("127.0.0.1", INNER_TCP), timeout=5)
            except OSError:
                a.close()
                continue
            # Relay without timeouts: a 5 s read timeout here once cut idle connections (a harness artifact).
            a.settimeout(None)
            b.settimeout(None)
            for src, dst in ((a, b), (b, a)):
                threading.Thread(target=self._pipe, args=(src, dst), daemon=True).start()

    @staticmethod
    def _pipe(src: socket.socket, dst: socket.socket) -> None:
        try:
            while data := src.recv(65536):
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for s in (src, dst):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def close(self) -> None:
        self.running = False
        self.listener.close()


class Endpoint:
    def __init__(self, name: str, cmd: list[str], log: Path, cwd: Path | None = None,
                 port: int = 6000) -> None:
        self.name, self.log = name, log
        self._out = open(log.with_suffix(".out"), "w", encoding="utf-8")
        self.proc = subprocess.Popen(cmd, stdout=self._out, stderr=subprocess.STDOUT, cwd=cwd,
                                     env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        deadline = time.time() + 15
        while time.time() < deadline and not port_open(port):
            if self.proc.poll() is not None:
                raise SystemExit(f"{name} exited early, see {log.with_suffix('.out')}")
            time.sleep(0.1)
        self.forwarder = Forwarder() if port != 6000 else None
        time.sleep(0.5)
        self.baseline = 0
        self.baseline = attempts(self)  # the readiness probe above is not an app attempt

    def stop(self) -> None:
        if self.forwarder:
            self.forwarder.close()
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self._out.close()


def port_open(port: int = 6000) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def drive_port_open() -> bool:
    return port_open(6000)


def wait_port_free(timeout: float = 15) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline and drive_port_open():
        time.sleep(0.2)


def server(args, cert: str, tag: str, old: bool = False) -> Endpoint:
    work = Path(os.environ["NV_WORK"])
    d = args.old_server if old else args.server
    cmd = [PY, "-B", "main.py", "--host", "127.0.0.1", "--tcp-port", str(INNER_TCP), "--udp-port", "6001",
           "--stats-interval", "2"]
    if not old:
        cmd += ["--tls-cert", str(args.pki / f"{cert}.pem"), "--tls-key", str(args.pki / f"{cert.split('-')[0]}.key")]
    return Endpoint(tag, cmd, work / f"id-{tag}.log", cwd=d, port=INNER_TCP)


def rogue(args, cert: str, tag: str) -> Endpoint:
    work = Path(os.environ["NV_WORK"])
    log = work / f"id-{tag}.log"
    log.unlink(missing_ok=True)
    key = args.pki / (f"{cert.split('-')[0]}.key")
    cmd = [PY, "-B", str(HERE / "rogue_tls.py"), str(args.pki / f"{cert}.pem"), str(key), str(log), "600"]
    return Endpoint(tag, cmd, log)


def attempts(ep: Endpoint) -> int:
    """Connection attempts the endpoint has seen."""
    if ep.forwarder is not None:
        return ep.forwarder.count - ep.baseline
    text = ep.log.read_text(encoding="utf-8") if ep.log.exists() else ""
    return len(re.findall(r"^\S+ \+\s*[\d.]+s attempt \d+", text, re.M)) - ep.baseline


def screen() -> list[str]:
    drive.launch()
    return [n.get("text") for n in drive.nodes() if n.get("package") == drive.PKG and n.get("text")]


def problem_text(texts: list[str]) -> str:
    keys = ("verification failed", "Incompatible", "does not match", "Encryption establishment", "Retrying",
            "Connection lost", "Secure connection established", "Connection refused")
    return " | ".join(t for t in texts if any(k in t for k in keys)) or "(no status line) " + str(texts[:6])


def fill_form() -> None:
    """Type the username and server if the form is empty (after an uninstall)."""
    drive.launch()
    u = drive.find(desc="Username", cls="android.widget.EditText")
    if u is not None and u.get("text") in ("", "e.g. Ana"):
        drive.tap(u)
        drive.sh("input text Phone")
        time.sleep(0.5)
    h = drive.find(desc="Server IP address", cls="android.widget.EditText")
    if h is not None and h.get("text") in ("", "IPv4 address from the server"):
        drive.tap(h)
        drive.sh("input text 10.0.2.2")
        time.sleep(0.5)
    drive.sh("input keyevent KEYCODE_ESCAPE")


def press_connect() -> None:
    fill_form()
    for label in ("Connect now", "Connect"):
        n = drive.find(text=label)
        if n is not None:
            drive.tap(n)
            return
    drive.log("  no Connect button")


def disconnect_if_connected() -> None:
    drive.launch()
    b = drive.find(text="◀ Channels")
    if b is not None:
        drive.tap(b)
    for label in ("Disconnect", "Cancel reconnect"):
        n = drive.find(text=label)
        if n is not None:
            drive.tap(n)
            time.sleep(1)


def ensure_apk(apk: str, current: list[str]) -> None:
    if current and current[0] == apk:
        return
    out = drive.adb("install", "-r", "-g", os.path.join(os.environ["NV_APKS"], apk)).strip()
    if "Success" not in out:
        drive.log(f"  install -r failed ({out.splitlines()[-1] if out else out}); uninstalling first")
        drive.adb("uninstall", drive.PKG)
        out = drive.adb("install", "-g", os.path.join(os.environ["NV_APKS"], apk)).strip()
    drive.log(f"INSTALL {apk}: {out.splitlines()[-1] if out else out}; "
              f"{sorted(set(re.findall(r'versionName=\S+', drive.sh(f'dumpsys package {drive.PKG}'))))}")
    current[:] = [apk]
    drive.step_bl("on")


def observe(ep: Endpoint, label: str) -> None:
    t0 = time.time()
    first = attempts(ep)
    time.sleep(WATCH_S)
    n_auto = attempts(ep)
    texts = screen()
    drive.log(f"  {label}: attempts in {WATCH_S}s = {n_auto} (at first check {first}); "
              f"pid={drive.sh(f'pidof {drive.PKG}').strip() or 'none'}; {drive.service_state()}")
    drive.log(f"  screen: {problem_text(texts)}")
    press_connect()
    time.sleep(10)
    n_manual = attempts(ep)
    drive.log(f"  after one manual Connect: +{n_manual - n_auto} attempt(s); "
              f"screen: {problem_text(screen())}")
    if ep.name.startswith("rogue"):
        sent = [l.strip() for l in ep.log.read_text(encoding="utf-8").splitlines() if "COMPLETED" in l]
        drive.log(f"  rogue log: {ep.log.read_text(encoding='utf-8').strip().splitlines()[1:]}")
        drive.log(f"  bytes sent after a completed handshake: {[re.search(r'sent (.*)$', s).group(1) for s in sent]}")
    _ = t0


def case_swap(args, apk: str, current: list[str], bad: str, kind: str) -> None:
    drive.step_mark(f"IDENTITY swap: app {apk}, genuine k2 server, then {kind} {bad}")
    ensure_apk(apk, current)
    good = server(args, "k2", f"good-{bad}")
    try:
        press_connect()
        out = good.log.with_suffix(".out")
        deadline = time.time() + 20
        while time.time() < deadline and "connected as 'Phone'" not in out.read_text(encoding="utf-8"):
            time.sleep(0.5)
        ok = "connected as 'Phone'" in out.read_text(encoding="utf-8")
        time.sleep(2)
        drive.log(f"  genuine server: Phone connected = {ok}; app: {problem_text(screen())}")
        if not ok:
            raise SystemExit("the app did not connect to the genuine server; case aborted")
    finally:
        good.stop()
    ep = rogue(args, bad, f"rogue-{bad}") if kind == "rogue" else server(args, bad, f"server-{bad}",
                                                                             old=(kind == "old"))
    try:
        observe(ep, f"{kind} {bad}")
    finally:
        ep.stop()
        disconnect_if_connected()
        wait_port_free()


def case_fresh(args, apk: str, current: list[str], ep_factory, label: str) -> None:
    drive.step_mark(f"IDENTITY fresh: app {apk} against {label}")
    ensure_apk(apk, current)
    disconnect_if_connected()
    ep = ep_factory()
    try:
        press_connect()
        time.sleep(5)
        n = attempts(ep)
        texts = screen()
        drive.log(f"  first Connect: attempts={n}; screen: {problem_text(texts)}")
        time.sleep(WATCH_S - 5)
        drive.log(f"  after {WATCH_S}s: attempts={attempts(ep)}; screen: {problem_text(screen())}")
    finally:
        ep.stop()
        disconnect_if_connected()
        wait_port_free()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--pki", type=Path, required=True)
    p.add_argument("--server", type=Path, required=True)
    p.add_argument("--old-server", type=Path, required=True)
    p.add_argument("--published-apk", default="")
    p.add_argument("--cases", default="all")
    args = p.parse_args()
    want = None if args.cases == "all" else set(args.cases.split(","))
    current: list[str] = []
    cases = [
        ("expired", lambda: case_swap(args, "nv150-normal.apk", current, "expired", "rogue")),
        ("future", lambda: case_swap(args, "nv150-normal.apk", current, "future", "rogue")),
        ("wrongip", lambda: case_swap(args, "nv150-normal.apk", current, "wrongip", "rogue")),
        ("noeku", lambda: case_swap(args, "nv150-normal.apk", current, "noeku", "rogue")),
        ("noekuext", lambda: case_swap(args, "nv150-normal.apk", current, "noekuext", "rogue")),
        ("untrusted", lambda: case_swap(args, "nv150-normal.apk", current, "untrusted", "rogue")),
        ("old-server", lambda: case_swap(args, "nv150-normal.apk", current, "v1.3.0", "old")),
        ("withdrawn-k1a", lambda: case_swap(args, "nv150-denied-k1.apk", current, "k1-a", "server")),
        ("withdrawn-k1b", lambda: case_swap(args, "nv150-denied-k1.apk", current, "k1-b", "server")),
        ("withdrawn-ca", lambda: case_fresh(args, "nv150-denied-ca.apk", current,
                                            lambda: server(args, "k2", "server-k2-denied-ca"),
                                            "genuine 1.5.0 server (k2) with the CA withdrawn in the build")),
        ("normal-k1", lambda: case_fresh(args, "nv150-normal.apk", current,
                                         lambda: server(args, "k1-a", "server-k1a-normal"),
                                         "1.5.0 server with k1-a on the normal build (k1 not withdrawn there)")),
    ]
    if args.published_apk:
        cases.append(("app-1.4.0", lambda: case_fresh(args, args.published_apk, current,
                                                      lambda: server(args, "k2", "server-k2-app140"),
                                                      "genuine 1.5.0 server (k2): published 1.4.0 app")))
    for name, run in cases:
        if want is None or name in want:
            try:
                run()
            except SystemExit as exc:
                drive.log(f"  CASE {name} ABORTED: {exc}")
                wait_port_free()
    drive.step_mark("IDENTITY matrix done")


if __name__ == "__main__":
    main()
