# Background Listening investigation (BLR, 2026-12-15)

Evidence labels follow `TEST_REPORT.md`: **[auto]** automated tests, **[emulator]** Android virtual device, **[1-phone]** / **[N-phone]** physical phones, **[owner]** owner-supplied, **[agent]** checked by the agent on this laptop. No physical phone was attached during this investigation (`adb devices -l` listed none), so **no result below is physical**.

## Report

During physical use of NetVoice 1.4.0 on two Android phones, a connected user's name disappeared from the other user's People list when the user closed the application. The owner asked for the root cause before continuing the 1.5.0 encryption integration. The acceptance gate is item **BLR** under ENC-11 in `ENCRYPTION_TRACKER.md`.

## Findings

| # | Finding | Status |
|---|---|---|
| 1 | **Root cause of the reported symptom:** the 1.3.0 → 1.4.0 upgrade cannot install in place, because 1.3.0 was debug-signed and 1.4.0 uses the production key (D-UPD-02). The required uninstall deletes the app's preferences (`allowBackup="false"`, so nothing is restored), and Background Listening returns to its default **OFF**. With it off, leaving the app (Home, Recents, screen lock) closes the connection with `bye` by design, so the other phone's People list drops the user immediately. | **Confirmed [emulator]**, reproduced end to end. Not yet confirmed on the owner's phones (see the physical checklist) |
| 2 | **No 1.4.0 code regression in the listening path.** `NetVoiceClient.kt` and `ListeningLifecycle.kt` are byte-identical in 1.3.0 (`dc4ddc5`) and 1.4.0 (`v1.4.0`). The `MainActivity` lifecycle calls are unchanged, and `NetVoiceService` only widened four constants to `internal`. With the switch ON, 1.4.0 behaves like 1.3.0. | **Confirmed [agent] + [emulator]** |
| 3 | **The updater and WorkManager do not interfere.** The update code never references `NetVoiceClient` or `NetVoiceService`, never calls `setForeground`, and posts on its own channel (`netvoice_updates`, id 41). WorkManager adds only its own startup provider, job and foreground services, receivers and permissions (including `WAKE_LOCK`) to the merged manifest. None of them interacts with the listening service. | **Confirmed [agent]** (code and merged manifest); 1.4.0 emulator runs showed no interference |
| 4 | **Latent defect with the switch ON, present since 1.3.0:** nothing keeps the CPU running while the screen is off and playback is idle. The `AudioTrack` pauses after 1 s of silence, and a foreground service does not hold a wake lock. The controller's 5 s heartbeat runs on an uptime-based `Handler`, so if the CPU suspends, pings stop and the server drops the user after its 15 s heartbeat timeout (`hub.tick`, `bye: timeout`). | **Hypothesis**, by code analysis. Not reproducible on the emulator (see Limitations); needs a physical phone |

### Fix for finding 4

`NetVoiceService` now holds a `PARTIAL_WAKE_LOCK` named `NetVoice:BackgroundListening` only while it is the promoted listening service. It is acquired after `attachListeningService` succeeds and released in `stopActive` (switch turned off, Disconnect, connection given up) and `onDestroy`. If the process dies, Android releases it. The manifest declares `WAKE_LOCK` explicitly; WorkManager's merged manifest already contained it. The wake lock never touches audio capture: microphone capture still requires the resumed activity (`PttForeground`). Background Listening stays opt-in and OFF by default. The cost is extra battery use while it is on. No Wi-Fi lock was added, because this investigation found no evidence that one is needed.

Changed files: `android/app/src/main/AndroidManifest.xml`, `ListeningLifecycle.kt` (`ListeningCpuHold`), `NetVoiceService.kt`, and `ListeningLifecycleTest.kt` (three regression tests).

## Lifecycle review

| Area | Behaviour (identical in 1.3.0 and 1.4.0 unless noted) |
|---|---|
| Activity stop (Home, Recents, screen lock) | `activityStopped` → `onBackground` → `pauseIfNoOwner`: the connection is kept only while the activity is visible or a listening service owns it (`shouldKeepConnection`); otherwise the client sends `bye` and reconnects on return |
| Foreground service | Started from `connect()` or from the switch while connected; `mediaPlayback` type; `START_NOT_STICKY`, so it is not restarted after the process is killed |
| Activity destruction / `onTaskRemoved` | Neither `MainActivity` nor `NetVoiceService` overrides `onDestroy`/`onTaskRemoved` to disconnect, and the service has no `stopWithTask`, so swiping the task away keeps the process and service |
| Notification permission | Denying `POST_NOTIFICATIONS` hides the notification; the service still starts and listens (verified below). 1.4.0 adds a one-time first-start request, which does not change listening |
| Socket ownership | One controller thread owns the TCP and UDP sockets; the service only attaches a listener |
| Heartbeat | Client ping every 5 s; server timeout 15 s; see finding 4 |
| Legitimate disconnection | Disconnect sends `bye`; force-stop and Wi-Fi loss close the connection or time out; all are preserved |

## Emulator verification

Setup **[emulator]**: AVD `Medium_Phone_API_37.0` (Android 17, API 37, Google Play x86_64 image) on `emulator-5590`. The server was the unmodified `8b58a40` code in an isolated worktree, started with `python -B server/main.py --host 127.0.0.1 --stats-interval 0 --verbose`; it reports version 1.3.0 because the server did not change in 1.4.0. The app connected to `10.0.2.2` (the host loopback). A simulated second user, "Observer" (`server/netvoice/simclient.py`), logged every roster change and sent calls, invitations and 3 s voice bursts (150 frames). A disposable adb/uiautomator driver in the session scratch area (not committed) drove the app. APKs: 1.3.0 `release/NetVoice.apk` from `dc4ddc5` (SHA-256 `ba72a1cd…`); 1.4.0 production `release/netvoice.apk` (`8547943a…`); fixed debug build (`5009e48e…`).

Commands per scenario:

| Scenario | Commands |
|---|---|
| Home | `input keyevent KEYCODE_HOME` |
| Recents | `input keyevent KEYCODE_APP_SWITCH`, then swipe the card up |
| Screen off + Doze | `input keyevent KEYCODE_SLEEP`, `dumpsys battery unplug`, `dumpsys deviceidle force-idle` |
| Wi-Fi loss | `svc wifi disable` / `enable` |
| Force-stop | `am force-stop com.netvoice.app` |
| Notification permission | `pm revoke` / `pm grant com.netvoice.app android.permission.POST_NOTIFICATIONS` |

State was read with:

- `dumpsys activity services com.netvoice.app` (service state)
- `dumpsys power` (wake lock)
- `dumpsys notification --noredact` (invitation notification)
- `cmd appops get com.netvoice.app RECORD_AUDIO` and `dumpsys audio` (microphone)
- the client's `diag udp sent=… recv=…` logcat line (voice packets)

### Reinstall reset (finding 1)

| Step | Result |
|---|---|
| 1.3.0 installed, Background Listening saved ON | Home kept the user visible for 60 s (service running) |
| `adb install -r netvoice-1.4.0.apk` | `INSTALL_FAILED_UPDATE_INCOMPATIBLE: Existing package com.netvoice.app signatures do not match` |
| `adb uninstall`, then install 1.4.0 | Switch **OFF**, username and server address empty |
| Connect with that default, then Home | The user vanished from Observer's People list at once (server: `disconnected`, a client `bye`). This matches the reported symptom |
| Same-key in-place reinstall (`adb install -r` of the same debug-signed build) | Switch stayed **ON**; username `Phone` and server `10.0.2.2` kept. Same-key updates, such as 1.4.0 → 1.5.0, keep the preference; the reset applies only to the 1.3.0 → 1.4.0 path |

### Scenario results

| Scenario | 1.3.0 | 1.4.0 production | Fixed build |
|---|---|---|---|
| Switch OFF, Home | Removed at once; reopening reconnected | Removed at once | Removed at once (unchanged by design); no wake lock |
| Switch ON, Home, 60 s | Visible; service running | Visible; service running; no wake lock | Visible; service running; wake lock held |
| Switch ON, task swiped from Recents, 60 s | not run | Task removed; process and service kept; visible | Same; wake lock held |
| Switch ON, private call, screen off + forced deep Doze, 90 s, voice burst | not run | Visible; **150/150** packets received | Visible; **150/150** packets; wake lock held and not disabled in deep idle |
| Switch ON, in General, invitation while in background | not run | "Observer invites you to a private call" posted; **Accept** from the shade started the private call without opening the app | Same |
| Switch ON, notification permission denied | not run | not run | Revoking kills the process (user removed, wake lock released); after reconnecting, the service started, held the wake lock and stayed visible for 30 s |
| Switch turned OFF while connected | not run | not run | Service stopped, wake lock released; Home then removed the user |
| Wi-Fi lost / restored, app in background | not run | not run | Removed within 13 s (server: `timeout`); visible again about 5 s after Wi-Fi returned |
| Disconnect | not run | not run | Removed at once; service stopped; wake lock released |
| Force-stop | not run | not run | Removed within 1 s; wake lock released |
| Microphone in background | not run | `RECORD_AUDIO` never accessed; phone sent 0 voice packets | Same |
| Extended: 10 min screen off + forced deep Doze, in General (shortened from 30 min at the owner's request) | not run | not run | One unbroken server connection (client 13 from 18:57:50, no disconnect); 0 drops in the 5 s samples. At 10.0 min (screen asleep, deep idle `IDLE`): **150/150** voice packets. At 10.5 min: the invitation notification was posted. Wake lock held for 10 min 40 s; `RECORD_AUDIO` never accessed |

The server log matched the Observer in every case. Its only two `timeout` drops were the Wi-Fi loss and the uninstall of the 1.4.0 production APK at the start of the fixed-build phase.

### Automated

**[auto]** In the isolated worktree (HEAD `8b58a40` plus the four changed files), from `android/`: `gradlew.bat --offline --no-daemon --console=plain --no-problems-report '-Pkotlin.compiler.execution.strategy=in-process' :app:testDebugUnitTest :app:assembleDebug :app:lintDebug`. Build successful, with **104 JVM tests, 0 failures** (the 101 recorded at ENC-01 plus three new):

- `leavingTheAppKeepsTheConnectionOnlyWhileBackgroundListeningOwnsIt`
- `listeningCpuHoldIsAcquiredOnceAndReleasedOnce`
- `manifestKeepsTheListeningServiceAcrossTaskRemoval`

Lint reported no new issue. The only warning in a changed file is the existing `allowBackup` deprecation. The `.gradle/netvoice-reliability` Gradle home lacks `androidx.work:work-runtime:2.12.0` offline; the default user Gradle cache was used.

## Limitations

- **The emulator does not show CPU suspension.** 1.4.0 without a wake lock kept its heartbeat through 90 s of screen-off forced Doze. `/sys/power/suspend_stats` is not readable on this image. Finding 4 and the effect of the fix therefore need a physical phone. The emulator results do show that the wake lock is acquired, held in deep idle, released on every stop path, and does not break any listening behaviour.
- **OEM battery managers** (for example "sleeping apps" or kill-on-swipe) can still stop a `START_NOT_STICKY` foreground service, which removes the user. The workaround is to set NetVoice's battery usage to **Unrestricted**. Record the phone model when this happens.
- Physical audio output, notification appearance on real lock screens and long-term battery cost were not measured.

## Physical verification checklist (owner action, BLR gate)

Use two phones on a permitted LAN with a local server, and record models, Android versions and the server log. Run this on the 1.5.0 build that contains the fix. To test finding 4 directly, also run step 4 on 1.4.0.

1. Before changing anything, open NetVoice on each phone that came from 1.3.0 and note whether **Background Listening** is off. If it is off, finding 1 is confirmed on the owner's devices.
2. Turn Background Listening ON on phone A and connect both phones.
3. On A: Home, then swipe from Recents. B must keep seeing A for 5 min after each.
4. Lock A's screen for 1, 5, 15 and 30+ minutes. B must keep seeing A throughout. In the server log, `client N (A) disconnected (timeout)` while A's screen is off would confirm finding 4 on that build.
5. With A locked, B talks in a shared group, and A must hear it. B invites A, and A must get the notification, where Accept and Decline must work.
6. Force-stop, Disconnect and Wi-Fi off on A must each remove A from B's list.
7. The microphone indicator must never appear on A while it is in the background.
