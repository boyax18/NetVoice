#!/usr/bin/env python3
"""Prepare NetVoice release artifacts locally. Nothing is pushed, uploaded or published.

Commands (run from the repository root):

  python release/tools/prepare_release.py check  --plan release/plans/1.4.0.json
      Validates the plan, trust anchors and tools. Needs no passwords.

  python release/tools/prepare_release.py build  --plan release/plans/1.4.0.json [--only NAME]
      Asks for the signing passwords in this terminal (not echoed), then for every target: runs the regression
      tests once, builds the production-signed APK, verifies APK signing and metadata, writes netvoice.apk,
      version.json, version.json.sig, SHA256SUMS.txt and RELEASE_NOTES.md, and re-verifies them from disk.

  python release/tools/prepare_release.py verify DIR --channel stable --tag v1.4.0
      Re-verifies prepared or downloaded artifacts with the public trust anchors only. Needs no passwords.

  python release/tools/prepare_release.py keys [--keystore FILE] [--metadata-keystore FILE]
      Asks for the keystore passwords and confirms that the keystores (for example backup copies) hold the trusted
      APK certificate and metadata key. On the first run it exports the metadata PUBLIC key to release/trust/.

Passwords are typed into a PowerShell or Command Prompt window through getpass and handed only to the Gradle and Java child processes
through their environment. They are never printed, logged, written to disk or placed on a command line.
"""

from __future__ import annotations

import argparse
import getpass
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import releaselib as rl  # noqa: E402

DEFAULT_KEYSTORE = Path.home() / ".netvoice-signing" / "netvoice-release.jks"
DEFAULT_METADATA_KEYSTORE = Path.home() / ".netvoice-signing" / "netvoice-metadata.p12"


def say(text: str = "") -> None:
    print(text, flush=True)


def interactive_console() -> bool:
    """True only for a real terminal. On Windows, NUL claims isatty() and getpass reads the console directly,
    so the standard-input handle must also be an actual console (PowerShell, Command Prompt, Windows Terminal)."""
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


def ask_secret(prompt: str, allow_blank: bool = False) -> str:
    """Passwords are only ever typed by the owner into this terminal; they are not read from files or variables."""
    if not interactive_console():
        raise rl.ReleaseError("passwords must be typed in an interactive PowerShell or Command Prompt window "
                              "(not Git Bash/mintty, a pipe or a redirected input)")
    value = getpass.getpass(f"  {prompt}")
    if not value and not allow_blank:
        raise rl.ReleaseError("empty password")
    return value


def tools_check(plan: list[rl.Target]) -> list[str]:
    notes = []
    notes.append(f"Java: {rl.find_java()}")
    notes.append(f"Android build-tools: {rl.find_build_tools()}")
    if not (rl.ANDROID_DIR / ("gradlew.bat" if os.name == "nt" else "gradlew")).is_file():
        raise rl.ReleaseError("android/gradlew not found")
    problems = []
    for target in plan:
        problems += [f"{target.label}: {p}" for p in rl.validate_target(target)]
    if problems:
        raise rl.ReleaseError("plan problems:\n  - " + "\n  - ".join(problems))
    trust = rl.load_trust()
    if not trust.certificates:
        raise rl.ReleaseError("release/trust/apk-signing-certificates.txt has no fingerprint")
    notes.append(f"Trusted APK certificate(s): {', '.join(sorted(trust.certificates))}")
    notes.append("Trusted metadata key(s): " + (", ".join(sorted(trust.metadata_keys)) or
                                                 "none yet (created from netvoice-metadata.p12 during build)"))
    return notes


def establish_trust(apk_keystore: Path, alias: str, metadata_keystore: Path, metadata_alias: str,
                    secrets: dict[str, str]) -> rl.Trust:
    """Confirms the APK certificate with the password-verified keystore and exports or checks the metadata key."""
    trust = rl.load_trust()
    certificate = rl.java_tool(["apk-certificate", "--keystore", str(apk_keystore), "--alias", alias],
                               {"NETVOICE_KEYSTORE_PASSWORD": secrets["NETVOICE_KEYSTORE_PASSWORD"]})
    if certificate not in trust.certificates:
        raise rl.ReleaseError(f"the keystore certificate {certificate} is not listed in release/trust/apk-signing-certificates.txt")
    say(f"  APK keystore integrity verified; certificate {certificate} is trusted.")
    line = rl.java_tool(["metadata-public-key", "--keystore", str(metadata_keystore), "--alias", metadata_alias],
                        {"NETVOICE_METADATA_PASSWORD": secrets["NETVOICE_METADATA_PASSWORD"]})
    kid, spki = line.split()
    if not trust.metadata_keys:
        rl.write_metadata_trust(spki)
        say(f"  Exported the metadata PUBLIC key to release/trust/ (key id {kid}). Commit these public files.")
        trust = rl.load_trust()
    elif kid not in trust.metadata_keys:
        raise rl.ReleaseError(f"netvoice-metadata.p12 holds key {kid}, which is not in release/trust/metadata-public-keys.txt")
    else:
        say(f"  Metadata keystore integrity verified; key {kid} is trusted.")
    return trust


def run_regression_tests() -> list[str]:
    env = rl.public_env()
    python = sys.executable
    gradlew = rl.ANDROID_DIR / ("gradlew.bat" if os.name == "nt" else "gradlew")
    say("\n[tests] Python server tests")
    rl.run([python, "-m", "unittest", "discover", "-s", str(rl.ROOT / "server" / "tests")], env=env, cwd=rl.ROOT, capture=False)
    say("[tests] Release tool tests")
    rl.run([python, "-m", "unittest", "discover", "-s", str(rl.TOOLS / "tests")], env=env, cwd=rl.ROOT, capture=False)
    say("[tests] Android JVM unit tests")
    rl.run([str(gradlew), "--no-daemon", "--console=plain", ":app:testDebugUnitTest"], env=env, cwd=rl.ANDROID_DIR, capture=False)
    return ["Python server tests passed", "Release tool tests passed", "Android JVM unit tests passed"]


def build_target(target: rl.Target, trust: rl.Trust, keystore: Path, alias: str, metadata_keystore: Path,
                 metadata_alias: str, secrets: dict[str, str], tests: list[str]) -> list[str]:
    say(f"\n[build] {target.label}: versionCode {target.version_code}, tag {target.tag}")
    gradlew = rl.ANDROID_DIR / ("gradlew.bat" if os.name == "nt" else "gradlew")
    env = rl.public_env()
    env.update({
        "NETVOICE_KEYSTORE_FILE": str(keystore),
        "NETVOICE_KEY_ALIAS": alias,
        "NETVOICE_KEYSTORE_PASSWORD": secrets["NETVOICE_KEYSTORE_PASSWORD"],
        "NETVOICE_KEY_PASSWORD": secrets["NETVOICE_KEY_PASSWORD"],
    })
    rl.run([str(gradlew), "--no-daemon", "--console=plain", "clean", ":app:assembleRelease",
            f"-Pnetvoice.versionCode={target.version_code}", f"-Pnetvoice.versionName={target.version_name}",
            f"-Pnetvoice.updateChannel={target.channel}"], env=env, cwd=rl.ANDROID_DIR, capture=False)
    built = rl.ANDROID_DIR / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
    if not built.is_file():
        raise rl.ReleaseError("Gradle did not produce a signed app-release.apk")

    signing = rl.apk_signing(built)
    if len(signing.signers) != 1 or signing.signers[0] not in trust.certificates:
        raise rl.ReleaseError("the built APK is not signed by exactly one trusted certificate")
    if not (signing.schemes.get("v2") and signing.schemes.get("v3")):
        raise rl.ReleaseError("the built APK lacks verified v2 and v3 signatures")
    badging = rl.apk_badging(built)
    if (badging["package"], badging["version_code"], badging["version_name"]) != \
            (rl.PACKAGE, str(target.version_code), target.version_name):
        raise rl.ReleaseError(f"the built APK identity {badging} does not match the plan")

    target.output.mkdir(parents=True, exist_ok=True)
    for name in (rl.APK_NAME, rl.METADATA_NAME, rl.SIGNATURE_NAME, rl.SUMS_NAME, rl.NOTES_NAME, rl.REPORT_NAME):
        (target.output / name).unlink(missing_ok=True)
    apk = target.output / rl.APK_NAME
    shutil.copyfile(built, apk)
    notes = target.notes.read_text(encoding="utf-8").strip()
    metadata = rl.build_metadata(target, apk_size=apk.stat().st_size, apk_sha256=rl.sha256_file(apk),
                                 min_sdk=int(badging["min_sdk"]), signing_cert=signing.signers[0], notes=notes)
    (target.output / rl.METADATA_NAME).write_bytes(metadata)
    kid = next(iter(trust.metadata_keys))
    signature = rl.java_tool(["sign", "--keystore", str(metadata_keystore), "--alias", metadata_alias,
                              "--in", str(target.output / rl.METADATA_NAME)],
                             {"NETVOICE_METADATA_PASSWORD": secrets["NETVOICE_METADATA_PASSWORD"]})
    (target.output / rl.SIGNATURE_NAME).write_bytes(rl.signature_document(kid, signature))
    title = f"NetVoice {target.version_name}" + (" (update test, not a stable release)" if target.channel == "test" else "")
    (target.output / rl.NOTES_NAME).write_text(f"# {title}\n\n{notes}\n", encoding="utf-8", newline="\n")
    rl.write_sums(target.output, [rl.APK_NAME, rl.METADATA_NAME, rl.SIGNATURE_NAME, rl.NOTES_NAME])

    passed = rl.verify_release_dir(target.output, target.channel, target.tag, trust)
    findings = rl.scan_for_secrets([p for p in target.output.iterdir() if p.is_file()], list(secrets.values()))
    if findings:
        raise rl.ReleaseError("secret material found in the artifacts: " + "; ".join(findings))
    passed.append("no signing password appears in any artifact or inside the APK")
    commit, dirty = rl.git_state()
    report = [
        f"NetVoice release preparation report — {title}",
        f"Prepared (UTC): {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"Source commit: {commit}" + (" (working tree had uncommitted changes)" if dirty else ""),
        f"Channel: {target.channel}    Tag: {target.tag}",
        f"Version: {target.version_name} (versionCode {target.version_code})",
        f"APK: {rl.APK_NAME}  {apk.stat().st_size} bytes  SHA-256 {rl.sha256_file(apk)}",
        f"Version-specific download: {rl.apk_url(target.tag)}",
        "", "Checks passed:", *[f"  - {line}" for line in tests + passed],
        "", "Not performed here: physical installation and update on a phone (see documentation/RELEASE.md).",
    ]
    (target.output / rl.REPORT_NAME).write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
    for line in passed:
        say(f"  ok  {line}")
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "build", "keys"):
        p = sub.add_parser(name)
        if name != "keys":
            p.add_argument("--plan", type=Path, required=True)
        p.add_argument("--keystore", type=Path, default=DEFAULT_KEYSTORE)
        p.add_argument("--alias", default="netvoice")
        p.add_argument("--metadata-keystore", type=Path, default=DEFAULT_METADATA_KEYSTORE)
        p.add_argument("--metadata-alias", default="netvoice-metadata")
        if name == "build":
            p.add_argument("--only", help="build only the target with this name")
        elif name == "check":
            p.add_argument("--skip-keystores", action="store_true",
                           help="do not require the keystore files (CI validation, where no private key exists)")
    v = sub.add_parser("verify")
    v.add_argument("directory", type=Path)
    v.add_argument("--channel", choices=rl.CHANNELS, required=True)
    v.add_argument("--tag", required=True)
    args = parser.parse_args()

    try:
        if args.command == "verify":
            for line in rl.verify_release_dir(args.directory.resolve(), args.channel, args.tag):
                say(f"ok  {line}")
            say("VERIFIED")
            return 0

        if args.command == "keys":
            for keystore in (args.keystore, args.metadata_keystore):
                if not keystore.is_file():
                    raise rl.ReleaseError(f"keystore not found: {keystore}")
            say("Enter the keystore passwords (input is hidden and never stored):")
            secrets = {
                "NETVOICE_KEYSTORE_PASSWORD": ask_secret(f"APK keystore password ({args.keystore.name}): "),
                "NETVOICE_METADATA_PASSWORD": ask_secret(f"Metadata keystore password ({args.metadata_keystore.name}): "),
            }
            establish_trust(args.keystore, args.alias, args.metadata_keystore, args.metadata_alias, secrets)
            secrets.clear()
            say("KEYS VERIFIED against release/trust (nothing was built or published)")
            return 0

        plan = rl.load_plan(args.plan.resolve())
        say("[check] " + "\n[check] ".join(tools_check(plan)))
        for keystore in (args.keystore, args.metadata_keystore):
            if args.command == "check" and args.skip_keystores:
                continue
            if not keystore.is_file():
                raise rl.ReleaseError(f"keystore not found: {keystore}")
            say(f"[check] Keystore present (not opened): {keystore}")
        if args.command == "check":
            say("CHECK PASSED (no passwords were requested)")
            return 0

        if args.only:
            plan = [t for t in plan if t.name == args.only]
            if not plan:
                raise rl.ReleaseError(f"no target named {args.only}")
        say("\nEnter the signing passwords (input is hidden and never stored):")
        secrets = {"NETVOICE_KEYSTORE_PASSWORD": ask_secret(f"APK keystore password ({args.keystore.name}): ")}
        key_password = ask_secret("APK key password [Enter = same as keystore]: ", allow_blank=True)
        secrets["NETVOICE_KEY_PASSWORD"] = key_password or secrets["NETVOICE_KEYSTORE_PASSWORD"]
        secrets["NETVOICE_METADATA_PASSWORD"] = ask_secret(f"Metadata keystore password ({args.metadata_keystore.name}): ")

        say("\n[trust]")
        trust = establish_trust(args.keystore, args.alias, args.metadata_keystore, args.metadata_alias, secrets)
        tests = run_regression_tests()
        for target in plan:
            build_target(target, trust, args.keystore, args.alias, args.metadata_keystore, args.metadata_alias, secrets, tests)
        secrets.clear()
        say("\nPREPARED (local only; nothing was pushed, uploaded or published):")
        for target in plan:
            say(f"  {target.label}: {target.output.relative_to(rl.ROOT)}")
        say("Next: follow documentation/RELEASE.md for owner-only publication.")
        return 0
    except rl.ReleaseError as error:
        rl.eprint(f"\nRELEASE PREPARATION STOPPED: {error}")
        return 1
    except KeyboardInterrupt:
        rl.eprint("\nCancelled.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
