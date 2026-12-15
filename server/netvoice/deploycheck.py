"""Pre-deployment checks of a NetVoice server runtime and its production TLS material (DEPLOYMENT.md §8).

Run inside the runtime that will serve NetVoice (the new container image, or the server's virtual environment):

    python3 -m netvoice.deploycheck --tls-cert server.pem --tls-key server.key --ca netvoice-comm-ca.pem \\
        --public-ip 192.168.3.32

It checks, without starting the server or opening any port:

- Python 3.11 or newer, and an OpenSSL release line that still receives security fixes;
- the pinned ``cryptography`` version from ``server/requirements.txt`` and a working AES-256-GCM;
- the certificate: valid now, serverAuth, an IP subjectAltName for every ``--public-ip``, issued by the given
  NetVoice Communication CA (not a development CA unless ``--allow-test-ca``), and a key that matches it and that
  other users cannot read.

Exit status 0 when every check passes, 1 otherwise. Nothing secret is printed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import ipaddress
import os
import re
import ssl
import sys
from dataclasses import dataclass, field
from pathlib import Path

MIN_PYTHON = (3, 11)
REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"

# OpenSSL release lines and the end of their upstream security support, as published by the OpenSSL project
# (https://openssl-library.org/policies/releasestrat/), checked on 2026-12-16. Review this table when it changes.
# Lines missing from it are refused unless the operator states that the operating system vendor still fixes them.
OPENSSL_SUPPORT: dict[tuple[int, int], dt.date | None] = {
    (3, 0): dt.date(2026, 9, 7),
    (3, 1): dt.date(2025, 3, 14),
    (3, 2): dt.date(2025, 11, 23),
    (3, 3): dt.date(2026, 4, 9),
    (3, 4): dt.date(2026, 10, 22),
    (3, 5): dt.date(2030, 4, 8),  # LTS
    (3, 6): dt.date(2026, 11, 1),
}
NEWER_LINES_FROM = (4, 0)  # 4.x lines are accepted; confirm their support dates before relying on one


@dataclass
class Report:
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def ok(self, text: str) -> None:
        print(f"OK    {text}", flush=True)

    def fail(self, text: str) -> None:
        self.failures.append(text)
        print(f"FAIL  {text}", flush=True)

    def warn(self, text: str) -> None:
        self.warnings.append(text)
        print(f"WARN  {text}", flush=True)


def openssl_problem(version: tuple[int, int], today: dt.date) -> str | None:
    """Why this OpenSSL line must not serve NetVoice in production, or None when it is supported."""
    if version >= NEWER_LINES_FROM:
        return None
    end = OPENSSL_SUPPORT.get(version)
    if end is None:
        return f"OpenSSL {version[0]}.{version[1]} is not a known supported release line"
    if today > end:
        return f"OpenSSL {version[0]}.{version[1]} reached the end of upstream security support on {end:%Y-%m-%d}"
    return None


def pinned_version(package: str, requirements: Path = REQUIREMENTS) -> str | None:
    match = re.search(rf"^{re.escape(package)}==([^\s\\]+)", requirements.read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1) if match else None


def check_runtime(report: Report, accept_distribution_openssl: str | None, today: dt.date) -> None:
    if sys.version_info[:2] >= MIN_PYTHON:
        report.ok(f"Python {sys.version.split()[0]}")
    else:
        report.fail(f"Python {sys.version.split()[0]} is older than {MIN_PYTHON[0]}.{MIN_PYTHON[1]}")
    line = tuple(ssl.OPENSSL_VERSION_INFO[:2])
    problem = openssl_problem(line, today)  # type: ignore[arg-type]
    if problem is None:
        report.ok(f"{ssl.OPENSSL_VERSION} (TLS for TCP 6000)")
    elif accept_distribution_openssl:
        report.warn(f"{ssl.OPENSSL_VERSION}: {problem}; accepted because the operator stated: "
                    f"{accept_distribution_openssl!r}")
    else:
        report.fail(f"{ssl.OPENSSL_VERSION}: {problem}. Use a runtime with a supported OpenSSL (for example 3.5 LTS), "
                    "or, if the operating system vendor still ships security fixes for it, pass "
                    "--accept-distribution-openssl with that reason")
    try:
        import cryptography
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        report.fail(f"cryptography is not installed ({exc}); install server/requirements.txt with --require-hashes")
        return
    wanted = pinned_version("cryptography")
    if cryptography.__version__ == wanted:
        report.ok(f"cryptography {cryptography.__version__} (pinned)")
    else:
        report.fail(f"cryptography {cryptography.__version__} is installed but server/requirements.txt pins {wanted}")
    key, nonce = AESGCM.generate_key(bit_length=256), os.urandom(12)
    box = AESGCM(key)
    if box.decrypt(nonce, box.encrypt(nonce, b"netvoice", b"aad"), b"aad") == b"netvoice":
        report.ok("AES-256-GCM works (UDP 6001)")
    else:  # pragma: no cover - a broken backend
        report.fail("AES-256-GCM self-test failed")


def check_certificate(report: Report, cert_file: Path, key_file: Path, ca_file: Path, public_ips: list[str],
                      allow_test_ca: bool, now: dt.datetime) -> None:
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature

    from .security import (EXPIRY_WARNING, CertificateProblem, certificate_covers, check_key_permissions,
                           inspect_certificate, server_context)

    for label, path in (("certificate", cert_file), ("private key", key_file), ("CA certificate", ca_file)):
        if not path.is_file():
            report.fail(f"{label} not found: {path}")
            return
    try:
        info = inspect_certificate(cert_file, now)
    except CertificateProblem as exc:
        report.fail(f"server certificate: {exc}")
        return
    report.ok(f"server certificate valid until {info.not_after:%Y-%m-%d} UTC, names {', '.join(info.ip_addresses)}")
    if info.expires_within(EXPIRY_WARNING, now):
        report.warn(f"the server certificate expires on {info.not_after:%Y-%m-%d}; issue a new one first")
    for address in public_ips:
        if certificate_covers(info, address):
            report.ok(f"certificate names {address}")
        else:
            report.fail(f"certificate does not name {address}: phones that connect to {address} would refuse it")
    try:
        ca = x509.load_pem_x509_certificate(ca_file.read_bytes())
        leaf = x509.load_pem_x509_certificate(cert_file.read_bytes())
    except ValueError as exc:
        report.fail(f"cannot read the certificates: {exc}")
        return
    try:
        constraints = ca.extensions.get_extension_for_class(x509.BasicConstraints).value
        is_ca = constraints.ca
    except x509.ExtensionNotFound:
        is_ca = False
    subject = ca.subject.rfc4514_string()
    if not is_ca:
        report.fail(f"{ca_file} is not a CA certificate")
    elif "DEVELOPMENT" in subject.upper() and not allow_test_ca:
        report.fail(f"{subject} is a development CA; official apps do not trust it")
    elif not ca.not_valid_before_utc <= now < ca.not_valid_after_utc:
        report.fail(f"the CA certificate is not valid now (until {ca.not_valid_after_utc:%Y-%m-%d})")
    else:
        try:
            leaf.verify_directly_issued_by(ca)
        except (ValueError, TypeError, InvalidSignature):
            report.fail(f"the server certificate was not issued by {subject}")
        else:
            note = " (test CA allowed)" if allow_test_ca else ""
            report.ok(f"issued by {subject}{note}")
    try:
        check_key_permissions(key_file)
        server_context(cert_file, key_file)
    except CertificateProblem as exc:
        report.fail(f"private key: {exc}")
    except OSError as exc:
        report.fail(f"private key cannot be read: {exc.strerror or exc}")
    else:
        report.ok("private key matches the certificate and is readable only by its owner")


def parse_ipv4(value: str) -> str:
    try:
        return str(ipaddress.IPv4Address(value))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an IPv4 address: {value}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a NetVoice server runtime and its TLS material")
    parser.add_argument("--runtime-only", action="store_true", help="check Python, OpenSSL and cryptography only")
    parser.add_argument("--tls-cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    parser.add_argument("--ca", type=Path, help="the NetVoice Communication CA certificate compiled into the app")
    parser.add_argument("--public-ip", type=parse_ipv4, action="append", default=[],
                        help="an IPv4 address that phones type in (repeat for each)")
    parser.add_argument("--allow-test-ca", action="store_true", help="accept a development CA (rehearsals only)")
    parser.add_argument("--accept-distribution-openssl", metavar="REASON",
                        help="accept an OpenSSL line past its upstream support, giving the vendor's support as reason")
    args = parser.parse_args(argv)
    if not args.runtime_only and not (args.tls_cert and args.tls_key and args.ca and args.public_ip):
        parser.error("--tls-cert, --tls-key, --ca and at least one --public-ip are required")
    now = dt.datetime.now(dt.timezone.utc)
    report = Report()
    check_runtime(report, args.accept_distribution_openssl, now.date())
    if not args.runtime_only:
        check_certificate(report, args.tls_cert, args.tls_key, args.ca, args.public_ip, args.allow_test_ca, now)
    if report.failures:
        print(f"NOT READY: {len(report.failures)} problem(s)", flush=True)
        return 1
    print("READY" + (f" with {len(report.warnings)} warning(s)" if report.warnings else ""), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
