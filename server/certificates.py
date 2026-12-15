"""NetVoice communication certificates (owner tool, NetVoice 1.5.0).

Run in the server's virtual environment from the repository root. Passwords are typed only into an
interactive PowerShell or Command Prompt window; they are never read from arguments, files or environment
variables, and never printed. The Communication CA is separate from the APK and metadata signing keys.

  create-ca       Create the Communication CA once (password-protected PKCS#12) and export its public
                  certificate for the app (release/trust/netvoice-comm-ca.pem).
  server-request  On the server host: create the server private key and a certificate request (CSR).
  issue           On the owner's laptop: sign a CSR with the CA for the given server IPv4 address(es).
  issue-local     Create a server key and certificate together (rehearsal servers; copy the key securely).
  dev             Disposable development CA and server certificate for local tests (no password, never for
                  production; the app trusts it only in debug builds configured with netvoice.devCommCa).
  inspect         Print a certificate's addresses, validity, fingerprint and public-key SHA-256 (the value
                  that withdraws the key in release/trust/netvoice-comm-denied-keys.txt).

Examples:
  .venv\\Scripts\\python server\\certificates.py create-ca
  python3 server/certificates.py server-request --ip 192.168.3.32 --key netvoice-server.key --csr netvoice-server.csr
  .venv\\Scripts\\python server\\certificates.py issue --csr netvoice-server.csr --ip 192.168.3.32 --out netvoice-server.pem
  .venv\\Scripts\\python server\\certificates.py dev --dir .netvoice-dev --ip 127.0.0.1 --ip 10.0.2.2
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cryptography import x509  # noqa: E402

from netvoice import pki  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DEFAULT_CA_STORE = Path.home() / ".netvoice-signing" / "netvoice-comm-ca.p12"
DEFAULT_CA_CERT = REPO / "release" / "trust" / "netvoice-comm-ca.pem"
SIGNING_KEYS = ("netvoice-release.jks", "netvoice-metadata.p12")


class ToolError(Exception):
    pass


def interactive_console() -> bool:
    """True only for a real terminal (same rule as release/tools/prepare_release.py)."""
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    if os.name != "nt":
        return True
    try:
        import ctypes
        import msvcrt
        mode = ctypes.c_uint32()
        handle = msvcrt.get_osfhandle(sys.stdin.fileno())
        return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(handle), ctypes.byref(mode)))
    except (OSError, AttributeError, ValueError):
        return False


def ask_password(prompt: str, confirm: bool = False) -> bytes:
    if not interactive_console():
        raise ToolError("passwords must be typed in an interactive PowerShell or Command Prompt window "
                        "(not Git Bash/mintty, a pipe or redirected input)")
    value = getpass.getpass(f"  {prompt}: ")
    if len(value) < 12:
        raise ToolError("use a CA password of at least 12 characters")
    if confirm and getpass.getpass("  Repeat the password: ") != value:
        raise ToolError("the passwords do not match")
    return value.encode("utf-8")


def refuse_signing_key_path(path: Path) -> None:
    if path.name in SIGNING_KEYS:
        raise ToolError(f"{path.name} is an app signing key; the Communication CA must use its own file")


def create_ca(args: argparse.Namespace) -> None:
    store, cert_out = args.store, args.cert
    refuse_signing_key_path(store)
    if store.exists():
        raise ToolError(f"{store} already exists; the CA is created only once (see DEPLOYMENT.md for recovery)")
    if cert_out.exists():
        raise ToolError(f"{cert_out} already exists; remove it deliberately before creating a new CA")
    print(f"Creating the NetVoice Communication CA in {store}")
    password = ask_password("New CA password", confirm=True)
    key = pki.new_key()
    cert = pki.build_ca(key)
    pki.save_ca(store, key, cert, password)
    cert_out.parent.mkdir(parents=True, exist_ok=True)
    cert_out.write_bytes(pki.cert_pem(cert))
    print(f"CA certificate (public): {cert_out}")
    print(f"SHA-256 fingerprint: {pki.fingerprint(cert)}")
    print(f"Valid until {cert.not_valid_after_utc:%Y-%m-%d} UTC. Back up {store} offline with the signing keys.")


def server_request(args: argparse.Namespace) -> None:
    ips = pki.parse_ips(args.ip)
    key = pki.new_key()
    pki.write_private(args.key, pki.key_pem(key))
    args.csr.write_bytes(pki.build_request(key, ips).public_bytes(pki.serialization.Encoding.PEM))
    print(f"private key (keep on this host, mode 600): {args.key}")
    print(f"certificate request for {', '.join(map(str, ips))}: {args.csr}")


def issue(args: argparse.Namespace) -> None:
    ips = pki.parse_ips(args.ip)
    csr = x509.load_pem_x509_csr(args.csr.read_bytes())
    public = pki.request_key(csr)
    requested = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    requested_ips = sorted(str(ip) for ip in requested.get_values_for_type(x509.IPAddress))
    if requested_ips != sorted(map(str, ips)):
        raise ToolError(f"the request names {requested_ips}, not the --ip addresses {sorted(map(str, ips))}")
    if args.out.exists():
        raise ToolError(f"{args.out} already exists")
    ca_key, ca_cert = pki.load_ca(args.store, ask_password("CA password"))
    cert = pki.build_server_certificate(ca_key, ca_cert, public, ips, days=args.days)
    args.out.write_bytes(pki.cert_pem(cert))
    print(f"server certificate for {', '.join(map(str, ips))}: {args.out}")
    print(f"valid until {cert.not_valid_after_utc:%Y-%m-%d} UTC; SHA-256 {pki.fingerprint(cert)}")


def issue_local(args: argparse.Namespace) -> None:
    ips = pki.parse_ips(args.ip)
    if args.out.exists() or args.key.exists():
        raise ToolError("the output certificate or key already exists")
    ca_key, ca_cert = pki.load_ca(args.store, ask_password("CA password"))
    key = pki.new_key()
    cert = pki.build_server_certificate(ca_key, ca_cert, key.public_key(), ips, days=args.days)
    pki.write_private(args.key, pki.key_pem(key))
    args.out.write_bytes(pki.cert_pem(cert))
    print(f"server certificate for {', '.join(map(str, ips))}: {args.out}; private key: {args.key}")


def dev(args: argparse.Namespace) -> None:
    ips = pki.parse_ips(args.ip)
    directory: Path = args.dir
    names = ("dev-ca.pem", "server.pem", "server.key")
    if any((directory / name).exists() for name in names):
        raise ToolError(f"{directory} already holds development certificates; delete them first")
    directory.mkdir(parents=True, exist_ok=True)
    ca_key = pki.new_key()
    ca_cert = pki.build_ca(ca_key, common_name="NetVoice DEVELOPMENT CA (not for production)", days=args.days)
    key = pki.new_key()
    cert = pki.build_server_certificate(ca_key, ca_cert, key.public_key(), ips, days=min(args.days, 825))
    (directory / "dev-ca.pem").write_bytes(pki.cert_pem(ca_cert))
    (directory / "server.pem").write_bytes(pki.cert_pem(cert))
    pki.write_private(directory / "server.key", pki.key_pem(key))
    print(f"development CA {directory / 'dev-ca.pem'} (SHA-256 {pki.fingerprint(ca_cert)})")
    print(f"server certificate for {', '.join(map(str, ips))}: {directory / 'server.pem'}")
    print("The development CA key was not saved: issue a new set when these expire.")


def inspect(args: argparse.Namespace) -> None:
    cert = x509.load_pem_x509_certificate(args.cert.read_bytes())
    try:
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        ips = [str(ip) for ip in names.get_values_for_type(x509.IPAddress)]
    except x509.ExtensionNotFound:
        ips = []
    print(f"subject: {cert.subject.rfc4514_string()}")
    print(f"issuer:  {cert.issuer.rfc4514_string()}")
    print(f"valid:   {cert.not_valid_before_utc:%Y-%m-%d %H:%M} to {cert.not_valid_after_utc:%Y-%m-%d %H:%M} UTC")
    print(f"IPs:     {', '.join(ips) or '(none)'}")
    print(f"SHA-256: {pki.fingerprint(cert)}")
    print(f"key:     {pki.public_key_sha256(cert)} (public-key SHA-256, for netvoice-comm-denied-keys.txt)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-ca")
    p.add_argument("--store", type=Path, default=DEFAULT_CA_STORE)
    p.add_argument("--cert", type=Path, default=DEFAULT_CA_CERT)
    p.set_defaults(func=create_ca)
    p = sub.add_parser("server-request")
    p.add_argument("--ip", action="append", required=True)
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("--csr", type=Path, required=True)
    p.set_defaults(func=server_request)
    for name, func in (("issue", issue), ("issue-local", issue_local)):
        p = sub.add_parser(name)
        p.add_argument("--ip", action="append", required=True)
        p.add_argument("--store", type=Path, default=DEFAULT_CA_STORE)
        p.add_argument("--days", type=int, default=pki.SERVER_DAYS)
        p.add_argument("--out", type=Path, required=True)
        if name == "issue":
            p.add_argument("--csr", type=Path, required=True)
        else:
            p.add_argument("--key", type=Path, required=True)
        p.set_defaults(func=func)
    p = sub.add_parser("dev")
    p.add_argument("--dir", type=Path, required=True)
    p.add_argument("--ip", action="append", required=True)
    p.add_argument("--days", type=int, default=90)
    p.set_defaults(func=dev)
    p = sub.add_parser("inspect")
    p.add_argument("cert", type=Path)
    p.set_defaults(func=inspect)
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (ToolError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
