"""Protocol-2 "second phone" for emulator checks (verifier-owned). Built on verification/lib/nv2client.py.

Usage: python observer2.py <ca.pem> <log_file> <cmd_file> [name]
Connects to 127.0.0.1:6000 (the emulator reaches it as 10.0.2.2), logs every change of the People list and every
audio burst it receives, and runs commands appended to <cmd_file>, one per line:
  join <group name> | leave | talk <seconds> | call <username> | accept | quit
"""

from __future__ import annotations

import collections
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from nv2client import AUDIO_INNER, Client, tls_context, tone_frames  # noqa: E402

ca, log_path, cmd_path = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
NAME = sys.argv[4] if len(sys.argv) > 4 else "Observer"
start = time.monotonic()


def log(text: str) -> None:
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} +{time.monotonic() - start:7.1f}s {text}\n")


client = Client("127.0.0.1", 6000, tls_context(ca))
welcome = client.hello(NAME)
client.open_udp()
log(f"observer {NAME} connected id={client.client_id} {client.version} {client.cipher[0]} "
    f"udp_registered={client.register()}")


def keepalive() -> None:  # REGISTER every 5 s, as the app does
    while not client.closed.wait(5.0):
        try:
            client.register(timeout=1.0)
        except OSError:
            return


threading.Thread(target=keepalive, daemon=True).start()
people: tuple = ()
groups: dict = {}
ids: dict = {}
session_id = None
invite_id = None
seen_audio = 0
bursts: collections.Counter = collections.Counter()
cmd_path.touch()
# Only commands appended after start-up run: a restarted observer must not replay an earlier session's commands.
done = len(cmd_path.read_text(encoding="utf-8").splitlines())

while not client.closed.is_set():
    with client._cond:
        inbox, client.inbox[:] = list(client.inbox), []
    for m in inbox:
        t = m["type"]
        if t == "roster":
            groups = {g["name"]: g["id"] for g in m["groups"]}
            ids = {u["name"]: u["id"] for u in m["users"]}
            now = tuple(sorted((u["name"], u["session_id"]) for u in m["users"] if u["name"] != NAME))
            if now != people:
                people = now
                log(f"PEOPLE {list(people)}")
        elif t == "session":
            session_id = m["session"]["id"] if m["session"] else None
            log(f"session {m['reason']} -> {session_id}")
        elif t == "invite":
            invite_id = m["invite_id"]
            log(f"msg {json.dumps(m)[:200]}")
        elif t != "pong":
            log(f"msg {json.dumps(m)[:200]}")
    frames = client.audio_frames()
    for _, _, inner in frames[seen_audio:]:
        speaker, sess, burst, seq = AUDIO_INNER.unpack(inner[:AUDIO_INNER.size])
        bursts[(speaker, sess, burst)] += 1
    if len(frames) > seen_audio:
        seen_audio = len(frames)
        log(f"AUDIO received so far per (speaker, session, burst): {dict(bursts)}")
    lines = cmd_path.read_text(encoding="utf-8").splitlines()
    for cmd in lines[done:]:
        done += 1
        verb, _, arg = cmd.partition(" ")
        log(f"CMD {cmd}")
        if verb == "join":
            client.send({"type": "join", "session_id": groups[arg]})
        elif verb == "leave":
            client.send({"type": "leave"})
        elif verb == "accept" and invite_id is not None:
            client.send({"type": "call_accept", "invite_id": invite_id})
        elif verb == "call":
            if arg in ids:
                client.send({"type": "call", "user_id": ids[arg]})
            else:
                log(f"call: {arg} is not in the People list")
        elif verb == "quit":
            client.close()
        elif verb == "talk":
            client.send({"type": "talk_request", "session_id": session_id})
            grant = client.expect("talk_granted", timeout=3) or client.expect("talk_denied", timeout=0.1)
            log(f"talk reply {grant}")
            if grant and grant["type"] == "talk_granted":
                t0 = time.perf_counter()
                for seq, pcm in enumerate(tone_frames(440, int(float(arg) * 50))):
                    while time.perf_counter() < t0 + seq * 0.02:
                        time.sleep(0.001)
                    client.sendto(client.audio(session_id, grant["burst_id"], seq, pcm))
                client.send({"type": "talk_release", "session_id": session_id, "burst_id": grant["burst_id"]})
                log(f"talk sent {seq + 1} frames")
    time.sleep(0.1)
log("observer connection closed")
