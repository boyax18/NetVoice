# Test report

Evidence labels: **[auto]** automated/simulated clients, **[1-phone]** one physical phone, **[N-phone]** several physical phones, **[owner]** owner-supplied.

## Checkpoints 2–5 — server, Android client, audio, PTT, sessions, UI (2026-12-09)

All results below are agent-run on the development laptop. **No physical-device test has been run for these tasks yet**: `adb devices -l` listed no device and `adb mdns services` discovered no wireless-debugging service.

| Check | Command/method | Result |
|---|---|---|
| Python server suite | `python -m unittest discover -s server\tests` (also with `PYTHONWARNINGS=default`) | [auto] **57 tests OK** in ~4 s, no warnings: protocol vectors and framing (11), hub logic (32: registry, UDP, floor, sessions, primitives), real-socket integration on loopback (11), CLI options (3) |
| LAN smoke test, three processes | `python server\main.py`; `python server\sim_client.py --server 192.168.100.46 --name Listener --group 1 --listen 5 --record …`; `python server\sim_client.py --server 192.168.100.46 --name Talker --group 1 --talk-tone 2` | [auto] Listener received burst 1: **100/100 frames**, 0 missing, 0 duplicates, 0 reordered, inter-arrival jitter 0.4 ms, RMS −15.3 dBFS (matches the 8000-amplitude test tone). Server log shows connect, UDP endpoint registration, grant, release, disconnect. Same host, so this is not a phone test. |
| Android unit tests + debug APK | `.\gradlew.bat --no-daemon --console=plain :app:testDebugUnitTest :app:assembleDebug` | `BUILD SUCCESSFUL`. JUnit XML: `ProtocolTest` 7/7, `JitterBufferTest` 10/10, 0 failures. One earlier run failed to compile a test (`JSONObject.similar` is absent from the android.jar stub used at compile time); the test was rewritten. Gradle prints a non-fatal "SDK XML version 4" toolchain warning. |
| APK metadata | `aapt dump badging app-debug.apk` (Build-Tools 36.0.0) | `com.netvoice.app`, versionCode 2, versionName 1.0.0, min SDK 26, target/compile SDK 37; permissions INTERNET, ACCESS_NETWORK_STATE, RECORD_AUDIO, ACCESS_LOCAL_NETWORK; launcher `MainActivity`. APK 922,546 bytes. |
| Physical phone | `adb devices -l`; `adb mdns services` | **Blocked**: no device available. NET-04, AUD-01/03 playback/capture, UI-01…03 remain unverified on hardware. |

## ENV-04 — protocol and scope (2026-12-09)

Baseline before changes (agent-run): `python -m unittest discover -s server\tests -v` → 1 test OK; `.\gradlew.bat --no-daemon --console=plain :app:assembleDebug` → `BUILD SUCCESSFUL` (all tasks up-to-date). ADB `devices -l` listed no attached device at that time.

| Check | Command/method | Result |
|---|---|---|
| Vector generation is deterministic | `python protocol/make_test_vectors.py` twice; SHA-256 compared | [auto] Identical (`07583673…998c`) |
| Valid vectors match their declared fields | Independent `struct` reference parser | [auto] 4/4 UDP and 2/2 TCP frames matched |
| Invalid vectors rejected for the declared reason | Same reference parser | [auto] 8/8 rejected with the expected reason |
| Tracker shape | Regex over the tracker table | [auto] 32 IDs, 32 unique, no MON IDs |
| Firewall precondition (read-only) | `Get-NetFirewallApplicationFilter` / port filters | Existing inbound Allow rules for `python313\python.exe` (TCP and UDP, Public profile). No firewall change made. |

## ENV-03

All required ENV-03 automated checks and physical-device checks below were executed. Implementation and verification remain distinct in `IMPLEMENTATION_TRACKER.md`.

## Environment prechecks

Agent-revalidated before implementation:

- Python 3.13.7 and Git 2.52.0 available.
- OpenJDK 25.0.4.1 available in Android Studio JBR.
- SDK API 37.0 and Build-Tools 36.0.0 metadata and required platform jar present.
- ADB 37.0.3 connected to the authorized Samsung A17 at `192.168.100.64:34621`.
- TShark 4.6.8 available.

See `ENVIRONMENT.md` for owner-supplied evidence and compatibility references.

## Required ENV-03 verification

| Check | Command/method | Result |
|---|---|---|
| Python entry point | `C:\Users\ronal\AppData\Local\Programs\Python\Python313\python.exe server\main.py` | Passed; printed `NetVoice server foundation ready; network services are not implemented.` and exited 0. |
| Python unit test | `python -m unittest discover -s server\tests -v` | Passed; 1 test, 0 failures. |
| Tracker shape | Python regex check of `documentation\IMPLEMENTATION_TRACKER.md` | Passed; 32 IDs, 32 unique. |
| Gradle Wrapper version | `.\gradlew.bat --version` from `android\` | Passed; Gradle 9.3.1, Launcher JVM 25.0.4.1. Wrapper distribution SHA-256 verified against the official published checksum. |
| Android dependency resolution | `.\gradlew.bat --no-daemon --console=plain :app:dependencies` | Passed; `BUILD SUCCESSFUL` (27 seconds). |
| Debug APK compilation | `.\gradlew.bat --no-daemon --console=plain :app:assembleDebug` | Passed; `BUILD SUCCESSFUL` (1 minute 9 seconds); Kotlin compile task executed. APK: `android\app\build\outputs\apk\debug\app-debug.apk` (841,688 bytes). |
| APK metadata | Build-Tools 36.0.0 `aapt dump badging <apk>` | Passed; package `com.netvoice.app`, label `NetVoice`, compile/target SDK 37, minimum SDK 26, launcher activity `MainActivity`. |
| Device endpoint revalidation | `adb devices -l`; `adb -s 192.168.100.64:34621 get-serialno`; selected-device `getprop` and `ip -4 addr show wlan0` | Passed at deployment time; selected serial connected as SM-A176B, Android 17/API 37, Wi-Fi `192.168.100.64/24`. |
| Existing package check | `adb -s 192.168.100.64:34621 shell pm path com.netvoice.app` | No package path returned (exit 1); package was not installed before deployment. |
| APK installation | `adb -s 192.168.100.64:34621 install <apk>` (no `-r`) | Passed; `Success`. No existing package data was replaced. |
| Application launch | `adb -s 192.168.100.64:34621 shell am start -W -n com.netvoice.app/.MainActivity` | Passed; status `ok`, completion reported, activity process PID 23708. `dumpsys activity` confirmed `MainActivity` resumed and focused. |
| Startup log inspection | `adb -s 192.168.100.64:34621 logcat -d --pid=23708 -t 300 -v threadtime` | Passed; no fatal exception, AndroidRuntime error, or process-death line. A non-fatal HWUI `Unknown dataspace 0` warning appeared. |
| Git root and status | `git -C C:\Users\ronal\Documents\NetVoice rev-parse --show-toplevel`; repository-scoped status/diff review | Passed; root exactly matches NetVoice workspace. No remote configured. Parent repository was not staged or committed. |

## Commands executed

- `python server\main.py`
- `python -m unittest discover -s server\tests -v`
- `.\gradlew.bat --version`
- `.\gradlew.bat --no-daemon --console=plain :app:dependencies`
- `.\gradlew.bat --no-daemon --console=plain :app:assembleDebug`
- `aapt dump badging android\app\build\outputs\apk\debug\app-debug.apk`
- `adb devices -l`
- `adb -s 192.168.100.64:34621 shell getprop ...`
- `adb -s 192.168.100.64:34621 shell pm path com.netvoice.app`
- `adb -s 192.168.100.64:34621 install android\app\build\outputs\apk\debug\app-debug.apk`
- `adb -s 192.168.100.64:34621 shell am start -W -n com.netvoice.app/.MainActivity`
- `adb -s 192.168.100.64:34621 shell dumpsys activity activities`
- `adb -s 192.168.100.64:34621 logcat -d --pid=23708 -t 300 -v threadtime`
- `git -C C:\Users\ronal\Documents\NetVoice rev-parse --show-toplevel`

The foreground activity and process launch were verified through ADB state/logs; no screenshot or visual usability review was performed. No second-phone, network, or audio behavior was tested, as those belong to later tasks.
