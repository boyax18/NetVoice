# Test report

Evidence labels: **[auto]** automated/simulated clients, **[1-phone]** one physical phone, **[N-phone]** several physical phones, **[owner]** owner-supplied.

## Checkpoint 7 — offline operation, second phone, final APK (2026-12-09)

**Devices.** Galaxy A17 (`192.168.100.64`, ADB-instrumented) and a second NetVoice client named "Lisa" at `192.168.100.22`. The owner reports two physical phones, the Galaxy A17 and a TECNO SPARK 20; "Lisa" is assumed to be the TECNO until it is connected to ADB. The TECNO is **not instrumented**: there is no ADB access, so its app logs, build version and playback statistics are unknown. Phone times are phone clock (~4 s behind the laptop); server times are laptop clock.

### Offline operation (TST-02): owner-performed, agent-analysed

The owner disconnected the internet and reported "Done with the offline testing". No packet capture of this window exists: there are no new capture files on the laptop and Wireshark/TShark was not running. Evidence is from the A17's logs and the server log.

| Time | Source | Evidence |
|---|---|---|
| phone 10:33:04.6 | A17 `WifiConnectivityMonitor` | Wi-Fi network 132 still `VALIDATED` (internet reachable) |
| phone 10:33:06.7 | A17 `ConnectivityService` / `NetworkMonitor` | `[132 WIFI] validation failed` → `-VALIDATED`. DNS probes `ETIMEDOUT`, HTTP/HTTPS/fallback probes fail (`UnknownHostException`); `play.googleapis.com` connect timeout. Validation keeps failing at 10:33:17, :19, :23 and :42 |
| phone 10:33:19–10:33:31 | A17 `NetVoice` | **No connection loss**, the TCP session stayed up (client 16 since 10:29:27). Bursts 26/27/28 captured from `MIC`: 38 + 35 + 66 = **139 frames**, RMS −15.8/−21.1/−22.1 dBFS |
| 10:33:23–10:33:36 | server | Grants and releases for bursts 26–28 in General; `audio_accepted` 2728 → 2867 (+139) and `audio_forwarded` +139, i.e. every frame was relayed to the one other user (`192.168.100.22`) |
| phone 10:33:58.3 | A17 `ConnectivityService` | `validation passed` → `+VALIDATED`. Outage observed by the phone: **≈ 52 s** |
| — | A17 telephony | SIM present, voice/data `OUT_OF_SERVICE`, `mDataConnectionState=0` (no cellular data path). The Mobile data *setting* was still on (`mobile_data=1`) |

Result: [1-phone] (A17 instrumented) NetVoice kept its control connection and relayed voice over the LAN while the Wi-Fi network had no internet and no cellular path existed. Not shown: playback on the receiving phone (not instrumented; the owner has not yet described what was heard), the TECNO's mobile-data state, and a capture of the window. The outage lasted under a minute.

### Two-phone traffic seen on the server (owner-initiated, 10:22–10:30)

| Evidence | Detail |
|---|---|
| Second client | `Lisa` from `192.168.100.22` (10:22:52 and 10:29:36), UDP endpoint registered both times |
| Direct calls between the phones | Session 1001 (Lisa → A17): Lisa bursts 7–11 and 16–17, A17 bursts 12–15. Session 1003 (Lisa → A17): A17 bursts 18–22. Session 1004 (A17 → Lisa): A17 bursts 23–24. Session 1002 was Lisa → the laptop simulated client |
| A17 capture (`MIC`) | 11 bursts in these calls (12–15, 18–24) at RMS −19.1 to −22.7 dBFS. Bursts 12 and 13 (11.2 s and 6.0 s), and later bursts 26 and 29, peaked at −0.1 to 0.0 dBFS, so loud close speech may clip |
| A17 playback of Lisa | Cumulative jitter statistics for the A17 process: received 332, played 306, concealed 0, late 0, duplicate 2, **latency-trimmed 26 (~8%)**. All received audio came from Lisa. Laptop → A17 streams earlier showed no trimming, so the TECNO's send pacing or Wi-Fi bunching should be examined with a capture |
| Background behaviour | 10:27:50–10:29:23 the A17 went to the home screen/recents several times; NetVoice disconnected on each stop and reconnected on each start, as designed (client ids 13–16); no `connection lost`, no crash. A second NetVoice copy in another Android profile on the A17 (user 95) showed permission prompts but never connected |

This is server-side evidence of two physical devices exchanging voice in both directions. **Intelligibility has not been confirmed by the owner**, so AUD-04/TST-01 are not marked verified.

### Final APK (FIN-01)

| Check | Command/method | Result |
|---|---|---|
| Build | `.\gradlew.bat --no-daemon --console=plain :app:testDebugUnitTest :app:assembleRelease` | `BUILD SUCCESSFUL`; JVM tests pass. (A first attempt named the nonexistent `:app:testReleaseUnitTest` task and failed before building.) |
| Signature | `apksigner verify --verbose --print-certs` (Build-Tools 36.0.0) | Exit 0; APK Signature Scheme v2 verified; 1 signer `CN=Android Debug, O=Android, C=US`, certificate SHA-256 `60afc2013edf2c3665ac12cc6a23887477c6281796717b24a77111b8d6add167` (this laptop's debug key, so the APK updates the tested installs in place) |
| Metadata | `aapt dump badging` | `com.netvoice.app`, versionCode **3**, versionName 1.0.0, min SDK 26, target SDK 37, not debuggable; permissions INTERNET, ACCESS_NETWORK_STATE, RECORD_AUDIO, ACCESS_LOCAL_NETWORK |
| Artifact | `release/NetVoice.apk` | 697,338 bytes, SHA-256 `8b12e49e007344afef1cf19917e6c194b2618ded202ea6ad79412aa569618951` (`release/SHA256SUMS.txt`) |
| Install | `adb -s 192.168.100.64:42767 install -r` | [1-phone] `Success`; versionCode 3; `firstInstallTime 2026-12-08 22:18:35` preserved; both permissions still granted; launch `Status: ok`; connected to the server (client 18) |

Test-process note: at 10:40:56 an injected "Connect" tap matched the "Disconnect" button (substring match) 3.6 s after the owner had connected by hand, which disconnected the owner. The scratch UI helper now prefers exact matches; it is not part of the product.

## Checkpoint 6 — single-phone physical verification (2026-12-09)

**Setup.** One physical phone: Samsung Galaxy A17 (SM-A176B), Android 17/API 37, wireless ADB. Wi-Fi `192.168.100.64/24` on SSID `HUAWEI-2.4G-7Gqp`, 2442 MHz (2.4 GHz, channel 7). Server on the laptop at `192.168.100.46` (`python -u server\main.py --stats-interval 10`). The second party is always the **laptop simulated client** (`netvoice.simclient`), never a second phone. Results are therefore labelled **[1-phone]** (+ simulated peer) and are **not phone-to-phone verification**. Owner observations are labelled **[owner]**. The phone clock ran ~4 s behind the laptop; times below are laptop time unless marked "phone".

**Installation.** `adb install -r` (in-place update) only; the app was never uninstalled and its data was never cleared. `firstInstallTime 2026-12-08 22:18:35` was preserved across every update; versionCode 2. Cold launch `TotalTime` 572 ms. Initial state: `RECORD_AUDIO` and `ACCESS_LOCAL_NETWORK` not granted.

### Results

| Area | Method | Result |
|---|---|---|
| Permissions | Connect pressed on a fresh install | [1-phone] Runtime prompts for `ACCESS_LOCAL_NETWORK` ("Allow NetVoice to find, connect to and determine the relative position of nearby devices?") and `RECORD_AUDIO`. [owner] allowed both. `dumpsys package` shows `ACCESS_LOCAL_NETWORK` protection `dangerous` (runtime). The **denial path is not verified**: in a later attempt (`pm revoke RECORD_AUDIO`), the owner tapped "While using the app" on the phone (a physical touch, without an `Inject motion` log entry) before the injected "Don't allow" tap arrived. Permission state was left as originally granted. |
| Connection screen (UI-01) | uiautomator dumps and screenshots | [1-phone] Screen renders; empty username and `192.168.100.300` are rejected with field-specific messages; the Wi-Fi line shows the phone's address. |
| TCP + UDP connectivity (NET-02/03/04) | App log, server log, capture | [1-phone] `connecting to 192.168.100.46:5000 (wifi bound=true)` → `welcome: client_id=1`; server: `client 1 connected as 'A17'` from `192.168.100.64:35600`, UDP voice endpoint registered 19 ms later; app diagnostics `registered=true`. Heartbeat seen in the capture (121 `ping` / 117 `pong`). |
| Playback (AUD-03) | Laptop client sends 3 s and 1.5 s tones in General | [1-phone] Jitter statistics for a 3 s tone: received 150, played 150, concealed 0, late 0, duplicate 1. Cumulative played 675 = 150 + 7 × 75 after seven 1.5 s beeps. `audio_flinger` showed the NetVoice track active (usage MEDIA, content SPEECH) at media volume 15/15 on the speaker. [owner] heard the beeps clearly and saw "Laptop is speaking". |
| Transmission (AUD-02) | PTT held 4 s by injected touch; laptop client records | [1-phone] Burst 5: 166/166 frames, 0 missing, 0 reordered, inter-arrival jitter 4.8 ms; sender counter rose by ~50/s. Capture: phone burst 19 at 49.9 pps, 660-byte datagrams, contiguous sequence numbers. |
| Microphone capture (AUD-01), first build | Owner pressed PTT and spoke; laptop recorded | [1-phone]+[owner] Capture source `VOICE_COMMUNICATION`: room noise −61.5 dBFS RMS (peak −40.3); two owner speech bursts −68 dBFS (peak −51.3) and −59.4 dBFS (peak −42.2), with no speech envelope. Speech was effectively inaudible. |
| Microphone A/B (AUD-01) | `ab_test.py`: the laptop loudspeaker plays a pulsed 800/1250 Hz signal (160 ms on / 90 ms off) while PTT is held over ADB; the source is switched with `--es nv_audio_source` | [1-phone] **Acoustic test signal, not speech.** `VOICE_COMMUNICATION`: RMS −61.0 / −59.2 dBFS, peak −37.1 / −41.2 dBFS. `MIC`: RMS −20.9 / −20.0 dBFS, peak −0.5 / −3.9 dBFS, 0 clipped samples (max 30,999). Tone on/off contrast ~30–34 dB for both, so the signal is present in both but ~40 dB lower with `VOICE_COMMUNICATION`. The default changed to `MIC`. **Owner speech with `MIC` is still to be recorded.** |
| PTT button (PTT-01, UI-02) | Injected holds; owner presses | [1-phone] Press → `talk_request` → grant → capture → release on lift. A system pointer cancel (`ACTION_CANCEL`, logged by InputDispatcher during an injected swipe) released the floor immediately (1-frame burst 32), as designed. [owner] completed two transmission attempts and saw the BUSY state. |
| Busy denial (PTT-02/03, TST-03 partial) | `busy_test.py`: the laptop holds the General floor for 5 s; phone PTT pressed for 1.5 s | [1-phone] Server `talk_denied_busy`; phone shows "🔊 Laptop is speaking", button "BUSY / listening", notice "Laptop is speaking. Wait until the channel is clear."; 0 audio packets from the phone. After the fix below, the notice clears when the channel is clear (verified). |
| Direct call from the phone (UI-03, SES-01) | `direct_test.py`: phone taps "Laptop" in People | [1-phone] Direct session 1000 created with members A17 and Laptop; phone shows "A17 ↔ Laptop · Private call (one-to-one)". Laptop → phone: 100 frames received, 100 played, 0 concealed. Phone → laptop: 119 frames, sequence 0–118, all in session 1000. When the laptop left, the phone showed "Private call ended" and the server closed session 1000. |
| Group channel (UI-03, SES-02 partial) | Tap General | [1-phone] Joins General; members and speaker shown. Multi-listener with phones still needs three phones. |
| Disconnect / reconnect (TST-04) | Disconnect button, then Connect | [1-phone] Server logs a clean disconnect (client 7); reconnect becomes client 9 with a new UDP endpoint; rejoin of General works. |
| Server restart (TST-04) | Stop the server process while the phone is in General; restart it 20 s later | [1-phone] Loss detected immediately (`Connection reset`); the app showed "Reconnecting (attempt n)…" with backoff 1, 2, 4, 8 s (each attempt timing out after 5 s while the port was closed). Server back up at 09:56:24.6; the phone reconnected on attempt 4 at 09:56:32.0 (7.4 s later) and **rejoined General automatically**. |
| Background / foreground (TST-04) | During a first restart test, another app (Messenger) came to the front on the phone | [1-phone] NetVoice `onStop` → reconnect loop paused, no background connection (by design). After `am start`, it reconnected within 116 ms to the restarted server (new client id 1) and rejoined General without input. |
| Packet capture (TST-05) | TShark on the laptop Wi-Fi interface, 597 s, 2,306 packets, `pcap_analyze.py` decoder (capture file kept out of Git) | [1-phone] **TCP 5000:** 10 connections, every frame decodes as uint32-BE length + UTF-8 JSON (0 undecodable, largest body 394 bytes); `hello`/`welcome`/`roster`/`session`/`join`/`talk_request`/`talk_granted`/`talk_release`/`ping`/`pong`/`bye` observed. **UDP 5001:** 1,650 datagrams, 0 malformed (magic `NV`, version 1, length consistent); `REGISTER` 28 bytes (20 + 8-byte token), `REGISTER_ACK` 20 bytes, `AUDIO` 660 bytes. 17 server→phone bursts (1,325 packets) at 50.0 pps, 0 missing/duplicate/reordered, inter-arrival SD mostly < 1 ms, worst gap 41 ms. The laptop simulated client uses loopback and is not in the capture. Payload rate: 50 × 640 B = 256 kbps (264 kbps with the NetVoice header). One downlink stall: a 540-byte control segment was retransmitted 4 times (09:39:46.7–48.8) until the phone acknowledged at 09:39:49.9 (~3.2 s); TCP recovered on the same connection. RST at 09:42:45 = app process killed by `adb install -r`. |
| Regression (TST-06) | `python -m unittest discover -s server\tests`; `gradlew :app:testDebugUnitTest --rerun-tasks` | [auto] Python 57/57 OK; Android JVM `ProtocolTest` 7/7 and `JitterBufferTest` 10/10. |

### Defects found on the phone and fixed (TST-06)

| # | Defect | Fix | Re-verified |
|---|---|---|---|
| 1 | After a notification relaunched the task (`NEW_TASK\|CLEAR_TASK`), the old activity's late `onStop` cleared the new activity's listener; the UI stayed on the connect screen while connected | Per-instance listener with identity check plus a started-instance counter (`activityStarted/activityStopped`) | [1-phone] `am start -f 0x10008000` over a running instance: connection kept (no new client id), lobby displayed |
| 2 | `VOICE_COMMUNICATION` capture ~40 dB too quiet on the A17 | Default source `MIC`, fallback `VOICE_COMMUNICATION` | [1-phone] acoustic A/B above; owner speech pending |
| 3 | Reconnect notice always said "attempt 0" (Kotlin receiver shadowing inside `update {}`) | Local copy of the counter | [1-phone] notice showed attempts 2, 3 |
| 4 | Busy notice stayed after the channel cleared | Cleared when the roster/session shows no speaker | [1-phone] `busy_test.py` rerun |
| 5 | `FLAG_KEEP_SCREEN_ON` set on every state update, causing a window relayout each time | Flag changed only on transitions | Code review + phone runs above |

### Not verified in this checkpoint

- Owner speech captured through `MIC` (AUD-01 acceptance requires speech).
- Offline operation with the router's internet disconnected and mobile data off (TST-02).
- Microphone-permission denial path on the phone.
- Wi-Fi loss/roaming on the phone; end-to-end latency; 5 GHz; cross-router operation.
- Anything needing two or more phones (AUD-04, TST-01, TST-03 physical, SES-02 physical, FIN-03).

## Checkpoints 2–5 — server, Android client, audio, PTT, sessions, UI (2026-12-09)

All results below are agent-run on the development laptop. **At the time of this checkpoint no physical-device test had been run** (see Checkpoint 6 for later phone results): `adb devices -l` listed no device and `adb mdns services` discovered no wireless-debugging service.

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
