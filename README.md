# NetVoice

NetVoice is an offline Android Wi-Fi walkie-talkie project. Its planned architecture uses a native Kotlin Android app, a Python standard-library server, TCP for control, and UDP for voice on a shared local Wi-Fi network.

## ENV-03 initialization status

This repository contains the initial Android application and Python server foundation. It does **not** yet implement TCP/UDP networking, audio capture/playback, push-to-talk, or network monitoring. Continue only with the task authorized by the owner; the next planned task is ENV-04, TCP/UDP protocol specification.

## Workspace

- `android/` — Gradle Wrapper project and minimal native Android app.
- `server/` — minimal Python entry point and focused tests.
- `protocol/` — reserved for the protocol specification.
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
