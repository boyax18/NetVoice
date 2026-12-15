"""Exercise NetVoice's updater on a fresh emulator with a disposable HTTPS release feed."""

from __future__ import annotations

import argparse
import base64
import http.server
import os
import re
import secrets
import ssl
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

import releaselib as rl


def build_fixtures(work: Path) -> str:
    gradle = rl.ANDROID_DIR / rl._executable("gradlew")
    outputs = rl.ANDROID_DIR / "app/build/outputs/apk"
    keytool = rl.find_java().with_name(rl._executable("keytool"))
    store = work / "emulator.p12"
    password = secrets.token_urlsafe(24)
    env = rl.public_env() | {"NETVOICE_EMULATOR_STOREPASS": password}
    for alias, key_options in [("apk", ["-keyalg", "RSA", "-keysize", "3072"]),
                               ("metadata", ["-keyalg", "EC", "-groupname", "secp256r1"])]:
        rl.run([str(keytool), "-genkeypair", *key_options, "-alias", alias, "-dname", "CN=NetVoice emulator fixture",
                "-validity", "1", "-storetype", "PKCS12", "-keystore", str(store),
                "-storepass:env", "NETVOICE_EMULATOR_STOREPASS"], env=env)

    apksigner = rl.find_build_tools() / rl._executable("apksigner")

    def sign(source: Path, name: str) -> str:
        apk = work / name
        rl.run([str(apksigner), "sign", "--ks", str(store), "--ks-key-alias", "apk",
                "--ks-pass", "env:NETVOICE_EMULATOR_STOREPASS", "--v1-signing-enabled", "false",
                "--v2-signing-enabled", "true", "--v3-signing-enabled", "true", "--v4-signing-enabled", "false",
                "--out", str(apk), str(source)], env=env)
        signing = rl.apk_signing(apk)
        rl.require_signature_schemes(signing, name)
        if len(signing.signers) != 1 or signing.signers[0] in rl.load_trust().certificates:
            raise rl.ReleaseError(f"{name} must have one disposable signer")
        return signing.signers[0]

    def build(version: int, *tasks: str) -> None:
        print(f"Building emulator fixture versionCode {version}", flush=True)
        rl.run([str(gradle), "--no-daemon", "--console=plain", f"-Pnetvoice.versionCode={version}",
                *tasks], cwd=rl.ANDROID_DIR, env=rl.public_env(), capture=False)

    build(10, ":app:assembleDebug")
    certificate = sign(outputs / "debug/app-debug.apk", rl.APK_NAME)
    build(9, ":app:assembleDebug", ":app:assembleDebugAndroidTest")
    if certificate != sign(outputs / "debug/app-debug.apk", "initial.apk") or certificate != sign(
            outputs / "androidTest/debug/app-debug-androidTest.apk", "instrumentation.apk"):
        raise rl.ReleaseError("Emulator APKs must share the same disposable signer")

    apk = work / rl.APK_NAME
    target = rl.Target("stable", "1.4.0", 10, "v1.4.0", work, work / rl.NOTES_NAME)
    metadata = work / rl.METADATA_NAME
    metadata.write_bytes(rl.build_metadata(target, apk_size=apk.stat().st_size, apk_sha256=rl.sha256_file(apk),
                                           min_sdk=26, signing_cert=certificate, notes="Emulator fixture"))
    args = ["--keystore", str(store), "--alias", "metadata"]
    child_env = {"NETVOICE_METADATA_PASSWORD": password}
    key_id, spki = rl.java_tool(["metadata-public-key", *args], child_env).split()
    signature = rl.java_tool(["sign", *args, "--in", str(metadata)], child_env)
    (work / rl.SIGNATURE_NAME).write_bytes(rl.signature_document(key_id, signature))
    return f"{key_id}:{spki}"


def fixture_server(work: Path, openssl: str) -> http.server.ThreadingHTTPServer:
    cert = work / "tls.pem"
    key = work / "tls.key"
    rl.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(cert)])
    release_path = urlsplit(rl.RELEASES).path
    asset_path = "/github-production-release-asset/emulator/"
    assets = {name: (work / name).read_bytes() for name in (rl.APK_NAME, rl.METADATA_NAME, rl.SIGNATURE_NAME)}

    class FixtureHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urlsplit(self.path)
            name = url.path.rsplit("/", 1)[-1]
            if url.path == f"{release_path}/latest/download/{rl.METADATA_NAME}":
                destination = f"{rl.RELEASES}/download/v1.4.0/{name}"
            elif name in assets and url.path == f"{release_path}/download/v1.4.0/{name}":
                destination = f"https://release-assets.githubusercontent.com{asset_path}{name}"
            elif name in assets and url.path == asset_path + name:
                data = assets[name]
                if url.query == "tampered=1":
                    data = bytes([data[0] ^ 1]) + data[1:]
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            else:
                self.send_error(404)
                return
            self.send_response(302)
            self.send_header("Location", destination)
            self.end_headers()

    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    return server


class Emulator:
    def __init__(self, serial: str):
        sdk = Path(os.environ.get("ANDROID_HOME") or os.environ["ANDROID_SDK_ROOT"])
        self.command = [str(sdk / "platform-tools" / rl._executable("adb")), "-s", serial]
        if not re.fullmatch(r"emulator-\d+", serial):
            raise rl.ReleaseError("The updater test requires an emulator serial")
        avd = self.adb("emu", "avd", "name").splitlines()[0]
        if avd not in {"NetVoice_CI", "NetVoice_Verification"} or self.installed_version() is not None:
            raise rl.ReleaseError("Use a fresh NetVoice_CI or NetVoice_Verification emulator without NetVoice installed")

    def adb(self, *args: str) -> str:
        return subprocess.check_output([*self.command, *args], text=True, encoding="utf-8", timeout=45).strip()

    def installed_version(self) -> int | None:
        package = self.adb("shell", "dumpsys", "package", rl.PACKAGE)
        version = re.search(r"\bversionCode=(\d+)\b", package)
        return int(version[1]) if version else None

    def find_control(self, label: str, packages: set[str]) -> tuple[int, int] | None:
        path = "/data/local/tmp/netvoice-window.xml"
        if path not in self.adb("shell", "uiautomator", "dump", path):
            return None
        tree = ET.fromstring(self.adb("exec-out", "cat", path))
        for node in tree.iter("node"):
            if node.get("text") == label and node.get("package") in packages:
                bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
                if bounds:
                    x1, y1, x2, y2 = map(int, bounds.groups())
                    return (x1 + x2) // 2, (y1 + y2) // 2
        return None

    def tap(self, control: tuple[int, int]) -> None:
        self.adb("shell", "input", "tap", *(str(coordinate) for coordinate in control))

    def test(self, work: Path, port: int, metadata_key: str) -> None:
        self.adb("install", "-g", str(work / "initial.apk"))
        self.adb("install", str(work / "instrumentation.apk"))
        self.adb("shell", "am", "start", "-W", "-a", "android.settings.MANAGE_UNKNOWN_APP_SOURCES",
                 "-d", f"package:{rl.PACKAGE}")
        settings = wait_until(lambda: self.find_control("Allow from this source", {"com.android.settings"}), 30)
        if not settings:
            raise rl.ReleaseError("The emulator did not show the per-app installation permission")
        self.tap(settings)
        self.adb("shell", "input", "keyevent", "KEYCODE_BACK")

        endpoint = f"tcp:{port}"
        self.adb("reverse", endpoint, endpoint)
        try:
            self.run_instrumentation(work, port, metadata_key)
        finally:
            self.adb("reverse", "--remove", endpoint)

    def run_instrumentation(self, work: Path, port: int, metadata_key: str) -> None:
        runner = f"{rl.PACKAGE}.test/{rl.PACKAGE}.update.EmulatorUpdateInstrumentation"
        log = work / "instrumentation.log"
        tls_certificate = base64.b64encode((work / "tls.pem").read_bytes()).decode("ascii")
        with log.open("wb") as output, subprocess.Popen(
                [*self.command, "shell", "am", "instrument", "-w", "-e", "port", str(port),
                 "-e", "metadataKey", metadata_key, "-e", "tlsCertificate", tls_certificate, runner],
                stdout=output, stderr=subprocess.STDOUT) as process:
            try:
                marker = "Waiting for Android installer confirmation"
                ready = wait_until(lambda: marker in log.read_text(encoding="utf-8") or process.poll() is not None, 90)
                if not ready or marker not in log.read_text(encoding="utf-8"):
                    raise rl.ReleaseError("The instrumented updater did not reach Android's installer")
                providers = {"com.google.android.packageinstaller", "com.android.packageinstaller",
                             "com.google.android.permissioncontroller", "com.android.permissioncontroller"}
                button = wait_until(lambda: self.find_control("Update", providers), 35)
                if not button or self.installed_version() != 9:
                    raise rl.ReleaseError("Android did not require confirmation while versionCode 9 was installed")
                self.tap(button)
                if not wait_until(lambda: self.installed_version() == 10, 45):
                    raise rl.ReleaseError("Android did not install versionCode 10 after confirmation")
                prefs = ET.fromstring(self.adb("exec-out", "run-as", rl.PACKAGE, "cat", "shared_prefs/netvoice.xml"))
                values = {node.get("name"): node.text for node in prefs.findall("string")}
                if values.get("username") != "Emulator Check" or values.get("host") != "192.0.2.10":
                    raise rl.ReleaseError("The in-place update did not retain the test settings")
                print("Android confirmed update 9 -> 10 and preserved the saved username and server address", flush=True)
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)
                print(log.read_text(encoding="utf-8", errors="replace"), end="", flush=True)


def wait_until(probe, seconds: int):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(1)
    return None


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--serial", required=True)
    cli.add_argument("--openssl", default="openssl")
    args = cli.parse_args()
    emulator = Emulator(args.serial)
    scratch = rl.ANDROID_DIR / ".gradle"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="emulator-update-", dir=scratch) as temp:
        work = Path(temp)
        metadata_key = build_fixtures(work)
        with fixture_server(work, args.openssl) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                emulator.test(work, server.server_port, metadata_key)
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    main()
