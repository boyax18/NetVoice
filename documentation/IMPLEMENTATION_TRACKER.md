# Implementation tracker

The fixed denominator is **32 task IDs**. Implementation and verification are tracked independently. Statuses are `Not started`, `In progress`, `Complete`, `Verified`, `Partially verified`, or `Blocked`; implementation status never implies verification status.

Evidence labels: **[auto]** automated tests with simulated clients, **[1-phone]** single physical phone, **[N-phone]** multiple physical phones, **[owner]** owner-supplied.

Change history: on 2026-12-09 the owner authorized replacing MON-01 … MON-04 (wireless monitoring, now excluded) with SES-01 … SES-04 and redefining UI-03 from "Network monitoring panel" to "Communication selection interface". The original monitoring tasks were never started. On 2026-12-09 the owner also required consent-based direct-call invitations (after multi-phone testing showed that a one-to-one call pulled the selected user out of General); SES-01, SES-04 and UI-03 acceptance criteria were updated accordingly, without changing any task ID.

For 1.2.2, the owner limited the acceptance requirement to receivers already in a channel and required restoration of both users' previous states.

| Phase | Task ID | Task | Implementation | Verification |
|---|---|---|---|---|
| 0 — Environment and initialization | ENV-01 | Environment verification | Complete: evidence recorded | Verified: owner results recorded; Python, Git, Java, Windows, and current Wi-Fi independently rechecked |
| 0 — Environment and initialization | ENV-02 | Android SDK and device configuration | Complete: evidence recorded | Verified: owner results recorded; SDK platform/build-tools metadata and ADB device rechecked |
| 0 — Environment and initialization | ENV-03 | Project initialization | Complete | Verified: Python, Gradle/dependencies, APK build, A17 install/launch/logs, and repository checks passed |
| 0 — Environment and initialization | ENV-04 | TCP/UDP protocol specification | Complete | Verified [auto]: vectors regenerate byte-identically and pass a reference layout check; tracker has 32 unique IDs; governance documents reconciled |
| 1 — Networking foundation | NET-01 | Python TCP server | Complete | Verified [auto]: hub unit tests and real-socket tests (partial reads, oversize frame, invalid JSON, duplicate names, resume, heartbeat timeout, abrupt disconnect); LAN smoke test via `192.168.100.46` |
| 1 — Networking foundation | NET-02 | Android TCP client | Complete | Verified [1-phone]: connects to the laptop server over Wi-Fi (socket bound to Wi-Fi), handshake, heartbeat (121 ping/117 pong in capture), status and error display, automatic reconnection after server restart, background/foreground resume, explicit disconnect/reconnect; JVM codec tests pass |
| 1 — Networking foundation | NET-03 | UDP endpoint registration and relay | Complete | Verified [auto]+[1-phone]: server tests (registration, spoofed source, invalid packets, recipient-only forwarding); phone REGISTER (28 B) / REGISTER_ACK seen in server log and capture, `registered=true` |
| 1 — Networking foundation | NET-04 | Physical phone connectivity verification | Complete: test performed on the Galaxy A17 | Verified [1-phone]: phone ↔ laptop TCP 5000 and UDP 5001 (the former default ports) registration in server log, app log and TShark capture |
| 2 — Audio engine | AUD-01 | Microphone recording | Complete: source changed to `MIC` after device testing | Partially verified [1-phone]: capture runs only while the floor is granted; with `MIC` an acoustic test signal arrives at −20 dBFS RMS without clipping. Owner speech through `MIC` not yet recorded (earlier speech through `VOICE_COMMUNICATION` was near-silent) |
| 2 — Audio engine | AUD-02 | PCM packetization | Complete | Verified [auto]+[1-phone]: encoder matches shared vectors; phone sends 660-byte datagrams at 49.9–50 pps with contiguous sequence numbers (laptop recording and TShark) |
| 2 — Audio engine | AUD-03 | Real-time audio playback | Complete | Verified [auto]+[1-phone]+[owner]: jitter-buffer tests; phone played simulated-client tones (150/150 frames, 0 concealed; direct call 100/100); owner heard them clearly |
| 2 — Audio engine | AUD-04 | Phone-to-phone voice verification | Complete: owner-run multi-phone session (12:15–13:30) | Verified [owner]+[N-phone, server-side]: the owner reports the physical multi-device testing as successful; server log shows two-way direct calls between physical phones (for example A17 → Clydeszz ×9 and Clydeszz → A17 ×7) and 507 talk bursts. Intelligibility is the owner's report and was not measured by the agent. Phones not instrumented (no ADB) |
| 3 — Walkie-talkie functionality | PTT-01 | Push-to-talk | Complete | Verified [auto]+[1-phone]+[owner]: floor protocol tests; press-and-hold requests, transmits only while granted, releases on lift and on touch cancel |
| 3 — Walkie-talkie functionality | PTT-02 | Speaking permissions and timeouts | Complete | Verified [auto]: contention (5 clients → 1 grant), idempotent grant, stale release, 60 s timeout revoke, speaker disconnect release, global mode |
| 3 — Walkie-talkie functionality | PTT-03 | Connected users and speaker status | Complete | Verified [auto]+[1-phone]+[owner]: roster/session snapshots; phone shows members, "Laptop is speaking", BUSY state and channel-clear state |
| 3 — Walkie-talkie functionality | PTT-04 | Jitter buffering and packet handling | Complete | Verified [auto]: 10 JVM tests (prebuffer, reorder, loss concealment, stall skip, duplicate/late, stale burst, reset, capacity/latency bound); server replay window tests |
| 4 — Communication sessions | SES-01 | Direct communication session management | Complete: immediate calls to idle users, explicit acceptance in channels, and pending-invitation cleanup when the receiver enters the lobby | Verified [auto]+[owner]+[N-phone]: simulated tests passed, the owner confirmed all three physical cases, and the live 1.2.3 log corroborated immediate starts and accept/decline |
| 4 — Communication sessions | SES-02 | Group communication session management | Complete | Verified [auto]+[1-phone]+[N-phone, server-side]+[owner]: one speaker → multiple simulated listeners over real sockets; in the owner's session, 67 ten-second windows had every General frame forwarded to ≥ 2 phones, up to 4 listeners per frame with 5 phones connected (12:45:32) |
| 4 — Communication sessions | SES-03 | Speaking permission and independent session management | Complete | Verified [auto]: two sessions speak concurrently with isolated recipients; `--floor global` denies with `global_busy` |
| 4 — Communication sessions | SES-04 | Session isolation and cleanup | Complete: server enforces exclusive membership and restores previous group or lobby | Verified [auto]: group join during a private call is refused, call end restores both online users, peer disconnect restores the remaining user, stale audio is rejected, and group audio resumes |
| 5 — Mobile interface | UI-01 | Connection screen | Complete | Verified [1-phone]: used to connect; username/IP validation messages; Wi-Fi address line; permission prompts |
| 5 — Mobile interface | UI-02 | Push-to-talk communication screen | Complete | Verified [1-phone]+[owner]: session name, members, speaker, HOLD TO TALK / BUSY states, notices, leave |
| 5 — Mobile interface | UI-03 | Communication selection interface | Complete: People identifies idle users and keeps the Accept/Decline/Cancel banner for invitations | Verified [auto]+[owner]+[N-phone]: owner confirmed immediate calls, in-channel invitations, and the banner clearing when the receiver leaves the channel |
| 6 — Integration testing | TST-01 | Physical phone-to-phone communication | Complete: owner-run session with up to 5 phones | Verified [owner]+[N-phone, server-side]: owner reports successful communication across multiple Android devices; 42 connections from 5 client names on TCP 6000, 44 direct calls and group traffic in both directions (server log) |
| 6 — Integration testing | TST-02 | Offline operation | Complete: owner disconnected the internet; agent analysed the logs | Verified [1-phone] (A17 instrumented): during a ≈52 s outage confirmed by Android's failing internet validation, with no cellular service, NetVoice stayed connected and 139/139 voice frames were relayed over the LAN to the other phone. No capture of the window; receiving-phone playback not instrumented |
| 6 — Integration testing | TST-03 | Simultaneous speaking attempts | Complete: owner multi-phone session | Verified [auto]+[1-phone]+[N-phone, server-side]: contention tests; 802 `busy` denials between physical phones (no simulated clients were connected) with one speaker per session; 44 grants while another session was speaking (independent sessions) |
| 6 — Integration testing | TST-04 | Packet loss and connection failures | Complete: test performed | Verified [auto]+[1-phone]: loss/invalid/replayed packet tests; phone explicit disconnect/reconnect, server restart with automatic rejoin, background/foreground resume. Wi-Fi loss/roaming not tested |
| 6 — Integration testing | TST-05 | Wireshark analysis | Complete: 597 s TShark capture analysed | Verified [1-phone]: TCP 5000 length-prefixed JSON and UDP 5001 voice datagrams (former default ports) decoded (0 malformed), 50 pps, no loss on the LAN, one 3.2 s Wi-Fi stall recovered by TCP |
| 6 — Integration testing | TST-06 | Critical defect remediation | Complete: earlier networking and single-phone fixes plus the revised private-call and lobby-invitation behavior | Partially verified: Python 86 and Android JVM 25 pass. Owner confirmed the physical idle-call retest on server 1.2.3. Wi-Fi transitions still need physical checks |
| 7 — Finalization | FIN-01 | Final APK compilation | Complete: `release/NetVoice.apk` built as versionCode 8 / 1.3.0 | Partially verified [auto]. Build, version metadata, v2/v3 signature with the previous certificate, and SHA-256 checked. Physical installation of 1.3.0 pending |
| 7 — Finalization | FIN-02 | Technical documentation | In progress: deployment and user documentation cover offline, routed and isolated networks, current IPv4 display, connection recovery and approved network use | Not verified: final pass after physical invitation and networking checks |
| 7 — Finalization | FIN-03 | Final demonstration | Not started | Not started |

## Acceptance criteria

| Task | Implementation done when | Verified when |
|---|---|---|
| ENV-04 | `protocol/README.md` defines framing, messages, UDP layouts, state machines, timeouts, reconnection, and test vectors; governance documents reconciled | Vectors regenerate identically; tracker has 32 unique IDs; documents consistent |
| NET-01 | Server accepts TCP clients, validates `hello`, assigns ids, maintains registry, heartbeat/timeout, cleanup | [auto] multi-client tests incl. partial reads, oversize frames, invalid JSON, duplicates, timeout |
| NET-02 | Android client connects, handshakes, heartbeats, shows status/errors, reconnects | Unit tests pass; APK builds; [1-phone] phone connects to laptop server |
| NET-03 | UDP registration with token, validated relay per §3.2 | [auto] registration, spoofed source, invalid packets, forwarding to intended recipients only |
| NET-04 | — (verification task) | [1-phone] phone ↔ laptop TCP + UDP registration observed in server log |
| AUD-01 | `AudioRecord` capture with runtime permission handling | [1-phone] captured speech reaches the server (non-silent PCM recorded by a simulated client) |
| AUD-02 | 640-byte frames packetized per §3 | Unit tests against vectors; [1-phone] 50 pkt/s observed |
| AUD-03 | `AudioTrack` streaming playback with jitter buffer | [1-phone] phone plays a simulated-client stream (owner listens) |
| AUD-04 | — (verification task) | [2-phone] intelligible speech in both directions |
| PTT-01 | Press-and-hold requests floor; capture only while granted; release/cancel | [auto] floor protocol; [1-phone] button behavior |
| PTT-02 | One speaker per session, grant/deny/timeout, disconnect releases | [auto] contention, timeout, speaker-disconnect tests |
| PTT-03 | Roster and current speaker shown | [auto] roster/session messages; [1-phone] UI shows them |
| PTT-04 | Bounded jitter buffer, loss concealment, reordering, stale-burst rejection | Unit tests with loss/reorder/duplicate/stale bursts |
| SES-01 | Immediate direct call to idle recipient. Explicit acceptance for a recipient in a group | [auto] online lobby, immediate and invitation-based calls, busy/speaker protection, accept/decline/cancel/expiry/disconnect and voice isolation. [2-phone] both call paths and decline |
| SES-02 | Group sessions with multiple listeners | [auto] one speaker → multiple listeners; [3-phone] physical |
| SES-03 | Per-session floors (`--floor session`) and global option | [auto] two sessions speak concurrently; global mode denies |
| SES-04 | Exclusive membership, session cleanup and restoration of each user's previous group or lobby | [auto] group join refusal during a call, end/disconnect restoration, and stale-packet isolation |
| UI-01 | Connection screen (username, server IP, status, errors) | [1-phone] screen used to connect |
| UI-02 | PTT screen (session, speaker, PTT status, prominent button) | [1-phone] button and status behavior |
| UI-03 | Users and groups list, online idle status, immediate calls and Accept/Decline/Cancel invitations | [1-phone] selection and UI. [2-phone] immediate and invitation-based call paths |
| TST-01 | — | [2-phone] bidirectional voice |
| TST-02 | — | [1-phone]+ with internet disconnected and mobile data off |
| TST-03 | — | [auto] + [2-phone] competing speakers |
| TST-04 | — | [auto] loss/invalid packets; [1-phone] disconnect/reconnect and server restart |
| TST-05 | — | Wireshark/TShark capture shows TCP control and UDP voice on the configured ports (default 6000/6001) |
| TST-06 | Fixes for defects found | Regression suite passes |
| FIN-01 | Release-ready APK built | APK metadata checked; installed on phone |
| FIN-02 | Architecture, protocol, deployment, user manual, limitations | Documents match implementation |
| FIN-03 | Demonstration procedure | Demonstration performed with the required devices |

## Evidence notes

- **Owner-supplied ENV-01 evidence:** Windows 11 26H2, Python 3.13.7, Git 2.52.0, Java 25.0.4.1, Android Studio 2026.2.3.6, Android SDK API 37, Build-Tools 36.0.0, ADB 37.0.3, Wireshark/TShark 4.6.8, Npcap 1.88, successful wireless ADB, and a 30-second/541-packet capture.
- **Agent-revalidated ENV-01 evidence:** Python 3.13.7, Git 2.52.0, Java 25.0.4.1 from Android Studio's JBR, Wi-Fi address `192.168.100.46`, and TShark 4.6.8. Versions and network addresses can change.
- **Owner-supplied ENV-02 evidence:** Android Studio, SDK/API 37, Build-Tools 36.0.0, and a Galaxy A17 on Android 17/API 37 connected over wireless ADB at `192.168.100.64:34621`.
- **Agent-revalidated ENV-02 evidence:** SDK metadata reports platform API `37.0` and Build-Tools `36.0.0`; ADB 37.0.3 sees serial `192.168.100.64:34621` as `device`, model `SM_A176B`; phone Wi-Fi is `192.168.100.64/24`.
- **Agent-run Checkpoint 6 evidence (single physical phone):** Galaxy A17 at `192.168.100.64` on 2.4 GHz channel 7, laptop server at `192.168.100.46`, laptop simulated client as the second party; details in `TEST_REPORT.md`. [owner] heard playback, saw the speaker/BUSY states, and pressed PTT.
- **Checkpoint 7 evidence:** owner-performed internet outage analysed from A17 logs and the server log; second phone client "Lisa" at `192.168.100.22` (owner reports a TECNO SPARK 20) seen on the server but not instrumented.
- **Owner multi-phone session (2026-12-09 12:15–13:30, laptop on `172.28.53.0/24`, 5 GHz):** owner-performed with up to 5 phones running 1.1.0; analysed by the agent from the server log only (no ADB, no capture, phone models not recorded). Details in `TEST_REPORT.md`, Checkpoint 8.
- **Port change (2026-12-09):** defaults are now TCP 6000/UDP 6001. Physical evidence for NET-04, TST-05 and earlier checkpoints was collected on the former ports 5000/5001 with the same protocol version; the 1.1.0 app was then used by the owner on several phones on 6000/6001 (server log).
- A second physical phone is now available (TECNO SPARK 20). Three phones are required for physical one-speaker/multi-listener tests and four for two concurrent two-person sessions; only two are available.

## Scope extension approved 2026-12-10

These requirements have their own implementation and verification status. The original denominator remains 32 task IDs. Historical results above apply to the versions tested.

| Requirement | Implementation | Verification |
|---|---|---|
| Server-authoritative invitations for group and private receivers, bounded acceptance during speech, atomic switching and original restoration | Complete in server 1.3.0 | Verified [auto] with hub and real TCP/UDP tests. [N-phone] pending. |
| Opt-in Android Background Listening, microphone restricted to foreground PTT, and same-session continuity while the connection remains live | Complete in Android 1.3.0 | Verified [auto] for lifecycle and microphone policy. Device lifecycle and playback pending. |
| Local request and service notifications, playback isolation on switch or reconnect, and clean stop | Complete in Android 1.3.0 | Verified [auto] for action validation and a simulated playback queue. Physical notification and audio checks pending. |
| Regression, Linux container, offline LAN, screen-off reception, performance, and release compatibility | Automated checks and signed APK completed. Physical test execution is pending. | [auto] 91 Python tests each on Windows, Ubuntu WSL2, and isolated Docker. TCP 6000 and UDP 6001 passed on WSL2 and Docker loopback. 32 Android JVM tests, release build, signing, and metadata checks passed. Docker host port publishing and physical checks are pending. |

## NetVoice 1.4.0 (separate tracker)

Automatic application updates and distribution are tracked as UPD-01 … UPD-13 in `UPDATER_TRACKER.md` with their own denominator of 13. They do not change the 32 IDs or the counts below. The 1.3.0 APK referenced by FIN-01 moved to `release/archive/1.3.0/NetVoice-1.3.0.apk` (bytes unchanged); the 1.4.0 release file is `release/netvoice.apk`.

2026-12-15: the owner's first 1.4.0 production build was signed with APK Signature Scheme v2 only, because AGP 9.1.1 leaves v3 off unless it is enabled. Release signing now enables v2 and v3 explicitly, and builds without both are refused. This was verified with disposable keys. The owner's rerun then produced production-signed 1.4.0 (versionCode 11) and the two update-test builds, all independently re-verified; the stable artifacts are committed in `release/` and nothing is published. Details are in `UPDATER_TRACKER.md` (UPD-02, UPD-03) and `TEST_REPORT.md`.

## NetVoice 1.5.0 (separate tracker)

Communication encryption is tracked as ENC-01 … ENC-18 in `ENCRYPTION_TRACKER.md` with its own denominator of 18. It does not change the 32 IDs or the counts below. The owner approved the design (`SECURITY_ARCHITECTURE.md`, D1–D5) on 2026-12-15. Task 1 (1.4.0) was accepted by the owner on 2026-12-15 (`UPDATER_TRACKER.md`).

From 1.5.0 the protocol is version 2: TLS on TCP 6000 and AES-256-GCM on UDP 6001. The 1.3.0 server and 1.4.0 app behaviour verified by the IDs below still describes those versions. The same functions in 1.5.0 (sessions, invitations, floor control, Background Listening) are re-verified under ENC-10, ENC-11, ENC-15 and the BLR gate.

## Progress

Current overall implementation progress: **30/32**. Current overall verification progress: **27/32**. The owner-confirmed physical retest verifies SES-01 and UI-03. See `TEST_REPORT.md` for the source of each result.

Verification tasks (NET-04, AUD-04, TST-01 … TST-05, FIN-03) count as implemented only once the test has been performed.
