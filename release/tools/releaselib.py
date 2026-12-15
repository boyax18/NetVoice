"""NetVoice release preparation library (Python standard library only).

Shared by prepare_release.py, its tests and the GitHub release-validation workflow. Nothing here reads a
password: secrets are passed by the caller to the Gradle and Java child processes through their environment.
Every rule that the Android updater enforces on ``version.json`` is mirrored in :func:`validate_metadata`, so
an artifact the app would reject is caught before publication.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "release" / "tools"
TRUST_DIR = ROOT / "release" / "trust"
ANDROID_DIR = ROOT / "android"

PACKAGE = "com.netvoice.app"
OWNER = "boyax18"
REPOSITORY = "NetVoice"
RELEASES = f"https://github.com/{OWNER}/{REPOSITORY}/releases"
WEBSITE = f"https://{OWNER}.github.io/{REPOSITORY}/"
APK_NAME = "netvoice.apk"
METADATA_NAME = "version.json"
SIGNATURE_NAME = "version.json.sig"
SUMS_NAME = "SHA256SUMS.txt"
NOTES_NAME = "RELEASE_NOTES.md"
REPORT_NAME = "release-report.txt"
TEST_TAG = "update-test"
CHANNELS = ("stable", "test")

SIGNATURE_FORMAT = "netvoice-metadata-signature"
SIGNATURE_ALGORITHM = "ECDSA_P256_SHA256"
SCHEMA_VERSION = 1
MAX_RELEASE_NOTES = 8000
MAX_METADATA_BYTES = 64 * 1024
MAX_SIGNATURE_BYTES = 4 * 1024
MAX_APK_BYTES = 100 * 1024 * 1024
MAX_VERSION_CODE = 2_100_000_000
# NetVoice 1.3.0 (versionCode 8) is the last version published before the updater.
LAST_PRE_UPDATER_VERSION_CODE = 8

VERSION_NAME = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}(-[0-9A-Za-z.]{1,20})?$")
SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
TAG = re.compile(r"^[0-9A-Za-z._-]{1,64}$")
APK_URL = re.compile(rf"^https://github\.com/{OWNER}/{REPOSITORY}/releases/download/([0-9A-Za-z._-]{{1,64}})/netvoice\.apk$")
P256_SPKI_PREFIX = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
SECRET_FILE_SUFFIXES = (".jks", ".keystore", ".p12", ".pfx", ".pk8", ".key")
PRIVATE_KEY_MARKERS = (b"PRIVATE KEY-----", b"BEGIN ENCRYPTED PRIVATE KEY")


class ReleaseError(Exception):
    """A release check failed; the message never contains secret material."""


# ---------------------------------------------------------------------------------------------- targets and plans
@dataclass(frozen=True)
class Target:
    channel: str
    version_name: str
    version_code: int
    tag: str
    output: Path
    notes: Path
    name: str = ""

    @property
    def label(self) -> str:
        return self.name or f"{self.version_name} ({self.channel})"


def apk_url(tag: str) -> str:
    return f"{RELEASES}/download/{tag}/{APK_NAME}"


def validate_target(target: Target, previous_code: int = LAST_PRE_UPDATER_VERSION_CODE) -> list[str]:
    """Static checks of an intended release before anything is built."""
    problems = []
    if target.channel not in CHANNELS:
        problems.append(f"channel must be one of {CHANNELS}")
    if not VERSION_NAME.match(target.version_name):
        problems.append(f"version name {target.version_name!r} is not MAJOR.MINOR.PATCH[-suffix]")
    if target.channel == "stable" and "-" in target.version_name:
        problems.append("a stable release cannot have a prerelease version name")
    if target.channel == "test" and "-" not in target.version_name:
        problems.append("an update-test build must have a prerelease suffix such as 1.4.0-test.1")
    if not 1 <= target.version_code <= MAX_VERSION_CODE:
        problems.append("version code out of range")
    if target.version_code <= previous_code:
        problems.append(f"version code {target.version_code} must be greater than {previous_code}")
    if not TAG.match(target.tag):
        problems.append(f"tag {target.tag!r} is malformed")
    if target.channel == "stable" and target.tag != f"v{target.version_name}":
        problems.append(f"a stable release must use tag v{target.version_name}")
    if target.channel == "test" and target.tag != TEST_TAG:
        problems.append(f"an update-test build must use tag {TEST_TAG}")
    if not target.notes.is_file():
        problems.append(f"release notes file {target.notes} not found")
    else:
        notes = target.notes.read_text(encoding="utf-8").strip()
        if not notes:
            problems.append("release notes are empty")
        if len(notes) > MAX_RELEASE_NOTES:
            problems.append(f"release notes exceed {MAX_RELEASE_NOTES} characters")
    return problems


def load_plan(path: Path) -> list[Target]:
    data = json.loads(path.read_text(encoding="utf-8"))
    targets = []
    for entry in data["targets"]:
        targets.append(Target(
            channel=entry["channel"], version_name=entry["version_name"], version_code=int(entry["version_code"]),
            tag=entry["tag"], output=ROOT / entry["output"], notes=ROOT / entry["notes"], name=entry.get("name", ""),
        ))
    codes = [t.version_code for t in targets]
    if len(set(codes)) != len(codes):
        raise ReleaseError("version codes in a plan must be unique")
    stable = [t for t in targets if t.channel == "stable"]
    tests = [t for t in targets if t.channel == "test"]
    if stable and tests and max(t.version_code for t in tests) >= min(t.version_code for t in stable):
        raise ReleaseError("stable version codes must be above every update-test build, so a test phone can move to stable in place")
    return targets


# ---------------------------------------------------------------------------------------------- trust anchors
@dataclass
class Trust:
    certificates: set[str] = field(default_factory=set)
    metadata_keys: dict[str, str] = field(default_factory=dict)  # key id -> base64 SubjectPublicKeyInfo


def _lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return [line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines() if line.split("#", 1)[0].strip()]


def key_id(spki: bytes) -> str:
    return hashlib.sha256(spki).hexdigest()


def is_p256_spki(spki: bytes) -> bool:
    return len(spki) == 91 and spki.startswith(P256_SPKI_PREFIX)


def load_trust(trust_dir: Path = TRUST_DIR) -> Trust:
    trust = Trust()
    for line in _lines(trust_dir / "apk-signing-certificates.txt"):
        if not SHA256_HEX.match(line.lower()):
            raise ReleaseError("malformed APK certificate fingerprint in the trust file")
        trust.certificates.add(line.lower())
    for line in _lines(trust_dir / "metadata-public-keys.txt"):
        parts = line.split()
        if len(parts) != 2:
            raise ReleaseError("malformed metadata key entry in the trust file")
        spki = base64.b64decode(parts[1], validate=True)
        if not is_p256_spki(spki) or key_id(spki) != parts[0].lower():
            raise ReleaseError("metadata key entry is not P-256 or does not match its key id")
        trust.metadata_keys[parts[0].lower()] = parts[1]
    return trust


# ------------------------------------------------------------------------------------ communication trust anchor
COMM_CA_NAME = "netvoice-comm-ca.pem"
COMM_DENIED_NAME = "netvoice-comm-denied-keys.txt"
RELEASE_BUILD_CONFIG = ANDROID_DIR / "app" / "build" / "generated" / "source" / "buildConfig" / "release" / "com" / \
    "netvoice" / "app" / "BuildConfig.java"
_PEM_CERTIFICATE = re.compile(rb"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.S)
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


def comm_ca_certificates(path: Path = TRUST_DIR / COMM_CA_NAME) -> list[bytes]:
    """DER bytes of the NetVoice Communication CA certificate(s) that official 1.5.0+ builds trust (public data)."""
    if not path.is_file():
        raise ReleaseError(f"{path.name} is missing from release/trust: the owner creates the Communication CA once "
                           "with server/certificates.py create-ca (documentation/DEPLOYMENT.md)")
    data = path.read_bytes()
    if any(marker in data for marker in PRIVATE_KEY_MARKERS):
        raise ReleaseError(f"{path.name} contains a private key; only the CA certificate belongs in release/trust")
    blocks = _PEM_CERTIFICATE.findall(data)
    if not blocks:
        raise ReleaseError(f"{path.name} holds no PEM certificate")
    return [base64.b64decode(b"".join(block.split()), validate=True) for block in blocks]


def comm_ca_field(certificates: list[bytes]) -> str:
    """The BuildConfig.COMM_CA_CERTIFICATES value the Gradle build derives from these certificates."""
    return ";".join(base64.b64encode(der).decode("ascii") for der in certificates)


def comm_denied_keys(path: Path = TRUST_DIR / COMM_DENIED_NAME) -> list[str]:
    """Withdrawn communication public keys (lowercase hex SHA-256 of the DER SubjectPublicKeyInfo, as printed by
    server/certificates.py inspect) in file order without repeats. An absent file withdraws nothing. The rules match
    the Gradle build, which refuses any malformed line."""
    if not path.is_file():
        return []
    keys: list[str] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        value = line.split("#", 1)[0].strip()
        if not value:
            continue
        if not _SHA256_HEX.fullmatch(value):
            raise ReleaseError(f"{path.name} line {number} is not a lowercase 64-digit hexadecimal SHA-256 value")
        if value not in keys:
            keys.append(value)
    return keys


def compiled_field(name: str, build_config: Path = RELEASE_BUILD_CONFIG) -> str:
    """A String field compiled into the last release build's BuildConfig."""
    if not build_config.is_file():
        raise ReleaseError("the release build left no generated BuildConfig.java to check")
    match = re.search(name + r'\s*=\s*"([^"]*)"', build_config.read_text(encoding="utf-8"))
    if match is None:
        raise ReleaseError(f"the release BuildConfig has no {name} field")
    return match.group(1)


def compiled_comm_ca(build_config: Path = RELEASE_BUILD_CONFIG) -> str:
    """The Communication CA field compiled into the last release build."""
    return compiled_field("COMM_CA_CERTIFICATES", build_config)


def compiled_comm_denied(build_config: Path = RELEASE_BUILD_CONFIG) -> list[str]:
    """The withdrawn communication keys compiled into the last release build."""
    return [key for key in compiled_field("COMM_DENIED_KEYS", build_config).split(";") if key]


def write_metadata_trust(spki_b64: str, trust_dir: Path = TRUST_DIR) -> str:
    spki = base64.b64decode(spki_b64, validate=True)
    if not is_p256_spki(spki):
        raise ReleaseError("metadata public key is not P-256")
    kid = key_id(spki)
    body = base64.encodebytes(spki).decode("ascii").strip()
    (trust_dir / "metadata-public-keys.txt").write_text(
        "# Release-metadata verification keys: <key id = lowercase hex SHA-256 of the DER SubjectPublicKeyInfo>\n"
        "# <base64 SubjectPublicKeyInfo>. EC P-256 public keys only (never private keys). Compiled into the app as\n"
        "# BuildConfig.UPDATE_METADATA_KEYS. Add a second line before rotating to a new metadata key.\n"
        "#\n# netvoice-metadata (ECDSA P-256), keystore netvoice-metadata.p12.\n"
        f"{kid} {spki_b64}\n",
        encoding="utf-8", newline="\n",
    )
    (trust_dir / "netvoice-metadata-public-key.pem").write_text(
        f"-----BEGIN PUBLIC KEY-----\n{body}\n-----END PUBLIC KEY-----\n", encoding="ascii", newline="\n",
    )
    return kid


# ---------------------------------------------------------------------------------------------- metadata
def build_metadata(target: Target, *, apk_size: int, apk_sha256: str, min_sdk: int, signing_cert: str,
                   notes: str, published_at: datetime | None = None) -> bytes:
    published = (published_at or datetime.now(timezone.utc)).replace(microsecond=0)
    document = {
        "schema_version": SCHEMA_VERSION,
        "channel": target.channel,
        "package_name": PACKAGE,
        "version_name": target.version_name,
        "version_code": target.version_code,
        "min_sdk": min_sdk,
        "apk_url": apk_url(target.tag),
        "apk_size": apk_size,
        "apk_sha256": apk_sha256,
        "signing_cert_sha256": signing_cert,
        "published_at": published.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "release_notes": notes.strip(),
    }
    data = (json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    if len(data) > MAX_METADATA_BYTES:
        raise ReleaseError("version.json exceeds the updater's size limit")
    return data


def _integer(document: dict, name: str) -> int:
    value = document.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReleaseError(f"version.json: missing or non-integer field {name}")
    return value


def _text(document: dict, name: str) -> str:
    value = document.get(name)
    if not isinstance(value, str):
        raise ReleaseError(f"version.json: missing or non-text field {name}")
    return value


def validate_metadata(data: bytes, channel: str, trust: Trust) -> dict:
    """Mirror of the app's VersionMetadata.parse: raises ReleaseError for anything the app would reject."""
    if len(data) > MAX_METADATA_BYTES:
        raise ReleaseError("version.json is too large")
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ReleaseError(f"version.json is not valid JSON: {error}") from None
    if not isinstance(document, dict):
        raise ReleaseError("version.json is not a JSON object")
    if _integer(document, "schema_version") != SCHEMA_VERSION:
        raise ReleaseError("unsupported schema_version")
    if _text(document, "channel") != channel:
        raise ReleaseError(f"version.json is for the {document['channel']} channel, expected {channel}")
    if _text(document, "package_name") != PACKAGE:
        raise ReleaseError("wrong package_name")
    code = _integer(document, "version_code")
    if not 1 <= code <= MAX_VERSION_CODE:
        raise ReleaseError("version_code out of range")
    name = _text(document, "version_name")
    if not VERSION_NAME.match(name) or (channel == "stable" and "-" in name):
        raise ReleaseError("version_name is malformed for this channel")
    if not 1 <= _integer(document, "min_sdk") <= 1000:
        raise ReleaseError("min_sdk out of range")
    if not APK_URL.match(_text(document, "apk_url")):
        raise ReleaseError("apk_url is not this repository's version-specific netvoice.apk")
    size = _integer(document, "apk_size")
    if not 1 <= size <= MAX_APK_BYTES:
        raise ReleaseError("apk_size out of range")
    if not SHA256_HEX.match(_text(document, "apk_sha256")):
        raise ReleaseError("apk_sha256 is malformed")
    certificate = _text(document, "signing_cert_sha256")
    if not SHA256_HEX.match(certificate) or certificate not in trust.certificates:
        raise ReleaseError("signing_cert_sha256 is not a trusted APK certificate")
    try:
        datetime.strptime(_text(document, "published_at"), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise ReleaseError("published_at is not an ISO-8601 UTC instant") from None
    if len(_text(document, "release_notes")) > MAX_RELEASE_NOTES:
        raise ReleaseError("release_notes is too long")
    return document


def tag_of_apk_url(url: str) -> str:
    match = APK_URL.match(url)
    if not match:
        raise ReleaseError("apk_url is not an official asset URL")
    return match.group(1)


# ---------------------------------------------------------------------------------------------- signatures
def signature_document(kid: str, signature_b64: str) -> bytes:
    document = {
        "format": SIGNATURE_FORMAT, "version": 1, "algorithm": SIGNATURE_ALGORITHM, "key_id": kid, "signature": signature_b64,
    }
    return (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8")


def parse_signature_document(data: bytes) -> tuple[str, str]:
    if len(data) > MAX_SIGNATURE_BYTES:
        raise ReleaseError("version.json.sig is too large")
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ReleaseError("version.json.sig is not valid JSON") from None
    if not isinstance(document, dict) or document.get("format") != SIGNATURE_FORMAT or document.get("version") != 1:
        raise ReleaseError("unknown signature format")
    if document.get("algorithm") != SIGNATURE_ALGORITHM:
        raise ReleaseError("unsupported signature algorithm")
    kid, signature = document.get("key_id"), document.get("signature")
    if not isinstance(kid, str) or not isinstance(signature, str) or not signature:
        raise ReleaseError("signature document lacks key_id or signature")
    try:
        der = base64.b64decode(signature, validate=True)
    except ValueError:
        raise ReleaseError("signature is not base64") from None
    if not 1 <= len(der) <= 80:
        raise ReleaseError("signature has an invalid length")
    return kid.lower(), signature


# ---------------------------------------------------------------------------------------------- checksums
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_sums(directory: Path, names: list[str]) -> Path:
    lines = [f"{sha256_file(directory / name)}  {name}\n" for name in names]
    path = directory / SUMS_NAME
    path.write_text("".join(lines), encoding="ascii", newline="\n")
    return path


def check_sums(directory: Path) -> list[str]:
    """Returns the verified file names; raises when any entry is missing or differs."""
    checked = []
    for line in (directory / SUMS_NAME).read_text(encoding="ascii").splitlines():
        if not line.strip():
            continue
        match = re.match(r"^([0-9a-f]{64}) [ *](.+)$", line)
        if not match:
            raise ReleaseError(f"malformed line in {SUMS_NAME}")
        expected, name = match.groups()
        if "/" in name or "\\" in name or name.startswith("."):
            raise ReleaseError(f"{SUMS_NAME} names a file outside the release directory")
        if not (directory / name).is_file() or sha256_file(directory / name) != expected:
            raise ReleaseError(f"checksum mismatch for {name}")
        checked.append(name)
    return checked


# ---------------------------------------------------------------------------------------------- external tools
def _executable(name: str) -> str:
    return name + (".bat" if os.name == "nt" and name in ("apksigner", "gradlew") else ".exe" if os.name == "nt" else "")


def find_java() -> Path:
    home = os.environ.get("JAVA_HOME")
    candidates = [Path(home) / "bin" / ("java.exe" if os.name == "nt" else "java")] if home else []
    found = shutil.which("java")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ReleaseError("Java (JDK 17 or newer) not found: set JAVA_HOME")


def find_build_tools() -> Path:
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if not sdk and (ANDROID_DIR / "local.properties").is_file():
        for line in (ANDROID_DIR / "local.properties").read_text(encoding="utf-8").splitlines():
            if line.startswith("sdk.dir="):
                sdk = line.split("=", 1)[1].replace("\\:", ":").replace("\\\\", "\\")
    if not sdk:
        raise ReleaseError("Android SDK not found: set ANDROID_HOME")
    tools_dir = Path(sdk) / "build-tools"
    requested = os.environ.get("NETVOICE_BUILD_TOOLS_VERSION")
    if requested:
        if not re.fullmatch(r"\d+\.\d+\.\d+", requested):
            raise ReleaseError("NETVOICE_BUILD_TOOLS_VERSION must be a numeric SDK revision (e.g. 37.0.0)")
        tools = tools_dir / requested
        if not all((tools / _executable(name)).is_file() for name in ("apksigner", "aapt2")):
            raise ReleaseError(f"Android build-tools {requested} with apksigner and aapt2 not found")
        return tools
    versions = sorted((p for p in tools_dir.glob("*") if (p / _executable("apksigner")).is_file()),
                      key=lambda p: [int(x) if x.isdigit() else 0 for x in re.split(r"[.-]", p.name)])
    if not versions:
        raise ReleaseError("Android build-tools with apksigner not found")
    return versions[-1]


def run(command: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None, capture: bool = True) -> str:
    result = subprocess.run(command, env=env, cwd=cwd, text=True, encoding="utf-8", errors="replace",
                            stdout=subprocess.PIPE if capture else None, stderr=subprocess.STDOUT if capture else None)
    if result.returncode != 0:
        tail = (result.stdout or "")[-2000:] if capture else ""
        raise ReleaseError(f"command failed ({result.returncode}): {Path(command[0]).name} {command[1] if len(command) > 1 else ''}\n{tail}")
    return result.stdout or ""


def public_env() -> dict[str, str]:
    """The caller's environment without any NetVoice secret."""
    return {k: v for k, v in os.environ.items() if not (k.startswith("NETVOICE_") and "PASSWORD" in k)}


def java_tool(args: list[str], secrets: dict[str, str] | None = None) -> str:
    env = public_env()
    env.update(secrets or {})
    return run([str(find_java()), str(TOOLS / "NetVoiceRelease.java"), *args], env=env).strip()


def verify_signature(metadata_path: Path, signature_path: Path, trust: Trust) -> str:
    """Verifies version.json.sig with the trust file's public key; returns the key id."""
    kid, signature = parse_signature_document(signature_path.read_bytes())
    spki = trust.metadata_keys.get(kid)
    if spki is None:
        raise ReleaseError(f"version.json.sig is signed by key {kid}, which is not in release/trust")
    env = public_env()
    result = subprocess.run([str(find_java()), str(TOOLS / "NetVoiceRelease.java"), "verify", "--spki", spki,
                             "--signature", signature, "--in", str(metadata_path)],
                            env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode != 0 or result.stdout.strip() != "valid":
        raise ReleaseError("version.json.sig does not verify against the trusted metadata key")
    return kid


@dataclass
class ApkSigning:
    schemes: dict[str, bool]
    signers: list[str]


# Official APKs must verify with both schemes: v2 (whole-file signature, Android 7+) and v3 (adds signing-key
# rotation, Android 9+). Gradle does not add v3 unless it is enabled explicitly (see DECISIONS.md, D-UPD-16).
REQUIRED_SCHEMES = ("v2", "v3")


def parse_apksigner(output: str) -> ApkSigning:
    schemes = {m.group(1): m.group(2) == "true" for m in re.finditer(r"Verified using (v[\d.]+) scheme[^:]*: (true|false)", output)}
    # Build Tools 37 labels signers by scheme instead of numbering them. Hash the verified certificate bytes.
    counts = re.findall(r"^Number of signers: (\d+)$", output, re.MULTILINE)
    certificates = re.findall(r"^-----BEGIN CERTIFICATE-----\n([A-Za-z0-9+/=\n]+)\n-----END CERTIFICATE-----$",
                              output, re.MULTILINE)
    if counts != [str(len(certificates))] or not certificates:
        raise ReleaseError("apksigner did not report one PEM certificate for each signer")
    try:
        signers = [hashlib.sha256(base64.b64decode("".join(pem.splitlines()), validate=True)).hexdigest()
                   for pem in certificates]
    except ValueError as exc:
        raise ReleaseError("apksigner reported an invalid PEM certificate") from exc
    return ApkSigning(schemes, signers)


def apk_signing(apk: Path, min_sdk: int | None = None) -> ApkSigning:
    """Runs `apksigner verify`; min_sdk is only for test archives without a compiled AndroidManifest.xml."""
    extra = ["--min-sdk-version", str(min_sdk)] if min_sdk else []
    out = run([str(find_build_tools() / _executable("apksigner")), "verify", "--verbose", "--print-certs-pem", *extra, str(apk)],
              env=public_env())
    return parse_apksigner(out)


def require_signature_schemes(signing: ApkSigning, what: str = APK_NAME) -> None:
    missing = [scheme for scheme in REQUIRED_SCHEMES if not signing.schemes.get(scheme)]
    if missing:
        found = ", ".join(f"{k}={'true' if v else 'false'}" for k, v in sorted(signing.schemes.items())) or "no scheme reported"
        raise ReleaseError(f"{what} is not verified with APK Signature Scheme {' and '.join(missing)} ({found})")


def apk_badging(apk: Path) -> dict[str, str]:
    out = run([str(find_build_tools() / _executable("aapt2")), "dump", "badging", str(apk)], env=public_env())
    package = re.search(r"package: name='([^']+)' versionCode='(\d+)' versionName='([^']*)'", out)
    min_sdk = re.search(r"(?:minSdkVersion|sdkVersion):'(\d+)'", out)
    target = re.search(r"targetSdkVersion:'(\d+)'", out)
    if not package or not min_sdk:
        raise ReleaseError("aapt2 could not read the APK's package information")
    return {"package": package.group(1), "version_code": package.group(2), "version_name": package.group(3),
            "min_sdk": min_sdk.group(1), "target_sdk": target.group(1) if target else ""}


# ---------------------------------------------------------------------------------------------- secret scanning
def scan_for_secrets(paths: list[Path], secrets: list[str] | None = None) -> list[str]:
    """Reports (by file name only) private keys, keystores or any given secret string inside the files."""
    findings = []
    needles = []
    for secret in secrets or []:
        if len(secret) >= 4:
            needles += [secret.encode("utf-8"), secret.encode("utf-16-le")]
    for path in paths:
        if path.suffix.lower() in SECRET_FILE_SUFFIXES:
            findings.append(f"{path.name}: keystore or private-key file")
            continue
        data = path.read_bytes()
        if any(marker in data for marker in PRIVATE_KEY_MARKERS):
            findings.append(f"{path.name}: contains a private-key block")
        if any(needle in data for needle in needles):
            findings.append(f"{path.name}: contains a signing password")
        if path.suffix.lower() == ".apk":
            with zipfile.ZipFile(path) as archive:
                for entry in archive.infolist():
                    if entry.filename.lower().endswith(SECRET_FILE_SUFFIXES):
                        findings.append(f"{path.name}: contains {entry.filename}")
                    content = archive.read(entry)
                    if any(marker in content for marker in PRIVATE_KEY_MARKERS):
                        findings.append(f"{path.name}: {entry.filename} contains a private-key block")
                    if any(needle in content for needle in needles):
                        findings.append(f"{path.name}: {entry.filename} contains a signing password")
    return findings


# ---------------------------------------------------------------------------------------------- full verification
def verify_release_dir(directory: Path, channel: str, tag: str, trust: Trust | None = None,
                       check_apk_tools: bool = True) -> list[str]:
    """Independently re-verifies prepared or downloaded artifacts. Returns human-readable passed checks."""
    trust = trust or load_trust()
    passed = []
    for name in (APK_NAME, METADATA_NAME, SIGNATURE_NAME, SUMS_NAME):
        if not (directory / name).is_file():
            raise ReleaseError(f"{name} is missing from {directory}")
    checked = check_sums(directory)
    for required in (APK_NAME, METADATA_NAME, SIGNATURE_NAME):
        if required not in checked:
            raise ReleaseError(f"{SUMS_NAME} does not cover {required}")
    passed.append(f"SHA256SUMS.txt matches {', '.join(checked)}")
    kid = verify_signature(directory / METADATA_NAME, directory / SIGNATURE_NAME, trust)
    passed.append(f"version.json.sig verifies with trusted metadata key {kid}")
    metadata = validate_metadata((directory / METADATA_NAME).read_bytes(), channel, trust)
    passed.append(f"version.json satisfies the app's metadata rules for the {channel} channel")
    if tag_of_apk_url(metadata["apk_url"]) != tag:
        raise ReleaseError(f"version.json points to tag {tag_of_apk_url(metadata['apk_url'])}, expected {tag}")
    apk = directory / APK_NAME
    if apk.stat().st_size != metadata["apk_size"] or sha256_file(apk) != metadata["apk_sha256"]:
        raise ReleaseError("netvoice.apk does not match apk_size/apk_sha256 in version.json")
    passed.append(f"netvoice.apk size {metadata['apk_size']} and SHA-256 {metadata['apk_sha256']} match version.json")
    if check_apk_tools:
        signing = apk_signing(apk)
        if len(signing.signers) != 1 or signing.signers[0] != metadata["signing_cert_sha256"]:
            raise ReleaseError("netvoice.apk is not signed by exactly the certificate named in version.json")
        if signing.signers[0] not in trust.certificates:
            raise ReleaseError("netvoice.apk signer is not a trusted certificate")
        require_signature_schemes(signing)
        passed.append(f"apksigner: v2+v3 verified, single signer {signing.signers[0]}")
        badging = apk_badging(apk)
        expected = {"package": PACKAGE, "version_code": str(metadata["version_code"]),
                    "version_name": metadata["version_name"], "min_sdk": str(metadata["min_sdk"])}
        for key, value in expected.items():
            if badging[key] != value:
                raise ReleaseError(f"APK {key} is {badging[key]}, version.json says {value}")
        passed.append(f"aapt2: {badging['package']} {badging['version_name']} ({badging['version_code']}), "
                      f"minSdk {badging['min_sdk']}, targetSdk {badging['target_sdk']}")
    findings = scan_for_secrets([p for p in directory.iterdir() if p.is_file()])
    if findings:
        raise ReleaseError("secret material found: " + "; ".join(findings))
    passed.append("no keystore, private key or private-key block in the artifacts")
    return passed


def git_state(own_outputs: Iterable[Path] = ()) -> tuple[str, list[str]]:
    """Returns HEAD and the paths `git status` reports, except the release files this run has just written."""
    ignored = {Path(p).resolve() for p in own_outputs}
    try:
        commit = run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], env=public_env()).strip()
        status = run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=all"], env=public_env())
    except (ReleaseError, FileNotFoundError):
        return "unknown", []
    dirty = [line[3:] for line in status.splitlines() if line and (ROOT / line[3:]).resolve() not in ignored]
    return commit, dirty


def eprint(*parts: object) -> None:
    print(*parts, file=sys.stderr, flush=True)
