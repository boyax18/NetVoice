# NetVoice

**NetVoice: Offline Wi-Fi Walkie-Talkie Communication System** — push-to-talk voice between Android phones on a local Wi-Fi network, relayed by a Python server. It uses a native Kotlin Android app, TCP port 6000 for control, and UDP port 6001 for voice. No internet or cellular service is required.

## Status

See `documentation/IMPLEMENTATION_TRACKER.md` for task-by-task implementation and verification status (32 tasks) and `documentation/TEST_REPORT.md` for actual test results. The protocol is specified in `protocol/README.md`.

Server and Android **1.3.0** support invitations to people in a group or private call. Their conversation continues while the invitation is pending. If they accept during speech, the server waits for the affected transmissions to finish before it switches sessions. Calls to idle users start directly when the caller's floor is clear.

**NetVoice 1.4.0** adds automatic application updates and a permanent download page. The app checks the official GitHub release page (on start, before connecting, on demand, and in the background about every 15 minutes with internet). It verifies signed release information, the APK checksum, package and signing certificate, and installs only after the user confirms in Android's installer. Updates never need the NetVoice server, and voice still works without internet. New users install from **https://boyax18.github.io/NetVoice/** or its QR code (`release/qr/`). Releases are published manually by the owner (`documentation/RELEASE.md`); progress is tracked in `documentation/UPDATER_TRACKER.md`. Phones on 1.3.0 must reinstall once (see the user manual).

**NetVoice 1.5.0** (in preparation, not published) encrypts communication. The control channel on TCP 6000 uses TLS 1.3, or TLS 1.2 with ECDHE and AEAD suites. Voice on UDP 6001 uses AES-256-GCM, keyed through TLS (protocol 2). Phones accept only a server whose certificate comes from the NetVoice Communication CA compiled into the app and names the typed IP address. Nothing is sent before that check, and there is no plaintext fallback. This is transport encryption, not end-to-end: the server decrypts and re-encrypts voice, and usernames are not verified identities. App 1.5.0 needs server 1.5.0 and app 1.4.0 needs server 1.3.0, so the two are switched together in a coordinated cutover (`documentation/DEPLOYMENT.md` §5). Design: `documentation/SECURITY_ARCHITECTURE.md`; progress and evidence: `documentation/ENCRYPTION_TRACKER.md`.

Developed by Ronald C. Arias. NetVoice lets faculty and school personnel directly contact OJT trainees when classrooms need televisions, computers, equipment setup, troubleshooting or other technical help, reducing unnecessary visits to the computer laboratory.

**Background Listening** is off by default. Enable it in Android to keep listening on the LAN with the app minimized or the screen locked. The ongoing notification offers Mute, Unmute, Open NetVoice, and Disconnect. Local call invitations offer Accept and Decline where Android permits. See [the user manual](documentation/USER_MANUAL.md) and [verification status](documentation/TEST_REPORT.md#background-listening-and-connection-requests-2026-12-10).

## Documentation

| Document | Audience |
|---|---|
| `documentation/USER_MANUAL.md` | Staff and trainees using the app |
| `documentation/DEPLOYMENT.md` | Whoever sets up the router, laptop server, and phones |
| `documentation/ARCHITECTURE.md` | Technical overview of components, threads, and data flow |
| `protocol/README.md` | TCP/UDP protocol specification and test vectors |
| `documentation/DEMONSTRATION.md` | Step-by-step demonstration procedure |
| `documentation/LIMITATIONS.md` | Known limitations and verification gaps |
| `documentation/RELEASE.md` | Owner procedure: preparing, testing and publishing releases, website, rollback, key recovery |
| `documentation/UPDATER_TRACKER.md` | NetVoice 1.4.0 updater tasks UPD-01 … UPD-13 and their verification |
| `documentation/SECURITY_ARCHITECTURE.md` | NetVoice 1.5.0 threat model, encryption design, trust model, migration and limitations |
| `documentation/ENCRYPTION_TRACKER.md` | NetVoice 1.5.0 encryption tasks ENC-01 … ENC-18, verification evidence and owner actions |

## Workspace

- `android/` — Gradle Wrapper project and native Android app.
- `server/` — Python server, certificate tool (`certificates.py`), pinned dependency list and tests.
- `protocol/` — protocol specification, shared test vectors and capture tooling.
- `verification/` — independent Task 2 verification record (kept separately from the implementation).
- `documentation/` — scope, workflow, tracker, environment evidence, decisions, and test report.
- `release/` — official `netvoice.apk` with signed `version.json`, checksums and notes (once prepared); `tools/` release preparation; `trust/` public verification keys and certificate; `plans/`, `notes/`, `qr/`, and `archive/1.3.0/`.
- `website/` — static GitHub Pages download site.
- `.github/workflows/` — CI tests, manual Pages deployment, read-only release validation (no automatic publishing).

## Run the server

From the repository root (Python 3.11+, linked with a supported OpenSSL for deployment). The server needs `cryptography`, installed hash-checked into a virtual environment, and a TLS certificate. For development, `certificates.py dev` creates a disposable development CA and server certificate in an ignored folder; production certificates come from the owner's Communication CA (`documentation/DEPLOYMENT.md` §3):

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install --require-hashes -r server\requirements.txt
.venv\Scripts\python server\certificates.py dev --dir .netvoice-dev --ip <laptop-ip>
.venv\Scripts\python server\main.py --tls-cert .netvoice-dev\server.pem --tls-key .netvoice-dev\server.key
```

It listens on TCP 6000 and UDP 6001 on all IPv4 interfaces by default. On Windows, the console lists physical Wi-Fi and Ethernet addresses and updates the list when addresses change. Enter the address reachable from the phones. Options include `--groups "General,Staff,Trainees"`, `--floor session|global`, `--max-talk-seconds 60`, `--max-clients 64` and `--verbose`. Stop with Ctrl+C.

Simulated client for testing without a second phone (results are simulated, not physical-device evidence). It verifies the server's certificate against the CA given with `--ca`:

```powershell
.venv\Scripts\python server\sim_client.py --server <laptop-ip> --ca .netvoice-dev\dev-ca.pem --name Laptop --group 1 --listen 30 --record phone.wav
.venv\Scripts\python server\sim_client.py --server <laptop-ip> --ca .netvoice-dev\dev-ca.pem --name Laptop --group 1 --talk-tone 3
```

## Build and test

Android (from `android\`):

```powershell
.\gradlew.bat :app:testDebugUnitTest :app:assembleDebug     # debug build and JVM tests
```

To let a debug build trust a development server, add `-Pnetvoice.devCommCa=<absolute path to .netvoice-dev\dev-ca.pem>`. Without it, a debug build trusts only `release/trust/netvoice-comm-ca.pem`, and release builds refuse a development CA.

Debug APK: `android\app\build\outputs\apk\debug\app-debug.apk` (debug-signed, for development only). Official release builds are produced only by the release tool, which asks for the signing passwords in the terminal and signs with the production key. A plain `assembleRelease` without it is refused:

```powershell
.venv\Scripts\python release\tools\prepare_release.py check --plan release\plans\1.5.0.json   # no passwords
.venv\Scripts\python release\tools\prepare_release.py build --plan release\plans\1.5.0.json   # owner, in PowerShell
```

The result is `netvoice.apk` with `version.json`, `version.json.sig`, `SHA256SUMS.txt` and `RELEASE_NOTES.md`. The 1.5.0 plan writes them to the ignored folder `release\candidate\1.5.0`; they move into `release\` only when the server cutover is ready (`documentation/RELEASE.md`). A 1.5.0 release build also needs the owner's `release/trust/netvoice-comm-ca.pem`. NetVoice 1.3.0 is archived in `release/archive/1.3.0/`.

Python tests (from the repository root):

```powershell
.venv\Scripts\python -m unittest discover -s server\tests -v   # communication server (needs cryptography)
python -m unittest discover -s release\tools\tests -v   # release tooling, QR code and website
```

The Android SDK location is machine-local and must be set in `android\local.properties` or `ANDROID_HOME`; local SDK configuration is ignored by Git.

See `documentation/ENVIRONMENT.md` and `documentation/TEST_REPORT.md` for verified environment details and actual results.
