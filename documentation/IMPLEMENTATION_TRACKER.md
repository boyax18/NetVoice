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
| 1 — Networking foundation | NET-01 | Python TCP server | Not started | Not started |
| 1 — Networking foundation | NET-02 | Android TCP client | Not started | Not started |
| 1 — Networking foundation | NET-03 | UDP endpoint registration and relay | Not started | Not started |
| 1 — Networking foundation | NET-04 | Physical phone connectivity verification | Not started | Not started |
| 2 — Audio engine | AUD-01 | Microphone recording | Not started | Not started |
| 2 — Audio engine | AUD-02 | PCM packetization | Not started | Not started |
| 2 — Audio engine | AUD-03 | Real-time audio playback | Not started | Not started |
| 2 — Audio engine | AUD-04 | Phone-to-phone voice verification | Not started | Not started |
| 3 — Walkie-talkie functionality | PTT-01 | Push-to-talk | Not started | Not started |
| 3 — Walkie-talkie functionality | PTT-02 | Speaking permissions and timeouts | Not started | Not started |
| 3 — Walkie-talkie functionality | PTT-03 | Connected users and speaker status | Not started | Not started |
| 3 — Walkie-talkie functionality | PTT-04 | Jitter buffering and packet handling | Not started | Not started |
| 4 — Communication sessions | SES-01 | Direct communication session management | Not started | Not started |
| 4 — Communication sessions | SES-02 | Group communication session management | Not started | Not started |
| 4 — Communication sessions | SES-03 | Speaking permission and independent session management | Not started | Not started |
| 4 — Communication sessions | SES-04 | Session isolation and cleanup | Not started | Not started |
| 5 — Mobile interface | UI-01 | Connection screen | Not started | Not started |
| 5 — Mobile interface | UI-02 | Push-to-talk communication screen | Not started | Not started |
| 5 — Mobile interface | UI-03 | Communication selection interface | Not started | Not started |
| 6 — Integration testing | TST-01 | Physical phone-to-phone communication | Not started | Not started |
| 6 — Integration testing | TST-02 | Offline operation | Not started | Not started |
| 6 — Integration testing | TST-03 | Simultaneous speaking attempts | Not started | Not started |
| 6 — Integration testing | TST-04 | Packet loss and connection failures | Not started | Not started |
| 6 — Integration testing | TST-05 | Wireshark analysis | Not started | Not started |
| 6 — Integration testing | TST-06 | Critical defect remediation | Not started | Not started |
| 7 — Finalization | FIN-01 | Final APK compilation | Not started | Not started |
| 7 — Finalization | FIN-02 | Technical documentation | Not started | Not started |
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
| TST-05 | — | Wireshark/TShark capture shows TCP 5000 control and UDP 5001 voice |
| TST-06 | Fixes for defects found | Regression suite passes |
| FIN-01 | Release-ready APK built | APK metadata checked; installed on phone |
| FIN-02 | Architecture, protocol, deployment, user manual, limitations | Documents match implementation |
| FIN-03 | Demonstration procedure | Demonstration performed with the required devices |

## Evidence notes

- **Owner-supplied ENV-01 evidence:** Windows 11 26H2, Python 3.13.7, Git 2.52.0, Java 25.0.4.1, Android Studio 2026.2.3.6, Android SDK API 37, Build-Tools 36.0.0, ADB 37.0.3, Wireshark/TShark 4.6.8, Npcap 1.88, successful wireless ADB, and a 30-second/541-packet capture.
- **Agent-revalidated ENV-01 evidence:** Python 3.13.7, Git 2.52.0, Java 25.0.4.1 from Android Studio's JBR, Wi-Fi address `192.168.100.46`, and TShark 4.6.8. Versions and network addresses can change.
- **Owner-supplied ENV-02 evidence:** Android Studio, SDK/API 37, Build-Tools 36.0.0, and a Galaxy A17 on Android 17/API 37 connected over wireless ADB at `192.168.100.64:34621`.
- **Agent-revalidated ENV-02 evidence:** SDK metadata reports platform API `37.0` and Build-Tools `36.0.0`; ADB 37.0.3 sees serial `192.168.100.64:34621` as `device`, model `SM_A176B`; phone Wi-Fi is `192.168.100.64/24`.
- A second physical phone remains required for end-to-end communication tests.

## Progress

Current overall implementation progress: **4/32**. Current overall verification progress: **4/32**.
