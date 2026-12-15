"""A TLS endpoint on 127.0.0.1:6000 that presents a chosen certificate (verifier-owned, identity tests only).

Usage: python rogue_tls.py <cert.pem> <key.pem> <log_file> [seconds]
The emulator reaches it as 10.0.2.2:6000. It logs every connection attempt, the handshake outcome and any bytes the
client sends after a completed handshake (a correct app must send nothing to a server whose identity fails, so the
username never leaves the phone). It never answers as NetVoice.
"""

from __future__ import annotations

import socket
import ssl
import sys
import time

cert, key, log_path = sys.argv[1], sys.argv[2], sys.argv[3]
seconds = float(sys.argv[4]) if len(sys.argv) > 4 else 60.0
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.minimum_version = ssl.TLSVersion.TLSv1_2
context.load_cert_chain(cert, key)
start = time.monotonic()


def log(text: str) -> None:
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} +{time.monotonic() - start:6.1f}s {text}\n")


listener = socket.create_server(("127.0.0.1", 6000))
listener.settimeout(1.0)
log(f"listening with {cert}")
attempts = 0
while time.monotonic() - start < seconds:
    try:
        raw, peer = listener.accept()
    except socket.timeout:
        continue
    attempts += 1
    raw.settimeout(5)
    try:
        tls = context.wrap_socket(raw, server_side=True)
        try:
            data = tls.recv(4096)
        except (OSError, ssl.SSLError) as exc:
            data = f"<{type(exc).__name__}: {exc}>".encode()
        log(f"attempt {attempts} from {peer}: handshake COMPLETED {tls.version()}; client then sent {data[:80]!r}")
        tls.close()
    except (ssl.SSLError, OSError) as exc:
        log(f"attempt {attempts} from {peer}: handshake failed: {getattr(exc, 'reason', None) or exc}")
        raw.close()
log(f"done: {attempts} attempt(s) in {seconds:.0f} s")
