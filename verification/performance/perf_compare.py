r"""Performance comparison: NetVoice 1.4.0 (protocol 1, plaintext) against 1.5.0 (protocol 2, encrypted).

Usage:
    python verification/performance/perf_compare.py --v1-server <wt-v1.4.0>\server --v2-server <wt>\server
        --certs <dir> --out <dir> [--repeat 2]

Both servers run, one after the other, as separate processes on free ports on 127.0.0.1 with the same groups and
limits, and receive the same simulated load from this process:
  setup      30 connections: TCP connect, TLS handshake (1.5.0 only), hello -> welcome
  ptt        40 talk_request -> talk_granted round trips (spaced to stay under the control rate limit)
  voice      1 speaker -> 1 listener, 500 frames at 20 ms: one-way latency, RFC 3550 jitter, loss
  fanout     1 speaker -> K listeners (K = 10, 40), 250 frames: latency, loss, server CPU per forwarded datagram
  concurrent 3 groups, each 1 speaker + 10 listeners, speaking at the same time, 250 frames each
Server CPU time and working set come from the server process (Windows GetProcessTimes/GetProcessMemoryInfo).
Arrival times are taken when a datagram is received; decryption and parsing happen after each run, so the
simulated clients' own crypto cost is not inside the latency. Everything runs on one PC over loopback, so the
results show the server's and the protocol's overhead, not phone or Wi-Fi performance.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import datetime as dt
import json
import socket
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from nv1client import Client1  # noqa: E402
from nv2client import AUDIO, AUDIO_INNER, Client, tls_context, tone_frames  # noqa: E402

GROUPS = "General,Staff,Trainees,Perf1,Perf2"


class _Mem(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


class _Entry(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_char * 260)]


def server_process(proc: subprocess.Popen, wait: float = 5.0) -> int:
    """A handle to the process that runs the server. A venv's python.exe on Windows is a launcher that starts the
    base interpreter as a child, so measure the child (the launcher itself uses almost no CPU or memory)."""
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    deadline = time.time() + wait
    pid = None
    while pid is None and time.time() < deadline:
        snap = k32.CreateToolhelp32Snapshot(0x2, 0)
        entry = _Entry()
        entry.dwSize = ctypes.sizeof(entry)
        ok = k32.Process32First(wt.HANDLE(snap), ctypes.byref(entry))
        while ok:
            if entry.th32ParentProcessID == proc.pid and entry.szExeFile.lower().startswith(b"python"):
                pid = entry.th32ProcessID
            ok = k32.Process32Next(wt.HANDLE(snap), ctypes.byref(entry))
        k32.CloseHandle(wt.HANDLE(snap))
        if pid is None:
            time.sleep(0.1)
    k32.OpenProcess.restype = wt.HANDLE
    handle = k32.OpenProcess(0x1000 | 0x0010, False, pid if pid is not None else proc.pid)
    return handle


def cpu_seconds(handle) -> float:
    c, e, k, u = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
    ctypes.windll.kernel32.GetProcessTimes(wt.HANDLE(handle), ctypes.byref(c), ctypes.byref(e),
                                           ctypes.byref(k), ctypes.byref(u))
    as_int = lambda f: (f.dwHighDateTime << 32) | f.dwLowDateTime  # noqa: E731
    return (as_int(k) + as_int(u)) / 1e7


def memory(handle) -> tuple[int, int]:
    m = _Mem()
    m.cb = ctypes.sizeof(m)
    ctypes.windll.psapi.GetProcessMemoryInfo(wt.HANDLE(handle), ctypes.byref(m), m.cb)
    return m.WorkingSetSize, m.PeakWorkingSetSize


def free_port(kind: int) -> int:
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pct(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(p / 100 * (len(ordered) - 1))))]


def summary_ms(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    ms = [v * 1000 for v in values]
    return {"n": len(ms), "median": round(statistics.median(ms), 3), "p95": round(pct(ms, 95), 3),
            "p99": round(pct(ms, 99), 3), "max": round(max(ms), 3), "mean": round(statistics.fmean(ms), 3)}


class Protocol:
    def __init__(self, label: str, version: int, server_dir: Path, certs: Path, out: Path, py: str) -> None:
        self.label, self.version = label, version
        self.ca = str(certs / "dev-ca.pem")
        self.tcp, self.udp = free_port(socket.SOCK_STREAM), free_port(socket.SOCK_DGRAM)
        cmd = [py, "-B", str(server_dir / "main.py"), "--host", "127.0.0.1", "--tcp-port", str(self.tcp),
               "--udp-port", str(self.udp), "--groups", GROUPS, "--max-clients", "200", "--stats-interval", "0"]
        if version == 2:
            cmd += ["--tls-cert", str(certs / "server.pem"), "--tls-key", str(certs / "server.key")]
        self._log = open(out / f"perf-server-{label}.log", "w", encoding="utf-8")
        self.proc = subprocess.Popen(cmd, stdout=self._log, stderr=subprocess.STDOUT, cwd=server_dir)
        deadline = time.time() + 20
        while time.time() < deadline:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", self.tcp)) == 0:
                    break
            time.sleep(0.1)
        time.sleep(0.3)
        self.handle = server_process(self.proc)

    def client(self):
        if self.version == 1:
            return Client1("127.0.0.1", self.tcp)
        return Client("127.0.0.1", self.tcp, tls_context(self.ca))

    def user(self, name: str, group: int | None = None):
        c = self.client()
        assert c.hello(name)["type"] == "welcome", name
        c.open_udp()
        assert c.register(), name
        if group is not None:
            c.send({"type": "join", "session_id": group})
            assert c.expect("session", lambda m: m["session"] and m["session"]["id"] == group, 5), name
        return c

    def parse(self, client, data: bytes):
        if self.version == 1:
            return Client1.parse_audio(data)
        opened = client.try_open(data)
        if not opened or opened[0] != AUDIO:
            return None
        inner = opened[2]
        return AUDIO_INNER.unpack(inner[:AUDIO_INNER.size]) + (inner[AUDIO_INNER.size:],)

    def stop(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self._log.close()


def paced_send(speaker, session: int, burst: int, frames: list[bytes], sent: dict, key) -> None:
    """Send ``frames`` every 20 ms against an absolute schedule; record perf_counter send times."""
    start = time.perf_counter() + 0.05
    for seq, pcm in enumerate(frames):
        target = start + seq * 0.02
        while True:
            now = time.perf_counter()
            if now >= target:
                break
            time.sleep(min(0.002, target - now) if target - now > 0.003 else 0)
        data = speaker.audio(session, burst, seq, pcm)
        sent[(key, seq)] = time.perf_counter()
        speaker.sendto(data)


def burst_from(p: Protocol, speaker, session: int, frames: list[bytes], key, sent: dict) -> int:
    speaker.send({"type": "talk_request", "session_id": session})
    grant = speaker.expect("talk_granted", timeout=3)
    assert grant, "no talk_granted"
    paced_send(speaker, session, grant["burst_id"], frames, sent, key)
    return grant["burst_id"]


def deliveries(p: Protocol, listener, mark: int, session: int, burst: int, key, sent: dict, frames: list[bytes]):
    lat, arrivals, intact = [], [], 0
    seen = set()
    for d in listener.datagrams[mark:]:
        parsed = p.parse(listener, d.data)
        if parsed is None:
            continue
        speaker_id, sess, b, seq, pcm = parsed
        if sess != session or b != burst or seq in seen:
            continue
        seen.add(seq)
        intact += pcm == frames[seq]
        lat.append(d.at - sent[(key, seq)])
        arrivals.append((d.at, sent[(key, seq)]))
    jitter = 0.0
    for (r0, s0), (r1, s1) in zip(arrivals, arrivals[1:]):
        jitter += (abs((r1 - r0) - (s1 - s0)) - jitter) / 16
    return lat, len(seen), intact, jitter


def run(p: Protocol) -> dict:
    result: dict = {"protocol": p.version, "idle_working_set_mb": round(memory(p.handle)[0] / 2**20, 1)}

    setup = {"tcp_connect": [], "tls_handshake": [], "hello_rtt": [], "total": []}
    for i in range(30):
        t0 = time.perf_counter()
        c = p.client()
        t_hs = time.perf_counter()
        w = c.hello(f"Setup{i}", heartbeat=False)
        t1 = time.perf_counter()
        assert w and w["type"] == "welcome"
        setup["tcp_connect"].append(c.tcp_connect_s)
        setup["tls_handshake"].append(c.handshake_s - c.tcp_connect_s)
        setup["hello_rtt"].append(t1 - t_hs)
        setup["total"].append(t1 - t0)
        c.close()
        time.sleep(0.05)
    result["setup_ms"] = {k: summary_ms(v) for k, v in setup.items()}

    u = p.user("PttUser", 1)
    rtt = []
    for _ in range(40):
        t0 = time.perf_counter()
        u.send({"type": "talk_request", "session_id": 1})
        g = u.expect("talk_granted", timeout=3)
        rtt.append(time.perf_counter() - t0)
        u.send({"type": "talk_release", "session_id": 1, "burst_id": g["burst_id"]})
        time.sleep(0.15)
    result["ptt_response_ms"] = summary_ms(rtt)
    u.close()

    frames = tone_frames(440, 500)
    speaker, listener = p.user("VoiceSpk", 2), p.user("VoiceLst", 2)
    sent: dict = {}
    mark = len(listener.datagrams)
    cpu0 = cpu_seconds(p.handle)
    burst = burst_from(p, speaker, 2, frames, "v", sent)
    time.sleep(0.5)
    cpu1 = cpu_seconds(p.handle)
    lat, got, intact, jitter = deliveries(p, listener, mark, 2, burst, "v", sent, frames)
    result["voice_1to1"] = {"frames": 500, "received": got, "intact": intact, "loss": 500 - got,
                            "latency_ms": summary_ms(lat), "jitter_ms": round(jitter * 1000, 3),
                            "server_cpu_ms": round((cpu1 - cpu0) * 1000, 1)}
    speaker.send({"type": "talk_release", "session_id": 2, "burst_id": burst})
    speaker.close()
    listener.close()

    result["fanout"] = {}
    for k in (10, 40):
        spk = p.user(f"FanSpk{k}", 3)
        listeners = [p.user(f"Fan{k}x{i}", 3) for i in range(k)]
        time.sleep(0.5)
        marks = [len(x.datagrams) for x in listeners]
        frames250 = frames[:250]
        sent = {}
        cpu0 = cpu_seconds(p.handle)
        burst = burst_from(p, spk, 3, frames250, "f", sent)
        time.sleep(0.5)
        cpu1 = cpu_seconds(p.handle)
        all_lat, total_got, total_intact = [], 0, 0
        for x, m in zip(listeners, marks):
            lat, got, intact, _ = deliveries(p, x, m, 3, burst, "f", sent, frames250)
            all_lat += lat
            total_got += got
            total_intact += intact
        forwarded = 250 * k
        result["fanout"][f"listeners_{k}"] = {
            "expected_deliveries": forwarded, "delivered": total_got, "intact": total_intact,
            "loss": forwarded - total_got, "latency_ms": summary_ms(all_lat),
            "server_cpu_ms": round((cpu1 - cpu0) * 1000, 1),
            "server_cpu_us_per_delivery": round((cpu1 - cpu0) * 1e6 / max(total_got, 1), 2),
            "server_working_set_mb": round(memory(p.handle)[0] / 2**20, 1)}
        spk.send({"type": "talk_release", "session_id": 3, "burst_id": burst})
        for x in [spk, *listeners]:
            x.close()
        time.sleep(0.5)

    groups = [1, 4, 5]
    speakers = [p.user(f"ConSpk{g}", g) for g in groups]
    listeners = {g: [p.user(f"Con{g}x{i}", g) for i in range(10)] for g in groups}
    time.sleep(0.5)
    marks = {g: [len(x.datagrams) for x in listeners[g]] for g in groups}
    frames250 = frames[:250]
    sent, bursts, threads = {}, {}, []
    cpu0 = cpu_seconds(p.handle)
    for g, s in zip(groups, speakers):
        t = threading.Thread(target=lambda g=g, s=s: bursts.__setitem__(g, burst_from(p, s, g, frames250, g, sent)))
        t.start()
        threads.append(t)
    for t in threads:
        t.join()
    time.sleep(0.5)
    cpu1 = cpu_seconds(p.handle)
    all_lat, total_got, total_intact = [], 0, 0
    for g in groups:
        for x, m in zip(listeners[g], marks[g]):
            lat, got, intact, _ = deliveries(p, x, m, g, bursts[g], g, sent, frames250)
            all_lat += lat
            total_got += got
            total_intact += intact
    result["concurrent_3x10"] = {
        "expected_deliveries": 3 * 10 * 250, "delivered": total_got, "intact": total_intact,
        "loss": 3 * 10 * 250 - total_got, "latency_ms": summary_ms(all_lat),
        "server_cpu_ms": round((cpu1 - cpu0) * 1000, 1),
        "server_cpu_us_per_delivery": round((cpu1 - cpu0) * 1e6 / max(total_got, 1), 2)}
    for g, s in zip(groups, speakers):
        s.send({"type": "talk_release", "session_id": g, "burst_id": bursts[g]})
    for x in speakers + [y for g in groups for y in listeners[g]]:
        x.close()
    ws, peak = memory(p.handle)
    result["final_working_set_mb"], result["peak_working_set_mb"] = round(ws / 2**20, 1), round(peak / 2**20, 1)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v1-server", type=Path, required=True)
    parser.add_argument("--v2-server", type=Path, required=True)
    parser.add_argument("--certs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    emulator = "qemu-system" in subprocess.run(["tasklist"], capture_output=True, text=True).stdout
    report = {"started": dt.datetime.now().isoformat(timespec="seconds"), "emulator_running": emulator,
              "v1_server": str(args.v1_server), "v2_server": str(args.v2_server), "runs": []}
    for r in range(args.repeat):
        for label, version, server in (("v1.4.0", 1, args.v1_server), ("v1.5.0", 2, args.v2_server)):
            p = Protocol(f"{label}-r{r + 1}", version, server, args.certs, args.out, args.python)
            try:
                res = run(p)
            finally:
                p.stop()
            res["label"], res["run"] = label, r + 1
            report["runs"].append(res)
            print(json.dumps(res), flush=True)
    (args.out / "perf-results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
