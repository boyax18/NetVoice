# Implementation tracker

The fixed denominator is **32 task IDs**. Implementation and verification are tracked independently. Statuses are `Not started`, `In progress`, `Complete`, `Verified`, `Partially verified`, or `Blocked`; implementation status never implies verification status.

Evidence labels: **[auto]** automated tests with simulated clients, **[1-phone]** single physical phone, **[N-phone]** multiple physical phones, **[owner]** owner-supplied.

Change history: on 2026-12-09 the owner authorized replacing MON-01 … MON-04 (wireless monitoring, now excluded) with SES-01 … SES-04 and redefining UI-03 from "Network monitoring panel" to "Communication selection interface". The original monitoring tasks were never started.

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
| 2 — Audio engine | AUD-04 | Phone-to-phone voice verification | In progress: owner-run calls between the A17 and a second device | Partially verified [2-phone, server-side]: A17 ↔ `192.168.100.22` direct calls with voice in both directions (server log); A17 played 306/332 received frames. Intelligibility not yet confirmed by the owner; second phone not instrumented |
| 3 — Walkie-talkie functionality | PTT-01 | Push-to-talk | Complete | Verified [auto]+[1-phone]+[owner]: floor protocol tests; press-and-hold requests, transmits only while granted, releases on lift and on touch cancel |
| 3 — Walkie-talkie functionality | PTT-02 | Speaking permissions and timeouts | Complete | Verified [auto]: contention (5 clients → 1 grant), idempotent grant, stale release, 60 s timeout revoke, speaker disconnect release, global mode |
| 3 — Walkie-talkie functionality | PTT-03 | Connected users and speaker status | Complete | Verified [auto]+[1-phone]+[owner]: roster/session snapshots; phone shows members, "Laptop is speaking", BUSY state and channel-clear state |
| 3 — Walkie-talkie functionality | PTT-04 | Jitter buffering and packet handling | Complete | Verified [auto]: 10 JVM tests (prebuffer, reorder, loss concealment, stall skip, duplicate/late, stale burst, reset, capacity/latency bound); server replay window tests |
| 4 — Communication sessions | SES-01 | Direct communication session management | Complete | Verified [auto]: direct audio reaches only the peer; busy/unknown/self-call; call ends on leave, switch, disconnect |
| 4 — Communication sessions | SES-02 | Group communication session management | Complete | Partially verified [auto]+[1-phone]: one speaker → multiple simulated listeners over real sockets; phone joins General and exchanges audio with the simulated client. [3-phone] pending |
| 4 — Communication sessions | SES-03 | Speaking permission and independent session management | Complete | Verified [auto]: two sessions speak concurrently with isolated recipients; `--floor global` denies with `global_busy` |
| 4 — Communication sessions | SES-04 | Session isolation and cleanup | Complete | Verified [auto]: switching/leaving releases floor, no old-session forwarding, stale-burst packets rejected |
| 5 — Mobile interface | UI-01 | Connection screen | Complete | Verified [1-phone]: used to connect; username/IP validation messages; Wi-Fi address line; permission prompts |
| 5 — Mobile interface | UI-02 | Push-to-talk communication screen | Complete | Verified [1-phone]+[owner]: session name, members, speaker, HOLD TO TALK / BUSY states, notices, leave |
| 5 — Mobile interface | UI-03 | Communication selection interface | Complete | Verified [1-phone]: group channel list and People list; tapping General joins the group; tapping a person starts a private call (session 1000) |
| 6 — Integration testing | TST-01 | Physical phone-to-phone communication | In progress: owner-run calls observed | Partially verified [2-phone, server-side]: bidirectional direct sessions 1001/1003/1004 and group traffic between two physical devices; owner confirmation of audio quality pending |
| 6 — Integration testing | TST-02 | Offline operation | Complete: owner disconnected the internet; agent analysed the logs | Verified [1-phone] (A17 instrumented): during a ≈52 s outage confirmed by Android's failing internet validation, with no cellular service, NetVoice stayed connected and 139/139 voice frames were relayed over the LAN to the other phone. No capture of the window; receiving-phone playback not instrumented |
| 6 — Integration testing | TST-03 | Simultaneous speaking attempts | In progress: automated and single-phone parts performed | Partially verified [auto]+[1-phone]: contention tests; phone denied with `busy` while the simulated client speaks. [2-phone] competing speakers pending |
| 6 — Integration testing | TST-04 | Packet loss and connection failures | Complete: test performed | Verified [auto]+[1-phone]: loss/invalid/replayed packet tests; phone explicit disconnect/reconnect, server restart with automatic rejoin, background/foreground resume. Wi-Fi loss/roaming not tested |
| 6 — Integration testing | TST-05 | Wireshark analysis | Complete: 597 s TShark capture analysed | Verified [1-phone]: TCP 5000 length-prefixed JSON and UDP 5001 voice datagrams (former default ports) decoded (0 malformed), 50 pps, no loss on the LAN, one 3.2 s Wi-Fi stall recovered by TCP |
| 6 — Integration testing | TST-06 | Critical defect remediation | In progress: 5 phone-found defects fixed | Partially verified: regression suites pass (Python 59, Android JVM 18 after the 2026-12-09 port change) and each phone-found fix re-checked on the phone; continues through multi-phone testing |
| 7 — Finalization | FIN-01 | Final APK compilation | Complete: `release/NetVoice.apk` rebuilt as versionCode 4 / 1.1.0 for the TCP 6000/UDP 6001 default ports | Verified [auto]+[owner]: `apksigner verify` (v2, same local debug certificate), metadata checked, SHA-256 recorded, connectivity on 6000/6001 checked with simulated clients; the owner installed it on several phones, which connected to TCP 6000 (server log: 42 connections, 12:15–13:30). versionCode 3 had been installed in place on the A17 [1-phone] |
| 7 — Finalization | FIN-02 | Technical documentation | In progress: architecture, deployment, user manual, demonstration, limitations drafted | Not verified: awaiting physical results and final APK |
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
| SES-01 | Direct sessions with explicit recipient | [auto] direct audio reaches only the peer; busy handling |
| SES-02 | Group sessions with multiple listeners | [auto] one speaker → multiple listeners; [3-phone] physical |
| SES-03 | Per-session floors (`--floor session`) and global option | [auto] two sessions speak concurrently; global mode denies |
| SES-04 | Session switch/leave/disconnect cleanup; no audio leakage | [auto] isolation and stale-packet tests |
| UI-01 | Connection screen (username, server IP, status, errors) | [1-phone] screen used to connect |
| UI-02 | PTT screen (session, speaker, PTT status, prominent button) | [1-phone] button and status behavior |
| UI-03 | Users and groups list, select direct or group | [1-phone] selection and session entry |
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
- **Port change (2026-12-09):** defaults are now TCP 6000/UDP 6001. Physical evidence for NET-04, TST-05 and earlier checkpoints was collected on the former ports 5000/5001 with the same protocol version; the 1.1.0 app was then used by the owner on several phones on 6000/6001 (server log).
- A second physical phone is now available (TECNO SPARK 20). Three phones are required for physical one-speaker/multi-listener tests and four for two concurrent two-person sessions; only two are available.

## Progress

Current overall implementation progress: **26/32**. Current overall verification progress: **24/32**.

Verification tasks (NET-04, AUD-04, TST-01 … TST-05, FIN-03) count as implemented only once the test has been performed.
