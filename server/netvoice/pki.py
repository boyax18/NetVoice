"""NetVoice Communication CA and server certificates (SECURITY_ARCHITECTURE.md section 8).

Standard X.509 through pyca/cryptography: ECDSA P-256 keys and SHA-256 signatures. The CA is limited to
signing end-entity certificates (``CA:true, pathlen:0``, key usage keyCertSign/cRLSign). Server certificates
carry the server's IPv4 addresses as iPAddress subjectAltNames and the serverAuth extended key usage, which
is what the app checks. Nothing here touches the APK or metadata signing keys.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import ipaddress
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_DAYS = 3650
SERVER_DAYS = 365
MAX_SERVER_DAYS = 825
CA_NAME = "NetVoice Communication CA"
BACKDATE = dt.timedelta(minutes=5)  # tolerate small clock differences between laptop and phones


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def new_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "NetVoice"),
                      x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def parse_ips(values: list[str]) -> list[ipaddress.IPv4Address]:
    ips: list[ipaddress.IPv4Address] = []
    for value in values:
        ip = ipaddress.ip_address(value.strip())
        if not isinstance(ip, ipaddress.IPv4Address) or ip.is_unspecified or ip.is_multicast:
            raise ValueError(f"{value} is not a usable IPv4 server address")
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise ValueError("at least one server IPv4 address is required")
    return ips


def build_ca(key: ec.EllipticCurvePrivateKey, common_name: str = CA_NAME, days: int = CA_DAYS,
             not_before: dt.datetime | None = None) -> x509.Certificate:
    start = (not_before or utc_now()) - BACKDATE
    public = key.public_key()
    return (
        x509.CertificateBuilder()
        .subject_name(_name(common_name))
        .issuer_name(_name(common_name))
        .public_key(public)
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + dt.timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                     crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public), critical=False)
        .sign(key, hashes.SHA256())
    )


def build_server_certificate(ca_key: ec.EllipticCurvePrivateKey, ca_cert: x509.Certificate,
                             public_key: ec.EllipticCurvePublicKey, ips: list[ipaddress.IPv4Address],
                             days: int = SERVER_DAYS, not_before: dt.datetime | None = None,
                             server_auth: bool = True) -> x509.Certificate:
    if not 1 <= days <= MAX_SERVER_DAYS and not_before is None:
        raise ValueError(f"server certificates are valid for 1-{MAX_SERVER_DAYS} days")
    start = (not_before or utc_now()) - BACKDATE
    if not_before is None and ca_cert.not_valid_after_utc <= start + BACKDATE:
        raise ValueError("the Communication CA has expired; create and distribute a new CA (DEPLOYMENT.md)")
    # A certificate cannot outlive its issuer: phones would reject it once the CA expires anyway.
    end = min(start + dt.timedelta(days=days), ca_cert.not_valid_after_utc)
    usage = [ExtendedKeyUsageOID.SERVER_AUTH] if server_auth else [ExtendedKeyUsageOID.CLIENT_AUTH]
    ca_ski = ca_cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    return (
        x509.CertificateBuilder()
        .subject_name(_name(f"NetVoice server {ips[0]}"))
        .issuer_name(ca_cert.subject)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(end)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                     crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage(usage), critical=False)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip) for ip in ips]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_ski), critical=False)
        .sign(ca_key, hashes.SHA256())
    )


def build_request(key: ec.EllipticCurvePrivateKey, ips: list[ipaddress.IPv4Address]) -> x509.CertificateSigningRequest:
    return (
        x509.CertificateSigningRequestBuilder()
        .subject_name(_name(f"NetVoice server {ips[0]}"))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip) for ip in ips]), critical=False)
        .sign(key, hashes.SHA256())
    )


def request_key(csr: x509.CertificateSigningRequest) -> ec.EllipticCurvePublicKey:
    if not csr.is_signature_valid:
        raise ValueError("the certificate request signature is invalid")
    public = csr.public_key()
    if not isinstance(public, ec.EllipticCurvePublicKey) or public.curve.name != "secp256r1":
        raise ValueError("the certificate request must use an ECDSA P-256 key")
    return public


def cert_pem(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def key_pem(key: ec.EllipticCurvePrivateKey) -> bytes:
    """Unencrypted PKCS#8 for the server process (protected by file permissions instead of a password)."""
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def write_private(path: Path, data: bytes) -> None:
    """Create a new file readable only by the current user. Refuses to overwrite."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def save_ca(path: Path, key: ec.EllipticCurvePrivateKey, cert: x509.Certificate, password: bytes) -> None:
    data = pkcs12.serialize_key_and_certificates(b"netvoice-comm-ca", key, cert, None,
                                                 serialization.BestAvailableEncryption(password))
    write_private(path, data)


def load_ca(path: Path, password: bytes) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate]:
    key, cert, _ = pkcs12.load_key_and_certificates(path.read_bytes(), password)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or cert is None:
        raise ValueError(f"{path} does not hold an ECDSA CA key and certificate")
    constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    if not constraints.ca:
        raise ValueError(f"{path} does not hold a CA certificate")
    return key, cert


def fingerprint(cert: x509.Certificate) -> str:
    return cert.fingerprint(hashes.SHA256()).hex()


def public_key_sha256(cert: x509.Certificate) -> str:
    """Lowercase hex SHA-256 of the DER SubjectPublicKeyInfo: the value that withdraws this key in
    release/trust/netvoice-comm-denied-keys.txt. It names the key, so it covers every certificate issued for it."""
    spki = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(spki).hexdigest()
