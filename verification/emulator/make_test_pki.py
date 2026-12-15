"""Disposable test PKI for the emulator identity tests (verifier-owned; never use it outside tests).

Usage: python verification/emulator/make_test_pki.py <dir>

Writes into <dir> (outside the repository):
  ca.pem / ca.key          "Verifier test CA": the app under test is built to trust this CA (-Pnetvoice.devCommCa)
  other-ca.pem             a second CA the app does not trust
  k1-a.pem, k1-b.pem, k1.key   two different server certificates for ONE key (withdrawn-key test)
  k2.pem / k2.key          a server certificate for a second key
  expired / future / wrongip / noeku / noekuext / untrusted (.pem + .key): certificates the app must refuse
                           (noeku: clientAuth-only EKU; noekuext: no EKU extension. Add noekuext to an existing
                           PKI with: make_test_pki.py <dir> --add-noekuext)
  spki-sha256.json         SHA-256 of the DER SubjectPublicKeyInfo of k1, k2 and the CA (the denylist format)
All server certificates name the IPv4 addresses 10.0.2.2 (the emulator's host) and 127.0.0.1, except wrongip.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import ipaddress
import json
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

NOW = dt.datetime.now(dt.timezone.utc)
DAY = dt.timedelta(days=1)


def write_key(path: Path, key) -> None:
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))


def spki_sha256(key) -> str:
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()


def make_ca(name: str):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(NOW - DAY).not_valid_after(NOW + 60 * DAY)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    return cert, key


def leaf(ca_cert, ca_key, key, name: str, before=-DAY, after=30 * DAY, ips=("10.0.2.2", "127.0.0.1"),
         server_auth: bool | None = True):
    """server_auth: True = serverAuth EKU; False = clientAuth-only EKU; None = no EKU extension at all."""
    builder = (x509.CertificateBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
               .issuer_name(ca_cert.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(NOW + before).not_valid_after(NOW + after)
               .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True))
    if server_auth is not None:
        builder = builder.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH if server_auth
                                                               else ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
    builder = (builder
               .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(i)) for i in ips]),
                              critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                              critical=False))
    return builder.sign(ca_key, hashes.SHA256())


def add_noekuext(out: Path) -> None:
    """Add noekuext.pem/.key (no EKU extension) to an existing PKI, signed by its ca.key, so APKs built
    against that ca.pem still trust it."""
    ca = x509.load_pem_x509_certificate((out / "ca.pem").read_bytes())
    ca_key = serialization.load_pem_private_key((out / "ca.key").read_bytes(), password=None)
    key = ec.generate_private_key(ec.SECP256R1())
    write_key(out / "noekuext.key", key)
    (out / "noekuext.pem").write_bytes(leaf(ca, ca_key, key, "netvoice noekuext", server_auth=None)
                                       .public_bytes(serialization.Encoding.PEM))
    print("added", out / "noekuext.pem")


def main() -> None:
    out = Path(sys.argv[1])
    if "--add-noekuext" in sys.argv[2:]:
        add_noekuext(out)
        return
    out.mkdir(parents=True, exist_ok=True)
    pem = serialization.Encoding.PEM
    ca, ca_key = make_ca("Verifier test CA")
    other, other_key = make_ca("Verifier untrusted CA")
    (out / "ca.pem").write_bytes(ca.public_bytes(pem))
    write_key(out / "ca.key", ca_key)
    (out / "other-ca.pem").write_bytes(other.public_bytes(pem))
    k1, k2 = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    write_key(out / "k1.key", k1)
    write_key(out / "k2.key", k2)
    (out / "k1-a.pem").write_bytes(leaf(ca, ca_key, k1, "netvoice k1 a").public_bytes(pem))
    (out / "k1-b.pem").write_bytes(leaf(ca, ca_key, k1, "netvoice k1 b", before=-2 * DAY, after=20 * DAY)
                                   .public_bytes(pem))
    (out / "k2.pem").write_bytes(leaf(ca, ca_key, k2, "netvoice k2").public_bytes(pem))
    bad = {
        "expired": dict(before=-10 * DAY, after=-DAY),
        "future": dict(before=2 * DAY, after=30 * DAY),
        "wrongip": dict(ips=("10.0.2.99", "127.0.0.2")),
        "noeku": dict(server_auth=False),     # clientAuth-only EKU
        "noekuext": dict(server_auth=None),   # no EKU extension
    }
    for name, options in bad.items():
        key = ec.generate_private_key(ec.SECP256R1())
        write_key(out / f"{name}.key", key)
        (out / f"{name}.pem").write_bytes(leaf(ca, ca_key, key, f"netvoice {name}", **options).public_bytes(pem))
    key = ec.generate_private_key(ec.SECP256R1())
    write_key(out / "untrusted.key", key)
    (out / "untrusted.pem").write_bytes(leaf(other, other_key, key, "netvoice untrusted").public_bytes(pem))
    hashes_out = {"k1": spki_sha256(k1), "k2": spki_sha256(k2), "ca": spki_sha256(ca_key)}
    (out / "spki-sha256.json").write_text(json.dumps(hashes_out, indent=2), encoding="utf-8")
    print(json.dumps(hashes_out, indent=2))


if __name__ == "__main__":
    main()
