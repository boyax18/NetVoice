# NetVoice

**NetVoice: Offline Wi-Fi Walkie-Talkie Communication System** — push-to-talk voice between Android phones on a local Wi-Fi network, relayed by a Python standard-library server. It uses a native Kotlin Android app, TCP port 6000 for control, and UDP port 6001 for voice. No internet or cellular service is required.

## Status

See `documentation/IMPLEMENTATION_TRACKER.md` for task-by-task implementation and verification status (32 tasks) and `documentation/TEST_REPORT.md` for actual test results. The protocol is specified in `protocol/README.md`.

## Documentation

| Document | Audience |
|---|---|
| `documentation/USER_MANUAL.md` | Staff and trainees using the app |
| `documentation/DEPLOYMENT.md` | Whoever sets up the router, laptop server, and phones |
| `documentation/ARCHITECTURE.md` | Technical overview of components, threads, and data flow |
| `protocol/README.md` | TCP/UDP protocol specification and test vectors |
| `documentation/DEMONSTRATION.md` | Step-by-step demonstration procedure |
| `documentation/LIMITATIONS.md` | Known limitations and verification gaps |

## Workspace

- `android/` — Gradle Wrapper project and native Android app.
- `server/` — Python server and tests.
- `protocol/` — protocol specification and test vectors.
- `documentation/` — scope, workflow, tracker, environment evidence, decisions, and test report.

## Run the server

From the repository root (Python 3.11+ standard library only):

```powershell
python server\main.py
```

It listens on TCP 6000 and UDP 6001 on all IPv4 interfaces by default. On Windows, the console lists physical Wi-Fi and Ethernet addresses and updates the list when addresses change. Enter the address reachable from the phones. Options include `--groups "General,Staff,Trainees"`, `--floor session|global`, `--max-talk-seconds 60`, `--max-clients 64` and `--verbose`. Stop with Ctrl+C.

Simulated client for testing without a second phone (results are simulated, not physical-device evidence):

```powershell
python server\sim_client.py --server <laptop-ip> --name Laptop --group 1 --listen 30 --record phone.wav
python server\sim_client.py --server <laptop-ip> --name Laptop --group 1 --talk-tone 3
```

## Build and test

Android (from `android\`):

```powershell
.\gradlew.bat :app:testDebugUnitTest :app:assembleDebug     # debug build
.\gradlew.bat :app:testDebugUnitTest :app:assembleRelease   # release build
```

Debug APK: `android\app\build\outputs\apk\debug\app-debug.apk`. Release APK: `android\app\build\outputs\apk\release\app-release.apk`, signed with this machine's Android debug key so it updates the tested installs in place (see `documentation/DECISIONS.md`). The verified release build is committed as `release/NetVoice.apk` with its checksum in `release/SHA256SUMS.txt`.

Python tests (from the repository root):

```powershell
python -m unittest discover -s server\tests -v
```

The Android SDK location is machine-local and must be set in `android\local.properties` or `ANDROID_HOME`; local SDK configuration is ignored by Git.

See `documentation/ENVIRONMENT.md` and `documentation/TEST_REPORT.md` for verified environment details and actual results.
