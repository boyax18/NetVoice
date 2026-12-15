"""TLS configuration and certificate checks for the NetVoice server (SECURITY_ARCHITECTURE.md sections 6.1, 8).

The server presents a certificate issued by the NetVoice Communication CA. Phones trust only that CA and
require the server's IPv4 address in the certificate's subjectAltName. This module builds the server's TLS
context and refuses to start with an unusable certificate or a private key readable by other users.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import ipaddress
import os
import ssl
import sys
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID

# TLS 1.2 is accepted only with ephemeral ECDH key exchange and AEAD ciphers (Android 8-9 have no TLS 1.3).
# TLS 1.3 cipher suites are all AEAD and are not affected by this string.
TLS12_CIPHERS = "ECDHE+AESGCM:ECDHE+CHACHA20"
EXPIRY_WARNING = dt.timedelta(days=30)


class CertificateProblem(ValueError):
    """The configured certificate or key cannot be used safely."""


@dataclass(frozen=True)
class CertificateInfo:
    subject: str
    issuer: str
    not_before: dt.datetime
    not_after: dt.datetime
    ip_addresses: tuple[str, ...]
    sha256: str

    def expires_within(self, delta: dt.timedelta, now: dt.datetime) -> bool:
        return self.not_after - now <= delta


def inspect_certificate(cert_file: str | Path, now: dt.datetime | None = None) -> CertificateInfo:
    """Read the leaf certificate and check validity, serverAuth usage and IP subjectAltNames."""
    now = now or dt.datetime.now(dt.timezone.utc)
    data = Path(cert_file).read_bytes()
    try:
        cert = x509.load_pem_x509_certificate(data)
    except ValueError as exc:
        raise CertificateProblem(f"{cert_file} is not a PEM certificate") from exc
    if now < cert.not_valid_before_utc:
        raise CertificateProblem(f"certificate is not valid before {cert.not_valid_before_utc:%Y-%m-%d %H:%M} UTC")
    if now >= cert.not_valid_after_utc:
        raise CertificateProblem(f"certificate expired on {cert.not_valid_after_utc:%Y-%m-%d %H:%M} UTC")
    try:
        usage = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        usage = None
    if usage is None or ExtendedKeyUsageOID.SERVER_AUTH not in usage:
        raise CertificateProblem("certificate lacks the serverAuth extended key usage")
    try:
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        addresses = tuple(str(ip) for ip in names.get_values_for_type(x509.IPAddress))
    except x509.ExtensionNotFound:
        addresses = ()
    if not addresses:
        raise CertificateProblem("certificate names no IP address in subjectAltName")
    der = cert.public_bytes(serialization.Encoding.DER)
    return CertificateInfo(cert.subject.rfc4514_string(), cert.issuer.rfc4514_string(), cert.not_valid_before_utc,
                           cert.not_valid_after_utc, addresses, hashlib.sha256(der).hexdigest())


def check_key_permissions(key_file: str | Path) -> None:
    """On POSIX systems refuse a private key that group or other users can read or write."""
    if sys.platform.startswith("win"):
        return  # NTFS ACLs: restrict the file to the service account (see DEPLOYMENT.md)
    mode = os.stat(key_file).st_mode
    if mode & 0o077:
        raise CertificateProblem(f"{key_file} is accessible to other users (mode {mode & 0o777:o}); run chmod 600")


def server_context(cert_file: str | Path, key_file: str | Path) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.set_ciphers(TLS12_CIPHERS)
    context.options |= (ssl.OP_NO_COMPRESSION | ssl.OP_NO_RENEGOTIATION | ssl.OP_NO_TICKET
                        | ssl.OP_CIPHER_SERVER_PREFERENCE)
    # No session tickets: TLS 1.3 connections always run a full ECDHE handshake. TLS 1.2 clients can still
    # resume from OpenSSL's in-memory session-ID cache, which Python cannot switch off (SECURITY_ARCHITECTURE.md).
    context.num_tickets = 0
    try:
        context.load_cert_chain(str(cert_file), str(key_file))
    except ssl.SSLError as exc:
        raise CertificateProblem(f"cannot load the certificate and key: {exc.reason or exc}") from exc
    return context


def certificate_covers(info: CertificateInfo, host: str) -> bool:
    """True if the certificate names ``host`` (or, for a wildcard bind, at least one address)."""
    if host in ("", "0.0.0.0"):
        return bool(info.ip_addresses)
    try:
        wanted = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(ipaddress.ip_address(ip) == wanted for ip in info.ip_addresses)
