# NetVoice 1.5.0 communication encryption tracker (ENC-01 … ENC-18)

This tracker is separate from `IMPLEMENTATION_TRACKER.md` (32 IDs) and `UPDATER_TRACKER.md` (13 IDs). Their denominators and history are unchanged. The fixed denominator here is **18**. Implementation, automated verification, emulator verification, physical verification and deployment are tracked separately. Source files existing or code compiling is not counted as verification. The design is in `SECURITY_ARCHITECTURE.md`.

Evidence labels:

- **[auto]**: automated tests (Python, JVM, simulated clients, disposable keys).
- **[emulator]**: an Android virtual device.
- **[1-phone]**: one physical phone. **[N-phone]**: several physical phones.
- **[review]**: reading the code; it is not a test.
- **[owner]**: supplied by the owner. **[agent]**: checked by the agent on this laptop.

Statuses: `Not started`, `In progress`, `Complete`, `Verified`, `Partially verified`, `Blocked`, `Awaiting approval`, `n/a`.

**Roles (owner direction, 2026-12-15).**

- Conversation 1 implements, integrates and fixes defects, and maintains the Implementation column.
- Conversation 2 independently tests committed snapshots in its own worktrees. It keeps its own record in `verification/README.md` and `verification/results/`, committed as `45eaa45`.
- The verification columns change only on Conversation 2 evidence. Developer-level results are recorded in the Implementation column and are not counted as verification.
- **Verified** means Conversation 2's own tests cover the item at a named commit. **Partially verified** means only part is covered: Conversation 2 re-ran the developer suites and reviewed the code, or covered one side (usually the server), while its own client tests are still pending.

Last updated 2026-12-16 at commit `d221b45`. Baseline commit `478c0c1` (published 1.4.0). The owner approved the architecture (ENC-02, decisions D1–D5) on 2026-12-15.

| ID | Task | Implementation | Automated verification (independent) | Emulator verification (independent) | Physical verification | Deployment |
|---|---|---|---|---|---|---|
| ENC-01 | Repository inspection and baseline verification | **Complete.** Documents, protocol, server and Android networking reviewed; Git state verified; Task 1 recorded (`8b58a40`) | **Verified [auto]+[agent]** (baseline, before the role split): 232 tests (91 + 101 + 40); 1.4.0 artifacts re-verified; protocol-1 capture analysed (`TEST_REPORT.md`) | n/a | n/a | n/a |
| ENC-02 | Threat model and security architecture | **Complete.** `SECURITY_ARCHITECTURE.md` (threats, options, design); decisions D1–D5 approved by the owner 2026-12-15 | n/a (design task) | n/a | n/a | n/a |
| ENC-03 | Certificate and cryptographic key management | **Complete.** Server side (`02352b9`): `netvoice/pki.py`, the owner tool `server/certificates.py` (create-ca, server-request, issue, issue-local, dev, inspect) and certificate checks at startup. App (`5eb3b00`): the Communication CA is compiled in from `release/trust/netvoice-comm-ca.pem`; release builds refuse a missing, development, expired or non-CA certificate and any private key. Withdrawn-key list `release/trust/netvoice-comm-denied-keys.txt` for compromise recovery, checked by the build and the release tool (`91b22ef`). The server console marks addresses that its certificate does not name (`80343ef`). Developer tests [auto]: certificate tool, startup, `SecureChannelTest`, the shared `withdrawn_key` vector, release-tool tests | **Partially verified [auto]** (`02352b9`, `80343ef`): S-CERT-01 refuses an expired, not-yet-valid, non-serverAuth, IP-less or wrong-IP certificate, a mismatched key and a non-certificate; S-CERT-02 warns 30 days before expiry. Withdrawn-key build checks at `bc166df`: a list with a comment and a duplicate compiled one key, a listed CA compiled its hash, and an uppercase value stopped the build. App trust code: [review]. Pending on the emulator: withdrawn key and CA refused at connection time | Pending: wrong CA, wrong IP, expired certificate, withdrawn key and CA | n/a | **Not started.** The owner creates the production Communication CA (console password); the school certificate needs authorization |
| ENC-04 | Server-side TCP encryption | **Complete** (`02352b9`). TLS-only listener (TLS 1.2–1.3, ECDHE+AEAD), protocol-1 update notice, handshake and hello timeouts, pending-connection limit. Developer tests [auto]: TLS, downgrade, plaintext, record-tampering and flooding tests; 16 integration tests over TLS | **Verified [auto]** at `02352b9` (3 runs) and `80343ef`: S-TLS-01…06 (TLS 1.3 by default; TLS 1.2 only ECDHE + AES-GCM/ChaCha20; TLS 1.0/1.1, CBC and NULL refused; no TLS 1.3 tickets) and S-PT-01…08 (no plaintext fallback, protocol 1 refused outside and inside TLS, `hello` first, 8 192-byte frame limit, 10 s handshake and hello timeouts, connection limits) | n/a | n/a | Not started |
| ENC-05 | Android-side TCP encryption | **Complete** (`5eb3b00`, `91b22ef`, `2af0033`). `net/SecureChannel.kt`: TLS 1.3, or TLS 1.2 with ECDHE+AEAD suites only, and a fresh `SSLContext` per connection. Trust comes only from the compiled CA. Leaf checks: validity, serverAuth, not a CA, an iPAddress SAN equal to the typed IPv4 address, and a key that is not withdrawn; the common name is never used. No SNI. Nothing is sent before every check passes. A non-TLS server is reported as incompatible (`2af0033` adds Conscrypt's engine-socket wording, I-03). No plaintext fallback. Developer tests [auto]: `SecureChannelTest` (14). Developer emulator smoke (not counted): see "Developer evidence" | **Partially verified [auto]+[review]**: JVM suite 128/128 at `5eb3b00` and 132/132 at `80343ef`; code review of the trust and identity checks (verification/README.md §6). `2af0033` not yet retested | Pending | Not started | n/a |
| ENC-06 | Authenticated session establishment | **Complete.** Server: `hello` accepted only inside verified TLS, voice keys only inside TLS, resume rotates every key (`02352b9`). App: protocol-2 `hello` only after every check; a `welcome` without protocol 2 and valid voice keys is fatal (`5eb3b00`) | **Partially verified [auto]**. Server side: S-PT-03/04, S-UDP-11 (resume needs the token, rotates the token and keys, old keys die); the key-logged capture shows that the voice keys appear only inside TLS (`welcome`). App side: JVM suite and [review] | Pending | Not started | n/a |
| ENC-07 | UDP voice encryption | **Complete.** AES-256-GCM datagrams with the 16-byte header as associated data. The server re-encrypts for each listener (`netvoice/voicecrypto.py`, `02352b9`). App: `protocol/VoiceCrypto.kt` and `net/VoiceSocket.kt` (`5eb3b00`). Shared vectors on both sides. An audio datagram is 686 bytes (+26 bytes, +3.9 %) | **Partially verified [auto]**. Server and wire format: S-UDP-04/05 (re-encrypted per listener; no other key opens it). Captures: 0 of 400 voice datagrams carry the tone. The key-logged capture decrypts 100/100 tone frames byte for byte with the keys taken from TLS; wrong key and flipped bit: 0/50. App: JVM vectors and [review] | Pending | Not started | n/a |
| ENC-08 | Packet integrity and replay protection | **Complete.** Both sides verify the tag before any state change, keep a 128-packet replay window and drop unknown key ids. Server: endpoint ownership by key possession, sender binding (`02352b9`). App: a REGISTER_ACK must echo one of its last 8 REGISTER packet numbers; datagrams accepted only from the server's address (`5eb3b00`) | **Partially verified [auto]**. Server: S-UDP-01/02/03/06/12 (separate keys per direction; replays, modified tags or headers, wrong key id, type, version, length or magic each dropped at the documented step; a forgery does not consume the genuine packet number; 3 000 forgeries dropped before decryption). App: JVM suite and [review]. S-UDP-10 observation: see "Open decisions" | n/a | n/a | n/a |
| ENC-09 | Session key lifecycle and rekeying | **Complete.** Fresh keys per connection, never persisted, forgotten on disconnect. Rekey at 2^22 packets (`voice_keys` / `voice_keys_ack`), 10 s grace for the old uplink key, hard limit 2^23 on both sides (`02352b9`, `5eb3b00`) | **Partially verified [auto]**. Server: S-UDP-09 (no (key id, packet number) repeats in 60 datagrams; 12 distinct key ids), S-UDP-11, S-KEY-01/02 (rekey with lowered limits; a client that never acknowledges is disconnected at the limit). App rekey: [review] | n/a | n/a | n/a |
| ENC-10 | Private and group communication integration | **Complete.** No session-specific code was needed: the server re-encrypts per listener and session routing is unchanged. Server integration tests over TLS cover private calls, groups and invitations. Developer emulator smoke on the 1.5.0 build (not counted): group voice, invitation, accept, private call and the return to General | **Partially verified [auto]**: server side S-UDP-04/07/08 (group audio only to members; former speakers and other sessions cannot inject; private-call audio only to the peer) | Pending | Not started (needs 2–4 phones) | n/a |
| ENC-11 | Connection lifecycle and background compatibility (includes the required BLR gate below) | **Complete.** Network and encryption failures retry with back-off while reconnecting. Identity and incompatible-server failures stop retrying (`5eb3b00`; Conscrypt wording `2af0033`). The BLR wake lock (`1afe03f`) is merged with the TLS client. Developer emulator smoke of the 1.5.0 build (not counted): see the BLR section | **Partially verified [auto]**: JVM suite at `80343ef`, including `ListeningLifecycleTest` (7) | 1.4.0 code + fix: BLR emulator matrix (BLR session). 1.5.0 build: pending | Not started (BLR needs a physical phone) | n/a |
| ENC-12 | Security failure handling and UI | **Complete** (`5eb3b00`; wording `91b22ef`, `2af0033`). States: "Connecting…", "Establishing secure connection…" and "● Secure connection established", shown only after TLS, the identity checks and a valid protocol-2 `welcome`. Failures: "Server identity verification failed: …" (reason, phone-date hint, no retry, no override), "Encryption establishment failed …", "Incompatible server version: …" (no retry, no fallback) and "Connection lost …" with reconnection. The voice indicator waits for an authenticated REGISTER_ACK | **Partially verified [auto]+[review]**: JVM classification tests in the suite at `80343ef`; [review] | Pending | Not started | n/a |
| ENC-13 | Wireshark before-and-after verification | **Complete** (tooling). Protocol-1 baseline captured and analysed (ENC-01). Simulator and capture scenario over TLS (`02352b9`). Argument-order and failure-cleanup fix (`bc166df`, V-03; `d221b45`, V-03a) | **Verified [auto]** (loopback, simulated clients, filter `tcp.port == 6000 or udp.port == 6001`): 1.4.0 against 1.5.0 under the same scenario. Readable control messages all → 0; usernames 279 → 0; tokens 5/5 → 0/0; tone-carrying voice 400/400 → 0/400; 5/5 TCP connections start with TLS 1.3. The key-logged capture proves what the ciphertext is (see ENC-07). Tooling retest at `bc166df`: both `--ca` positions and the busy-port refusal pass; V-03a fixed in `d221b45`, retest pending | Not started | Not started | n/a |
| ENC-14 | Latency, bandwidth and scalability testing | **In progress.** Overhead calculated: about 285.6 kbps instead of 275.2 kbps at 50 packets/s at the IP layer. No performance defect reported. Acceptance thresholds will be proposed from Conversation 2's baseline measurements | **Partially verified [auto]**: bandwidth from the captures. Same scenario: 322 351 → 343 713 bytes (+6.6 %); UDP +3.9 %; TCP +29 % (handshakes and records). Handshake, PTT, latency, jitter, CPU, memory and concurrency: in progress (Conversation 2) | Not started | Not started | n/a |
| ENC-15 | Security and functional regression testing | **Complete** (developer level). Latest developer suites [auto]: server 140 (`80343ef`), Android JVM 132 (`2af0033`), release tools 44 (`3efde22`): 316 in total. Android lint 0 errors. Server attack tests `test_security.py` (22). Disposable-key signing self-test passed. Dependency vulnerability check: OSV, 41 packages (the 3 server packages and the 38 Maven libraries in the APK), 0 advisories. Secret scan: no private key, keystore or password in tracked files | **Partially verified [auto]**: all suites at `80343ef` (server 140, JVM 132, release tools 44, lint 0 errors); 31 independent server security tests, 29 PASS / 0 FAIL / 2 documented observations, at `02352b9` (3 runs) and `80343ef` | Not started | Not started | n/a |
| ENC-16 | Compatibility and migration testing | **Complete.** Matrix and cutover runbook (`SECURITY_ARCHITECTURE.md` §7, `DEPLOYMENT.md` §5, `3efde22`); M1 coordinated cutover approved (D5). Developer tests [auto]: a protocol-1 client gets `unsupported_protocol`; a protocol-1 server gives "Incompatible server version". Developer emulator smoke (not counted): the 1.5.0 app against server 1.3.0, and the published 1.4.0 APK against the 1.5.0 server | **Partially verified [auto]**: S-PT-01 (a 1.4.0 client gets one fixed notice and no session); a 1.4.0 server answers TLS with `frame_too_large`, so a TLS client fails at once (`WRONG_VERSION_NUMBER`). Runbook review pending | Pending | Not started | n/a |
| ENC-17 | Secure release preparation | **Complete** (local preparation). versionName 1.5.0, versionCode 12. Release builds require the production Communication CA and compile the withdrawn-key list; the release tool verifies both; the disposable-key self-test covers both (`5eb3b00`, `91b22ef`). `release/plans/1.5.0.json`, `release/notes/1.5.0.md`, the 1.5.0 section of `RELEASE.md` and the website encryption text (`3efde22`). The production APK cannot be built until the owner creates the Communication CA and signs | Developer [agent]: self-test passed; `check --plan release/plans/1.5.0.json --skip-keystores` passed; release build refused without the CA. Independent: not started | n/a | n/a | **Not started.** The owner signs, and publishes only after the server is deployed |
| ENC-18 | Documentation, deployment and rollback preparation | **Complete** (documentation at the current state). `SECURITY_ARCHITECTURE.md`, protocol specification, this tracker, `DEPLOYMENT.md` (requirements, offline install, certificates, school plan, cutover, rollback) and `RELEASE.md` (`3efde22`). README, ARCHITECTURE, DECISIONS (D-ENC-06 … 11), LIMITATIONS, USER_MANUAL, PROJECT_SCOPE, IMPLEMENTATION_TRACKER, UPDATER_TRACKER, AGENTS and TEST_REPORT (this commit). Results that are still to come must be added when they arrive: independent emulator and physical results, performance and the S-UDP-10 decision | n/a | n/a | n/a | **Not started.** School deployment needs owner and administrator authorization. Independent review of the runbook: pending |

## Progress

| Measure | Result |
|---|---|
| Implementation | **17/18 (94.4 %)** complete: ENC-01–13, ENC-15–18. In progress: ENC-14 (thresholds wait for Conversation 2's measurements) |
| Automated verification (independent) | **3/18 (16.7 %) verified**: ENC-01, ENC-04, ENC-13. **12 partially verified**: ENC-03, 05–12, 14–16. Not started: ENC-17. n/a: ENC-02, ENC-18 |
| Emulator verification (independent) | **0/18.** The developer emulator smoke (below) is not counted |
| Physical verification | **0/18** |
| Deployment readiness | **Not ready.** Nothing is deployed. The school server was not accessed. The production Communication CA does not exist yet |
| Required BLR gate | **Open.** Fixed and merged. Developer emulator smoke on 1.5.0 passed; independent emulator and physical verification pending |

## Required acceptance gate: BLR — Background Listening regression

**Owner direction (2026-12-15):** the Background Listening issue is a **required** part of Task 2, not an optional improvement. Task 2 cannot be completed until:

- its root cause is identified,
- any confirmed regression is fixed, and
- background connection persistence is verified on the 1.5.0 (encrypted) build.

The owner also asked to verify wake-lock acquisition and release, battery consumption, background socket persistence and encrypted communication while the screen is locked. All approved encryption requirements and school-server restrictions apply unchanged.

**Acceptance criteria (1.5.0 build, Background Listening ON).** Each result must be labelled emulator or physical.

1. A second user keeps seeing the phone in the People list, and the phone keeps receiving voice and invitations, through:
   - Home,
   - recent-app dismissal,
   - screen lock, and
   - extended screen-off.

   Proposed physical minimum: **10 minutes** screen-off (pending owner confirmation); 15- and 30-minute runs are optional.
2. The wake lock is held only while the listening service owns the connection. It is released on Disconnect, when the setting is switched off, and when the service stops or is destroyed.
3. Background socket persistence: one unbroken TLS connection (no reconnection) and a registered voice link throughout the screen-off period.
4. Encrypted communication while locked: the control channel stays TLS and voice arrives as protocol-2 datagrams (captures on locally controlled networks only).
5. Battery consumption over the screen-off run is measured and reported, compared with the same run with the switch OFF. A pass threshold will be proposed from the first measurement and confirmed by the owner.
6. Force-stop, manual Disconnect and Wi-Fi loss still remove the user. The microphone never starts in the background.

**Findings** (evidence from the BLR session, recorded as received: emulator-5590, Android 17 / API 37 image, loopback server, simulated second user; no physical device was attached):

| Finding | Status and label |
|---|---|
| No client or service code changed between 1.3.0 and 1.4.0 that affects Background Listening (`git diff dc4ddc5 v1.4.0`); the updater never touches the listening service | **Confirmed** [review] + [emulator] (BLR session) |
| The 1.3.0 → 1.4.0 upgrade requires an uninstall (signing-key change). That resets the Background Listening switch to **OFF** (`allowBackup=false`). With the switch OFF, leaving the app disconnects by design, so the user disappears at once. This reproduces the reported symptom | **Confirmed** [emulator] (BLR session). Root cause of the reported symptom. Not a code regression; 1.4.0 → 1.5.0 updates in place with the same key and keeps the setting |
| 1.4.0 with the switch ON: Home, recent-app swipe, screen off with forced Doze (150/150 voice packets) and a background invitation all keep the user online; the microphone is never opened | **Confirmed** [emulator] (BLR session) |
| On a physical phone with the screen off, the CPU can suspend while playback is idle and no wake lock is held. The heartbeat (`Handler.postDelayed`, uptime-based) then stops and the server times the user out after 15 s. Pre-existing since 1.3.0 | **Hypothesis** (code analysis; the emulator does not suspend). Needs a physical phone |
| Fix: `NetVoiceService` holds a `PARTIAL_WAKE_LOCK` only while it owns the connection, released on stop and destroy (D-BLR-01) | **Committed** `1afe03f`; merged into the 1.5.0 client in `5eb3b00`. [emulator] on 1.4.0 code + fix: 9 checks passed, including 10 min screen-off with forced deep Doze (BLR session) |

| BLR verification | Status |
|---|---|
| Root cause | Reported symptom: confirmed (preference reset by the forced reinstall) [emulator]. Screen-off disconnect: hypothesis pending physical evidence |
| Fix | Committed `1afe03f`; integrated `5eb3b00` |
| Automated | 3 regression tests in `ListeningLifecycleTest` (7 tests in the class). The committed `1afe03f` tree fails 2 unrelated tests (V-01, resolved in `5eb3b00`). Independent JVM runs at `5eb3b00` (128/128) and `80343ef` (132/132) |
| Emulator, developer (1.5.0, not counted) | Criteria 1 (Home and a short screen-off only), 2 (acquire and release on Disconnect), 3, 4 (voice counters) and 6 (Disconnect; microphone) observed. Criterion 5 cannot be measured on an emulator. See "Developer evidence" |
| Emulator, independent (1.5.0) | Pending (Conversation 2) |
| Physical | **Not started** (owner action: one phone with a second user observing; the proposed 10 min minimum awaits owner confirmation) |

## Developer evidence (Conversation 1; not counted as verification)

Developer emulator smoke test of the 1.5.0 debug build, built with a disposable development CA. Setup: emulator-5590, Android 17 / API 37 image; server 1.5.0 bound to 127.0.0.1 and reached from the emulator as 10.0.2.2; a TLS simulated client as the second user. Ports 6000/6001 were used in a window agreed with Conversation 2.

| Check | Observed |
|---|---|
| Secure connection | Negotiated TLSv1.3. The app shows "● Secure connection established", "Phone · server 10.0.2.2 · TLS 1.3" and "Encrypted voice link ready" |
| Group voice | Downlink 150/150 frames, with 0 authentication failures and 0 replays. Uplink: every captured frame was sent, accepted and forwarded |
| Private call | Invitation shown in the app → accept → direct session 1000 → 150/150 → back to General after leaving |
| BLR on 1.5.0 | Switch ON → `PARTIAL_WAKE_LOCK` `NetVoice:BackgroundListening` acquired. Home 20 s, then screen off with forced deep Doze 60 s: the user stayed visible and the lock stayed held. 150/150 frames received with the screen off. The microphone was last used 3.5 min earlier, in the foreground. Disconnect → lock released and service stopped. One TLS connection throughout (no reconnection) |
| Untrusted CA | Server signed by a second development CA: "Server identity verification failed: it is not a trusted NetVoice server. Your username was not sent. …". Server log `SSLV3_ALERT_CERTIFICATE_UNKNOWN`; 1 attempt in 25 s (no retry) |
| 1.5.0 app against server 1.3.0 | First run: "Encryption establishment failed", retried (defect I-03). After `2af0033`: "Incompatible server version: the server at 10.0.2.2 does not use the encrypted protocol of NetVoice 1.5.0. …", with no retry |
| Published 1.4.0 APK against server 1.5.0 | APK SHA-256 matches the published `SHA256SUMS`. The app shows "This app version does not match the server version."; the server logs "protocol 1 connection … refused: update required"; 1 attempt in 30 s |
| Deployment readiness check | `sim_client.py --ca` against a local 1.5.0 server: TLSv1.3, identity verified, connected, UDP voice endpoint registered. With the wrong CA: "server identity verification failed … Nothing was sent." Against 1.3.0: the `WRONG_VERSION_NUMBER` explanation, exit code 1 |

## Defects and corrections

| ID | Found by | Affected | Defect | Correction | Retest |
|---|---|---|---|---|---|
| V-01 | Conversation 2 | `02352b9`, `1afe03f` | The Android JVM suite fails 2/104 (`ProtocolTest`: `udp_valid` not found; protocol-1 REGISTER accepted). `02352b9` changed the shared `protocol/test_vectors.json` before the Android client was converted | Fixed by `5eb3b00`. Those two commits must not be pushed or tagged on their own. History is not rewritten, because the verifier's worktrees use those commits | **Resolved, independently retested:** 128/128 at `5eb3b00` [auto] |
| V-02 | Conversation 2 (record correction) | `1afe03f` commit message | "104 JVM tests pass" applied to `8b58a40` plus the patch, not the committed tree | Recorded here and in `verification/README.md`; the commit message is not rewritten | n/a |
| V-03 | Conversation 2 | `02352b9` | `protocol/capture/capture_scenario.py`: with the documented usage, `--ca` went to the server, which exited. tshark then kept recording for 45 s, so whatever used 6000/6001 next was captured | `bc166df`: the server gets only what follows `--`. On failure, tshark is stopped at once and the partial file is deleted. The script refuses to start while 6000 is in use and reports an early server exit | **Partially resolved, independently retested at `bc166df`:** both `--ca` positions and the busy-port refusal pass with real tshark; deletion failed in 7 of 10 runs (V-03a) |
| V-03a | Conversation 2 (retest of `bc166df`) | `bc166df` | On Windows tshark records through a dumpcap child that still holds the file just after tshark is terminated. Deleting it raised `PermissionError`, the traceback hid the scenario's error, and a 356–444-byte partial file (0–1 packets) was left. No capture process remained afterwards | `d221b45`: deletion retried for about 5 s; if the file is still held, a plain message and the original error. Developer check with a stand-in whose child holds the file: 3 s hold deleted, 15 s hold reported | Requested (10 failure-path runs plus T1, T2, T4) |
| I-01 | Conversation 1 (design review) | `5eb3b00` | `SECURITY_ARCHITECTURE.md` §8 handles a server-key compromise with a withdrawn-key list compiled into the app; none existed | `91b22ef` | Build-time handling independently retested at `bc166df` (comment, duplicate, CA hash, uppercase refused). Refusal at connection time on the emulator: requested |
| I-02 | Conversation 1 (design review) | `5eb3b00` | §6.5 requires identity failures to point at the phone's date; the expired-certificate message did not | `91b22ef` | Requested (emulator) |
| I-03 | Conversation 1 (developer emulator smoke) | `5eb3b00`, `91b22ef`, `80343ef` | Against a 1.3.0 server, Conscrypt's engine socket fails with "Unable to parse TLS packet header". That text was not classified as a non-TLS server, so the app showed "Encryption establishment failed" and retried | `2af0033`: classified as INCOMPATIBLE (no retry); JVM test added. Developer emulator recheck: "Incompatible server version" | Requested |

## Open decisions and documented observations

| ID | Observation (Conversation 2, `02352b9` and `80343ef`) | Status |
|---|---|---|
| S-UDP-10 | Endpoint race (`protocol/README.md` §4.2): a copy of a fresh REGISTER that arrives first from another address moves the voice endpoint until the phone's next REGISTER, at most 5 s. The copy is only delivered datagrams that the phone's key opens, so confidentiality and integrity hold; availability is affected | **Owner decision:** accept as a documented residual for 1.5.0, or ask for a protocol change. A change would alter the UDP protocol on both sides and would be re-verified. No code is changed until the owner decides |
| S-SES-01 | No user authentication: a connected name cannot be taken over without its token, but anyone on the network can use any free name | Documented limitation (`SECURITY_ARCHITECTURE.md` §9). Usernames are not verified identities |

## Confirmed security properties

Conversation 2 confirmed these independently: automated tests with simulated clients on loopback, at `02352b9` (3 runs) and `80343ef`. Server and wire format only; Android emulator and physical confirmation are pending.

- The control channel is TLS only: TLS 1.3 by default; TLS 1.2 only with ECDHE and an AEAD suite; older versions and weak suites are refused.
- There is no plaintext fallback. A protocol-1 client gets one fixed notice and no session; protocol 1 inside TLS is refused.
- The server refuses to start with an unusable certificate.
- Control messages, usernames and tokens are not readable in captures: usernames found 279 times in the 1.4.0 capture and 0 times in the 1.5.0 capture; tokens 5/5 and 0/0.
- Voice is AES-256-GCM with keys that travel only inside TLS. With the TLS secrets the voice decrypts exactly; without them, or with one bit flipped, nothing decrypts.
- Modified, replayed and cross-session datagrams are dropped. Audio reaches only the members of its session.
- No nonce repeats. Resume and rekey replace keys, and old keys stop working.

**Not provided** (documented residuals): end-to-end encryption, since the server decrypts and re-encrypts voice; user authentication; hiding of metadata (addresses, ports, timing, sizes, key ids). TLS 1.2 also shows the server certificate in the clear. See `SECURITY_ARCHITECTURE.md` §9 and `LIMITATIONS.md`.

## Deployment requirements found during preparation

- **Supported OpenSSL on the server.** The server's TLS comes from Python's `ssl` module and the OpenSSL it is linked with. OpenSSL 3.0 reached end of life on 2026-09-07. The Python 3.13.7 on this laptop uses OpenSSL 3.0.16, which is acceptable for local tests only. The deployed server must use a Python build linked with a supported OpenSSL, such as 3.5 LTS (`DEPLOYMENT.md`, "What you need"). The `cryptography` 51.0.1 wheel bundles its own OpenSSL 4.1.1 for AES-GCM.
- **pyca/cryptography in the server environment.** Install hash-pinned from `server/requirements.txt`, also offline (`DEPLOYMENT.md` §2).
- **A certificate naming the server's IP address.** Phones refuse an address that the certificate does not name. The server console marks such addresses (`80343ef`).

## Tracker reconciliation

The 18 IDs proposed by the owner were kept without renaming (`SECURITY_ARCHITECTURE.md` §11). Certificate tooling is part of ENC-03, the protocol-1 rejection notice and TLS-only listener of ENC-04, connection-state UI of ENC-12, the compatibility matrix of ENC-16 and the school deployment plan of ENC-18.

## Local commits

None of these commits has been pushed.

| Commit | Author role | Content |
|---|---|---|
| `8b58a40` | Conversation 1 | Task 1 closure, ENC-01 baseline, ENC-02 proposal, this tracker |
| `02352b9` | Conversation 1 | Owner approval of D1–D5; protocol 2 server, simulator, PKI and certificate tool, pinned dependencies, 138 server tests; protocol specification; BLR gate |
| `1afe03f` | BLR session | BLR: wake lock while Background Listening owns the connection, 3 tests, investigation record |
| `5eb3b00` | Conversation 1 | Android client: TLS control channel, AES-GCM voice, Communication CA trust anchor, security states; version 1.5.0 (12); release-tool CA checks |
| `91b22ef` | Conversation 1 | Withdrawn-key list (ENC-03); phone-date hint in the expired-certificate message (ENC-12) |
| `b809a80` | Conversation 1 | Tracker: implementation status, role split, defects, BLR acceptance criteria |
| `80343ef` | Conversation 1 | Server console marks addresses that the TLS certificate does not name |
| `45eaa45` | Conversation 2 | Independent verification record (`verification/`): server security tests, captures, suites, findings V-01–V-03 |
| `2af0033` | Conversation 1 | I-03: a non-TLS server is reported as incompatible on Conscrypt's engine socket |
| `3efde22` | Conversation 1 | 1.5.0 deployment, cutover and rollback runbook; release plan, notes and `RELEASE.md` steps; website encryption text |
| `bc166df` | Conversation 1 | V-03: capture scenario argument parsing and failure cleanup |
| `91d8aba` | Conversation 1 | Tracker: independent evidence from `45eaa45`, developer evidence, defects, open decisions |
| `d221b45` | Conversation 1 | V-03a: retry deleting an incomplete capture while dumpcap releases it |
| (this commit) | Conversation 1 | ENC-18 documentation: README, ARCHITECTURE, DECISIONS, LIMITATIONS, USER_MANUAL, PROJECT_SCOPE, IMPLEMENTATION_TRACKER, UPDATER_TRACKER, AGENTS, TEST_REPORT; this tracker |

## Owner actions

1. ~~Review `SECURITY_ARCHITECTURE.md` and decide D1–D5~~ (approved 2026-12-15).
2. Confirm or change the proposed 10-minute physical screen-off minimum for the BLR gate.
3. Decide S-UDP-10: accept the endpoint race as a documented 1.5.0 residual, or ask for a protocol change.
4. Create the Communication CA in a local console (`.venv\Scripts\python server\certificates.py create-ca`; `DEPLOYMENT.md` §3) and commit `release/trust/netvoice-comm-ca.pem`. Its key stays offline and separate from both signing keys.
5. Provide phones for the physical tests: one for the BLR gate, and 2–4 for the communication tests.
6. Obtain school administrator authorization for the deployment, including a Python linked with a supported OpenSSL and the `cryptography` package on the server (`DEPLOYMENT.md` §5).
7. Sign 1.5.0 (`RELEASE.md`), and publish it only after the server has been deployed and passed its readiness check.
