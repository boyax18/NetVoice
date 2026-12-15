r"""Independent security tests for the NetVoice protocol-2 server (verifier-owned).

Usage (with a Python that has the hash-locked server requirements installed):
    python verification/security/server_security.py --server-dir <worktree>\server --certs <dir> --out <dir>

<dir> for --certs must hold dev-ca.pem, server.pem and server.key from
``server/certificates.py dev --dir <dir> --ip 127.0.0.1``. Each server under test runs as a separate process
bound to 127.0.0.1 on free ephemeral ports (never 0.0.0.0, never 6000/6001), logging statistics every second,
so every drop is attributed to the server's own counter. The rekey tests run one in-process server with
lowered key limits. Results: <out>/server-security-results.json and .txt.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import datetime as dt
import ipaddress
import json
import re
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from nv2client import (ACK_INNER, AUDIO, AUDIO_INNER, CHALLENGE, CHALLENGE_INNER, HEADER,  # noqa: E402
                       REGISTER, REGISTER_ACK, RESPONSE, Client, InvalidTag, Key, tls_context, tone_frames)

warnings.filterwarnings("ignore", category=DeprecationWarning)  # TLS 1.0/1.1 probes
RESULTS: list[dict] = []
VALIDATING: list[bool] = []  # set when the server under test validates UDP endpoints (§4.2, 0f9df04+)


def record(tid: str, title: str, ok: bool | None, evidence: str) -> None:
    status = {True: "PASS", False: "FAIL", None: "OBSERVATION"}[ok]
    RESULTS.append({"id": tid, "title": title, "status": status, "evidence": evidence})
    print(f"[{status}] {tid} {title}\n        {evidence}", flush=True)


def free_port(kind: int) -> int:
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, py: str, server_dir: Path, out: Path, tag: str, cert: str, key: str,
                 extra: tuple[str, ...] = (), wait: bool = True) -> None:
        self.tcp, self.udp = free_port(socket.SOCK_STREAM), free_port(socket.SOCK_DGRAM)
        self.log = out / f"server-{tag}.log"
        self.cmd = [py, "-B", str(server_dir / "main.py"), "--host", "127.0.0.1", "--tcp-port", str(self.tcp),
                    "--udp-port", str(self.udp), "--tls-cert", cert, "--tls-key", key, "--stats-interval", "1",
                    "--verbose", *extra]
        self._logf = open(self.log, "w", encoding="utf-8")
        self.proc = subprocess.Popen(self.cmd, stdout=self._logf, stderr=subprocess.STDOUT, cwd=server_dir)
        if wait:
            deadline = time.time() + 20
            while time.time() < deadline and "listening on TCP" not in self.text() and self.proc.poll() is None:
                time.sleep(0.1)
            if "listening on TCP" not in self.text():
                raise RuntimeError(f"server did not start: {self.text()[-800:]}")

    def text(self) -> str:
        if not self._logf.closed:
            self._logf.flush()
        return self.log.read_text(encoding="utf-8", errors="replace")

    def stats(self) -> dict:
        """The first statistics line written after this call (one per second), so it includes every event
        the server processed before the call."""
        seen = self.text().count("stats=")
        deadline = time.time() + 5
        text = self.text()
        while time.time() < deadline and text.count("stats=") <= seen:
            time.sleep(0.05)
            text = self.text()
        found = re.findall(r"stats=(\{.*\})", text)
        return ast.literal_eval(found[-1]) if found else {}

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._logf.close()


def delta(before: dict, after: dict, key: str) -> int:
    return after.get(key, 0) - before.get(key, 0)


def raw_exchange(port: int, payload: bytes, wait: float) -> tuple[bytes, float | None]:
    """Send ``payload`` on a plain TCP connection; return (all bytes received, seconds until EOF or None)."""
    s = socket.create_connection(("127.0.0.1", port), timeout=wait)
    t0 = time.monotonic()
    if payload:
        s.sendall(payload)
    data = bytearray()
    closed_at = None
    s.settimeout(0.25)
    while time.monotonic() - t0 < wait:
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            closed_at = time.monotonic() - t0
            break
        if not chunk:
            closed_at = time.monotonic() - t0
            break
        data += chunk
    s.close()
    return bytes(data), closed_at


def frame(message: dict) -> bytes:
    body = json.dumps(message, separators=(",", ":")).encode()
    return struct.pack(">I", len(body)) + body


def latest(client: Client, mtype: str, timeout: float = 3.0) -> dict | None:
    message = client.expect(mtype, timeout=timeout)
    while message is not None:
        newer = client.expect(mtype, timeout=0.2)
        if newer is None:
            break
        message = newer
    return message


def connect(port: int, ca: str, name: str, **kw) -> Client:
    c = Client("127.0.0.1", port, tls_context(ca, **kw))
    welcome = c.hello(name)
    assert welcome and welcome["type"] == "welcome", f"hello failed: {welcome}"
    c.open_udp()
    assert c.register(), f"{name}: no REGISTER_ACK"
    return c


def join(client: Client, session_id: int) -> None:
    client.send({"type": "join", "session_id": session_id})
    assert client.expect("session", lambda m: m["session"] and m["session"]["id"] == session_id, 3), session_id


def opened_after(client: Client, mark: int, key: Key) -> list[tuple[int, int, bytes]]:
    out = []
    for d in client.datagrams[mark:]:
        try:
            out.append(key.open(d.data))
        except (InvalidTag, struct.error, ValueError):
            pass
    return out


def follow_rekey(client: Client) -> bool:
    vk = client.expect("voice_keys", timeout=0)
    if vk is None:
        return False
    client.up = Key(vk["voice"]["up"])
    client.send({"type": "voice_keys_ack", "epoch": vk["voice"]["epoch"]})
    client.down = Key(vk["voice"]["down"])
    return True


# ---------------------------------------------------------------------------------------------------- TLS
def tls_tests(srv: Server, ca: str) -> None:
    ctx13 = tls_context(ca)
    c = Client("127.0.0.1", srv.tcp, ctx13)
    w = c.hello("VerTls13")
    peer = c.sock.getpeercert()
    record("S-TLS-01", "Default handshake: TLS 1.3, AEAD suite, no compression, server certificate for the IP",
           c.version == "TLSv1.3" and w is not None and w.get("protocol") == 2
           and w["voice"]["cipher"] == "AES-256-GCM" and c.sock.compression() is None,
           f"version={c.version} cipher={c.cipher[0]} compression={c.sock.compression()} "
           f"handshake={c.handshake_s * 1000:.1f} ms; verified against the test CA with IP identity check; "
           f"subjectAltName={peer.get('subjectAltName')}; welcome.protocol={w and w.get('protocol')} "
           f"voice.cipher={w and w['voice']['cipher']}")
    session13 = c.sock.session
    c.close()

    ctx12 = tls_context(ca, maximum=ssl.TLSVersion.TLSv1_2)
    c12 = Client("127.0.0.1", srv.tcp, ctx12)
    w12 = c12.hello("VerTls12")
    name = c12.cipher[0]
    record("S-TLS-02", "TLS 1.2 (the Android 8-9 path) negotiates ECDHE with an AEAD suite",
           c12.version == "TLSv1.2" and name.startswith("ECDHE-") and ("GCM" in name or "CHACHA20" in name)
           and w12 is not None and w12["type"] == "welcome",
           f"version={c12.version} cipher={name} bits={c12.cipher[2]}")
    session12 = c12.sock.session
    token12, keys12 = w12["session_token"], (c12.up.key, c12.down.key)
    c12.close()

    before = srv.stats()
    notes = []
    for label, version in (("TLS 1.1", ssl.TLSVersion.TLSv1_1), ("TLS 1.0", ssl.TLSVersion.TLSv1)):
        try:
            Client("127.0.0.1", srv.tcp, tls_context(ca, minimum=version, maximum=version,
                                                     ciphers="DEFAULT:@SECLEVEL=0"))
            notes.append(f"{label}: HANDSHAKE SUCCEEDED")
        except ssl.SSLError as exc:
            notes.append(f"{label}: {exc.reason or exc}")
    after = srv.stats()
    failed = delta(before, after, "tls_handshake_failed")
    record("S-TLS-03", "TLS 1.0 and 1.1 are refused by the server",
           not any("SUCCEEDED" in n for n in notes) and failed == 2,
           "; ".join(notes) + f"; server tls_handshake_failed +{failed} (the refusal happened at the server)")

    good = ["ECDHE-ECDSA-AES128-GCM-SHA256", "ECDHE-ECDSA-AES256-GCM-SHA384", "ECDHE-ECDSA-CHACHA20-POLY1305"]
    bad = ["ECDHE-ECDSA-AES128-SHA256", "ECDHE-ECDSA-AES256-SHA", "ECDHE-ECDSA-NULL-SHA"]
    outcome, offered_bad = {}, 0
    before = srv.stats()
    for suite in good + bad:
        try:
            ctx = tls_context(ca, maximum=ssl.TLSVersion.TLSv1_2, ciphers=f"{suite}:@SECLEVEL=0")
        except ssl.SSLError:
            outcome[suite] = "not offered (unavailable in this client's OpenSSL)"
            continue
        offered_bad += suite in bad
        try:
            cc = Client("127.0.0.1", srv.tcp, ctx)
            outcome[suite] = f"accepted ({cc.cipher[0]})"
            cc.sock.close()
        except ssl.SSLError as exc:
            outcome[suite] = f"refused ({exc.reason})"
    after = srv.stats()
    failed = delta(before, after, "tls_handshake_failed")
    ok = all(outcome[s].startswith("accepted") for s in good) and \
        all(not outcome[s].startswith("accepted") for s in bad) and failed == offered_bad and offered_bad >= 2
    record("S-TLS-04", "TLS 1.2 accepts only ECDHE + AEAD: CBC and NULL suites are refused by the server", ok,
           "; ".join(f"{k}: {v}" for k, v in outcome.items()) + f"; server tls_handshake_failed +{failed}. "
           "Static-RSA and DHE-RSA suites cannot be negotiated with the ECDSA certificate at all")

    r13 = Client("127.0.0.1", srv.tcp, ctx13, session=session13)
    record("S-TLS-05", "TLS 1.3: no session tickets issued, so every connection is a full ECDHE handshake",
           not session13.has_ticket and not r13.sock.session_reused,
           f"first session has_ticket={session13.has_ticket}; offering it again: session_reused="
           f"{r13.sock.session_reused}")
    r13.sock.close()

    r12 = Client("127.0.0.1", srv.tcp, ctx12, session=session12)
    w = r12.hello("VerTls12b")
    parts = {"welcome": w is not None and w.get("type") == "welcome",
             "new_token": w is not None and w.get("session_token") not in (None, token12),
             "new_up_key": r12.up is not None and r12.up.key not in keys12,
             "new_down_key": r12.down is not None and r12.down.key not in keys12}
    fresh = all(parts.values())
    record("S-TLS-06", "TLS 1.2 session-ID resumption (documented residual) still yields fresh voice keys and "
                       "a fresh session token", fresh,
           f"session_reused={r12.sock.session_reused} (documented in SECURITY_ARCHITECTURE.md as possible); "
           f"checks {parts}; reply type={w and w.get('type')} code={w and w.get('code')}")
    r12.close()


# ---------------------------------------------------------------------------------------------- plaintext
def plaintext_tests(py: str, server_dir: Path, out: Path, srv: Server, ca: str, cert: str, key: str) -> None:
    before = srv.stats()
    legacy = frame({"type": "hello", "protocol": 1, "username": "Legacy14", "client": "android/1.4.0"})
    data, closed = raw_exchange(srv.tcp, legacy + frame({"type": "join", "session_id": 1}), 6)
    frames, rest = [], data
    while len(rest) >= 4:
        (n,) = struct.unpack(">I", rest[:4])
        frames.append(json.loads(rest[4:4 + n]))
        rest = rest[4 + n:]
    after = srv.stats()
    ok = (len(frames) == 1 and frames[0].get("code") == "unsupported_protocol" and frames[0].get("fatal") is True
          and not rest and closed is not None and delta(before, after, "legacy_protocol_rejected") == 1
          and delta(before, after, "clients_accepted") == 0)
    record("S-PT-01", "A protocol-1 (plaintext) client gets one fixed unsupported_protocol notice, then the close; "
                      "no session starts", ok,
           f"frames={frames} trailing_bytes={len(rest)}; server half-closed (FIN) {closed and round(closed, 2)} s after "
           f"the hello, then discarded input as designed; "
           f"legacy_protocol_rejected +{delta(before, after, 'legacy_protocol_rejected')}, clients_accepted "
           f"+{delta(before, after, 'clients_accepted')}; the plaintext join that followed got no reply")

    before = srv.stats()
    data, closed = raw_exchange(srv.tcp, b"GET / HTTP/1.1\r\nHost: netvoice\r\n\r\n", 6)
    after = srv.stats()
    record("S-PT-02", "Bytes that are neither TLS nor protocol 1 are closed without any reply",
           data == b"" and closed is not None and closed < 2 and delta(before, after, "tcp_not_tls") == 1,
           f"bytes_received={len(data)} closed_after={closed and round(closed, 2)} s; tcp_not_tls "
           f"+{delta(before, after, 'tcp_not_tls')}")

    c = Client("127.0.0.1", srv.tcp, tls_context(ca))
    reply = c.hello("VerProto1", protocol=1, heartbeat=False)
    c.closed.wait(3)
    record("S-PT-03", "Protocol 1 inside TLS is rejected (no downgrade of the inner protocol)",
           reply is not None and reply.get("code") == "unsupported_protocol" and c.closed.is_set(),
           f"reply={reply} connection_closed={c.closed.is_set()}")

    c = Client("127.0.0.1", srv.tcp, tls_context(ca))
    c.send({"type": "join", "session_id": 1})
    reply = c.expect("error", timeout=3)
    c.closed.wait(3)
    record("S-PT-04", "The first message inside TLS must be hello",
           reply is not None and reply.get("code") == "hello_required" and c.closed.is_set(),
           f"reply={reply} connection_closed={c.closed.is_set()}")

    c = Client("127.0.0.1", srv.tcp, tls_context(ca))
    c.send_raw(struct.pack(">I", 9000) + b"x" * 9000)
    reply = c.expect("error", timeout=3)
    c.closed.wait(3)
    record("S-PT-05", "An oversized frame (9 000 > 8 192 bytes) is refused and the connection closed",
           reply is not None and reply.get("code") == "frame_too_large" and c.closed.is_set(), f"reply={reply}")

    before = srv.stats()
    with ThreadPoolExecutor(2) as pool:
        partial = pool.submit(raw_exchange, srv.tcp, b"\x16", 14)
        silent = pool.submit(raw_exchange, srv.tcp, b"", 14)
        (_, closed1), (_, closed2) = partial.result(), silent.result()
    after = srv.stats()
    record("S-PT-06", "Unfinished TLS handshakes are closed by the 10 s handshake timeout",
           closed1 is not None and 9 <= closed1 <= 12 and closed2 is not None and 9 <= closed2 <= 12
           and delta(before, after, "tls_handshake_timeouts") == 2,
           f"one TLS byte then silence: closed after {closed1 and round(closed1, 1)} s; no bytes at all: closed "
           f"after {closed2 and round(closed2, 1)} s; tls_handshake_timeouts "
           f"+{delta(before, after, 'tls_handshake_timeouts')}")

    before = srv.stats()
    c = Client("127.0.0.1", srv.tcp, tls_context(ca))
    t0 = time.monotonic()
    c.closed.wait(14)
    waited = time.monotonic() - t0 if c.closed.is_set() else None
    after = srv.stats()
    record("S-PT-07", "A TLS connection that never sends hello is closed by the 10 s hello timeout",
           waited is not None and 9 <= waited <= 12 and delta(before, after, "hello_timeouts") == 1,
           f"closed {waited and round(waited, 1)} s after the handshake; hello_timeouts "
           f"+{delta(before, after, 'hello_timeouts')}")

    small = Server(py, server_dir, out, "max1", cert, key, extra=("--max-clients", "1"))
    try:
        first = Client("127.0.0.1", small.tcp, tls_context(ca))
        w1 = first.hello("Full1")
        second = Client("127.0.0.1", small.tcp, tls_context(ca)).hello("Full2", heartbeat=False)
        before = small.stats()
        holders = []
        for _ in range(16):
            holders.append(socket.create_connection(("127.0.0.1", small.tcp)))
            time.sleep(0.02)
        _, refused_after = raw_exchange(small.tcp, b"", 3)
        first.send({"type": "ping", "t": 7})
        pong = first.expect("pong", timeout=3)
        after = small.stats()
        for h in holders:
            h.close()
        time.sleep(1.0)
        recovered = Client("127.0.0.1", small.tcp, tls_context(ca)).hello("Full3", heartbeat=False)
        ok = (w1["type"] == "welcome" and second.get("code") == "server_full" and refused_after is not None
              and refused_after < 1 and delta(before, after, "connections_refused_busy") == 1 and pong is not None
              and recovered is not None and recovered.get("code") == "server_full")
        record("S-PT-08", "Connection limits (--max-clients 1): a second user gets server_full; 16 unfinished "
                          "connections fill the pending allowance and the next one is refused at once; the "
                          "connected user keeps working", ok,
               f"second hello -> {second.get('code')}; 17th unfinished connection closed after "
               f"{refused_after and round(refused_after, 2)} s; connections_refused_busy "
               f"+{delta(before, after, 'connections_refused_busy')}; connected user ping -> pong="
               f"{pong is not None}; after the 16 closed, a new connection completed TLS and was answered ("
               f"{recovered and recovered.get('code')}, as Full1 still holds the only slot)")
        first.close()
    finally:
        small.stop()


# --------------------------------------------------------------------------------------------------- UDP
def udp_tests(srv: Server, ca: str) -> None:
    a = connect(srv.tcp, ca, "VerA")
    # From 0f9df04 a CHALLENGE (§4.2) arrives before the REGISTER_ACK; take the ACK itself.
    ack = next(d for d in a.datagrams if (a.try_open(d.data) or (0,))[0] == REGISTER_ACK)
    ptype, pn, inner = a.try_open(ack.data)
    ack_kid = HEADER.unpack_from(ack.data)[3]
    try:
        a.up.open(ack.data)
        wrong_direction = "opened with the uplink key (BAD)"
    except InvalidTag:
        wrong_direction = "does not open with the uplink key"
    record("S-UDP-01", "REGISTER (32 B) is answered by an authenticated REGISTER_ACK (40 B) that echoes its "
                       "packet number, under the separate downlink key",
           ptype == REGISTER_ACK and ACK_INNER.unpack(inner)[0] == 0 and ack_kid == a.down.key_id
           and len(ack.data) == 40 and "does not" in wrong_direction and a.up.key_id != a.down.key_id
           and a.up.key != a.down.key and a.up.iv != a.down.iv,
           f"ack type={ptype} key_id={ack_kid} (downlink {a.down.key_id}, uplink {a.up.key_id}) pn={pn} "
           f"echo={ACK_INNER.unpack(inner)[0]} len={len(ack.data)}; {wrong_direction}; uplink and downlink "
           f"keys and IVs differ")

    before = srv.stats()
    register = a.up.seal(REGISTER, b"")
    pn_reg = a.up.next_pn - 1
    a.sendto(register)
    got_first = a.wait_ack(pn_reg, 2) is not None
    count = len(a.datagrams)
    a.sendto(register)
    time.sleep(0.5)
    after = srv.stats()
    record("S-UDP-02", "A replayed REGISTER is dropped (no second ACK)",
           got_first and len(a.datagrams) == count and delta(before, after, "udp_replay") == 1,
           f"first copy acknowledged={got_first}; the replay produced {len(a.datagrams) - count} datagrams; "
           f"udp_replay +{delta(before, after, 'udp_replay')}")

    before = srv.stats()
    genuine = a.up.seal(REGISTER, b"")
    pn_gen = a.up.next_pn - 1
    count = len(a.datagrams)
    forged = {
        "tag bit flipped": genuine[:-1] + bytes([genuine[-1] ^ 1]),
        "packet number in the header changed": genuine[:8] + struct.pack(">Q", pn_gen ^ (1 << 20)) + genuine[16:],
        "key id in the header changed": genuine[:4] + struct.pack(">I", (a.up.key_id ^ 0x5A5A5A5A) or 1) + genuine[8:],
        "type changed to REGISTER_ACK": genuine[:3] + bytes([2]) + genuine[4:] + bytes(8),
        "truncated to 24 bytes": genuine[:24],
        "version 1 (protocol-1 style)": genuine[:2] + bytes([1]) + genuine[3:],
        "wrong magic": b"XX" + genuine[2:],
    }
    for data in forged.values():
        a.sendto(data)
    time.sleep(0.5)
    replies = len(a.datagrams) - count
    no_reply = replies == 0
    a.sendto(genuine)
    genuine_ok = a.wait_ack(pn_gen, 2) is not None
    after = srv.stats()
    counters = {k: delta(before, after, k) for k in (
        "udp_auth_failed", "udp_unknown_key", "udp_unexpected_type", "udp_invalid_bad_length",
        "udp_invalid_bad_version", "udp_invalid_bad_magic", "udp_replay")}
    expected = {"udp_auth_failed": 2, "udp_unknown_key": 1, "udp_unexpected_type": 1, "udp_invalid_bad_length": 1,
                "udp_invalid_bad_version": 1, "udp_invalid_bad_magic": 1, "udp_replay": 0}
    record("S-UDP-03", "Modified, truncated, wrong-version and wrong-type datagrams are dropped, each at the "
                       "documented check; a forgery does not consume the genuine packet number",
           no_reply and genuine_ok and counters == expected,
           f"replies to {len(forged)} forgeries: {replies}; the genuine REGISTER sent afterwards "
           f"was acknowledged={genuine_ok}; counters {counters}")

    b, b2, c, d, e = (connect(srv.tcp, ca, n) for n in ("VerB", "VerB2", "VerC", "VerD", "VerE"))
    roster = latest(a, "roster")
    groups = {g["name"]: g["id"] for g in roster["groups"]}
    general, staff = groups["General"], groups["Staff"]
    for cl in (a, b, b2):
        join(cl, general)
    join(c, staff)
    a.send({"type": "talk_request", "session_id": general})
    burst = a.expect("talk_granted", timeout=3)["burst_id"]
    frames = tone_frames(440, 20)
    base = {cl: len(cl.audio_frames()) for cl in (b, b2)}
    base_dg = {cl: len(cl.datagrams) for cl in (c, d, e)}
    sent = []
    for seq, pcm in enumerate(frames):
        dg = a.audio(general, burst, seq, pcm)
        sent.append(dg)
        a.sendto(dg)
        time.sleep(0.02)
    time.sleep(0.5)
    got_b, got_b2 = b.audio_frames()[base[b]:], b2.audio_frames()[base[b2]:]

    def decode(got):
        return [AUDIO_INNER.unpack(i[:AUDIO_INNER.size]) + (i[AUDIO_INNER.size:],) for _, _, i in got]
    expected_frames = [(a.client_id, general, burst, s, frames[s]) for s in range(20)]
    record("S-UDP-04", "Group audio reaches each member intact, re-encrypted per member; another group and "
                       "lobby users receive nothing", decode(got_b) == expected_frames
           and decode(got_b2) == expected_frames and all(len(cl.datagrams) == base_dg[cl] for cl in (c, d, e)),
           f"B {len(got_b)}/20 and B2 {len(got_b2)}/20 intact (speaker, session, burst, sequence and PCM equal "
           f"what A sent); datagrams to C (Staff) {len(c.datagrams) - base_dg[c]}, D (lobby) "
           f"{len(d.datagrams) - base_dg[d]}, E (lobby) {len(e.datagrams) - base_dg[e]}")

    db, db2 = got_b[0][0].data, got_b2[0][0].data
    kb, kb2 = HEADER.unpack_from(db)[3], HEADER.unpack_from(db2)[3]
    cross = []
    for label, k, data in (("B2's key on B's copy", b2.down, db), ("B's key on B2's copy", b.down, db2),
                           ("A's uplink key on B's copy", a.up, db),
                           ("B's key on A's uplink original", b.down, sent[0])):
        try:
            k.open(data)
            cross.append(f"{label}: OPENED (BAD)")
        except InvalidTag:
            cross.append(f"{label}: rejected")
    record("S-UDP-05", "Per-listener keys: one frame has a different key id and ciphertext for each listener, and "
                       "no other key opens it", kb != kb2 and db[16:] != db2[16:] and sent[0][16:] != db[16:]
           and all("rejected" in x for x in cross),
           f"key ids B={kb} B2={kb2}; ciphertexts differ between B, B2 and the uplink original; " + "; ".join(cross))

    before = srv.stats()
    n0 = {cl: len(cl.audio_frames()) for cl in (b, b2)}
    a.sendto(a.audio(general, burst, 20, frames[0], speaker=b.client_id))  # claims to be B
    a2 = a.new_udp_socket()
    a.sendto(a.audio(general, burst, 21, frames[1]), a2)  # authentic, but from an unregistered address
    a.sendto(sent[5])  # exact copy of an accepted datagram
    high = a.up.next_pn + 1000
    a.sendto(a.audio(general, burst, 22, frames[2], pn=high))  # far ahead: a fresh number, accepted
    a.sendto(a.audio(general, burst, 23, frames[3], pn=high - 200))  # more than 127 below the highest: refused
    a.up.next_pn = high + 1
    time.sleep(0.5)
    after = srv.stats()
    nb = {cl: len(cl.audio_frames()) - n0[cl] for cl in (b, b2)}
    counters = {k: delta(before, after, k) for k in ("audio_drop_wrong_sender", "audio_drop_unregistered",
                                                     "udp_replay", "audio_accepted")}
    record("S-UDP-06", "Sender binding, endpoint binding and the 128-packet replay window hold for AUDIO",
           counters == {"audio_drop_wrong_sender": 1, "audio_drop_unregistered": 1, "udp_replay": 2,
                        "audio_accepted": 1} and nb == {b: 1, b2: 1},
           f"forwarded to B {nb[b]}, to B2 {nb[b2]} (only the fresh in-window frame); counters {counters}")

    a.send({"type": "talk_release", "session_id": general, "burst_id": burst})
    time.sleep(0.3)
    before = srv.stats()
    a.sendto(a.audio(general, burst, 30, frames[0]))  # no longer the speaker
    c.sendto(c.audio(general, burst, 0, frames[0]))  # a Staff member injecting into General
    time.sleep(0.3)
    after = srv.stats()
    counters = {k: delta(before, after, k) for k in ("audio_accepted", "audio_drop_not_speaker",
                                                     "audio_drop_wrong_session")}
    record("S-UDP-07", "A former speaker and a member of another session cannot inject audio",
           counters == {"audio_accepted": 0, "audio_drop_not_speaker": 1, "audio_drop_wrong_session": 1},
           f"counters {counters}")

    d.send({"type": "call", "user_id": e.client_id})
    sd = d.expect("session", lambda m: m["session"] and m["session"]["kind"] == "direct", 3)
    assert e.expect("session", lambda m: m["session"] and m["session"]["kind"] == "direct", 3)
    sid = sd["session"]["id"]
    d.send({"type": "talk_request", "session_id": sid})
    g = d.expect("talk_granted", timeout=3)
    others = {cl: len(cl.datagrams) for cl in (a, b, b2, c)}
    ne = len(e.audio_frames())
    for seq, pcm in enumerate(tone_frames(880, 10)):
        d.sendto(d.audio(sid, g["burst_id"], seq, pcm))
        time.sleep(0.02)
    time.sleep(0.5)
    d.send({"type": "talk_release", "session_id": sid, "burst_id": g["burst_id"]})
    record("S-UDP-08", "Private-call audio reaches only the other member",
           len(e.audio_frames()) - ne == 10 and all(len(cl.datagrams) == others[cl] for cl in others),
           f"direct session {sid}: E received {len(e.audio_frames()) - ne}/10; datagrams to A, B, B2, C: "
           f"{[len(cl.datagrams) - others[cl] for cl in (a, b, b2, c)]}")

    every = []
    for cl in (a, b, b2, c, d, e):
        for dg in cl.datagrams:
            if cl.try_open(dg.data):
                _, _, _, kid, pn = HEADER.unpack_from(dg.data)
                every.append((cl.welcome["username"], kid, pn))
    pairs = [(k, p) for _, k, p in every]
    rising = all([p for n, _, p in every if n == cl.welcome["username"]] ==
                 sorted(p for n, _, p in every if n == cl.welcome["username"]) for cl in (a, b, b2, c, d, e))
    key_ids = [k.key_id for cl in (a, b, b2, c, d, e) for k in (cl.up, cl.down)]
    record("S-UDP-09", "Nonce uniqueness: no (key id, packet number) pair repeats, numbers rise per key, and key "
                       "ids are unique", len(pairs) == len(set(pairs)) and rising and len(key_ids) == len(set(key_ids)),
           f"{len(pairs)} authenticated downlink datagrams, {len(set(pairs))} distinct (key id, packet number) "
           f"pairs; increasing per receiver={rising}; {len(key_ids)} live key ids, {len(set(key_ids))} distinct")

    attacker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    attacker.bind(("127.0.0.1", 0))
    if hasattr(socket, "SIO_UDP_CONNRESET"):
        attacker.ioctl(socket.SIO_UDP_CONNRESET, False)
    attacker.settimeout(0.3)
    if a.challenges():  # the server validates endpoints (protocol/README.md §4.2, from 0f9df04)
        s_udp_10_validated(srv, a, b, general, frames, attacker)
        attacker.close()
        VALIDATING.append(True)
        return udp_tests_rest(srv, ca, a, b, b2, c, d, e, general)
    reg = a.up.seal(REGISTER, b"")
    before = srv.stats()
    mark = len(srv.text())
    a.sendto(reg, attacker)  # the observer's copy arrives first
    time.sleep(0.2)
    a.sendto(reg)  # the client's own copy
    time.sleep(0.3)
    moved = re.findall(r"\(VerA\) voice endpoint 127\.0\.0\.1:(\d+)", srv.text()[mark:])
    b.send({"type": "talk_request", "session_id": general})
    gb = b.expect("talk_granted", timeout=3)
    n_victim = len(a.audio_frames())
    b.sendto(b.audio(general, gb["burst_id"], 0, frames[0]))
    time.sleep(0.4)
    victim_got = len(a.audio_frames()) - n_victim
    stolen = []
    try:
        while True:
            stolen.append(attacker.recv(4096))
    except (socket.timeout, OSError):
        pass
    stolen_kinds = []
    for data in stolen:
        opened = a.try_open(data)
        stolen_kinds.append("REGISTER_ACK" if opened and opened[0] == REGISTER_ACK else
                            "AUDIO" if opened else "unreadable")
    a.register()  # the client's next REGISTER moves the endpoint back
    b.sendto(b.audio(general, gb["burst_id"], 1, frames[1]))
    time.sleep(0.4)
    restored = len(a.audio_frames()) - n_victim - victim_got
    b.send({"type": "talk_release", "session_id": general, "burst_id": gb["burst_id"]})
    after = srv.stats()
    record("S-UDP-10", "Endpoint race (documented in protocol/README.md section 4.2): a copied REGISTER that "
                       "arrives first from another address moves the voice endpoint until the client's next "
                       "REGISTER", None,
           f"endpoint moved to port {moved[0] if moved else '?'} (observer socket {attacker.getsockname()[1]}); "
           f"the client's own copy was counted as a replay (+{delta(before, after, 'udp_replay')}); while moved, "
           f"the client received {victim_got} audio frame(s) and the observer received {len(stolen)} "
           f"datagram(s) ({', '.join(stolen_kinds)}) that only the client's downlink key opens; after the client's "
           f"next REGISTER it received {restored}. Confidentiality and integrity hold; availability is affected "
           f"for up to one keepalive interval (5 s)")
    attacker.close()
    udp_tests_rest(srv, ca, a, b, b2, c, d, e, general)


def udp_tests_rest(srv: Server, ca: str, a: Client, b: Client, b2: Client, c: Client, d: Client, e: Client,
                   general: int) -> None:
    old_up, old_token, old_ids = b2.up, b2.welcome["session_token"], (b2.up.key_id, b2.down.key_id)
    wrong = Client("127.0.0.1", srv.tcp, tls_context(ca)).hello("VerB2", resume_token="0" * 32, heartbeat=False)
    nb2 = Client("127.0.0.1", srv.tcp, tls_context(ca))
    w = nb2.hello("VerB2", resume_token=old_token)
    bye = b2.expect("bye", timeout=3)
    nb2.open_udp()
    nb2.register()
    before = srv.stats()
    b2.sendto(old_up.seal(REGISTER, b""))
    time.sleep(0.3)
    after = srv.stats()
    record("S-UDP-11", "Resume: a wrong token is refused; the right token replaces the old connection with a "
                       "new token and new keys; the old keys stop working",
           wrong is not None and wrong.get("code") == "username_taken" and w["type"] == "welcome"
           and w["session_token"] != old_token and nb2.up.key != old_up.key
           and not set(old_ids) & {nb2.up.key_id, nb2.down.key_id} and bye is not None
           and bye.get("reason") == "replaced" and delta(before, after, "udp_unknown_key") == 1,
           f"wrong token -> {wrong and wrong.get('code')}; old connection got bye "
           f"reason={bye and bye.get('reason')}; new token differs={w['session_token'] != old_token}; key ids "
           f"{old_ids} -> {(nb2.up.key_id, nb2.down.key_id)}; REGISTER under the old uplink key -> "
           f"udp_unknown_key +{delta(before, after, 'udp_unknown_key')}")

    impostor = Client("127.0.0.1", srv.tcp, tls_context(ca)).hello("VerC", heartbeat=False)
    c.close()
    time.sleep(0.5)
    taker = Client("127.0.0.1", srv.tcp, tls_context(ca))
    took = taker.hello("VerC")
    record("S-SES-01", "Identity limitation (documented): a connected name cannot be taken without its token, but "
                       "anyone can use any free name - there is no user authentication", None,
           f"while VerC was connected -> {impostor and impostor.get('code')}; after VerC left, another client "
           f"became '{took and took.get('username')}' (type={took and took.get('type')})")

    flood = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    flood.bind(("127.0.0.1", 0))
    before = srv.stats()
    t0 = time.perf_counter()
    for i in range(3000):
        flood.sendto(HEADER.pack(0x4E56, 2, 3, ((i + 1) * 2654435761) & 0xFFFFFFFF or 1, i) + bytes(670),
                     ("127.0.0.1", int(a.welcome["udp_port"])))
        if i % 100 == 99:
            time.sleep(0.005)
    spent = time.perf_counter() - t0
    alive = a.register()
    after = srv.stats()
    flood.close()
    counters = {k: delta(before, after, k) for k in ("udp_unknown_key", "udp_auth_failed", "audio_accepted")}
    record("S-UDP-12", "3 000 forged AUDIO datagrams with arbitrary key ids are dropped before any decryption; "
                       "service continues", alive and counters["udp_auth_failed"] == 0
           and counters["audio_accepted"] == 0 and counters["udp_unknown_key"] > 0,
           f"sent 3000 in {spent:.2f} s; counters {counters}; not counted (lost in the operating system's receive "
           f"buffer): {3000 - counters['udp_unknown_key']}; registration still answered={alive}")
    for cl in (a, b, nb2, d, e, taker):
        cl.close()


# ------------------------------------------------------------------- endpoint validation (§4.2, 0f9df04+)
def endpoint_ports(srv: Server, mark: int, name: str) -> list[str]:
    return re.findall(rf"\({name}\) voice endpoint 127\.0\.0\.1:(\d+)", srv.text()[mark:])


def raw_udp() -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    if hasattr(socket, "SIO_UDP_CONNRESET"):
        s.ioctl(socket.SIO_UDP_CONNRESET, False)
    s.settimeout(0.3)
    return s


def drain(s: socket.socket) -> list[bytes]:
    out = []
    try:
        while True:
            out.append(s.recv(4096))
    except (socket.timeout, OSError):
        pass
    return out


def kind(client: Client, data: bytes) -> str:
    opened = client.try_open(data)
    if not opened:
        return f"unreadable {len(data)} B"
    return f"{ {REGISTER_ACK: 'REGISTER_ACK', AUDIO: 'AUDIO', CHALLENGE: 'CHALLENGE'}.get(opened[0], opened[0])} " \
           f"{len(data)} B"


def s_udp_10_validated(srv: Server, a: Client, b: Client, general: int, frames: list[bytes],
                       attacker: socket.socket) -> None:
    pn, reg = a.seal_register()
    before = srv.stats()
    mark = len(srv.text())
    attacker.sendto(reg, a.server_udp())  # the observer's copy arrives first
    time.sleep(0.2)
    a.sendto(reg)  # the client's own copy
    acked = a.wait_ack(pn, 2) is not None
    time.sleep(0.3)
    moved = endpoint_ports(srv, mark, "VerA")
    b.send({"type": "talk_request", "session_id": general})
    gb = b.expect("talk_granted", timeout=3)
    n_victim = len(a.audio_frames())
    b.sendto(b.audio(general, gb["burst_id"], 0, frames[0]))
    time.sleep(0.4)
    victim_got = len(a.audio_frames()) - n_victim
    stolen = [kind(a, x) for x in drain(attacker)]
    b.send({"type": "talk_release", "session_id": general, "burst_id": gb["burst_id"]})
    after = srv.stats()
    counters = {k: delta(before, after, k) for k in ("udp_challenge_sent", "udp_endpoint_kept", "udp_registered",
                                                     "udp_replay", "udp_challenge_failed")}
    record("S-UDP-10", "Endpoint redirection (corrected in 0f9df04): a copied REGISTER that arrives first from "
                       "another address does not move the voice endpoint; that address receives only one "
                       "challenge it cannot answer",
           not moved and acked and victim_got == 1 and stolen == ["CHALLENGE 56 B"]
           and counters == {"udp_challenge_sent": 2, "udp_endpoint_kept": 1, "udp_registered": 0, "udp_replay": 1,
                            "udp_challenge_failed": 0},
           f"endpoint log lines after the copy: {moved or 'none'}; the observer received {stolen} (only the "
           f"client's downlink key opens it); the client answered the probe and its REGISTER pn={pn} was "
           f"acknowledged={acked}; audio frames to the client afterwards {victim_got}/1; counters {counters}")


def validation_tests(srv: Server, ca: str) -> None:
    server_udp = ("127.0.0.1", srv.udp)
    spk = connect(srv.tcp, ca, "ValSpk")
    trainees = {g["name"]: g["id"] for g in latest(spk, "roster")["groups"]}["Trainees"]
    join(spk, trainees)

    def speak(count: int, freq: float) -> None:
        spk.send({"type": "talk_request", "session_id": trainees})
        burst = spk.expect("talk_granted", timeout=3)["burst_id"]
        for seq, pcm in enumerate(tone_frames(freq, count)):
            spk.sendto(spk.audio(trainees, burst, seq, pcm))
            time.sleep(0.02)
        time.sleep(0.4)
        spk.send({"type": "talk_release", "session_id": trainees, "burst_id": burst})
        time.sleep(0.2)

    def fresh(name: str) -> Client:
        c = Client("127.0.0.1", srv.tcp, tls_context(ca))
        assert c.hello(name)["type"] == "welcome"
        c.auto_respond = False
        c.open_udp()
        return c

    def counts(before: dict, after: dict, *keys: str) -> dict:
        return {k: delta(before, after, k) for k in keys}

    clients = [spk]

    # S-VAL-01 first registration
    v = fresh("ValFirst")
    clients.append(v)
    before, mark = srv.stats(), len(srv.text())
    pn, reg = v.seal_register()
    v.sendto(reg)
    time.sleep(0.5)
    ch = v.challenges()
    early_acks = [d for d in v.datagrams if (v.try_open(d.data) or (0,))[0] == REGISTER_ACK]
    early_moves = endpoint_ports(srv, mark, "ValFirst")
    d0, echo, value = ch[0] if ch else (None, None, None)
    up_opens = True
    try:
        v.up.open(d0.data)
    except (InvalidTag, AttributeError):
        up_opens = False
    resp = v.response(value) if value else b""
    v.udp.sendto(resp, server_udp)
    ack = v.wait_ack(pn, 2)
    after = srv.stats()
    moves = endpoint_ports(srv, mark, "ValFirst")
    c = counts(before, after, "udp_challenge_sent", "udp_registered")
    record("S-VAL-01", "First registration: the server answers REGISTER with one 56-byte CHALLENGE under the "
                       "downlink key echoing its packet number, and acknowledges only after a 48-byte RESPONSE",
           len(ch) == 1 and len(d0.data) == 56 and d0.source == server_udp
           and HEADER.unpack_from(d0.data)[3] == v.down.key_id and not up_opens and echo == pn
           and not early_acks and not early_moves and len(resp) == 48 and ack is not None
           and moves == [str(v.udp.getsockname()[1])] and c == {"udp_challenge_sent": 1, "udp_registered": 1},
           f"challenges before answering {len(ch)} ({len(d0.data) if d0 else '-'} B, key id "
           f"{d0 and HEADER.unpack_from(d0.data)[3]} = downlink {v.down.key_id}, opens with uplink={up_opens}, echo "
           f"{echo} for REGISTER pn {pn}); ACKs before the RESPONSE {len(early_acks)}, endpoint lines "
           f"{early_moves or 'none'}; RESPONSE {len(resp)} B -> ACK={ack is not None}, endpoint {moves}; "
           f"counters {c}")

    # S-VAL-11 randomness; only the latest challenge counts
    r = fresh("ValRand")
    clients.append(r)
    pns = []
    for _ in range(20):
        p, data = r.seal_register()
        r.sendto(data)
        pns.append(p)
        time.sleep(0.02)
    time.sleep(0.5)
    ch = r.challenges()
    values = [x[2] for x in ch]
    before = srv.stats()
    r.udp.sendto(r.response(ch[0][2]), server_udp)  # superseded by the 19 later ones
    time.sleep(0.3)
    last = [x for x in ch if x[1] == pns[-1]]
    r.udp.sendto(r.response(last[0][2]), server_udp)
    ack = r.wait_ack(pns[-1], 2)
    after = srv.stats()
    c = counts(before, after, "udp_challenge_failed", "udp_registered")
    record("S-VAL-11", "Challenge values are fresh and random (20 REGISTERs -> 20 distinct 16-byte values); only "
                       "the latest outstanding challenge is accepted",
           len(ch) == 20 and len(set(values)) == 20 and all(len(x) == 16 for x in values)
           and sorted(x[1] for x in ch) == pns and ack is not None
           and c == {"udp_challenge_failed": 1, "udp_registered": 1},
           f"{len(ch)} challenges, {len(set(values))} distinct values, echoes match the 20 REGISTER pns="
           f"{sorted(x[1] for x in ch) == pns}; answering the first (superseded) one -> counters "
           f"{c['udp_challenge_failed']} failed; answering the latest -> ACK={ack is not None}; counters {c}")

    # S-VAL-04 legitimate network change: the old path is gone
    m = connect(srv.tcp, ca, "ValMove")
    clients.append(m)
    join(m, trainees)
    m.udp.close()
    new = m.new_udp_socket()
    m.udp = new
    before, mark = srv.stats(), len(srv.text())
    t0 = time.perf_counter()
    pn, reg = m.seal_register()
    m.sendto(reg)
    ack = m.wait_ack(pn, 2)
    moves = endpoint_ports(srv, mark, "ValMove")
    n0 = len(m.audio_frames())
    speak(5, 660)
    got = [x for x in m.audio_frames()[n0:] if x[0].sock is new]
    after = srv.stats()
    c = counts(before, after, "udp_challenge_sent", "udp_registered", "udp_endpoint_kept")
    record("S-VAL-04", "Legitimate address change (old socket closed): the endpoint moves after one challenge "
                       "round trip and voice reaches the new address",
           ack is not None and moves == [str(new.getsockname()[1])] and len(got) == 5
           and c == {"udp_challenge_sent": 2, "udp_registered": 1, "udp_endpoint_kept": 0},
           f"REGISTER from the new socket -> ACK after {((ack.at - t0) * 1000) if ack else float('nan'):.1f} ms "
           f"(REGISTER, CHALLENGE, RESPONSE, ACK); endpoint {moves}; audio frames on the new socket {len(got)}/5; "
           f"counters {c} (one candidate challenge, one unanswered probe to the closed socket)")

    # S-VAL-05 RESPONSE copies and replays
    w = connect(srv.tcp, ca, "ValResp")
    clients.append(w)
    w.auto_respond = False
    s1, s2, snoop = w.udp, w.new_udp_socket(), raw_udp()
    n = len(w.datagrams)
    before, mark = srv.stats(), len(srv.text())
    pn, reg = w.seal_register()
    w.sendto(reg, s2)
    time.sleep(0.3)
    ch = w.challenges(n)
    cand = next(x for x in ch if x[0].sock is s2)
    probe = next((x for x in ch if x[0].sock is s1), None)
    resp = w.response(cand[2])
    snoop.sendto(resp, server_udp)  # a copy from another address, first
    time.sleep(0.2)
    s2.sendto(resp, server_udp)  # the genuine one, same packet number
    ack = w.wait_ack(pn, 2)
    moved = endpoint_ports(srv, mark, "ValResp")
    snoop_got = drain(snoop)
    s1.sendto(resp, server_udp)  # the same RESPONSE from the still-probed old address: decrypts, then a replay
    s2.sendto(resp, server_udp)  # replay from the new endpoint: no challenge is outstanding there
    s2.sendto(w.response(cand[2]), server_udp)  # the used challenge again under a fresh packet number
    time.sleep(0.3)
    after = srv.stats()
    c = counts(before, after, "udp_response_unexpected", "udp_replay", "udp_registered", "udp_challenge_failed")
    record("S-VAL-05", "A RESPONSE copied to another address is dropped before decryption and does not use up "
                       "the genuine packet number; replayed and reused responses are dropped",
           probe is not None and ack is not None and moved == [str(s2.getsockname()[1])] and not snoop_got
           and c == {"udp_response_unexpected": 3, "udp_replay": 1, "udp_registered": 1,
                     "udp_challenge_failed": 0},
           f"candidate challenge on the new socket, probe on the old={probe is not None}; copy from another "
           f"address first, then the genuine RESPONSE -> ACK={ack is not None}, endpoint {moved}; replies to the "
           f"copier {len(snoop_got)}; then replay from the probed address, replay and reuse from the new endpoint; "
           f"counters {c}")
    snoop.close()

    # S-VAL-07 forged and wrong-content responses; a pending probe returns the endpoint
    k = connect(srv.tcp, ca, "ValTag")
    clients.append(k)
    k.auto_respond = False
    s1, s2 = k.udp, k.new_udp_socket()
    n = len(k.datagrams)
    before, mark = srv.stats(), len(srv.text())
    pn, reg = k.seal_register()
    k.sendto(reg, s2)
    time.sleep(0.3)
    ch = k.challenges(n)
    cand = next(x for x in ch if x[0].sock is s2)
    probe = next(x for x in ch if x[0].sock is s1)
    s2.sendto(k.response(bytes(16)), server_udp)  # authentic, wrong content
    resp = k.response(cand[2])
    s2.sendto(resp[:-1] + bytes([resp[-1] ^ 1]), server_udp)  # forged tag, same packet number as the genuine one
    time.sleep(0.2)
    s2.sendto(resp, server_udp)
    ack1 = k.wait_ack(pn, 2)
    time.sleep(0.2)
    s1.sendto(k.response(probe[2]), server_udp)  # the old endpoint answers its probe
    time.sleep(0.4)
    moved = endpoint_ports(srv, mark, "ValTag")
    after = srv.stats()
    c = counts(before, after, "udp_challenge_failed", "udp_auth_failed", "udp_registered", "udp_endpoint_kept",
               "udp_challenge_sent")
    record("S-VAL-07", "A forged RESPONSE fails authentication without consuming its packet number; a wrong "
                       "challenge value fails; a pending probe answered later returns the endpoint",
           ack1 is not None and moved == [str(s2.getsockname()[1]), str(s1.getsockname()[1])]
           and c == {"udp_challenge_failed": 1, "udp_auth_failed": 1, "udp_registered": 2, "udp_endpoint_kept": 1,
                     "udp_challenge_sent": 2},
           f"wrong value and forged tag first, then the genuine RESPONSE -> ACK={ack1 is not None}; then the probe "
           f"answer from the old socket; endpoint lines {moved} (new, then old again); counters {c}")

    # S-VAL-06 expiry
    x = connect(srv.tcp, ca, "ValExp")
    clients.append(x)
    x.auto_respond = False
    s2 = x.new_udp_socket()
    n = len(x.datagrams)
    before, mark = srv.stats(), len(srv.text())
    pn, reg = x.seal_register()
    x.sendto(reg, s2)
    time.sleep(0.3)
    cand = next(y for y in x.challenges(n) if y[0].sock is s2)
    time.sleep(5.2)  # HubConfig.challenge_timeout_ms = 5000
    s2.sendto(x.response(cand[2]), server_udp)
    late_ack = x.wait_ack(pn, 1)
    moved_late = endpoint_ports(srv, mark, "ValExp")
    n = len(x.datagrams)
    pn2, reg = x.seal_register()
    x.sendto(reg, s2)
    time.sleep(0.3)
    cand2 = next(y for y in x.challenges(n) if y[0].sock is s2)
    s2.sendto(x.response(cand2[2]), server_udp)
    ack2 = x.wait_ack(pn2, 2)
    after = srv.stats()
    c = counts(before, after, "udp_challenge_sent", "udp_challenge_failed", "udp_registered")
    record("S-VAL-06", "A challenge answered after 5 s is refused and the endpoint does not move; a fresh "
                       "REGISTER starts a new validation",
           late_ack is None and not moved_late and ack2 is not None
           and c == {"udp_challenge_sent": 4, "udp_challenge_failed": 1, "udp_registered": 1},
           f"answer after 5.5 s -> ACK={late_ack is not None}, endpoint lines {moved_late or 'none'}; fresh "
           f"REGISTER and answer -> ACK={ack2 is not None}; counters {c} (2 challenges per attempt: candidate "
           f"and a new probe after the old one expired)")

    # S-VAL-08 server-to-client types sent to the server
    t = connect(srv.tcp, ca, "ValType")
    clients.append(t)
    n = len(t.datagrams)
    before = srv.stats()
    t.sendto(t.up.seal(REGISTER_ACK, bytes(8)))
    t.sendto(t.up.seal(CHALLENGE, bytes(CHALLENGE_INNER.size)))
    t.sendto(t.down.seal(CHALLENGE, bytes(CHALLENGE_INNER.size)))  # a challenge reflected back to the server
    time.sleep(0.4)
    after = srv.stats()
    c = counts(before, after, "udp_unexpected_type", "udp_unknown_key", "udp_auth_failed")
    record("S-VAL-08", "REGISTER_ACK and CHALLENGE datagrams sent to the server are dropped by type before any "
                       "key lookup", c == {"udp_unexpected_type": 3, "udp_unknown_key": 0, "udp_auth_failed": 0}
           and len(t.datagrams) == n, f"counters {c}; replies {len(t.datagrams) - n}")

    # S-VAL-09 reflection
    y = connect(srv.tcp, ca, "ValRefl")
    clients.append(y)
    y.auto_respond = False
    att = raw_udp()
    before, mark = srv.stats(), len(srv.text())
    pn, reg = y.seal_register()
    for _ in range(10):
        att.sendto(reg, server_udp)
    time.sleep(0.3)
    for _ in range(3):
        att.sendto(y.seal_register()[1], server_udp)
    time.sleep(0.4)
    got = [kind(y, z) for z in drain(att)]
    after = srv.stats()
    moved = endpoint_ports(srv, mark, "ValRefl")
    c = counts(before, after, "udp_challenge_sent", "udp_replay", "udp_registered")
    record("S-VAL-09", "Reflection is bounded: 10 copies of one REGISTER give one challenge; each fresh REGISTER "
                       "gives one 56-byte challenge; the validated endpoint gets one probe",
           got == ["CHALLENGE 56 B"] * 4 and c == {"udp_challenge_sent": 5, "udp_replay": 9, "udp_registered": 0}
           and not moved,
           f"another address sent 13 x 32 B (10 copies + 3 fresh authentic REGISTERs) = 416 B and received "
           f"{got} = {56 * len(got)} B; counters {c}; endpoint lines {moved or 'none'}. Sending fresh REGISTERs "
           f"requires the uplink key or capturing them")
    att.close()

    # S-VAL-03 on-path relay (documented residual)
    z = connect(srv.tcp, ca, "ValRelay")
    clients.append(z)
    join(z, trainees)
    z.auto_respond = False
    relay = raw_udp()
    n = len(z.datagrams)
    before, mark = srv.stats(), len(srv.text())
    pn, reg = z.seal_register()
    relay.sendto(reg, server_udp)  # an on-path relay forwards the phone's REGISTER from its own address
    time.sleep(0.3)
    to_relay = drain(relay)
    opened = z.try_open(to_relay[0]) if to_relay else None
    if opened and opened[0] == CHALLENGE:
        # The relay passes the challenge to the phone and the phone's answer back; on loopback the relay cannot
        # forge the server's source address, so the phone's answer is produced here with its keys and relayed.
        relay.sendto(z.response(CHALLENGE_INNER.unpack(opened[2])[1]), server_udp)
    time.sleep(0.3)
    moved1 = endpoint_ports(srv, mark, "ValRelay")
    nz = len(z.audio_frames())
    speak(3, 550)
    via_relay = [kind(z, q) for q in drain(relay)]
    phone_while = len(z.audio_frames()) - nz
    probe = next((q for q in z.challenges(n) if q[0].sock is z.udp), None)
    if probe:
        z.udp.sendto(z.response(probe[2]), server_udp)
    ack = z.wait_ack(pn, 2)
    moved2 = endpoint_ports(srv, mark, "ValRelay")
    nz = len(z.audio_frames())
    speak(3, 550)
    phone_after = len(z.audio_frames()) - nz
    after = srv.stats()
    c = counts(before, after, "udp_registered", "udp_endpoint_kept")
    returned = moved2[-1:] == [str(z.udp.getsockname()[1])] and phone_after == 3
    record("S-VAL-03", "On-path relay (documented residual in protocol/README.md §4.2): a relay that forwards the "
                       "phone's REGISTER and its answer moves the endpoint until the phone answers the probe at "
                       "its validated address", None if returned else False,
           f"endpoint lines {moved1} while relayed; relayed voice {via_relay} (only the phone's downlink key "
           f"opens it), frames to the phone meanwhile {phone_while}; probe answered from the phone's own socket "
           f"-> ACK={ack is not None}, endpoint lines {moved2}, frames to the phone afterwards {phone_after}/3; "
           f"counters {c}. Confidentiality and integrity hold; the relay can only delay or drop")
    relay.close()

    # S-VAL-10 state cleared when the TCP connection ends
    g = connect(srv.tcp, ca, "ValGone")
    g.auto_respond = False
    s2 = g.new_udp_socket()
    n = len(g.datagrams)
    pn, reg = g.seal_register()
    g.sendto(reg, s2)
    time.sleep(0.3)
    cand = next(q for q in g.challenges(n) if q[0].sock is s2)
    resp = g.response(cand[2])
    g.close()
    time.sleep(0.5)
    before, mark = srv.stats(), len(srv.text())
    s2.sendto(resp, server_udp)
    time.sleep(0.3)
    after = srv.stats()
    c = counts(before, after, "udp_unknown_key", "udp_registered")
    record("S-VAL-10", "Validation state and keys are discarded when the TCP connection ends: a pending answer "
                       "sent afterwards is dropped as an unknown key",
           c == {"udp_unknown_key": 1, "udp_registered": 0} and not endpoint_ports(srv, mark, "ValGone"),
           f"counters {c}")
    s2.close()
    for cl in clients:
        cl.close()


# ------------------------------------------------------------------------------------------ certificates
def certificate_tests(py: str, server_dir: Path, out: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    folder = out / "certs-negative"
    folder.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Verifier disposable test CA")])

    def leaf(name, before, after, eku=True, ips=("127.0.0.1",), other_key=False):
        key = ec.generate_private_key(ec.SECP256R1())
        builder = (x509.CertificateBuilder()
                   .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
                   .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now + before).not_valid_after(now + after))
        if eku:
            builder = builder.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
        if ips:
            builder = builder.add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(i)) for i in ips]), False)
        cert = builder.sign(ca_key, hashes.SHA256())
        if other_key:
            key = ec.generate_private_key(ec.SECP256R1())
        cp, kp = folder / f"{name}.pem", folder / f"{name}.key"
        cp.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        kp.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
        return str(cp), str(kp)

    day = dt.timedelta(days=1)
    cases = {
        "expired": leaf("expired", -10 * day, -1 * day),
        "not yet valid": leaf("future", 2 * day, 30 * day),
        "no serverAuth usage": leaf("noeku", -day, 30 * day, eku=False),
        "no IP subjectAltName": leaf("noip", -day, 30 * day, ips=()),
        "IP SAN not covering 127.0.0.1": leaf("wrongip", -day, 30 * day, ips=("192.0.2.10",)),
        "private key of another certificate": leaf("mismatch", -day, 30 * day, other_key=True),
    }
    junk = folder / "junk.pem"
    junk.write_text("not a certificate\n")
    cases["not a certificate"] = (str(junk), cases["expired"][1])
    lines, all_refused = [], True
    for label, (cert, key) in cases.items():
        srv = Server(py, server_dir, out, "cert-" + label.split()[0], cert, key, wait=False)
        try:
            code = srv.proc.wait(20)
        except subprocess.TimeoutExpired:
            code = None
        text = srv.text().strip().splitlines()
        srv.stop()
        refused = code not in (None, 0) and not any("listening on TCP" in t for t in text)
        traceback = any("Traceback" in t for t in text)
        all_refused &= refused
        lines.append(f"{label}: exit={code}{' (uncaught exception)' if traceback else ''} -> "
                     f"{text[-1][-120:] if text else ''}")
    record("S-CERT-01", "The server refuses to start with an unusable certificate or key", all_refused,
           " | ".join(lines))
    soon = leaf("soon", -day, 10 * day)
    srv = Server(py, server_dir, out, "cert-soon", *soon)
    warning = [t for t in srv.text().splitlines() if "expir" in t.lower()]
    srv.stop()
    record("S-CERT-02", "A certificate that expires within 30 days starts with a warning", bool(warning),
           str(warning[:1]))


# ------------------------------------------------------------------------------------------------- rekey
def rekey_tests(server_dir: Path, certs: Path) -> None:
    sys.path.insert(0, str(server_dir))
    from netvoice.hub import HubConfig  # noqa: E402
    from netvoice.security import server_context  # noqa: E402
    from netvoice.server import NetVoiceServer, ServerConfig  # noqa: E402

    loop = asyncio.new_event_loop()
    server = NetVoiceServer(ServerConfig(host="127.0.0.1", tcp_port=0, udp_port=0,
                                         hub=HubConfig(rekey_after_packets=8, packet_limit=16, key_grace_ms=1500),
                                         tls=server_context(certs / "server.pem", certs / "server.key")))
    loop.run_until_complete(server.start())
    threading.Thread(target=loop.run_forever, daemon=True).start()
    stats = server.hub.stats
    ca = str(certs / "dev-ca.pem")
    try:
        r = Client("127.0.0.1", server.tcp_port, tls_context(ca))
        r.hello("VerRekey")
        r.open_udp()
        for _ in range(8):
            assert r.register()
        vk = r.expect("voice_keys", timeout=3)
        old_up, old_down = r.up, r.down
        new_up, new_down = Key(vk["voice"]["up"]), Key(vk["voice"]["down"])
        ids = {old_up.key_id, old_down.key_id, new_up.key_id, new_down.key_id}

        def acks(mark):
            found = []
            for label, key in (("old", old_down), ("new", new_down)):
                found += [(label, p, ACK_INNER.unpack(i)[0]) for t, p, i in opened_after(r, mark, key)
                          if t == REGISTER_ACK]
            return found

        # Expected packet numbers are counted, not fixed: from 0f9df04 the first registration adds a CHALLENGE
        # (downlink) and a RESPONSE (uplink), so every later number is one higher than in protocol 2 before it.
        old_down_next = len(opened_after(r, 0, old_down))
        stale_before = stats["voice_keys_ack_stale"]
        r.send({"type": "voice_keys_ack", "epoch": vk["voice"]["epoch"] + 5})
        mark = len(r.datagrams)
        r.sendto(new_up.seal(REGISTER, b""))  # the new uplink key is accepted at once
        time.sleep(0.4)
        step1 = acks(mark)
        stale = stats["voice_keys_ack_stale"] - stale_before
        r.send({"type": "voice_keys_ack", "epoch": vk["voice"]["epoch"]})
        time.sleep(0.3)
        mark = len(r.datagrams)
        r.sendto(new_up.seal(REGISTER, b""))
        time.sleep(0.4)
        step2 = acks(mark)
        mark = len(r.datagrams)
        old_up_pn = old_up.next_pn
        r.sendto(old_up.seal(REGISTER, b""))  # in flight under the replaced key, within the grace period
        time.sleep(0.4)
        step3 = acks(mark)
        time.sleep(1.6)
        unknown_before = stats["udp_unknown_key"]
        mark = len(r.datagrams)
        r.sendto(old_up.seal(REGISTER, b""))
        time.sleep(0.4)
        step4 = acks(mark)
        unknown = stats["udp_unknown_key"] - unknown_before
        ok = (vk["voice"]["epoch"] == 1 and len(ids) == 4 and new_up.key != old_up.key
              and new_down.key != old_down.key and stale == 1 and step1 == [("old", old_down_next, 0)]
              and step2 == [("new", 0, 1)] and step3 == [("new", 1, old_up_pn)] and step4 == [] and unknown == 1)
        record("S-KEY-01", "Rekey (limits lowered in-process to 8 and 16): fresh keys and ids; a wrong epoch is "
                           "ignored; the downlink switches only after voice_keys_ack; the replaced uplink key works "
                           "only during the grace period", ok,
               f"voice_keys epoch={vk['voice']['epoch']} after 8 packets; 4 distinct key ids={len(ids) == 4}; "
               f"ack with a wrong epoch -> voice_keys_ack_stale +{stale}; (key, ack pn, echoed pn) before the "
               f"ack {step1}, after it {step2}; old uplink key within 1.5 s grace {step3}, after it {step4} "
               f"(udp_unknown_key +{unknown}); expected old downlink pn {old_down_next}, old uplink pn {old_up_pn}")
        r.close()

        q = Client("127.0.0.1", server.tcp_port, tls_context(ca))
        q.hello("VerNoAck")
        q.open_udp()
        assert q.register()
        join(q, 1)
        s = Client("127.0.0.1", server.tcp_port, tls_context(ca))
        s.hello("VerSpeaker")
        s.open_udp()
        assert s.register()
        join(s, 1)
        s.send({"type": "talk_request", "session_id": 1})
        burst = s.expect("talk_granted", timeout=3)["burst_id"]
        q_down = q.down
        exhausted_before = stats["udp_send_key_exhausted"]
        seq, rekeys = 0, 0
        for pcm in tone_frames(440, 40):
            if q.closed.is_set():
                break
            rekeys += follow_rekey(s)
            s.sendto(s.audio(1, burst, seq, pcm))
            seq += 1
            time.sleep(0.03)
        q.closed.wait(2)
        bye = q.expect("bye", timeout=1)
        under_old = len(opened_after(q, 0, q_down))
        offered = q.expect("voice_keys", timeout=0)
        record("S-KEY-02", "A client that never confirms new keys is disconnected when its downlink key reaches "
                           "the limit (16 here); no key carries more than the limit",
               bye is not None and bye.get("reason") == "protocol_error" and under_old == 16
               and stats["udp_send_key_exhausted"] - exhausted_before == 1 and offered is not None,
               f"voice_keys was offered={offered is not None} and never acknowledged; datagrams received under the "
               f"original downlink key={under_old}; then bye={bye}; udp_send_key_exhausted "
               f"+{stats['udp_send_key_exhausted'] - exhausted_before}; the speaker followed {rekeys} rekey(s) and "
               f"sent {seq} frames")
        s.close()
    finally:
        loop.call_soon_threadsafe(loop.stop)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-dir", type=Path, required=True)
    parser.add_argument("--certs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--only", default="tls,plaintext,udp,cert,rekey")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    ca = str(args.certs / "dev-ca.pem")
    cert, key = str(args.certs / "server.pem"), str(args.certs / "server.key")
    only = set(args.only.split(","))
    started = dt.datetime.now().isoformat(timespec="seconds")
    srv = Server(args.python, args.server_dir, args.out, "main", cert, key)
    try:
        if "tls" in only:
            tls_tests(srv, ca)
        if "plaintext" in only:
            plaintext_tests(args.python, args.server_dir, args.out, srv, ca, cert, key)
        if "udp" in only:
            udp_tests(srv, ca)
            if VALIDATING:
                validation_tests(srv, ca)
    finally:
        srv.stop()
    if "cert" in only:
        certificate_tests(args.python, args.server_dir, args.out)
    if "rekey" in only:
        rekey_tests(args.server_dir, args.certs)
    counts = {s: sum(1 for r in RESULTS if r["status"] == s) for s in ("PASS", "FAIL", "OBSERVATION")}
    summary = {"started": started, "server_dir": str(args.server_dir), "counts": counts, "results": RESULTS}
    (args.out / "server-security-results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with open(args.out / "server-security-results.txt", "w", encoding="utf-8") as f:
        f.write(f"started {started}; server {args.server_dir}; {counts}\n\n")
        for r in RESULTS:
            f.write(f"[{r['status']}] {r['id']} {r['title']}\n    {r['evidence']}\n")
    print(counts)


if __name__ == "__main__":
    main()
