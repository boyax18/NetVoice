r"""Control-channel round trips without the test harness's own polling delay.

Usage:
    python verification/performance/control_rtt.py --v1-server <wt-v1.4.0>\server --v2-server <wt>\server
        --certs <dir> --out <dir> [--repeat 2]

perf_compare.py's protocol-2 client reads TLS on a background thread that holds a lock with a 10 ms socket
timeout (OpenSSL forbids two threads on one SSL object). On Windows a 10 ms timeout lasts a timer tick
(~15.6 ms), so a request can wait one tick to be sent and its reply another to be read. That inflates
protocol-2 hello and talk_request round trips, and it is a cost of the harness, not of the server.

Here both protocols use the same synchronous client: no TCP reader thread, and every reply is read on the
measuring thread with a blocking socket. UDP registration (required before talk_request is granted) still uses
the clients' UDP reader, which does not touch the TLS object. Measured per connection: TCP connect, TLS
handshake (1.5.0 only), hello -> welcome, then 40 talk_request -> talk_granted round trips.
"""

from __future__ import annotations

import argparse
import json
import socket
import ssl
import struct
import sys
import time
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import perf_compare as pc  # noqa: E402
from nv1client import Client1  # noqa: E402
from nv2client import Client, tls_context  # noqa: E402


class _Sync:
    """Mixin: replace the background TCP reader with reads on the caller's thread."""

    def _read_tcp(self) -> None:  # the base constructor starts this thread; make it a no-op
        return

    def _frame(self, timeout: float) -> dict[str, Any] | None:
        self.sock.settimeout(max(timeout, 0.001))
        try:
            (length,) = struct.unpack(">I", self._exact(4))
            return json.loads(self._exact(length))
        except (socket.timeout, ssl.SSLWantReadError):
            return None

    def _exact(self, count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            chunk = self.sock.recv(count - len(data))
            if not chunk:
                raise ConnectionError("closed")
            data += chunk
        return bytes(data)

    def expect(self, mtype: str, where: Callable[[dict[str, Any]], bool] | None = None,
               timeout: float = 3.0) -> dict[str, Any] | None:
        deadline = time.monotonic() + timeout
        for i, m in enumerate(self.inbox):
            if m.get("type") == mtype and (where is None or where(m)):
                return self.inbox.pop(i)
        while (remaining := deadline - time.monotonic()) > 0:
            m = self._frame(remaining)
            if m is None:
                return None
            if m.get("type") == mtype and (where is None or where(m)):
                return m
            self.inbox.append(m)
        return None


class Sync1(_Sync, Client1):
    pass


class Sync2(_Sync, Client):
    pass


def measure(label: str, version: int, server: Path, certs: Path, out: Path, py: str) -> dict:
    p = pc.Protocol(label, version, server, certs, out, py)
    try:
        ca = str(certs / "dev-ca.pem")
        new = (lambda: Sync1("127.0.0.1", p.tcp)) if version == 1 else \
            (lambda: Sync2("127.0.0.1", p.tcp, tls_context(ca)))
        setup = {"tcp_connect": [], "tls_handshake": [], "hello_rtt": [], "total": []}
        for i in range(30):
            t0 = time.perf_counter()
            c = new()
            t_hs = time.perf_counter()
            # hello() polls expect() with 0.1 s waits; a synchronous expect returns as soon as the reply is read
            c.send({"type": "hello", "protocol": version, "username": f"Rtt{i}", "client": "netvoice-verifier"})
            w = c.expect("welcome", timeout=3)
            t1 = time.perf_counter()
            assert w, f"{label}: no welcome"
            setup["tcp_connect"].append(c.tcp_connect_s if version == 2 else t_hs - t0)
            setup["tls_handshake"].append(c.handshake_s - c.tcp_connect_s if version == 2 else 0.0)
            setup["hello_rtt"].append(t1 - t_hs)
            setup["total"].append(t1 - t0)
            c.close()
            time.sleep(0.05)

        u = new()
        assert u.hello("RttPtt", heartbeat=False)["type"] == "welcome"
        u.open_udp()
        assert u.register()
        u.send({"type": "join", "session_id": 1})
        assert u.expect("session", lambda m: m["session"] and m["session"]["id"] == 1, 5)
        rtt = []
        for _ in range(40):
            t0 = time.perf_counter()
            u.send({"type": "talk_request", "session_id": 1})
            g = u.expect("talk_granted", timeout=3)
            rtt.append(time.perf_counter() - t0)
            assert g, f"{label}: no talk_granted"
            u.send({"type": "talk_release", "session_id": 1, "burst_id": g["burst_id"]})
            time.sleep(0.15)
        u.close()
        return {"label": label, "protocol": version,
                "setup_ms": {k: pc.summary_ms(v) for k, v in setup.items()},
                "ptt_response_ms": pc.summary_ms(rtt)}
    finally:
        p.stop()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v1-server", type=Path, required=True)
    parser.add_argument("--v2-server", type=Path, required=True)
    parser.add_argument("--certs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    runs = []
    for r in range(args.repeat):
        for label, version, server in (("v1.4.0", 1, args.v1_server), ("v1.5.0", 2, args.v2_server)):
            res = measure(f"{label}-rtt-r{r + 1}", version, server, args.certs, args.out, args.python)
            print(json.dumps(res), flush=True)
            runs.append(res)
    (args.out / "control-rtt-results.json").write_text(json.dumps({"runs": runs}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
