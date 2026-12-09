# NetVoice

**NetVoice: Offline Wi-Fi Walkie-Talkie Communication System** — push-to-talk voice between Android phones on a local Wi-Fi network, relayed by a Python standard-library server. It uses a native Kotlin Android app, TCP port 5000 for control, and UDP port 5001 for voice. No internet or cellular service is required.

## Status

See `documentation/IMPLEMENTATION_TRACKER.md` for task-by-task implementation and verification status (32 tasks) and `documentation/TEST_REPORT.md` for actual test results. The protocol is specified in `protocol/README.md`.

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

It listens on TCP 5000 and UDP 5001 on all interfaces and prints the laptop addresses to type into the app. Options: `--groups "General,Staff,Trainees"`, `--floor session|global` (one speaker per session, or one for the whole server), `--max-talk-seconds 60`, `--max-clients 64`, `--verbose`. Stop with Ctrl+C.

Simulated client for testing without a second phone (results are simulated, not physical-device evidence):

```powershell
python server\sim_client.py --server <laptop-ip> --name Laptop --group 1 --listen 30 --record phone.wav
python server\sim_client.py --server <laptop-ip> --name Laptop --group 1 --talk-tone 3
```

## Build and test

Android (from `android\`):

```powershell
.\gradlew.bat :app:testDebugUnitTest :app:assembleDebug
```

The APK is written to `android\app\build\outputs\apk\debug\app-debug.apk`.

Python tests (from the repository root):

```powershell
python -m unittest discover -s server\tests -v
```

The Android SDK location is machine-local and must be set in `android\local.properties` or `ANDROID_HOME`; local SDK configuration is ignored by Git.

See `documentation/ENVIRONMENT.md` and `documentation/TEST_REPORT.md` for verified environment details and actual results.
