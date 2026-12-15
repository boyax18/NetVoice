"""Certificate tooling tests (ENC-03). Evidence label: [auto].

Every CA, key and password here is disposable and lives in a temporary directory. The owner's real
Communication CA is created only by the owner, in an interactive console (DEPLOYMENT.md).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import support
from cryptography import x509
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID

from netvoice import pki
from netvoice.security import inspect_certificate
from server import certificates

PASSWORD = b"disposable test password"


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = certificates.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CertificateToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="netvoice-cert-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.store = self.dir / "comm-ca.p12"
        self.ca_pem = self.dir / "comm-ca.pem"

    def create_ca(self) -> None:
        with patch.object(certificates, "ask_password", return_value=PASSWORD):
            code, out, err = run("create-ca", "--store", str(self.store), "--cert", str(self.ca_pem))
        self.assertEqual(code, 0, err)
        self.assertIn("SHA-256 fingerprint", out)

    def test_ca_is_limited_to_issuing_server_certificates(self) -> None:
        self.create_ca()
        ca = x509.load_pem_x509_certificate(self.ca_pem.read_bytes())
        constraints = ca.extensions.get_extension_for_class(x509.BasicConstraints)
        self.assertTrue(constraints.critical)
        self.assertEqual((constraints.value.ca, constraints.value.path_length), (True, 0))
        usage = ca.extensions.get_extension_for_class(x509.KeyUsage).value
        self.assertTrue(usage.key_cert_sign and usage.crl_sign and not usage.digital_signature)
        self.assertEqual(ca.public_key().curve.name, "secp256r1")
        self.assertNotIn(b"PRIVATE KEY", self.ca_pem.read_bytes())  # only the public certificate is exported

    def test_ca_store_is_password_protected(self) -> None:
        self.create_ca()
        data = self.store.read_bytes()
        with self.assertRaises(ValueError):
            pkcs12.load_key_and_certificates(data, None)
        with self.assertRaises(ValueError):
            pkcs12.load_key_and_certificates(data, b"wrong password!!")
        key, cert, _ = pkcs12.load_key_and_certificates(data, PASSWORD)
        self.assertIsNotNone(key)
        if os.name != "nt":
            self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)

    def test_request_issue_and_inspect(self) -> None:
        self.create_ca()
        key, csr, cert = self.dir / "server.key", self.dir / "server.csr", self.dir / "server.pem"
        code, _, err = run("server-request", "--ip", "192.0.2.10", "--key", str(key), "--csr", str(csr))
        self.assertEqual(code, 0, err)
        with patch.object(certificates, "ask_password", return_value=PASSWORD):
            code, out, err = run("issue", "--csr", str(csr), "--ip", "192.0.2.10", "--store", str(self.store),
                                 "--out", str(cert))
        self.assertEqual(code, 0, err)
        leaf = x509.load_pem_x509_certificate(cert.read_bytes())
        ca = x509.load_pem_x509_certificate(self.ca_pem.read_bytes())
        leaf.verify_directly_issued_by(ca)
        self.assertFalse(leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        self.assertEqual(list(leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value),
                         [ExtendedKeyUsageOID.SERVER_AUTH])
        info = inspect_certificate(cert)
        self.assertEqual(info.ip_addresses, ("192.0.2.10",))
        self.assertLessEqual(info.not_after - info.not_before, dt.timedelta(days=pki.SERVER_DAYS, minutes=5))
        code, out, _ = run("inspect", str(cert))
        self.assertEqual(code, 0)
        self.assertIn("192.0.2.10", out)
        self.assertIn(info.sha256, out)
        self.assertIn(pki.public_key_sha256(leaf), out)

    def test_public_key_sha256_matches_the_shared_vector_and_names_the_key(self) -> None:
        # The value the owner prints here must equal what the app computes (ProtocolTest, same vector).
        vector = support.VECTORS["withdrawn_key"]
        cert = x509.load_pem_x509_certificate(vector["certificate_pem"].encode("ascii"))
        self.assertEqual(pki.public_key_sha256(cert), vector["public_key_sha256"])
        self.assertEqual(pki.fingerprint(cert), vector["certificate_sha256"])
        self.assertNotEqual(vector["public_key_sha256"], vector["certificate_sha256"])
        # Two certificates for one key share the value, so withdrawing a key withdraws both.
        self.create_ca()
        key, csr = self.dir / "server.key", self.dir / "server.csr"
        code, _, err = run("server-request", "--ip", "192.0.2.10", "--key", str(key), "--csr", str(csr))
        self.assertEqual(code, 0, err)
        values = set()
        for name, ip in (("a.pem", "192.0.2.10"), ("b.pem", "192.0.2.10")):
            with patch.object(certificates, "ask_password", return_value=PASSWORD):
                code, _, err = run("issue", "--csr", str(csr), "--ip", ip, "--store", str(self.store),
                                   "--out", str(self.dir / name))
            self.assertEqual(code, 0, err)
            values.add(pki.public_key_sha256(x509.load_pem_x509_certificate((self.dir / name).read_bytes())))
        self.assertEqual(len(values), 1)

    def test_issue_refuses_mismatched_addresses_long_validity_and_wrong_password(self) -> None:
        self.create_ca()
        key, csr = self.dir / "server.key", self.dir / "server.csr"
        run("server-request", "--ip", "192.0.2.10", "--key", str(key), "--csr", str(csr))
        cases = {
            "other address": (["--ip", "192.0.2.11"], PASSWORD, "not the --ip addresses"),
            "too long": (["--ip", "192.0.2.10", "--days", str(pki.MAX_SERVER_DAYS + 1)], PASSWORD, "valid for 1-825"),
            "wrong password": (["--ip", "192.0.2.10"], b"wrong password!!", "error:"),
        }
        for name, (extra, password, reason) in cases.items():
            with self.subTest(name), patch.object(certificates, "ask_password", return_value=password):
                out = self.dir / f"{name}.pem"
                code, _, err = run("issue", "--csr", str(csr), "--store", str(self.store), "--out", str(out), *extra)
                self.assertEqual(code, 1)
                self.assertIn(reason, err)
                self.assertFalse(out.exists())

    def test_server_certificate_never_outlives_the_ca(self) -> None:
        ca_key = pki.new_key()
        ca = pki.build_ca(ca_key, days=30)
        leaf = pki.build_server_certificate(ca_key, ca, pki.new_key().public_key(), pki.parse_ips(["192.0.2.1"]))
        self.assertEqual(leaf.not_valid_after_utc, ca.not_valid_after_utc)
        expired_ca = pki.build_ca(ca_key, days=1, not_before=pki.utc_now() - dt.timedelta(days=3))
        with self.assertRaisesRegex(ValueError, "CA has expired"):
            pki.build_server_certificate(ca_key, expired_ca, pki.new_key().public_key(), pki.parse_ips(["192.0.2.1"]))

    def test_create_ca_never_overwrites_or_reuses_signing_key_files(self) -> None:
        self.create_ca()
        before = self.store.read_bytes()
        with patch.object(certificates, "ask_password", return_value=PASSWORD):
            code, _, err = run("create-ca", "--store", str(self.store), "--cert", str(self.dir / "other.pem"))
            self.assertEqual(code, 1)
            self.assertIn("already exists", err)
            for name in ("netvoice-release.jks", "netvoice-metadata.p12"):
                code, _, err = run("create-ca", "--store", str(self.dir / name), "--cert", str(self.dir / "x.pem"))
                self.assertEqual(code, 1)
                self.assertIn("app signing key", err)
                self.assertFalse((self.dir / name).exists())
        self.assertEqual(self.store.read_bytes(), before)

    def test_passwords_only_from_an_interactive_console(self) -> None:
        with patch.object(certificates, "interactive_console", return_value=False):
            code, _, err = run("create-ca", "--store", str(self.store), "--cert", str(self.ca_pem))
        self.assertEqual(code, 1)
        self.assertIn("interactive", err)
        self.assertFalse(self.store.exists())
        with patch.object(certificates, "interactive_console", return_value=True), \
                patch.object(certificates.getpass, "getpass", return_value="too short"):
            code, _, err = run("create-ca", "--store", str(self.store), "--cert", str(self.ca_pem))
        self.assertEqual(code, 1)
        self.assertIn("at least 12", err)
        self.assertFalse(self.store.exists())

    def test_development_certificates_work_with_a_real_server(self) -> None:
        directory = self.dir / "dev"
        code, out, err = run("dev", "--dir", str(directory), "--ip", "127.0.0.1")
        self.assertEqual(code, 0, err)
        self.assertIn("not saved", out)
        names = sorted(p.name for p in directory.iterdir())
        self.assertEqual(names, ["dev-ca.pem", "server.key", "server.pem"])  # no CA private key is kept
        ca = x509.load_pem_x509_certificate((directory / "dev-ca.pem").read_bytes())
        self.assertIn("DEVELOPMENT", ca.subject.rfc4514_string())
        with support.ServerThread(tls=(directory / "server.pem", directory / "server.key")) as server:
            client = server.client(ca_file=directory / "dev-ca.pem")
            try:
                self.assertEqual(client.hello("Ana")["type"], "welcome")
            finally:
                client.close()
            with self.assertRaises(Exception):
                server.client()  # the test CA does not trust the development certificate
        code, _, err = run("dev", "--dir", str(directory), "--ip", "127.0.0.1")
        self.assertEqual(code, 1)
        self.assertIn("already holds", err)


if __name__ == "__main__":
    unittest.main()
