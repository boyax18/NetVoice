# NetVoice

**NetVoice: Offline Wi-Fi Walkie-Talkie Communication System** — push-to-talk voice between Android phones on a local Wi-Fi network, relayed by a Python standard-library server. It uses a native Kotlin Android app, TCP port 5000 for control, and UDP port 5001 for voice. No internet or cellular service is required.

## Status

See `documentation/IMPLEMENTATION_TRACKER.md` for task-by-task implementation and verification status (32 tasks) and `documentation/TEST_REPORT.md` for actual test results. The protocol is specified in `protocol/README.md`.

## Workspace

- `android/` — Gradle Wrapper project and native Android app.
- `server/` — Python server and tests.
- `protocol/` — protocol specification and test vectors.
- `documentation/` — scope, workflow, tracker, environment evidence, decisions, and test report.

## Build and verification

Run commands from `android\` on Windows:

```powershell
.\gradlew.bat --version
.\gradlew.bat :app:dependencies
.\gradlew.bat :app:assembleDebug
```

Run the Python foundation and its tests from the repository root:

```powershell
python server\main.py
python -m unittest discover -s server\tests -v
```

The Android SDK location is machine-local and must be set in `android\local.properties` or `ANDROID_HOME`; local SDK configuration is ignored by Git.

See `documentation/ENVIRONMENT.md` and `documentation/TEST_REPORT.md` for verified environment details and actual results.
