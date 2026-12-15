"""Tests for the NetVoice release tooling. Keys are throwaway keys generated per run with keytool."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import releaselib as rl  # noqa: E402

PRODUCTION_CERT = "c7f55711e3a1f34d2bf98b12bae987bb668279f414e00b214614b07711cb903c"
NOTES = rl.ROOT / "release" / "notes" / "1.4.0.md"


def target(**overrides) -> rl.Target:
    values = dict(channel="stable", version_name="1.4.0", version_code=11, tag="v1.4.0", output=Path("."), notes=NOTES)
    values.update(overrides)
    return rl.Target(**values)


def java_available() -> bool:
    try:
        rl.find_java()
        return True
    except rl.ReleaseError:
        return False


class TargetValidationTest(unittest.TestCase):
    def test_official_plan_is_valid(self):
        plan = rl.load_plan(rl.ROOT / "release" / "plans" / "1.4.0.json")
        self.assertEqual([(t.channel, t.version_name, t.version_code, t.tag) for t in plan], [
            ("test", "1.4.0-test.1", 9, "update-test"),
            ("test", "1.4.0-test.2", 10, "update-test"),
            ("stable", "1.4.0", 11, "v1.4.0"),
        ])
        for entry in plan:
            self.assertEqual([], rl.validate_target(entry), entry.label)
        self.assertEqual("release", plan[-1].output.name)

    def test_release_identity_rules(self):
        self.assertEqual([], rl.validate_target(target()))
        cases = {
            "prerelease name on stable": target(version_name="1.4.0-rc.1", tag="v1.4.0-rc.1"),
            "malformed name": target(version_name="1.4", tag="v1.4"),
            "not above 1.3.0": target(version_code=8),
            "wrong stable tag": target(tag="1.4.0"),
            "test without suffix": target(channel="test", tag="update-test"),
            "test with wrong tag": target(channel="test", version_name="1.4.0-test.1", tag="v1.4.0-test.1"),
            "unknown channel": target(channel="beta"),
            "missing notes": target(notes=Path("missing-notes.md")),
        }
        for name, case in cases.items():
            self.assertTrue(rl.validate_target(case), name)

    def test_plan_rejects_stable_below_test_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plan.json"
            plan.write_text(json.dumps({"targets": [
                {"channel": "test", "version_name": "1.4.0-test.1", "version_code": 12, "tag": "update-test",
                 "output": "x", "notes": "release/notes/1.4.0-test.md"},
                {"channel": "stable", "version_name": "1.4.0", "version_code": 11, "tag": "v1.4.0",
                 "output": "y", "notes": "release/notes/1.4.0.md"},
            ]}), encoding="utf-8")
            with self.assertRaises(rl.ReleaseError):
                rl.load_plan(plan)


class MetadataTest(unittest.TestCase):
    trust = rl.Trust({PRODUCTION_CERT}, {})

    def make(self, **overrides) -> dict:
        data = rl.build_metadata(target(), apk_size=4_000_000, apk_sha256="ab" * 32, min_sdk=26, signing_cert=PRODUCTION_CERT,
                                 notes="Notes", published_at=datetime(2026, 12, 15, 8, 0, 5, 123, tzinfo=timezone.utc))
        document = json.loads(data)
        document.update(overrides)
        return document

    def validate(self, document: dict, channel: str = "stable") -> dict:
        return rl.validate_metadata(json.dumps(document).encode(), channel, self.trust)

    def test_metadata_contains_every_required_field(self):
        document = self.make()
        self.assertEqual(document, {
            "schema_version": 1, "channel": "stable", "package_name": "com.netvoice.app", "version_name": "1.4.0",
            "version_code": 11, "min_sdk": 26, "apk_size": 4_000_000, "apk_sha256": "ab" * 32,
            "apk_url": "https://github.com/boyax18/NetVoice/releases/download/v1.4.0/netvoice.apk",
            "signing_cert_sha256": PRODUCTION_CERT, "published_at": "2026-12-15T08:00:05Z", "release_notes": "Notes",
        })
        self.validate(document)

    def test_rules_mirror_the_app(self):
        bad = {
            "channel": self.make(channel="test"),
            "package": self.make(package_name="com.example"),
            "prerelease on stable": self.make(version_name="1.4.0-test.1"),
            "string code": self.make(version_code="11"),
            "boolean code": self.make(version_code=True),
            "zero code": self.make(version_code=0),
            "other repository": self.make(apk_url="https://github.com/x/NetVoice/releases/download/v1.4.0/netvoice.apk"),
            "latest url": self.make(apk_url="https://github.com/boyax18/NetVoice/releases/latest/download/netvoice.apk"),
            "uppercase name": self.make(apk_url="https://github.com/boyax18/NetVoice/releases/download/v1.4.0/NetVoice.apk"),
            "untrusted cert": self.make(signing_cert_sha256="11" * 32),
            "bad sha": self.make(apk_sha256="xyz"),
            "too large": self.make(apk_size=rl.MAX_APK_BYTES + 1),
            "bad date": self.make(published_at="15 December 2026"),
            "long notes": self.make(release_notes="x" * (rl.MAX_RELEASE_NOTES + 1)),
            "schema": self.make(schema_version=2),
        }
        for name, document in bad.items():
            with self.assertRaises(rl.ReleaseError, msg=name):
                self.validate(document)
        with self.assertRaises(rl.ReleaseError):
            rl.validate_metadata(b"[1, 2]", "stable", self.trust)

    def test_tag_is_read_from_the_version_specific_url(self):
        self.assertEqual("v1.4.0", rl.tag_of_apk_url(rl.apk_url("v1.4.0")))
        self.assertEqual("update-test", rl.tag_of_apk_url(rl.apk_url("update-test")))


class SignatureDocumentTest(unittest.TestCase):
    def test_round_trip_matches_the_documented_format(self):
        der = base64.b64encode(b"\x30" + b"\x01" * 70).decode()
        data = rl.signature_document("ab" * 32, der)
        self.assertEqual(json.loads(data), {"format": "netvoice-metadata-signature", "version": 1,
                                            "algorithm": "ECDSA_P256_SHA256", "key_id": "ab" * 32, "signature": der})
        self.assertEqual(("ab" * 32, der), rl.parse_signature_document(data))

    def test_malformed_documents_are_rejected(self):
        good = json.loads(rl.signature_document("ab" * 32, base64.b64encode(b"\x30" * 70).decode()))
        variants = [dict(good, format="x"), dict(good, version=2), dict(good, algorithm="RSA"), dict(good, signature=""),
                    dict(good, signature="!!"), dict(good, signature=base64.b64encode(b"x" * 100).decode()),
                    {k: v for k, v in good.items() if k != "key_id"}]
        for variant in variants:
            with self.assertRaises(rl.ReleaseError, msg=str(variant)):
                rl.parse_signature_document(json.dumps(variant).encode())
        with self.assertRaises(rl.ReleaseError):
            rl.parse_signature_document(b"not json")


class ChecksumTest(unittest.TestCase):
    def test_sums_detect_modification_and_refuse_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "a.bin").write_bytes(b"alpha")
            (directory / "b.bin").write_bytes(b"beta")
            rl.write_sums(directory, ["a.bin", "b.bin"])
            self.assertEqual(["a.bin", "b.bin"], rl.check_sums(directory))
            self.assertIn("8ed3f6ad685b959ead7022518e1af76cd816f8e8ec7ccdda1ed4018e8f2223f8  a.bin",
                          (directory / rl.SUMS_NAME).read_text())
            (directory / "b.bin").write_bytes(b"BETA")
            with self.assertRaises(rl.ReleaseError):
                rl.check_sums(directory)
            (directory / rl.SUMS_NAME).write_text(f"{'0' * 64}  ../outside.txt\n")
            with self.assertRaises(rl.ReleaseError):
                rl.check_sums(directory)


class TrustFileTest(unittest.TestCase):
    def test_repository_trust_anchor_is_the_production_certificate(self):
        trust = rl.load_trust()
        self.assertEqual({PRODUCTION_CERT}, trust.certificates)
        for kid, spki in trust.metadata_keys.items():
            self.assertTrue(rl.is_p256_spki(base64.b64decode(spki)))
            self.assertEqual(kid, rl.key_id(base64.b64decode(spki)))

    def test_public_certificate_file_matches_the_fingerprint(self):
        pem = (rl.TRUST_DIR / "netvoice-release-certificate.pem").read_text(encoding="ascii")
        der = base64.b64decode("".join(line for line in pem.splitlines() if not line.startswith("-----")))
        self.assertEqual(PRODUCTION_CERT, rl.hashlib.sha256(der).hexdigest())

    def test_trust_directory_holds_no_private_material(self):
        self.assertEqual([], rl.scan_for_secrets([p for p in rl.TRUST_DIR.iterdir() if p.is_file()]))


class CommunicationCaTest(unittest.TestCase):
    """The Communication CA (NetVoice 1.5.0) compiled into release builds: public certificate data only."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="netvoice-comm-ca-test-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        # Any public certificate exercises the parsing; the release certificate is one.
        self.pem = (rl.TRUST_DIR / "netvoice-release-certificate.pem").read_bytes()

    def test_certificates_round_trip_into_the_build_config_field(self):
        path = self.dir / rl.COMM_CA_NAME
        path.write_bytes(self.pem + b"\n" + self.pem)
        ders = rl.comm_ca_certificates(path)
        self.assertEqual(2, len(ders))
        self.assertEqual(PRODUCTION_CERT, rl.hashlib.sha256(ders[0]).hexdigest())
        field = rl.comm_ca_field(ders)
        self.assertEqual([base64.b64encode(ders[0]).decode()] * 2, field.split(";"))
        build_config = self.dir / "BuildConfig.java"
        build_config.write_text(f'public final class BuildConfig {{\n  public static final String COMM_CA_CERTIFICATES = "{field}";\n}}\n')
        self.assertEqual(field, rl.compiled_comm_ca(build_config))

    def test_missing_private_or_empty_files_are_refused(self):
        with self.assertRaisesRegex(rl.ReleaseError, "create-ca"):
            rl.comm_ca_certificates(self.dir / "absent.pem")
        leaked = self.dir / "leaked.pem"
        leaked.write_bytes(self.pem + b"-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n")
        with self.assertRaisesRegex(rl.ReleaseError, "private key"):
            rl.comm_ca_certificates(leaked)
        empty = self.dir / "empty.pem"
        empty.write_text("no certificate here")
        with self.assertRaisesRegex(rl.ReleaseError, "no PEM certificate"):
            rl.comm_ca_certificates(empty)
        build_config = self.dir / "BuildConfig.java"
        build_config.write_text("public final class BuildConfig {}")
        with self.assertRaisesRegex(rl.ReleaseError, "COMM_CA_CERTIFICATES"):
            rl.compiled_comm_ca(build_config)
        with self.assertRaisesRegex(rl.ReleaseError, "BuildConfig"):
            rl.compiled_comm_ca(self.dir / "absent.java")


class CommunicationDeniedKeysTest(unittest.TestCase):
    """Withdrawn communication keys (NetVoice 1.5.0): the same parsing rules as the Gradle build."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="netvoice-comm-denied-test-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def test_absent_file_withdraws_nothing_and_comments_and_repeats_are_ignored(self):
        self.assertEqual([], rl.comm_denied_keys(self.dir / "absent.txt"))
        a, b = "ab" * 32, "0123456789abcdef" * 4
        path = self.dir / rl.COMM_DENIED_NAME
        path.write_text(f"# withdrawn 2027-01-02, old school server key\n{a}  # server 192.168.3.32\n\n{b}\n{a}\n",
                        encoding="utf-8")
        self.assertEqual([a, b], rl.comm_denied_keys(path))
        build_config = self.dir / "BuildConfig.java"
        build_config.write_text(f'public final class BuildConfig {{\n  public static final String COMM_DENIED_KEYS = "{a};{b}";\n}}\n')
        self.assertEqual([a, b], rl.compiled_comm_denied(build_config))
        build_config.write_text('public final class BuildConfig {\n  public static final String COMM_DENIED_KEYS = "";\n}\n')
        self.assertEqual([], rl.compiled_comm_denied(build_config))

    def test_malformed_values_are_refused(self):
        path = self.dir / rl.COMM_DENIED_NAME
        for bad in ("AB" * 32, "ab" * 31, "ab" * 33, "sha256/" + "a" * 43 + "=", "zz" * 32):
            path.write_text(f"{'ab' * 32}\n{bad}\n", encoding="utf-8")
            with self.assertRaisesRegex(rl.ReleaseError, "line 2"):
                rl.comm_denied_keys(path)
        build_config = self.dir / "BuildConfig.java"
        build_config.write_text("public final class BuildConfig {}")
        with self.assertRaisesRegex(rl.ReleaseError, "COMM_DENIED_KEYS"):
            rl.compiled_comm_denied(build_config)


class SecretScanTest(unittest.TestCase):
    def test_passwords_private_keys_and_keystores_are_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "clean.json").write_text("{}")
            (directory / "leak.txt").write_text("password is Hunter2-secret")
            (directory / "key.pem").write_text("-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n")
            (directory / "store.p12").write_bytes(b"\x30\x82")
            with zipfile.ZipFile(directory / "app.apk", "w") as apk:
                apk.writestr("classes.dex", "Hunter2-secret".encode("utf-16-le"))
                apk.writestr("assets/release.jks", b"x")
            findings = rl.scan_for_secrets(sorted(directory.iterdir()), ["Hunter2-secret"])
            text = "\n".join(findings)
            self.assertNotIn("Hunter2-secret", text, "findings must never echo the secret")
            self.assertIn("leak.txt: contains a signing password", text)
            self.assertIn("key.pem: contains a private-key block", text)
            self.assertIn("store.p12: keystore or private-key file", text)
            self.assertIn("app.apk: classes.dex contains a signing password", text)
            self.assertIn("app.apk: contains assets/release.jks", text)
            self.assertNotIn("clean.json", text)


@unittest.skipUnless(java_available(), "JDK not available")
class JavaToolTest(unittest.TestCase):
    """End-to-end signing with throwaway keystores, exactly as prepare_release.py drives the Java helper."""

    password = "throwaway-only-123"

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        keytool = rl.find_java().with_name("keytool.exe" if os.name == "nt" else "keytool")

        def generate(store: str, *options: str) -> Path:
            path = cls.tmp / store
            subprocess.run([str(keytool), "-genkeypair", *options, "-dname", "CN=throwaway", "-validity", "2",
                            "-keystore", str(path), "-storepass", cls.password, "-keypass", cls.password],
                           check=True, capture_output=True)
            return path

        cls.metadata = generate("meta.p12", "-keyalg", "EC", "-groupname", "secp256r1", "-alias", "meta", "-storetype", "PKCS12")
        cls.other = generate("other.p12", "-keyalg", "EC", "-groupname", "secp256r1", "-alias", "meta", "-storetype", "PKCS12")
        cls.p384 = generate("p384.p12", "-keyalg", "EC", "-groupname", "secp384r1", "-alias", "meta", "-storetype", "PKCS12")
        cls.apk = generate("apk.jks", "-keyalg", "RSA", "-keysize", "2048", "-alias", "apk", "-storetype", "JKS")
        der = subprocess.run([str(keytool), "-exportcert", "-alias", "apk", "-keystore", str(cls.apk), "-storepass", cls.password],
                             check=True, capture_output=True).stdout
        cls.apk_cert = rl.hashlib.sha256(der).hexdigest()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def secret(self, name="NETVOICE_METADATA_PASSWORD", value=None):
        return {name: value or self.password}

    def key(self, store: Path) -> tuple[str, str]:
        kid, spki = rl.java_tool(["metadata-public-key", "--keystore", str(store), "--alias", "meta"], self.secret()).split()
        return kid, spki

    def test_public_key_export_is_p256_with_matching_key_id(self):
        kid, spki = self.key(self.metadata)
        self.assertTrue(rl.is_p256_spki(base64.b64decode(spki)))
        self.assertEqual(kid, rl.key_id(base64.b64decode(spki)))
        self.assertEqual(kid, rl.java_tool(["key-id", "--spki", spki]))

    def test_non_p256_keys_are_refused(self):
        with self.assertRaises(rl.ReleaseError):
            rl.java_tool(["metadata-public-key", "--keystore", str(self.p384), "--alias", "meta"], self.secret())

    def test_apk_certificate_needs_the_correct_password(self):
        self.assertEqual(self.apk_cert, rl.java_tool(["apk-certificate", "--keystore", str(self.apk), "--alias", "apk"],
                                                     self.secret("NETVOICE_KEYSTORE_PASSWORD")))
        with self.assertRaises(rl.ReleaseError) as caught:
            rl.java_tool(["apk-certificate", "--keystore", str(self.apk), "--alias", "apk"],
                         self.secret("NETVOICE_KEYSTORE_PASSWORD", "wrong-password-456"))
        self.assertNotIn("wrong-password-456", str(caught.exception))
        with self.assertRaises(rl.ReleaseError):
            rl.java_tool(["apk-certificate", "--keystore", str(self.apk), "--alias", "apk"])  # no password at all

    def test_establish_trust_exports_once_then_enforces_both_keys(self):
        import prepare_release as pr
        from unittest import mock
        secrets = {"NETVOICE_KEYSTORE_PASSWORD": self.password, "NETVOICE_METADATA_PASSWORD": self.password}
        load, write = rl.load_trust, rl.write_metadata_trust
        with tempfile.TemporaryDirectory() as tmp:
            trust_dir = Path(tmp)
            with mock.patch.object(rl, "load_trust", lambda: load(trust_dir)), \
                    mock.patch.object(rl, "write_metadata_trust", lambda spki: write(spki, trust_dir)), \
                    mock.patch.object(pr, "say", lambda *_: None):
                (trust_dir / "apk-signing-certificates.txt").write_text(PRODUCTION_CERT + "\n")
                with self.assertRaises(rl.ReleaseError, msg="keystore certificate not trusted"):
                    pr.establish_trust(self.apk, "apk", self.metadata, "meta", secrets)
                self.assertFalse((trust_dir / "metadata-public-keys.txt").exists())

                (trust_dir / "apk-signing-certificates.txt").write_text(self.apk_cert + "\n")
                trust = pr.establish_trust(self.apk, "apk", self.metadata, "meta", secrets)  # first run exports
                self.assertEqual({self.key(self.metadata)[0]}, set(trust.metadata_keys))
                pem = (trust_dir / "netvoice-metadata-public-key.pem").read_text(encoding="ascii")
                self.assertTrue(pem.startswith("-----BEGIN PUBLIC KEY-----"))
                self.assertEqual([], rl.scan_for_secrets(sorted(trust_dir.iterdir()), [self.password]))

                exported = (trust_dir / "metadata-public-keys.txt").read_bytes()
                pr.establish_trust(self.apk, "apk", self.metadata, "meta", secrets)  # later runs only check
                self.assertEqual(exported, (trust_dir / "metadata-public-keys.txt").read_bytes())
                with self.assertRaises(rl.ReleaseError, msg="a different metadata key must be refused"):
                    pr.establish_trust(self.apk, "apk", self.other, "meta", secrets)
                with self.assertRaises(rl.ReleaseError, msg="wrong password"):
                    pr.establish_trust(self.apk, "apk", self.metadata, "meta",
                                       dict(secrets, NETVOICE_METADATA_PASSWORD="wrong-password-789"))

    def prepared(self, directory: Path, store: Path) -> rl.Trust:
        kid, spki = self.key(self.metadata)
        trust = rl.Trust({PRODUCTION_CERT}, {kid: spki})
        apk = directory / rl.APK_NAME
        with zipfile.ZipFile(apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"placeholder")
        t = target(output=directory)
        (directory / rl.METADATA_NAME).write_bytes(rl.build_metadata(
            t, apk_size=apk.stat().st_size, apk_sha256=rl.sha256_file(apk), min_sdk=26, signing_cert=PRODUCTION_CERT, notes="n"))
        signature = rl.java_tool(["sign", "--keystore", str(store), "--alias", "meta", "--in", str(directory / rl.METADATA_NAME)],
                                 self.secret())
        signer_kid = self.key(store)[0]
        (directory / rl.SIGNATURE_NAME).write_bytes(rl.signature_document(signer_kid, signature))
        rl.write_sums(directory, [rl.APK_NAME, rl.METADATA_NAME, rl.SIGNATURE_NAME])
        return trust

    def test_prepared_release_verifies_and_tampering_is_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            trust = self.prepared(directory, self.metadata)
            passed = rl.verify_release_dir(directory, "stable", "v1.4.0", trust, check_apk_tools=False)
            self.assertTrue(any("verifies with trusted metadata key" in line for line in passed))
            with self.assertRaises(rl.ReleaseError):
                rl.verify_release_dir(directory, "stable", "v1.4.1", trust, check_apk_tools=False)  # wrong tag
            with self.assertRaises(rl.ReleaseError):
                rl.verify_release_dir(directory, "test", "v1.4.0", trust, check_apk_tools=False)  # wrong channel
            metadata = directory / rl.METADATA_NAME
            metadata.write_bytes(metadata.read_bytes().replace(b'"version_code": 11', b'"version_code": 99'))
            rl.write_sums(directory, [rl.APK_NAME, rl.METADATA_NAME, rl.SIGNATURE_NAME])
            with self.assertRaises(rl.ReleaseError) as caught:
                rl.verify_release_dir(directory, "stable", "v1.4.0", trust, check_apk_tools=False)
            self.assertIn("does not verify", str(caught.exception))

    def test_metadata_signed_by_an_untrusted_key_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            trust = self.prepared(directory, self.other)
            with self.assertRaises(rl.ReleaseError) as caught:
                rl.verify_release_dir(directory, "stable", "v1.4.0", trust, check_apk_tools=False)
            self.assertIn("not in release/trust", str(caught.exception))

    def test_modified_apk_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            trust = self.prepared(directory, self.metadata)
            with (directory / rl.APK_NAME).open("ab") as apk:
                apk.write(b"tampered")
            rl.write_sums(directory, [rl.APK_NAME, rl.METADATA_NAME, rl.SIGNATURE_NAME])
            with self.assertRaises(rl.ReleaseError) as caught:
                rl.verify_release_dir(directory, "stable", "v1.4.0", trust, check_apk_tools=False)
            self.assertIn("does not match", str(caught.exception))


def build_tools_available() -> bool:
    try:
        rl.find_build_tools()
        return True
    except rl.ReleaseError:
        return False


def platform_jar() -> Path | None:
    """Any installed android.jar, used only to compile a minimal test manifest with aapt2."""
    if not build_tools_available():
        return None
    jars = sorted(rl.find_build_tools().parent.parent.glob("platforms/*/android.jar"))
    return jars[-1] if jars else None


# apksigner output recorded from the production-signed 1.4.0-test.1 build of 2026-12-15 (signed by Gradle before
# v3 was enabled explicitly). Append the same public certificate as emitted by --print-certs-pem.
PRODUCTION_PEM = (rl.TRUST_DIR / "netvoice-release-certificate.pem").read_text(encoding="ascii").strip() + "\n"
APKSIGNER_V2_ONLY = """Verifies
Verified using v1 scheme (JAR signing): false
Verified using v2 scheme (APK Signature Scheme v2): true
Verified using v3 scheme (APK Signature Scheme v3): false
Verified using v3.1 scheme (APK Signature Scheme v3.1): false
Verified using v4 scheme (APK Signature Scheme v4): false
Number of signers: 1
Signer #1 certificate SHA-256 digest: c7f55711e3a1f34d2bf98b12bae987bb668279f414e00b214614b07711cb903c
Signer #1 key algorithm: RSA
Signer #1 key size (bits): 3072
""" + PRODUCTION_PEM


class SignatureSchemeRequirementTest(unittest.TestCase):
    def test_the_observed_v2_only_build_is_rejected(self):
        signing = rl.parse_apksigner(APKSIGNER_V2_ONLY)
        self.assertEqual({"v1": False, "v2": True, "v3": False, "v3.1": False, "v4": False}, signing.schemes)
        self.assertEqual([PRODUCTION_CERT], signing.signers)
        with self.assertRaises(rl.ReleaseError) as caught:
            rl.require_signature_schemes(signing)
        self.assertIn("APK Signature Scheme v3", str(caught.exception))
        self.assertNotIn("Scheme v2 ", str(caught.exception))

    def test_both_v2_and_v3_are_required(self):
        both = APKSIGNER_V2_ONLY.replace("Scheme v3): false", "Scheme v3): true")
        rl.require_signature_schemes(rl.parse_apksigner(both))
        v3_only = both.replace("Scheme v2): true", "Scheme v2): false")
        with self.assertRaises(rl.ReleaseError) as caught:
            rl.require_signature_schemes(rl.parse_apksigner(v3_only))
        self.assertIn("v2", str(caught.exception))
        with self.assertRaises(rl.ReleaseError):
            rl.require_signature_schemes(rl.parse_apksigner("Verifies\n"))  # no scheme reported at all

    def test_build_tools_37_signer_label_and_pem_count(self):
        both = APKSIGNER_V2_ONLY.replace("Scheme v3): false", "Scheme v3): true")
        current = both.replace("Signer #1 ", "V3.0 Signer: ")
        signing = rl.parse_apksigner(current)
        self.assertEqual([PRODUCTION_CERT], signing.signers)
        rl.require_signature_schemes(signing)
        with self.assertRaisesRegex(rl.ReleaseError, "one PEM certificate for each signer"):
            rl.parse_apksigner(current.replace(PRODUCTION_PEM, ""))
        with self.assertRaisesRegex(rl.ReleaseError, "one PEM certificate for each signer"):
            rl.parse_apksigner(current + PRODUCTION_PEM)


@unittest.skipUnless(java_available() and platform_jar(), "JDK, Android build-tools or an Android platform not available")
class ApkSignatureSchemeTest(unittest.TestCase):
    """Real APKs compiled with aapt2 and signed with throwaway keys: release checks must reject anything but v2+v3."""

    password = "throwaway-only-456"

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        tools = rl.find_build_tools()
        cls.apksigner = tools / rl._executable("apksigner")
        keytool = rl.find_java().with_name("keytool.exe" if os.name == "nt" else "keytool")
        cls.env = rl.public_env()
        cls.env["NETVOICE_TEST_STOREPASS"] = cls.password

        def generate(store: str, *options: str) -> Path:
            path = cls.tmp / store
            subprocess.run([str(keytool), "-genkeypair", *options, "-dname", "CN=throwaway", "-validity", "2",
                            "-keystore", str(path), "-storepass:env", "NETVOICE_TEST_STOREPASS",
                            "-keypass:env", "NETVOICE_TEST_STOREPASS"], check=True, capture_output=True, env=cls.env)
            return path

        cls.apk_store = generate("apk.jks", "-keyalg", "RSA", "-keysize", "2048", "-alias", "apk", "-storetype", "JKS")
        cls.meta_store = generate("meta.p12", "-keyalg", "EC", "-groupname", "secp256r1", "-alias", "meta", "-storetype", "PKCS12")
        subprocess.run([str(keytool), "-exportcert", "-alias", "apk", "-keystore", str(cls.apk_store), "-file", str(cls.tmp / "apk.der"),
                        "-storepass:env", "NETVOICE_TEST_STOREPASS"], check=True, capture_output=True, env=cls.env)
        cls.apk_cert = rl.sha256_file(cls.tmp / "apk.der")

        manifest = cls.tmp / "AndroidManifest.xml"
        manifest.write_text('<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
                            'package="com.netvoice.app"><application/></manifest>', encoding="utf-8")
        cls.unsigned = cls.tmp / "unsigned.apk"
        subprocess.run([str(tools / rl._executable("aapt2")), "link", "--manifest", str(manifest), "-I", str(platform_jar()),
                        "--min-sdk-version", "26", "--target-sdk-version", "37", "--version-code", "11",
                        "--version-name", "1.4.0", "-o", str(cls.unsigned)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def sign(self, name: str, v2: bool, v3: bool) -> Path:
        out = self.tmp / name
        subprocess.run([str(self.apksigner), "sign", "--ks", str(self.apk_store), "--ks-key-alias", "apk",
                        "--ks-pass", "env:NETVOICE_TEST_STOREPASS", "--key-pass", "env:NETVOICE_TEST_STOREPASS",
                        "--v1-signing-enabled", "false", "--v2-signing-enabled", str(v2).lower(),
                        "--v3-signing-enabled", str(v3).lower(), "--v4-signing-enabled", "false",
                        "--out", str(out), str(self.unsigned)], check=True, capture_output=True, env=self.env)
        return out

    def test_v2_and_v3_pass_and_v2_only_is_rejected(self):
        signing = rl.apk_signing(self.sign("v2-v3.apk", True, True))
        self.assertEqual((True, True), (signing.schemes.get("v2"), signing.schemes.get("v3")))
        self.assertEqual([self.apk_cert], signing.signers)
        rl.require_signature_schemes(signing)

        signing = rl.apk_signing(self.sign("v2-only.apk", True, False))
        self.assertEqual((True, False), (signing.schemes.get("v2"), signing.schemes.get("v3")))
        with self.assertRaises(rl.ReleaseError) as caught:
            rl.require_signature_schemes(signing)
        self.assertIn("Scheme v3", str(caught.exception))

    def test_v3_without_v2_is_rejected(self):
        # Android 8.x (minSdk 26) cannot read v3, so apksigner itself may already fail; either way it is rejected.
        apk = self.sign("v3-only.apk", False, True)
        with self.assertRaises(rl.ReleaseError):
            rl.require_signature_schemes(rl.apk_signing(apk))

    def release_dir(self, apk: Path) -> tuple[Path, rl.Trust]:
        directory = self.tmp / f"release-{apk.stem}"
        directory.mkdir()
        shutil.copyfile(apk, directory / rl.APK_NAME)
        meta = {"NETVOICE_METADATA_PASSWORD": self.password}
        kid, spki = rl.java_tool(["metadata-public-key", "--keystore", str(self.meta_store), "--alias", "meta"], meta).split()
        trust = rl.Trust({self.apk_cert}, {kid: spki})
        (directory / rl.METADATA_NAME).write_bytes(rl.build_metadata(
            target(), apk_size=(directory / rl.APK_NAME).stat().st_size, apk_sha256=rl.sha256_file(directory / rl.APK_NAME),
            min_sdk=26, signing_cert=self.apk_cert, notes="n"))
        signature = rl.java_tool(["sign", "--keystore", str(self.meta_store), "--alias", "meta",
                                  "--in", str(directory / rl.METADATA_NAME)], meta)
        (directory / rl.SIGNATURE_NAME).write_bytes(rl.signature_document(kid, signature))
        rl.write_sums(directory, [rl.APK_NAME, rl.METADATA_NAME, rl.SIGNATURE_NAME])
        return directory, trust

    def test_full_release_verification_requires_v2_and_v3(self):
        directory, trust = self.release_dir(self.sign("release-v2-v3.apk", True, True))
        passed = rl.verify_release_dir(directory, "stable", "v1.4.0", trust)
        self.assertTrue(any("v2+v3 verified" in line for line in passed), passed)
        self.assertTrue(any("com.netvoice.app 1.4.0 (11)" in line for line in passed), passed)

        directory, trust = self.release_dir(self.sign("release-v2-only.apk", True, False))
        with self.assertRaises(rl.ReleaseError) as caught:
            rl.verify_release_dir(directory, "stable", "v1.4.0", trust)
        self.assertIn("not verified with APK Signature Scheme v3", str(caught.exception))


@unittest.skipUnless(shutil.which("git"), "git not available")
class GitStateTest(unittest.TestCase):
    """The report's "uncommitted changes" note must ignore the release files the run itself has just written."""

    def test_own_outputs_are_not_source_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git = ["git", "-C", tmp, "-c", "user.name=test", "-c", "user.email=test@invalid"]
            subprocess.run(git[:3] + ["init", "-q"], check=True)
            (root / "release").mkdir()
            (root / "app.txt").write_text("source\n", encoding="utf-8")
            (root / "release" / "README.md").write_text("tracked\n", encoding="utf-8")
            subprocess.run(git + ["add", "."], check=True)
            subprocess.run(git + ["commit", "-q", "-m", "base"], check=True)
            outputs = [root / "release" / name for name in ("netvoice.apk", "version.json", "release-report.txt")]
            for path in outputs:
                path.write_bytes(b"artifact")
            original = rl.ROOT
            rl.ROOT = root
            try:
                self.assertEqual(rl.git_state(outputs)[1], [])
                self.assertEqual(len(rl.git_state()[1]), 3)
                (root / "app.txt").write_text("changed\n", encoding="utf-8")
                self.assertEqual(rl.git_state(outputs)[1], ["app.txt"])
            finally:
                rl.ROOT = original


@unittest.skipUnless(java_available() and build_tools_available(), "JDK or Android build-tools not available")
class PasswordPromptTest(unittest.TestCase):
    def test_password_commands_refuse_without_an_interactive_console_and_never_wait(self):
        plan = ["--plan", str(rl.ROOT / "release" / "plans" / "1.4.0.json")]
        for command in (["build", *plan, "--only", "stable"], ["keys"]):
            with tempfile.TemporaryDirectory() as tmp:
                stand_in = Path(tmp) / "stand-in.bin"  # only has to exist; the tool must stop before opening it
                stand_in.write_bytes(b"x")
                env = rl.public_env()
                env["NETVOICE_KEYSTORE_PASSWORD"] = "must-not-be-used"
                result = subprocess.run(
                    [sys.executable, str(rl.TOOLS / "prepare_release.py"), *command,
                     "--keystore", str(stand_in), "--metadata-keystore", str(stand_in)],
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, env=env, cwd=rl.ROOT)
            self.assertEqual(1, result.returncode, result.stdout + result.stderr)
            self.assertIn("interactive PowerShell or Command Prompt", result.stderr)
            self.assertNotIn("must-not-be-used", result.stdout + result.stderr)
            self.assertNotIn("[trust]", result.stdout, "no keystore may be opened without typed passwords")


class GoldenFixtureTest(unittest.TestCase):
    """The fixture the Android tests verify was produced by this tooling; it must keep verifying here too."""

    fixture = rl.ROOT / "android" / "app" / "src" / "test" / "resources" / "update-fixture"

    @unittest.skipUnless(java_available(), "JDK not available")
    def test_fixture_verifies(self):
        kid, spki = rl._lines(self.fixture / "metadata-public-keys.txt")[0].split()
        trust = rl.Trust({PRODUCTION_CERT}, {kid: spki})
        self.assertEqual(kid, rl.verify_signature(self.fixture / "version.json", self.fixture / "version.json.sig", trust))
        self.assertEqual(12, rl.validate_metadata((self.fixture / "version.json").read_bytes(), "stable", trust)["version_code"])


if __name__ == "__main__":
    unittest.main()
