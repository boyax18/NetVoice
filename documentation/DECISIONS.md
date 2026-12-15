# Technical decisions

## ENV-03

| Decision | Rationale |
|---|---|
| Initialize an independent Git repository at the NetVoice workspace root | Explicitly authorized; prevents staging or committing the unrelated parent repository's existing personal changes. No remote is configured. |
| Use AGP 9.1.1 with Gradle Wrapper 9.3.1 | AGP 9.1.1 officially supports API 37 and requires Gradle 9.3.1 or newer. This stable pairing supports the installed SDK while avoiding unnecessary SDK installs. |
| Use existing Java 25.0.4.1 | Gradle 9.3.1 explicitly supports Java 25 as a runtime. No JDK downgrade or extra JDK is needed. |
| Use AGP built-in Kotlin (KGP runtime minimum 2.2.10) | AGP 9 enables built-in Kotlin and carries its Kotlin Gradle plugin runtime dependency. Applying the separate Kotlin Android plugin is incompatible with AGP 9's new DSL and unnecessary. |
| Compile and target API 37; minimum API 26 | Use the installed, metadata-verified API 37 platform and the connected API 37 device; retain a practical lower app baseline without needing more SDK packages. |
| Keep the starter activity platform-native and dependency-free | ENV-03 requires only a launchable name display. No UI, networking, or audio framework is needed. |
| Keep the Python entry point inert | Provide a successful executable foundation without implementing TCP or UDP services before authorization. |

## Scope boundary (historical, ENV-03)

ENV-03 ended at project initialization. Later tasks were authorized on 2026-12-09 (see ENV-04).

## ENV-04 — governance and protocol (2026-12-09)

| Decision | Rationale |
|---|---|
| Continuous execution of ENV-04 … FIN-03 with checkpoints | Owner authorization in the master implementation prompt; recorded in `AGENTS.md` and `MASTER_WORKFLOW.md`. |
| Replace MON-01 … MON-04 with SES-01 … SES-04; redefine UI-03 as the communication selection interface | Monitoring dashboards are now excluded; owner explicitly authorized the replacement. The denominator stays 32. The MON tasks had never started, so no evidence is lost. |
| Remove `WifiInfo` wireless measurement from the approved technologies | RSSI/frequency monitoring is excluded. Wi-Fi band use is a property of the hardware, not of NetVoice. |
| Per-session speaking floor by default, with `--floor global` server option | The proposal implies one speaker at a time; the extension requires one speaker per session. Supporting both keeps the proposal's behavior available and makes the active mode explicit in `welcome.floor_scope`. |
| Groups are server-configured channels (`--groups`, default `General,Staff,Trainees`) | Deterministic, matches walkie-talkie channels, needs no administrator UI or persistence. |
| Direct sessions connect immediately without an accept step, unless the peer is busy | Mirrors a radio private call and avoids an invitation state machine; a user can leave at any time. Busy = already in a direct session or currently speaking. **Superseded on 2026-12-09 by consent-based invitations (see "Direct-call invitations").** |
| Full-snapshot `roster` and `session` messages instead of deltas | Small user counts; snapshots are idempotent and avoid client desynchronization. |
| UDP endpoint learned from the source address of a token-bearing REGISTER | Works through NAT and across routed subnets; the client never needs to know its own address. |
| Audio forwarded unchanged; server validates source endpoint, session, speaker, burst, rate, and replay window | Simple, low-latency relay that is server-authoritative and prevents stale bursts from leaking. |
| Server-wide monotonically increasing `burst_id` | Distinguishes every talk burst so receivers and the server can reject stale packets. |
| Reconnection via `resume_token` that replaces a stale connection with the same username | Avoids a 15-second `username_taken` window after Wi-Fi drops while preventing name hijacking by other clients. |
| Header big-endian, PCM little-endian | Network byte order for protocol fields; PCM kept in Android's native format to avoid per-sample conversion. |
| No secure authentication or encryption | Out of scope for the proposal; documented explicitly so nothing is over-claimed. |

## Checkpoints 2–5 — implementation (2026-12-09)

| Decision | Rationale |
|---|---|
| Server split into an I/O-free `Hub` and an asyncio transport | Every protocol rule is unit-tested deterministically with a fake clock; asyncio's single thread removes locking. |
| Server-side token buckets (control 20/s burst 40; audio 60/s burst 25) and a 64-packet anti-replay window | Bounded resource use and rejection of duplicate/replayed audio, as required by the specification. |
| `--max-talk-seconds` limited to 5–600 | Keeps every burst below 65,536 frames so the uint16 sequence never wraps within a burst. |
| Simulated client (`server/netvoice/simclient.py`, CLI `server/sim_client.py`) | Protocol verification without phones, and a laptop-side peer for single-phone tests. Results are labelled [auto]. |
| Android: platform APIs only; programmatic views; no AndroidX | Approved scope excludes unnecessary frameworks and keeps the APK small (~0.9 MB). |
| Android test-only dependencies: JUnit 4.13.2 and `org.json` 20240303 | Needed to run JVM unit tests; `android.jar` contains only stubs for `org.json`. Not packaged in the APK. |
| One controller `HandlerThread` with connection generations | All client state changes are serialized; callbacks from stale connections are ignored. |
| Bind TCP and UDP sockets to the Wi-Fi `Network` | Keeps traffic on Wi-Fi when Android treats a no-internet Wi-Fi as non-default and mobile data is on. |
| Runtime request for `ACCESS_LOCAL_NETWORK` on API 37+ | Android 17 local network protection. The code also works if the permission is install-time. Confirmed in Checkpoint 6: `dangerous` (runtime) on the Galaxy A17, shown as the "Nearby devices" prompt. |
| Capture `VOICE_COMMUNICATION` (fallback `MIC`); playback `USAGE_MEDIA`/speech on the loudspeaker | Voice processing for intelligibility; walkie-talkie audio should come from the loudspeaker, with hardware volume keys controlling media volume. **Capture source superseded in Checkpoint 6** (now `MIC`, fallback `VOICE_COMMUNICATION`); playback unchanged. |
| Jitter buffer: 3-frame prebuffer, capacity 25, latency trim above 10, conceal (attenuated repeat) only when later frames prove a loss | Low latency (~60 ms buffering) with bounded memory, reordering tolerance, and no stale-burst playback. |
| Disconnect when the app leaves the foreground; reconnect and rejoin the last group on return | Background voice communication is excluded. The screen is kept on while connected. |
| Press-and-hold PTT disables parent scroll interception | Prevents a small finger drag from cancelling a transmission. |

## Checkpoint 6 — single-phone physical verification (2026-12-09)

| Decision | Rationale |
|---|---|
| Capture with `MediaRecorder.AudioSource.MIC` by default; `VOICE_COMMUNICATION` only as fallback | Half-duplex push-to-talk never plays and captures at the same time on one phone, so echo cancellation is not needed. On the Galaxy A17 the same acoustic test signal arrived at −61.0/−59.2 dBFS RMS with `VOICE_COMMUNICATION` and −20.9/−20.0 dBFS with `MIC` (no clipping), and two owner speech attempts through `VOICE_COMMUNICATION` were near-silent (−59 to −68 dBFS). Other phones may differ; the fallback keeps capture working if `MIC` cannot be opened. |
| Hidden diagnostic switch `--es nv_audio_source mic\|voice` on the launch intent, persisted in app preferences; per-burst RMS/peak logged under tag `NetVoiceCapture` | Lets the capture path be compared on a specific phone over ADB without a settings screen (no UI added). It only selects between two microphone sources. |
| `NetVoiceClient.activityStarted/activityStopped` with a started-instance counter and listener identity check | Defect found on the phone: when a notification relaunched the task, the old `MainActivity` instance's `onStop` ran after the new instance's `onStart` and cleared the new listener, leaving the UI on the connect screen while connected. Background disconnect now happens only when no instance is started. |
| Connect pressed while already connected/connecting to the same server as the same user republishes state instead of reconnecting | Avoids needless reconnections and makes a stale screen recover on the next press. |
| `FLAG_KEEP_SCREEN_ON` changed only on online/offline transitions | Setting a window flag always triggers a WindowManager relayout; it was being set on every state update (several per second while talking). |
| Busy-denial notice cleared automatically once nobody is speaking | The "X is speaking. Wait until the channel is clear." notice previously stayed after the channel cleared. |
| Reconnect attempt number captured in a local before `update {}` | Defect: inside the `UiState` receiver lambda, `reconnectAttempt` resolved to the stale `UiState` property, so the UI always showed "attempt 0". |
| Release build type signed with the local Android debug key; minification off | Produces a demonstration APK that installs as an in-place update over the tested debug build without creating or storing a release keystore. Not suitable for store distribution. Minification is off so the release build behaves exactly like the tested code. |
| Single-phone tests use the laptop simulated client as the second party | Only one physical phone is available. Results are labelled [1-phone] + simulated peer and are not presented as phone-to-phone verification. |

## Default port change (2026-12-09)

| Decision | Rationale |
|---|---|
| Default ports changed from TCP 5000/UDP 5001 to **TCP 6000/UDP 6001** (owner request) | Before the change, `Get-NetTCPConnection`/`Get-NetUDPEndpoint` showed nothing on 6000/6001, and `netsh int ipv4 show excludedportrange` showed that neither port was reserved. The existing Windows Firewall rules allow `python.exe` inbound on any port, so no firewall change was needed on the development laptop. |
| One source of truth per language: `server/netvoice/protocol.py` `TCP_PORT`/`UDP_PORT` (used by `ServerConfig`, `HubConfig`, `SimClient`, `main.py`, `sim_client.py`) and Android `Protocol.TCP_PORT` | Removes duplicate literals that could drift. Tests check every default against these constants (`test_main.py`) and the Android constant (`ProtocolTest`). |
| Protocol version stays **1** | Ports are not part of the wire format: the frames, packets and test vectors are unchanged, and the client learns the UDP port from `welcome.udp_port`. |
| App version 1.1.0 (versionCode 4), same signing certificate | The Android app only hard-codes the control port, so a 1.0.0 app (versionCode ≤ 3) cannot reach a server on the new default. Phones must be updated in place with the new APK, or the server can be started with `--tcp-port 5000` for old apps (UDP then follows `--udp-port`, announced in `welcome`). |
| Wireshark analysis uses Decode As for TCP 6000 | Wireshark assigns TCP 6000 to the X11 dissector, which misreads NetVoice frames. `-d tcp.port==6000,data -d udp.port==6001,data` shows the raw payload. |

## Direct-call invitations (2026-12-09)

Historical 1.2.0 behavior. The owner requested invitations after multi-phone testing showed that a one-to-one call pulled the selected user out of General. The 1.2.2 revision below supersedes the call-start, reciprocal-call, and group-switch rules.

| Decision | Rationale |
|---|---|
| `call` now creates an invitation; new client messages `call_accept`, `call_decline`, `call_cancel` (`invite_id`) and server messages `invite`, `invite_closed`; protocol version stays 1 | Additive control messages only. UDP packets, audio and ports 6000/6001 are unchanged. Keeping version 1 lets older apps connect: their `call` becomes an invitation the other user must accept, and they ignore unknown server messages. A version bump would have locked them out. |
| All invitation rules are enforced in the server `Hub` | The server stays authoritative. A modified or older client cannot pull another user into a call. Both users stay in their sessions until acceptance. |
| One pending invitation per user (as caller or invited user); `peer_busy` / `invite_pending` otherwise | Avoids queues and ambiguous multi-invite UIs. A caller must cancel before inviting someone else. |
| Users who are speaking or in a direct session cannot be invited; a caller in a direct session gets `already_in_call` | An invitation must not interrupt an active speaker or an existing private call. |
| Acceptance refused with `speaking` while either user holds a floor; the invitation stays pending | Acceptance moves both users out of their groups. Doing that mid-burst would cut off a speaker, so the user retries after the speaker finishes. |
| Crossed invitations (B calls A while A's invitation to B is pending) count as acceptance | Both users asked for the same call. Rejecting one of them as busy would leave both waiting. |
| 30 s expiry checked in the server's 250 ms `tick` (`invite_timeout_ms`, not a command-line option) | Required by the owner. The server clock decides, so a phone's clock or a lost tap cannot keep an invitation alive. |
| The server records each user's group at acceptance and returns both users there when the call ends (leave, peer disconnect, or peer switching group). The app also keeps that group for reconnection | Required by the owner. A user who explicitly joins another group goes there instead. Users not in a group before the call return to the lobby. |
| Android: banner with Accept/Decline (invited user) or Cancel (caller) on both screens, a short vibration for an incoming invitation, and amber status in People. No ringtone or notification | Minimal UI that satisfies the requirement. Background operation is out of scope, so a system notification would never be seen. |

## Networking reliability (2026-12-09)

| Decision | Rationale |
|---|---|
| Use Windows IP Helper interface and unicast tables and compare snapshots every two seconds | The hardware flag and interface type distinguish physical Wi-Fi and Ethernet from software adapters without relying on adapter names or hostname resolution. Reading on a worker keeps polling independent of the relay. Wildcard sockets already accept traffic on newly assigned addresses. |
| Observe IPv4 on non-VPN Wi-Fi only. Pin TCP and UDP to the same Android `Network` for each attempt | Separate lookups could select different networks, and nullable socket bindings could use mobile data or another default network. Wi-Fi without internet remains eligible. The client closes both sockets after the selected link is lost or its IPv4 addresses change. |
| Keep the connection form accessible during reconnection | Users can replace a stale IP or cancel retries. Reconnection to the saved server can resume a session and rejoin the last group. An edited IP starts a new connection without the old server's resume token. |
| Reject replayed sequences before charging the voice token bucket | Duplicate packets used to consume allowance before rejection. New sequences still face the 60/s, capacity-25 limit. The historical 516 drops lack arrival timestamps and cannot be attributed to a specific cause. |
| App version 1.2.1 (versionCode 6), same signing certificate and protocol version | Supports an in-place update for installations signed with the repository's existing debug certificate. Control remains on TCP 6000 and the server's default voice port remains UDP 6001. |

[Windows adapter flags](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/ns-netioapi-mib_if_row2), [Windows unicast addresses](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-getunicastipaddresstable), [Android network callbacks](https://developer.android.com/reference/android/net/ConnectivityManager.NetworkCallback).

## Private-call routing (1.2.2, 2026-12-09)

| Decision | Rationale |
|---|---|
| A new call opens immediately for an idle receiver and sends an invitation to a receiver in a group | The server already tracks an online lobby user with no session. The receiver stays in their group until explicitly accepting. |
| An existing invitation keeps its acceptance requirement after a group change or reciprocal call | Tapping a name cannot implicitly accept an invitation. Server 1.2.3 updates what happens when the receiver leaves for the lobby. |
| Block a private-call transition while either affected group has an active speaker. Block voluntary call termination while the direct floor is held | Both participants can finish hearing the current transmission. Disconnects still clean up immediately. |
| Require the private call to end before joining another group | The server can restore both previous states on a normal call end and enforces one session per user. Android remembers the actual preceding group for automatic reconnect. |
| Keep protocol version 1 and the existing signing certificate. Advance the server and app to 1.2.2 (versionCode 7) | Existing control messages express both paths. Port 6000 TCP and port 6001 UDP remain the defaults. |

## Lobby invitation cleanup (server 1.2.3, 2026-12-09)

Close a pending incoming invitation when the invited user explicitly leaves for the lobby. A group switch keeps the invitation. Ending the pending invitation releases both participants to make a new call and clears the banner through the existing `invite_closed` handler in APK 1.2.2. The original invitation never starts a call by itself. The simulated client prints the server version from `welcome` so deployment checks identify the running process.

## Background Listening and call switching scope (2026-12-10)

The owner approved opt-in LAN-only background reception and invitations to private-call participants. The tracker records this scope extension separately from the original 32 task IDs.

Server 1.3.0 uses the receiver's current status to choose immediate start or consent. An accepted switch waits up to 60 seconds for existing speech. It reserves only the source floors and releases them on commit, cancellation, invalidation or timeout. Expiry does not revoke an existing speaker. A displaced peer returns to the group or lobby preceding their private session. Repeated switches retain that original destination for each moving participant. Protocol 1 uses an additional `invite_waiting` control event and reuses existing closure and session snapshots. TCP and UDP port defaults, PCM and UDP packet handling are unchanged.

Android 1.3.0 uses one process-wide LAN controller. An explicitly started, non-sticky `mediaPlayback` service keeps it live when the Activity leaves the screen. Local notification answers carry the service token, TCP connection generation and invitation ID. A focused and resumed Activity must own PTT before a grant can start the recorder. Mute and session changes reset the jitter buffer and pause and flush the same platform output before new audio is played. A return to a group rejects packets from a burst already observed there before departure. The PCM format, audio buffer sizes and PTT transport are unchanged.

## NetVoice 1.4.0 application updates and distribution (2026-12-15)

| ID | Decision | Rationale |
|---|---|---|
| D-UPD-01 | Add **AndroidX WorkManager 2.12.0** (latest stable on Google Maven; AAR minSdk 24, minCompileSdk 35, minimum AGP 8.6.0) as the only runtime library | Owner-approved for background update checks. WorkManager survives reboots and respects Doze, battery and network constraints, which a hand-written `JobScheduler`/alarm scheme would have to reimplement. It brings Room, coroutines, startup and lifecycle artifacts and keeps its own internal schedule database; NetVoice adds no database of its own. The debug APK is about 3.1 MB (1.3.0 release APK: 726,333 bytes). |
| D-UPD-02 | Sign 1.4.0 and later with the owner's production key (`netvoice-release.jks`, RSA 3072, certificate SHA-256 `c7f55711…903c`). Phones on 1.3.0 (debug certificate `60afc201…d167`) uninstall once and reinstall | Android only updates in place when the signer matches or a signing lineage links the keys. A lineage from the debug key was **rejected**: the debug key is not a protected secret (any copy of the development laptop's `debug.keystore` could sign), and a lineage keeps it a trusted ancestor. The reinstall removes the saved username, server address and options; the release notes, website and in-app message (`REINSTALL_REQUIRED`) say so. The debug keystore is kept for development builds. |
| D-UPD-03 | Release metadata (`version.json`) is signed separately with an **ECDSA P-256** key (`netvoice-metadata.p12`), as a detached DER signature in `version.json.sig`; the key id is SHA-256 of the DER SubjectPublicKeyInfo | Keeps the APK key out of routine metadata signing and gives two independent checks: the signed metadata names the APK's SHA-256 and certificate, and the APK itself must carry the compiled-in certificate. The app accepts only the exact 91-byte P-256 SubjectPublicKeyInfo form. |
| D-UPD-04 | Metadata `apk_url` is the **version-specific** asset (`releases/download/<tag>/netvoice.apk`). The app reads the tag from the `latest` redirect and fetches the signature from the same tag | A release published between two requests cannot pair one version's metadata with another's signature or APK. Every redirect hop must stay on `github.com/boyax18/NetVoice/releases/…` or GitHub's release-asset hosts over HTTPS. |
| D-UPD-05 | versionCodes 9 and 10 for the update-test builds (`1.4.0-test.1`, `1.4.0-test.2`, channel `test`, prerelease tag `update-test`) and **11** for stable 1.4.0 | Physical update testing needs two production-signed builds and a real GitHub path, isolated from stable users: GitHub never serves a prerelease at `/releases/latest`, and stable metadata rejects prerelease version names. Stable 11 is above both test builds, so a test phone moves to stable in place. |
| D-UPD-06 | Release tooling uses the Python standard library plus a JDK single-file Java program (`NetVoiceRelease.java`) for keystore access and ECDSA | No new dependencies; Java reads JKS/PKCS12 and produces the same DER signatures that Android verifies. A golden fixture produced by the tooling is verified by the app's own code in the JVM tests. |
| D-UPD-07 | Passwords are typed by the owner into `getpass` in a real console only and passed to Gradle and Java solely through the child-process environment; Gradle runs with `--no-daemon` | Keeps passwords off command lines, files, logs and long-lived daemons. Environment-variable input was removed. Windows' `NUL` claims to be a terminal, so the tool also checks for a real console handle and refuses otherwise. |
| D-UPD-08 | A release build without production signing or trust anchors **fails** (`verifyReleaseConfiguration`); there is no debug-signing fallback | An official build can never silently ship with the wrong key or without update verification. |
| D-UPD-09 | Install only from the visible Settings screen, never during a transmission, and only after confirmation when it would end an active connection or call. Android's installer confirmation is always required (`USER_ACTION_REQUIRED` on API 31+) | Protects voice sessions and keeps installation user-controlled; no silent installation. |
| D-UPD-10 | Update requests use a validated internet network chosen per request; LAN sockets stay bound per socket to Wi-Fi, and the process is never bound | Update checks work over mobile data while the Wi-Fi is a LAN without internet, and never interfere with voice traffic. |
| D-UPD-11 | Background checks every 15 minutes (WorkManager minimum), unique work with the `UPDATE` policy, network-connected constraint, exponential back-off from 15 minutes; GitHub rate limits postpone automatic checks for 15 minutes to 6 hours | Anonymous GitHub requests are limited per IP address (shared by a school's NAT). Android may defer periodic work, so notifications are never described as instantaneous. |
| D-UPD-12 | Website is static (`website/`), loads nothing from third parties, uses a strict Content Security Policy and reads only `api.github.com/…/releases/latest` | Always shows the latest approved stable release without rebuilding the site; drafts and prereleases are never returned there, and the script also requires a `vX.Y.Z` tag and a `netvoice.apk` asset. |
| D-UPD-13 | The QR code is generated by a small in-repository encoder (byte mode, version 5, level H) and checked against ISO/IEC 18004 reference values; zxing-cpp 3.2.2 in an isolated scratch environment decoded the outputs | No new project dependency; level H tolerates about 30 % damage on printed sheets. The encoded URL is the permanent site, which never changes between releases. |
| D-UPD-14 | `.gitattributes` stores release artifacts, the QR files and the signed test fixture byte-for-byte (`-text`) | With `core.autocrlf=true`, a Windows checkout would otherwise convert line endings and break `version.json.sig` and the checksums. |
| D-UPD-15 | GitHub Actions: `contents: read` by default, every action pinned to a full commit SHA, Pages deployment manual (`workflow_dispatch`) with `pages`/`id-token` write only in the deploy job, release validation read-only. No workflow signs, tags, uploads or publishes | Least privilege and the owner's manual-publication policy. |
| D-UPD-16 | Release signing explicitly enables **APK Signature Scheme v2 and v3** (`enableV2Signing = true`, `enableV3Signing = true`; v1 and v4 off). Three guards enforce it: a configuration check before packaging, an `apksig` verification of the packaged APK (`verifyReleaseApkSignatures`) before `assembleRelease` completes, and the release tool's `apksigner` check. `prepare_release.py build` first builds with a disposable key and requires v2+v3 before asking for any production password; CI runs the same self-test | The first production build (2026-12-15) verified with v2 only. AGP 9.1.1 sets v3 from the DSL value and treats an unset value as **false** (confirmed in `SigningConfigImpl` bytecode); v2 defaults to on only while minSdk < 28. NetVoice 1.3.0 had v3 only because it was re-signed by hand with `apksigner`, whose defaults include v3. v3 is required because it is the scheme that allows a future signing-key rotation (D-UPD-02). v1 adds nothing from API 24, and v4 needs a separate `.idsig` file. |
| D-UPD-17 | Hash the verified PEM certificate emitted by `apksigner --print-certs-pem` and require its certificate count to match the signer count. Select Build Tools 37.0.0 explicitly in verification workflows | Build Tools 37 reported `V3.0 Signer:` where 36 reported `Signer #1`. The old parser found no certificate, so CI rejected otherwise valid APKs. The single trusted signer and v2/v3 checks remain mandatory. |
| D-UPD-18 | Use a fresh Android 17 emulator, a loopback HTTPS fixture and disposable signing keys in CI. Keep the transport and signing setup in test code | Exercises the Android updater and real installer UI without publishing a fixture release or using production signing credentials. The owner deferred UPD-13 physical testing. |
| D-UPD-19 | Export the installed platform-tools directory with `GITHUB_PATH`. Use a single runner-local `ANDROID_AVD_HOME` and verify the AVD registration through the emulator before launch. Check KVM and monitor the emulator PID during boot | Hosted run `49490348408` could not resolve `adb` or find `NetVoice_CI.ini`. Its boot loop hid the startup failure until the timeout. Explicit checks distinguish setup, startup and boot failures. |
| D-UPD-20 | Run the hosted emulator in an independent diagnostic workflow with its own pass or failure result. Require the mandatory `ci.yml` jobs for release. Use the passing native Windows emulator run as the alternative emulator acceptance evidence, subject to owner approval | Hosted run `49497974032` passed the mandatory checks and reached signed APK verification before Android reported a system crash at installation. The native Windows test exercised Android's confirmation and in-place replacement. UPD-13 physical verification remains deferred. |

## NetVoice 1.5.0 communication encryption (approved by the owner 2026-12-15)

Full analysis, alternatives and limitations: `SECURITY_ARCHITECTURE.md`. The owner approved D-ENC-01 … D-ENC-05 as proposed on 2026-12-15 (design with pyca/cryptography, TLS 1.2+1.3 with minSdk 26, private NetVoice CA, coordinated cutover).

| ID | Decision | Rationale |
|---|---|---|
| D-ENC-01 | Transport (hop-by-hop) encryption: TLS on TCP 6000, AES-256-GCM on UDP 6001 with per-connection, per-direction keys sent inside TLS; protocol version 2; no end-to-end claim | Uses only established protocols and the platforms' maintained TLS and AEAD implementations. DTLS and SRTP lack support in Python's standard library and Android's platform API; voice over TCP suffers head-of-line blocking; a VPN would require network changes. End-to-end encryption needs verified user identities and group key agreement that NetVoice does not have, so the server could still impersonate users |
| D-ENC-02 | TLS 1.3 preferred, TLS 1.2 accepted only with ECDHE and AEAD suites; minSdk stays 26 | Android 8–9 (API 26–28) support TLS 1.2 only; requiring 1.3 would strand them on 1.4.0, which cannot connect to an encrypted server. TLS 1.3's downgrade protection covers capable devices |
| D-ENC-03 | Add pinned, hash-checked pyca/cryptography to the server, simulator, CI and container | Python's standard library has TLS but no AEAD cipher. `cryptography` is the maintained OpenSSL-backed library; calling OpenSSL through `ctypes` was rejected |
| D-ENC-04 | Private NetVoice Communication CA (offline, owner-held, separate from the signing keys) compiled into the app; server certificates bound to IP addresses | Works offline without trust on first use, lets server certificates be renewed without an app update, and verifies the server at the address the user typed |
| D-ENC-05 | Coordinated cutover (M1): deploy server 1.5.0, then publish app 1.5.0 in the same maintenance window; protocol-1 apps receive `unsupported_protocol` | No plaintext path remains after cutover, and the 1.4.0 app already stops retrying and shows a version message for that error. Alternative M2 (time-boxed legacy mode) is described in the architecture document |
| D-BLR-01 | Background Listening holds a `PARTIAL_WAKE_LOCK` only while its foreground service owns the connection | The 5 s heartbeat and the server's 15 s timeout require the CPU to run with the screen off. It costs battery while listening; Background Listening stays opt-in and OFF by default. No Wi-Fi lock is added. Proposed by the Background Listening regression session (required Task 2 gate BLR, `ENCRYPTION_TRACKER.md`); physical confirmation pending |

### Implementation decisions (Conversation 1, 2026-12-15 and 2026-12-16)

These follow from the approved design; none changes the protocol, the ports or the trust model.

| ID | Decision | Rationale |
|---|---|---|
| D-ENC-06 | Recovery from a compromised communication key: an optional public list `release/trust/netvoice-comm-denied-keys.txt` of SHA-256 values of DER SubjectPublicKeyInfo (as `certificates.py inspect` prints them) is compiled into the app. A listed server key is refused; a listed CA is dropped from the trust anchors. A malformed line stops every build, and the release tool checks that the release build compiled exactly the file's values | `SECURITY_ARCHITECTURE.md` §8 relies on this list and there is no online revocation on an offline LAN. A mistyped value would silently leave a compromised key trusted, so it fails the build instead of being skipped |
| D-ENC-07 | On Android, a fresh `SSLContext` per connection, no SNI and no session reuse. On the server, no TLS 1.3 session tickets, renegotiation or compression. TLS 1.2 session-ID resumption from OpenSSL's in-memory cache stays possible, because Python cannot switch it off; it is documented | Every TLS 1.3 connection runs a full ECDHE handshake. A resumed TLS 1.2 connection still receives a new session token and new voice keys (verified independently, S-TLS-06) |
| D-ENC-08 | The app classifies handshake failures: identity problems and a non-TLS (older) server stop retrying, while other TLS failures are retried with back-off while reconnecting. A non-TLS server is recognised from each Android TLS stack's wording, including Conscrypt's engine socket ("Unable to parse TLS packet header") | Retrying cannot fix a wrong certificate or an old server, and a silent retry loop would hide the cause. Found on the emulator against server 1.3.0 (defect I-03) |
| D-ENC-09 | The server console marks listed addresses that its TLS certificate does not name, and explains that phones refuse them | The app requires the typed IP address in the certificate. Without the mark, a coordinator could announce an address that every phone then refuses as "Server identity verification failed" |
| D-ENC-10 | The 1.5.0 release plan writes its artifacts to the Git-ignored `release/candidate/1.5.0`. They are copied into `release/` only after the server cutover passes its readiness check (`RELEASE.md`) | The website and validation read `release/`. Keeping the 1.5.0 APK out of it prevents the encrypted app from being committed or published before the server can serve it |
| D-ENC-11 | The deployed server must run a Python whose `ssl` module uses a supported OpenSSL (for example 3.5 LTS). The laptop's Python 3.13.7 with OpenSSL 3.0.16 is used for development and tests only | The server's TLS comes from Python's `ssl` module. OpenSSL 3.0 reached end of life on 2026-09-07 and no longer receives public security fixes. AES-GCM comes from `cryptography`, whose wheel bundles its own OpenSSL (4.1.1 in 51.0.1) |
| D-ENC-12 | **S-UDP-10 (owner decision, 2026-12-16).** A voice endpoint moves only after the new address answers a CHALLENGE (16 random bytes sealed with the downlink key) with a RESPONSE sealed with the uplink key; the current endpoint is probed at the same time and keeps the voice if it still answers. Responses are accepted only from a challenged address, within 5 s, once. Ports and keys are unchanged (`protocol/README.md` §4.2, `0f9df04`) | The owner did not accept the endpoint race as a residual, nor server-side IP matching as the complete correction. This is QUIC path validation (RFC 9000 §8.2, §9.3.3) built from the existing AES-256-GCM datagrams: no new primitive or key exchange. A copied REGISTER can no longer redirect voice; a genuine network change still completes because the old address stops answering. An attacker who can also drop the phone's traffic can still disrupt voice |
| D-ENC-13 | **Release decision (owner, 2026-12-16).** Physical-phone verification is not a mandatory gate for publishing 1.5.0; it is deferred, recorded as not passed, and kept as a checklist for actual use. Before publication: all 18 implementation tasks; independent software, security, emulator and performance verification of the final implementation; no known release-blocking security defect (including S-UDP-10); the production Communication CA; production signing and update compatibility verified; mandatory GitHub CI passed; the encrypted server deployed with authorization and ready. Defects found later are evaluated for a 1.5.1 corrective release, started only with owner approval | The owner publishes manually. Recording the deferral keeps emulator and automated evidence from being presented as physical verification |
