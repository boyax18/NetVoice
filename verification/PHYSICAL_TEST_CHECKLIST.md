# NetVoice 1.5.0: physical-phone test checklist (owner action)

> **Status: DEFERRED by the owner until after the 1.5.0 release (decision of 2026-12-16).** Deferred means
> **not run and not passed**. Every item below stays open. This checklist is kept for the actual use of 1.5.0 on
> phones; run it then, and report each result as described at the end.

These tests need real phones and the owner. No result in this list exists yet: everything the verifier has
checked so far is **[auto]** (simulated clients) or **[emulator]** (Android virtual device), recorded in
`verification/README.md`. A physical result is recorded only from these tests, labelled **[1-phone]** or
**[N-phone]**. It never replaces, and is never replaced by, an emulator result.

**Required** items are needed for Task 2 acceptance (`documentation/ENCRYPTION_TRACKER.md`: the BLR gate, ENC-10,
ENC-11, ENC-12, ENC-13; `AGENTS.md`: two phones for voice, three for one speaker with several listeners, four for
two concurrent two-person sessions). **Recommended** items add confidence but are not acceptance criteria.

## 0. Setup (do this first)

| ID | Step | Notes |
|---|---|---|
| S-1 | **Server:** run NetVoice server 1.5.0 (`3a9d863` or later) on your own laptop on a network you control, for example your home Wi-Fi or the laptop's hotspot. **Not** the school server (192.168.3.32), and not school Wi-Fi without permission | Inbound TCP 6000 and UDP 6001 must reach the laptop. Do not disable Windows Firewall. If a rule is needed, it is a separate authorization for a narrowly scoped rule |
| S-2 | **Build:** use the production-signed 1.5.0 candidate (`RELEASE.md` 1.5.0 steps 1–3: create the Communication CA, `prepare_release.py check/build/verify`; nothing is published) | Only this build also tests the in-place update from 1.4.0 and the production signature. A debug build signed with the verifier's development CA works for an early look, but it must replace 1.4.0 by uninstalling it, which deletes settings. Label any such result "debug build" |
| S-3 | **Server certificate:** `server\certificates.py issue-local --ip <laptop IPv4>` with the Communication CA, and start the server with `--tls-cert`/`--tls-key` | The startup lines must show the laptop's address as named in the certificate. Note the laptop IP; if it changes, issue a new certificate |
| S-4 | **Phones:** A, B (required); C, D (for the 3- and 4-phone tests). For each, record the model, the Android version, and the app version from Settings › Application Updates | At least one phone should run 1.4.0 (production-signed) before the update, for U-1 |
| S-5 | **Logs:** start the server with `--stats-interval 5` and keep its console log. Optional: connect a phone with USB debugging for the `adb` evidence below | Keep every log with its date and time. Do not upload logs that contain other people's data |
| S-6 | **Captures (only for W-1, W-2):** Wireshark on the laptop, only its own interface, display filter `tcp.port == 6000 or udp.port == 6001` | Capture only your own devices on your own network, never unrelated school traffic |

## 1. Install and update

| ID | Required? | Steps | Expected result | Evidence |
|---|---|---|---|---|
| U-1 | Required | On a phone running production 1.4.0 with Background Listening **ON**, username and server set: `adb install -r release\candidate\1.5.0\netvoice.apk` (or open the APK) | It installs in place without uninstalling. The username, server address and Background Listening **ON** are kept. Settings › Application Updates shows 1.5.0 | Screenshot before and after; the `adb install` output |
| U-2 | Required | Check the candidate's signer: `apksigner verify --print-certs release\candidate\1.5.0\netvoice.apk` | Certificate SHA-256 `c7f55711…cb903c` (the same production key as 1.4.0) | Command output |
| U-3 | Recommended | On a phone that came from 1.3.0, open NetVoice before changing anything | Background Listening shows OFF. This confirms BLR finding 1 on your devices (reinstall reset) | Screenshot |
| U-4 | Recommended | On 1.5.0, Settings › Application Updates › check now (internet needed) | "Up to date" while v1.4.0 is the latest published release. No download prompt for an older version | Screenshot |

## 2. Secure connection and server identity

| ID | Required? | Steps | Expected result | Evidence |
|---|---|---|---|---|
| I-1 | Required | Connect A to the laptop's IP | "Connecting…", then "Establishing secure connection…", then "● Secure connection established". The header shows "server <IP> · TLS 1.3". The server log shows `connected as '<name>'` | Screenshot, server log line |
| I-2 | Required | On A, type an IP of the laptop that the certificate does not name (for example its other adapter), or issue a certificate for a different IP | "Server identity verification failed: its certificate is not issued for the address …". It does not retry, and the username is not sent (no `connected as` line) | Screenshot, server log |
| I-3 | Required | Restart the server with a development certificate (`certificates.py dev`), so it is not from the Communication CA; connect | "…it is not a trusted NetVoice server…", one attempt, no retry | Screenshot, server log (handshake failure, no `connected as`) |
| I-4 | Required | Run server **1.3.0 or 1.4.0** on the laptop; connect the 1.5.0 phone | "Incompatible server version: … does not use the encrypted protocol of NetVoice 1.5.0 …", one attempt, no retry | Screenshot |
| I-5 | Required | Server 1.5.0; connect a phone still on **1.4.0** | "This app version does not match the server version." It stops retrying | Screenshot, server log (`legacy_protocol_rejected` in stats) |
| I-6 | Recommended | On A, set the date 2 years ahead (automatic time off); connect. Restore the date afterwards | "…its certificate has expired, or this phone's date and time are wrong…" | Screenshot |

## 3. Communication over the encrypted link

| ID | Required? | Phones | Steps | Expected result | Evidence |
|---|---|---|---|---|---|
| C-1 | Required | A, B | Both join General. A holds PTT and speaks; then B | Each hears the other clearly. While A talks, B's PTT is refused ("channel busy" or similar). The microphone indicator shows on the talking phone only while PTT is held | Notes on audio quality; server log `granted burst` / `released burst` |
| C-2 | Required | A, B | B invites A while A is in a channel; A accepts. Repeat with A declining | Accept starts a private call; both hear each other. Decline ends the invitation on both phones | Screenshots, server log `invitation N`, `direct session` |
| C-3 | Required | A, B | During a private call, end it, then switch A between General and Staff | The People list on B follows A's session. A hears only the channel it is in | Screenshots |
| C-4 | Required | A, B, C | A speaks in General; B and C listen | B and C both hear A. Server stats: `audio_forwarded` is about 2 × `audio_accepted` for the burst | Server stats lines |
| C-5 | Required | A, B, C, D | Two private calls at once (A↔B, C↔D), both pairs talking | Each pair hears only its partner; no audio crosses between the calls | Notes, server log of both direct sessions |
| C-6 | Required | A, B | Stop the server for 15 s, then start it again | Both phones show "Reconnecting…" with attempt numbers, then reconnect by themselves, return to their channel and work again | Screenshots, server log |
| C-7 | Required | A, B | Turn Wi-Fi off on A for 30 s, then on | B's list drops A within about 15–20 s; A reconnects by itself after Wi-Fi returns | Server log `disconnected`, then `connected as` |

## 4. Background Listening gate (BLR, ENC-11)

Background Listening **ON** on phone A. B observes A in the People list. Criteria numbers refer to the BLR acceptance
criteria in `ENCRYPTION_TRACKER.md`. If a phone has a battery manager (for example "sleeping apps"), record its
setting; if NetVoice is killed, set its battery use to Unrestricted, retest and note both results.

| ID | Required? | Steps | Expected result | Evidence |
|---|---|---|---|---|
| B-1 | Required (crit. 1) | A: press Home. Wait 5 min | B keeps seeing A throughout. B speaks in their shared channel and A hears it | Server log (no `disconnected` for A) |
| B-2 | Required (crit. 1) | A: open Recents and swipe NetVoice away. Wait 5 min | As B-1. The NetVoice notification stays | Server log, screenshot of the notification |
| B-3 | Required (crit. 1, 3) | Lock A's screen for **10 min** (the proposed minimum awaits your confirmation; 15 and 30 min are optional). B speaks every 2–3 min | B keeps seeing A. A plays every burst. The server log shows **one** `connected as 'A'` and no disconnect or reconnect during the locked period | Server log for the whole period; note the time of each burst |
| B-4 | Required (crit. 1) | With A locked, B (in another channel) invites A | A's lock screen shows the invitation notification. Accept and Decline both work from it | Photo or screenshot of the notification |
| B-5 | Required (crit. 2) | With USB debugging: `adb shell dumpsys power \| findstr NetVoice` while connected in the background, then after Disconnect, then after turning the switch OFF while connected | `PARTIAL_WAKE_LOCK 'NetVoice:BackgroundListening'` held while listening. A `REL` entry after Disconnect and after switching it off. Nothing held when not listening | Command output each time |
| B-6 | Required (crit. 4) | During B-3, capture on the laptop (S-6) | Only TLS records on TCP 6000 (no readable JSON or usernames). UDP 6001 datagrams start `4e 56 02` and are 686 bytes for voice | The capture file and its SHA-256; screenshot of the filtered view |
| B-7 | Required (crit. 5) | Full charge, then a 30 min screen-off run with the switch **ON** and connected; repeat with the switch **OFF**, everything else equal | Report the battery % used in each run (Settings › Battery, or `adb shell dumpsys batterystats`). A pass threshold is proposed from this first measurement and confirmed by you | Both readings with start and end times |
| B-8 | Required (crit. 6) | A: force-stop (App info › Force stop); then reconnect and press Disconnect; then reconnect and turn Wi-Fi off | Each time B's list drops A (force-stop and Disconnect at once; Wi-Fi loss within about 15–20 s) | Server log |
| B-9 | Required (crit. 6) | Throughout B-1 to B-4 | The microphone indicator (green dot) never appears on A while it is in the background | Your observation; note any exception with the time |
| B-10 | Recommended | Repeat B-3 on **1.4.0** with the switch ON (before updating) | If the server log shows `disconnected (timeout)` for A while its screen is off, that confirms BLR finding 4 (no wake lock in 1.4.0) | Server log |

## 5. Wireshark on a real network

| ID | Required? | Steps | Expected result | Evidence |
|---|---|---|---|---|
| W-1 | Required (ENC-13 on phones) | Capture C-1 and C-2 on the laptop (S-6) | Every TCP 6000 connection starts with a TLS handshake (TLS 1.3). No username, channel name or JSON is readable. UDP voice datagrams are 686 bytes, `4e 56 02` followed by a key id and packet number only | Capture file, SHA-256, screenshot |
| W-2 | Recommended | Same scenario with server 1.4.0 and two 1.4.0 phones | Usernames and JSON readable (the baseline), 660-byte voice | Capture file, SHA-256 |

## 6. Performance on phones

| ID | Required? | Steps | Expected result | Evidence |
|---|---|---|---|---|
| P-1 | Recommended | Screen-record A pressing Connect, 5 times | Time from tap to "● Secure connection established". On loopback the TLS handshake added about 3–4 ms; on Wi-Fi expect well under 1 s | Video timestamps |
| P-2 | Recommended | A and B side by side; A says a sharp sound; screen-record B | Perceived delay similar to 1.4.0 (the encryption added no measurable latency on loopback) | Notes |
| P-3 | Recommended | After C-1 to C-5, read the server stats | No `udp_auth_failed`, `udp_replay` or `audio_drop_*` counters other than expected ones | Stats lines |

## How to report

For each item, send: the ID, the date and time, the phone models and Android versions, the app and server versions,
**pass / fail / not run**, the evidence files, and any deviation. A failure goes to Conversation 1 in the failure
report format (`verification/README.md` §7). Physical results are added to the tracker as **[1-phone]** or
**[N-phone]**; emulator results stay as they are.
