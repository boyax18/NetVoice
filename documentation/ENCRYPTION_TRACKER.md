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

Last updated 2026-12-16: implementation at commit `e4f5bef`, independent evidence up to `b2719d7`. Baseline commit `478c0c1` (published 1.4.0). The owner approved the architecture (ENC-02, decisions D1–D5) on 2026-12-15.

| ID | Task | Implementation | Automated verification (independent) | Emulator verification (independent) | Physical verification | Deployment |
|---|---|---|---|---|---|---|
| ENC-01 | Repository inspection and baseline verification | **Complete.** Documents, protocol, server and Android networking reviewed; Git state verified; Task 1 recorded (`8b58a40`) | **Verified [auto]+[agent]** (baseline, before the role split): 232 tests (91 + 101 + 40); 1.4.0 artifacts re-verified; protocol-1 capture analysed (`TEST_REPORT.md`) | n/a | n/a | n/a |
| ENC-02 | Threat model and security architecture | **Complete.** `SECURITY_ARCHITECTURE.md` (threats, options, design); decisions D1–D5 approved by the owner 2026-12-15. Owner decision of 2026-12-16 on S-UDP-10 (challenge-response endpoint validation, D-ENC-12) added to the design | n/a (design task) | n/a | n/a | n/a |
| ENC-03 | Certificate and cryptographic key management | **Complete.** Server side (`02352b9`): `netvoice/pki.py`, the owner tool `server/certificates.py` (create-ca, server-request, issue, issue-local, dev, inspect) and certificate checks at startup. App (`5eb3b00`): the Communication CA is compiled in from `release/trust/netvoice-comm-ca.pem`; release builds refuse a missing, development, expired or non-CA certificate and any private key. Withdrawn-key list `release/trust/netvoice-comm-denied-keys.txt` for compromise recovery, checked by the build and the release tool (`91b22ef`). The server console marks addresses that its certificate does not name (`80343ef`). Developer tests [auto]: certificate tool, startup, `SecureChannelTest`, the shared `withdrawn_key` vector, release-tool tests | **Partially verified [auto]** (`02352b9`, `80343ef`, `3a9d863`): S-CERT-01 refuses an expired, not-yet-valid, non-serverAuth, IP-less or wrong-IP certificate, a mismatched key and a non-certificate; S-CERT-02 warns 30 days before expiry. Withdrawn-key build checks at `bc166df`: a list with a comment and a duplicate compiled one key, a listed CA compiled its hash, and an uppercase value stopped the build. App trust code: [review] | **Verified [emulator]** at `bc166df`: expired, not yet valid, wrong IP, certificate from another CA, withdrawn key (two certificates for it) and withdrawn CA are each refused: one attempt, the specific message, nothing sent. Recheck on the final build requested (`e4f5bef` changes how one certificate failure is named) | Deferred by the owner (2026-12-16); not passed | **Not started.** The owner creates the production Communication CA (console password); the school certificate needs authorization |
| ENC-04 | Server-side TCP encryption | **Complete** (`02352b9`). TLS-only listener (TLS 1.2–1.3, ECDHE+AEAD), protocol-1 update notice, handshake and hello timeouts, pending-connection limit. Developer tests [auto]: TLS, downgrade, plaintext, record-tampering and flooding tests; 16 integration tests over TLS | **Verified [auto]** at `02352b9` (3 runs) and `80343ef`: S-TLS-01…06 (TLS 1.3 by default; TLS 1.2 only ECDHE + AES-GCM/ChaCha20; TLS 1.0/1.1, CBC and NULL refused; no TLS 1.3 tickets) and S-PT-01…08 (no plaintext fallback, protocol 1 refused outside and inside TLS, `hello` first, 8 192-byte frame limit, 10 s handshake and hello timeouts, connection limits) | n/a | n/a | Not started |
| ENC-05 | Android-side TCP encryption | **Complete** (`5eb3b00`, `91b22ef`, `2af0033`, `e4f5bef`). `net/SecureChannel.kt`: TLS 1.3, or TLS 1.2 with ECDHE+AEAD suites only, and a fresh `SSLContext` per connection. Trust comes only from the compiled CA. Leaf checks: validity, serverAuth, not a CA, an iPAddress SAN equal to the typed IPv4 address, and a key that is not withdrawn; the common name is never used. No SNI. Nothing is sent before every check passes. A non-TLS server is reported as incompatible (I-03). A leaf whose extended key usage excludes serverAuth is named as such (V-04, `e4f5bef`). No plaintext fallback. Developer tests [auto]: `SecureChannelTest` (15) | **Partially verified [auto]+[review]**: JVM suite 128/128 at `5eb3b00` and 132/132 at `80343ef` and `bc166df`; code review of the trust and identity checks (verification/README.md §8.1). `e4f5bef` not yet retested | **Verified [emulator]** at `bc166df`: TLS 1.3 secure connection; every identity case of ENC-03 plus a certificate without EKU refused before anything is sent. V-04 (clientAuth-only certificate got the generic message) fixed in `e4f5bef`; retest requested | Deferred by the owner; not passed | n/a |
| ENC-06 | Authenticated session establishment | **Complete.** Server: `hello` accepted only inside verified TLS, voice keys only inside TLS, resume rotates every key (`02352b9`). App: protocol-2 `hello` only after every check; a `welcome` without protocol 2 and valid voice keys is fatal (`5eb3b00`) | **Partially verified [auto]**. Server side: S-PT-03/04, S-UDP-11 (resume needs the token, rotates the token and keys, old keys die); the key-logged capture shows that the voice keys appear only inside TLS (`welcome`). App side: JVM suite and [review] | **Verified [emulator]** at `bc166df`: "Secure connection established" only after TLS, identity and `welcome`; every identity failure says "Your username was not sent" and the server logged no `connected as` line for it | Deferred by the owner; not passed | n/a |
| ENC-07 | UDP voice encryption | **Complete.** AES-256-GCM datagrams with the 16-byte header as associated data. The server re-encrypts for each listener (`netvoice/voicecrypto.py`, `02352b9`). App: `protocol/VoiceCrypto.kt` and `net/VoiceSocket.kt` (`5eb3b00`). CHALLENGE (type 4, 56 B) and RESPONSE (type 5, 48 B) added for endpoint validation (`0f9df04`). Shared vectors on both sides. An audio datagram is 686 bytes (+26 bytes, +3.9 %) | **Partially verified [auto]**. Server and wire format: S-UDP-04/05 (re-encrypted per listener; no other key opens it). Captures: 0 of 400 voice datagrams carry the tone. The key-logged capture decrypts 100/100 tone frames byte for byte with the keys taken from TLS; wrong key and flipped bit: 0/50. App: JVM vectors and [review]. `0f9df04` not yet retested | **Verified [emulator]** at `bc166df`, before the S-UDP-10 correction: 150/150 frames in every burst; the locked-screen capture shows only protocol-2 datagrams. **Retest on `0f9df04` requested** | Deferred by the owner; not passed | n/a |
| ENC-08 | Packet integrity and replay protection | **Complete.** Both sides verify the tag before any state change, keep a 128-packet replay window and drop unknown key ids. Server: endpoint ownership by key possession, sender binding (`02352b9`). App: a REGISTER_ACK must echo one of its last 8 REGISTER packet numbers; datagrams accepted only from the server's address (`5eb3b00`). **S-UDP-10 corrected** (`0f9df04`, owner decision D-ENC-12): a new address must answer an encrypted challenge before the voice endpoint moves, and the current endpoint is probed at the same time; a copied REGISTER no longer redirects voice (`protocol/README.md` §4.2). Developer tests [auto]: 6 hub tests and 1 attack test for the challenge, shared vectors, JVM tests | **Partially verified [auto]**. Server: S-UDP-01/02/03/06/12 (separate keys per direction; replays, modified tags or headers, wrong key id, type, version, length or magic each dropped at the documented step; a forgery does not consume the genuine packet number; 3 000 forgeries dropped before decryption). S-UDP-10 race confirmed before the correction. App: JVM suite and [review]. **Retest of `0f9df04` requested** | Retest on `0f9df04` requested (voice registration through the challenge) | n/a | n/a |
| ENC-09 | Session key lifecycle and rekeying | **Complete.** Fresh keys per connection, never persisted, forgotten on disconnect. Rekey at 2^22 packets (`voice_keys` / `voice_keys_ack`), 10 s grace for the old uplink key, hard limit 2^23 on both sides (`02352b9`, `5eb3b00`) | **Partially verified [auto]**. Server: S-UDP-09 (no (key id, packet number) repeats in 60 datagrams; 12 distinct key ids), S-UDP-11, S-KEY-01/02 (rekey with lowered limits; a client that never acknowledges is disconnected at the limit). App rekey: [review] | n/a | n/a | n/a |
| ENC-10 | Private and group communication integration | **Complete.** No session-specific code was needed: the server re-encrypts per listener and session routing is unchanged. Server integration tests over TLS cover private calls, groups and invitations | **Partially verified [auto]**: server side S-UDP-04/07/08 (group audio only to members; former speakers and other sessions cannot inject; private-call audio only to the peer) | **Verified [emulator]** at `bc166df`: group voice 150/150; phone push-to-talk 197/197 with the floor held against a second speaker (`talk_denied busy`); invitation, accept and private call 150/150; session switching isolated (0 frames from another channel). Retest on `0f9df04` requested | Deferred by the owner (needs 2–4 phones); not passed | n/a |
| ENC-11 | Connection lifecycle and background compatibility (includes the required BLR gate below) | **Complete.** Network and encryption failures retry with back-off while reconnecting. Identity and incompatible-server failures stop retrying (`5eb3b00`; Conscrypt wording `2af0033`). The BLR wake lock (`1afe03f`) is merged with the TLS client. Endpoint validation keeps legitimate network changes working: the old address no longer answers, so the new one is validated (`0f9df04`) | **Partially verified [auto]**: JVM suite at `80343ef`, including `ListeningLifecycleTest` (7) | **Verified [emulator]** at `bc166df`: BLR criteria 1–4 and 6 (see the BLR section), reconnection after a 15 s server outage, Wi-Fi off 14 s and back. Retest on `0f9df04` requested | Deferred by the owner; not passed | n/a |
| ENC-12 | Security failure handling and UI | **Complete** (`5eb3b00`; wording `91b22ef`, `2af0033`, `e4f5bef`). States: "Connecting…", "Establishing secure connection…" and "● Secure connection established", shown only after TLS, the identity checks and a valid protocol-2 `welcome`. Failures: "Server identity verification failed: …" (reason, phone-date hint, no retry, no override), "Encryption establishment failed …", "Incompatible server version: …" (no retry, no fallback) and "Connection lost …" with reconnection. The voice indicator waits for an authenticated REGISTER_ACK | **Partially verified [auto]+[review]**: JVM classification tests in the suite at `80343ef`; [review] | **Verified [emulator]** at `bc166df`: every state and failure message of the identity and compatibility matrix, the phone-date hint and the absence of retries. V-04 message fixed in `e4f5bef`; retest requested | Deferred by the owner; not passed | n/a |
| ENC-13 | Wireshark before-and-after verification | **Complete** (tooling). Protocol-1 baseline captured and analysed (ENC-01). Simulator and capture scenario over TLS (`02352b9`). Argument-order and failure-cleanup fix (`bc166df`, V-03; `d221b45`, V-03a) | **Verified [auto]** (loopback, simulated clients, filter `tcp.port == 6000 or udp.port == 6001`): 1.4.0 against 1.5.0 under the same scenario. Readable control messages all → 0; usernames 279 → 0; tokens 5/5 → 0/0; tone-carrying voice 400/400 → 0/400; 5/5 TCP connections start with TLS 1.3. The key-logged capture proves what the ciphertext is (see ENC-07). V-03 and V-03a resolved (retest at `d221b45`: 10/10 failure-path runs). Capture of the new CHALLENGE/RESPONSE datagrams on `0f9df04`: requested | **Verified [emulator]** at `bc166df`: capture with the screen locked and Background Listening on: TLS application data only on TCP, only protocol-2 datagrams on UDP, 0 plaintext markers | Deferred by the owner; not passed | n/a |
| ENC-14 | Latency, bandwidth and scalability testing | **Complete.** Overhead calculated (about 285.6 kbps instead of 275.2 kbps at 50 packets/s at the IP layer). Acceptance thresholds established from the measured 1.4.0 baseline and **approved by the owner (2026-12-16) for controlled local testing only**, not as campus-network guarantees (section "Performance acceptance thresholds", D-ENC-14). No performance defect reported | **Partially verified [auto]**: 1.4.0 against 1.5.0 on loopback (server code identical to `3a9d863`): every proposed threshold met. Measured before the S-UDP-10 correction: **repeat on `0f9df04` requested** | Partial: process CPU about 0.3 % of one core and memory 59.9 → 56.3 MB PSS over a 10 min 40 s screen-off run (`bc166df`); battery is not measurable on an emulator | Deferred by the owner; not passed | n/a |
| ENC-15 | Security and functional regression testing | **Complete** (developer level). Latest developer suites [auto]: server 146 (`0f9df04`), Android JVM 134 (`e4f5bef`), release tools 44 (`3efde22`; the release tools have not changed since): 324 in total. Android lint 0 errors. Server attack tests `test_security.py` (23). Disposable-key signing self-test passed. Dependency vulnerability check: OSV, 41 packages, 0 advisories. Secret scan: no private key, keystore or password in tracked files | **Partially verified [auto]**: all suites at `80343ef` and `3a9d863` (server 140, release tools 44; JVM 132 at `80343ef`); 31 independent server security tests, 29 PASS / 0 FAIL / 2 documented observations, at `02352b9` (3 runs), `80343ef` and `3a9d863`. Final commits: retest requested | **Verified [emulator]** at `bc166df`: the communication matrix of ENC-10 and ENC-11. Retest on the final build requested | Deferred by the owner; not passed | n/a |
| ENC-16 | Compatibility and migration testing | **Complete.** Matrix and cutover runbook (`SECURITY_ARCHITECTURE.md` §7, `DEPLOYMENT.md` §5, `3efde22`); M1 coordinated cutover approved (D5). Developer tests [auto]: a protocol-1 client gets `unsupported_protocol`; a protocol-1 server gives "Incompatible server version" | **Partially verified [auto]+[review]**: S-PT-01 (a 1.4.0 client gets one fixed notice and no session); a 1.4.0 server answers TLS with `frame_too_large`, so a TLS client fails at once. Runbook reviewed at `3a9d863`: premature publication is explicitly not acceptable in every document; the gate is procedural; rollback is consistent with no plaintext fallback | **Verified [emulator]** at `bc166df`: 1.5.0 app with server 1.3.0 → "Incompatible server version", no retry; published 1.4.0 APK with server 1.5.0 → "This app version does not match the server version.", no retry | Deferred by the owner; not passed | n/a |
| ENC-17 | Secure release preparation | **Complete** (local preparation). versionName 1.5.0, versionCode 12. Release builds require the production Communication CA and compile the withdrawn-key list; the release tool verifies both; the disposable-key self-test covers both (`5eb3b00`, `91b22ef`). `release/plans/1.5.0.json`, `release/notes/1.5.0.md`, the 1.5.0 section of `RELEASE.md` and the website encryption text (`3efde22`). The production APK cannot be built until the owner creates the Communication CA and signs | Developer [agent]: self-test passed; `check --plan release/plans/1.5.0.json --skip-keystores` passed; release build refused without the CA. Independent: not started (no release artifact exists yet) | n/a | n/a | **Not started.** The owner signs, and publishes only after the server is deployed |
| ENC-18 | Documentation, deployment and rollback preparation | **Complete** (documentation at the current state). `SECURITY_ARCHITECTURE.md`, protocol specification, this tracker, `DEPLOYMENT.md` (requirements, offline install, certificates, school plan, cutover, rollback) and `RELEASE.md` (`3efde22`). README, ARCHITECTURE, DECISIONS, LIMITATIONS, USER_MANUAL, PROJECT_SCOPE, IMPLEMENTATION_TRACKER, UPDATER_TRACKER, AGENTS and TEST_REPORT (`3a9d863`). S-UDP-10 specification (`0f9df04`). Release decision, D-ENC-12/13, V-04 and the independent records of `b2719d7` (`96d0343`). Production deployment tool `server/deploy/netvoice_deploy.py` with `Dockerfile`, runtime and certificate check `python -m netvoice.deploycheck`, 21 tests, `DEPLOYMENT.md` §8 and the owner command sheet in `RELEASE.md` (D-ENC-15; this commit) | Deployment tool: requested | n/a | n/a | **Not started on the school server.** The tool was rehearsed locally in WSL2 Docker only (upgrade 1.3.0 → 1.5.0, readiness, automatic and manual rollback, refusals). School deployment needs owner and administrator authorization. Runbook reviewed independently at `3a9d863` |

## Progress

| Measure | Result |
|---|---|
| Implementation | **18/18 (100 %)** complete at developer level, committed up to this commit (deployment tool). ENC-14 thresholds approved by the owner for controlled local testing |
| Automated verification (independent) | **3/18 (16.7 %) verified**: ENC-01, ENC-04, ENC-13. **12 partially verified**: ENC-03, 05–12, 14–16. Not started: ENC-17 (no release artifact yet). n/a: ENC-02, ENC-18. The corrections `0f9df04` (S-UDP-10) and `e4f5bef` (V-04) are not yet retested |
| Emulator verification (independent) | **10/18 (55.6 %) verified on the `bc166df` build**: ENC-03, 05, 06, 07, 10, 11, 12, 13, 15, 16. ENC-14 partial (CPU and memory only). The app changed afterwards (`0f9df04`, `e4f5bef`), so these must be rechecked on the final build; the retest is requested |
| Physical verification | **0/18. Deferred by the owner (2026-12-16) until after the 1.5.0 release: not run and not passed.** No longer a release gate. Checklist for later use: `verification/PHYSICAL_TEST_CHECKLIST.md` |
| Deployment readiness | **Not ready.** Nothing is deployed. The school server was not accessed. The production Communication CA does not exist yet. The deployment tool and procedure are prepared and were rehearsed locally (WSL2 Docker), not on the school server |
| Required BLR gate | **Emulator part met** independently at `bc166df` (criteria 1–4 and 6), recheck on the final build requested. Criterion 5 (battery) and every physical check: deferred by the owner, not passed |

## Release decision (owner, 2026-12-16)

Physical-phone verification is **no longer a mandatory gate** for publishing 1.5.0. It is recorded as **deferred by the owner, not passed**. Defects found later in physical testing or actual use are evaluated for a 1.5.1 corrective release; 1.5.1 work starts only if defects are found and the owner approves it. The owner pushes and publishes 1.5.0 manually.

| Release prerequisite | Status |
|---|---|
| All 18 implementation tasks complete | **Done** at developer level (this commit); ENC-14 thresholds approved for controlled local testing |
| Independent software, security, emulator and performance verification | **Pending** for the final commits: retest of `0f9df04`, `e4f5bef`, `10eee2a` and the deployment tool requested from Conversation 2 (in progress) |
| Known release-blocking security defects resolved, including S-UDP-10 | S-UDP-10: **implemented** (`0f9df04`), independent retest pending. No other open security defect is known. V-04 (low, message only) fixed in `e4f5bef` |
| Affected tests and performance repeated on the corrected implementation | **Pending** (Conversation 2) |
| Production Communication CA | **Not started** (owner, local console) |
| Production APK signing and automatic update compatibility | **Not started**: needs the CA, then the owner signs (`RELEASE.md`) |
| Mandatory GitHub CI on the final commit | **Not started**: runs after the owner pushes |
| Authorized encrypted server deployment and readiness check | **Not started**: needs owner and school administrator authorization. Tool and procedure ready (`DEPLOYMENT.md` §8), rehearsed locally only |

Publication comes only after every row is met.

## Performance acceptance thresholds (ENC-14)

Established from the measured 1.4.0 baseline (Conversation 2, loopback, simulated clients; `verification/README.md` §6) and **approved by the owner on 2026-12-16 for controlled local testing** (D-ENC-14). They are **not guarantees for the campus network**: loopback has no Wi-Fi, radio, access-point or competing traffic, so the thresholds limit only what encryption adds under equal local conditions. They say nothing about latency, loss or capacity on phones or on the school network.

| Measure | Threshold | Measured before the S-UDP-10 correction (1.4.0 → 1.5.0) |
|---|---|---|
| Voice loss, every phase (1→1, fan-out 10 and 40, 3 groups × 10) | 0 | 0 of 20 500 → 0 of 20 500 per run |
| Added one-way voice latency, median | ≤ 1 ms | 0.52–0.69 → 0.53–0.68 ms (1→1); fan-out 40 +0.3–0.5 ms |
| TLS handshake, p95 | ≤ 50 ms | 3.3–3.8 ms |
| UDP voice overhead | ≤ 5 % | +3.9 % (686 B instead of 660 B) |
| Server CPU per forwarded datagram (fan-out 40) | ≤ 1.5 × 1.4.0 | 46.9 / 37.5 → 53.1 / 46.9 µs (about +15–25 %) |
| Server memory | ≤ 2 × 1.4.0 | idle 26.7 → 33.7 MB, peak about 33.5 → 41.5 MB |

Every threshold was met at server code identical to `3a9d863`. `0f9df04` adds one challenge round trip when a voice address is registered or changes; the measurements are to be repeated on it.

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
| Emulator, independent (1.5.0) | **Passed at `bc166df`** (Conversation 2, `verification/README.md` §7.3): criterion 1 (Home, recent-app dismissal, forced-Doze screen-off 60 s, 10 min 40 s screen-off with 4 × 150/150 frames, background invitation accepted from the notification); 2 (wake lock held while listening, released on Disconnect, on switching off and after identity failures); 3 (one TLS connection throughout); 4 (locked-screen capture: TLS and protocol-2 datagrams only); 6 (Force-stop, Disconnect and Wi-Fi loss remove the user; no background microphone). Criterion 5: CPU about 0.3 % of one core, battery not measurable. Recheck on the final build requested |
| Physical | **Deferred by the owner (2026-12-16); not passed.** Includes criterion 5 (battery) and the screen-off disconnect hypothesis. Checklist: `verification/PHYSICAL_TEST_CHECKLIST.md` |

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
| S-UDP-10 correction (`0f9df04` content) | TLS 1.3 connect; the voice endpoint was validated 136 ms after connecting (one CHALLENGE per connection: `udp_challenge_sent` 1, `udp_registered` 1); 150/150 frames. Background Listening ON: Home 20 s, forced deep Doze screen-off 60 s and 150/150 frames with the screen off on one connection; keepalives caused no further challenge; Disconnect released the wake lock |
| I-04 investigation | Repeated runs of the isolation test only: 5/30 failures at `0f9df04`, 2/30 at `3a9d863`, all with 29 accepted and 1 `audio_drop_not_speaker`. With the 0.1 s settle (`10eee2a`): 0/60. Full server suite: 146 OK three times |
| Deployment tool rehearsal (WSL2 Ubuntu, Docker 29.6.1, loopback ports only) | A 1.3.0 container (`dc4ddc5`, restart `unless-stopped`) upgraded to 1.5.0 in 13 s of interruption; readiness from inside the new container: TLSv1.3, identity verified, UDP endpoint registered. Rollback without `--before-publication` refused; with it, 1.3.0 restored and running. A deliberately failing upgrade rolled back automatically in 7 s, same container ID. Offline build from downloaded wheels with `--network none`. 1.5.0 → 1.5.0 in 3 s and rolled back. With the real ports published on the Docker bridge gateway, the readiness check and a separate client crossed the host's published 6000/tcp and 6001/udp (12 s interruption). Refused before any change: an unrelated container (also one of the owner's own WSL containers), remapped ports, a missing production CA, a key readable by others, a missing `--confirm`, a certificate not naming the requested IP. Unrelated containers' configuration unchanged and never named in a Docker command. `request`: key 600, folder 700, CSR signature valid for 192.168.3.32, second request refused |
| Deployment readiness check | `sim_client.py --ca` against a local 1.5.0 server: TLSv1.3, identity verified, connected, UDP voice endpoint registered. With the wrong CA: "server identity verification failed … Nothing was sent." Against 1.3.0: the `WRONG_VERSION_NUMBER` explanation, exit code 1 |

## Defects and corrections

| ID | Found by | Affected | Defect | Correction | Retest |
|---|---|---|---|---|---|
| V-01 | Conversation 2 | `02352b9`, `1afe03f` | The Android JVM suite fails 2/104 (`ProtocolTest`: `udp_valid` not found; protocol-1 REGISTER accepted). `02352b9` changed the shared `protocol/test_vectors.json` before the Android client was converted | Fixed by `5eb3b00`. Those two commits must not be pushed or tagged on their own. History is not rewritten, because the verifier's worktrees use those commits | **Resolved, independently retested:** 128/128 at `5eb3b00` [auto] |
| V-02 | Conversation 2 (record correction) | `1afe03f` commit message | "104 JVM tests pass" applied to `8b58a40` plus the patch, not the committed tree | Recorded here and in `verification/README.md`; the commit message is not rewritten | n/a |
| V-03 | Conversation 2 | `02352b9` | `protocol/capture/capture_scenario.py`: with the documented usage, `--ca` went to the server, which exited. tshark then kept recording for 45 s, so whatever used 6000/6001 next was captured | `bc166df`: the server gets only what follows `--`. On failure, tshark is stopped at once and the partial file is deleted. The script refuses to start while 6000 is in use and reports an early server exit | **Resolved** (with V-03a): both `--ca` positions and the busy-port refusal pass with real tshark at `bc166df` |
| V-03a | Conversation 2 (retest of `bc166df`) | `bc166df` | On Windows tshark records through a dumpcap child that still holds the file just after tshark is terminated. Deleting it raised `PermissionError`, the traceback hid the scenario's error, and a 356–444-byte partial file (0–1 packets) was left. No capture process remained afterwards | `d221b45`: deletion retried for about 5 s; if the file is still held, a plain message and the original error. Developer check with a stand-in whose child holds the file: 3 s hold deleted, 15 s hold reported | **Resolved, independently retested at `d221b45`:** 10/10 failure-path runs; T1, T2 and T4 pass |
| I-01 | Conversation 1 (design review) | `5eb3b00` | `SECURITY_ARCHITECTURE.md` §8 handles a server-key compromise with a withdrawn-key list compiled into the app; none existed | `91b22ef` | **Independently retested at `bc166df`:** build-time handling (comment, duplicate, CA hash, uppercase refused) and refusal at connection time on the emulator (withdrawn key on two certificates; withdrawn CA) |
| I-02 | Conversation 1 (design review) | `5eb3b00` | §6.5 requires identity failures to point at the phone's date; the expired-certificate message did not | `91b22ef` | **Independently retested at `bc166df`** [emulator]: "…its certificate has expired, or this phone's date and time are wrong…" |
| I-03 | Conversation 1 (developer emulator smoke) | `5eb3b00`, `91b22ef`, `80343ef` | Against a 1.3.0 server, Conscrypt's engine socket fails with "Unable to parse TLS packet header". That text was not classified as a non-TLS server, so the app showed "Encryption establishment failed" and retried | `2af0033`: classified as INCOMPATIBLE (no retry); JVM test added. Developer emulator recheck: "Incompatible server version" | **Independently retested at `bc166df`** [emulator]: "Incompatible server version", no retry |
| V-04 | Conversation 2 (`b2719d7`) | `bc166df` (= `3a9d863`) | Low, message accuracy. A certificate whose extended key usage is clientAuth only is refused by the platform trust manager first, so the app showed the generic "not a trusted NetVoice server". Security unaffected: one attempt, nothing sent | `e4f5bef`: such a PKIX failure is named NOT_A_SERVER_CERTIFICATE ("its certificate is not a NetVoice server certificate"); the JVM test now requires that reason | Requested (`identity_matrix.py --cases noeku,noekuext`) |
| S-UDP-10 | Conversation 2 (`45eaa45`) | `02352b9` … `b2719d7` | A copy of a fresh REGISTER forwarded first from another address moved the phone's voice endpoint until its next REGISTER (up to 5 s). Confidentiality and integrity held; availability was affected | `0f9df04` (owner decision 2026-12-16, D-ENC-12): challenge-response endpoint validation on server and app (`protocol/README.md` §4.2) | Requested: the attack and relay cases, a legitimate network change, response replay and wrong-address copies, suites, emulator voice and BLR, performance |
| I-04 | Conversation 1 (developer runs) | `02352b9` … `0f9df04` (test simulator) | Intermittent: `test_security` `test_simultaneous_group_and_private_sessions_stay_isolated` missed the last of 10 frames. **Root cause: test timing sensitivity**, not interference and not a concurrency defect. The simulator sent `talk_release` over TCP immediately after its last UDP frame; the server's single event loop sometimes handled the release first and the floor rule then correctly dropped the late frame. Every failure had the same counters (29 accepted, 1 `audio_drop_not_speaker`). Reproduced without other load: 5/30 at `0f9df04`, 2/30 at `3a9d863` (pre-existing) | `10eee2a`: `SimClient.talk` waits 0.1 s before the release; `protocol/README.md` §4.3 documents that a frame overtaken by the release is dropped (at most the last 20–40 ms of a burst). Developer: 0/60 failures; full server suite 3 × OK | Requested (repeated full-suite runs) |

## Open decisions and documented observations

| ID | Observation | Status |
|---|---|---|
| S-UDP-10 | Endpoint race (Conversation 2, `02352b9` … `3a9d863`): a copied REGISTER could move the voice endpoint for up to 5 s | **Decided by the owner (2026-12-16): corrected**, not accepted. Challenge-response validation in `0f9df04`; independent retest pending. Remaining residual: an attacker on the path who relays the challenge and can also drop the phone's own traffic can disrupt voice, which such an attacker can already do; redirected voice stays encrypted |
| S-SES-01 | No user authentication: a connected name cannot be taken over without its token, but anyone on the network can use any free name | Documented limitation (`SECURITY_ARCHITECTURE.md` §9). Usernames are not verified identities |
| ENC-14 thresholds | Proposed from the measured baseline (section above) | **Approved by the owner (2026-12-16) for controlled local testing only**; not campus-network guarantees (D-ENC-14) |

## Confirmed security properties

Conversation 2 confirmed these independently: automated tests with simulated clients on loopback, at `02352b9` (3 runs) and `80343ef`. Server and wire format. On the Android emulator (`bc166df`) Conversation 2 also confirmed that the app refuses every invalid, untrusted or withdrawn server identity before sending anything, reports an older server as incompatible without retrying, and keeps voice encrypted with the screen locked. Physical confirmation is deferred by the owner.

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
- **A Python 3.11+ runtime with a supported OpenSSL in the NetVoice container.** The deployment tool builds the image from `python:3.13-slim-trixie` (Python 3.13, OpenSSL 3.5 LTS in the rehearsal) and refuses an unsupported runtime unless the administrator records a distribution-support reason.
- **A standalone NetVoice container.** The tool refuses a container that is not NetVoice, that is managed by Docker Compose or Swarm, or that publishes 6000/6001 on other host ports, before changing anything (`DEPLOYMENT.md` §8.1). Measured interruption in the rehearsal: 13–15 s from a 1.3.0 container, about 3 s between 1.5.0 containers.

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
| `3a9d863` | Conversation 1 | ENC-18 documentation: README, ARCHITECTURE, DECISIONS, LIMITATIONS, USER_MANUAL, PROJECT_SCOPE, IMPLEMENTATION_TRACKER, UPDATER_TRACKER, AGENTS, TEST_REPORT; this tracker |
| `b2719d7` | Conversation 2 | Emulator verification of 1.5.0 (identity, compatibility, communication, BLR), ENC-14 performance, retests, V-04, physical test checklist |
| `0f9df04` | Conversation 1 | S-UDP-10: challenge-response UDP endpoint validation on server and app, vectors, tests, specification |
| `e4f5bef` | Conversation 1 | V-04: name a certificate whose extended key usage excludes serverAuth |
| `96d0343` | Conversation 1 | Tracker: S-UDP-10 and release decisions, independent records of `b2719d7`, ENC-14 thresholds; DECISIONS, LIMITATIONS, TEST_REPORT, AGENTS, release notes |
| `10eee2a` | Conversation 1 | I-04: the simulator waits before `talk_release`; protocol §4.3 end-of-burst note |
| (this commit) | Conversation 1 | Production deployment tool, Dockerfile and runtime/certificate check with 21 tests; `DEPLOYMENT.md` §8; `RELEASE.md` 1.5.0 owner commands; threshold approval; I-04 record |

## Owner actions

1. ~~Review `SECURITY_ARCHITECTURE.md` and decide D1–D5~~ (approved 2026-12-15).
2. ~~Decide S-UDP-10~~ (2026-12-16: correct it with challenge-response; implemented in `0f9df04`).
3. ~~Confirm the ENC-14 thresholds~~ (2026-12-16: approved for controlled local testing only).
4. Return Conversation 2's results for `0f9df04`, `e4f5bef`, `10eee2a` and the deployment tool for integration. Conversation 2 must commit its `verification/` changes before you push, or the release commands' clean-checkout check stops.
5. Create the Communication CA in a local console and commit `release/trust/netvoice-comm-ca.pem` (`RELEASE.md`, "1.5.0 owner commands", A). Its key stays offline and separate from both signing keys.
6. Build, sign and verify the 1.5.0 candidate and test the in-place update on the emulator (same sheet, C and D); signing passwords only in your local console.
7. Push and confirm that the mandatory GitHub CI passes on the final commit (E).
8. Obtain owner and school administrator authorization for the deployment. The administrator runs `server/deploy/netvoice_deploy.py` (`DEPLOYMENT.md` §8) with the certificate you issue (B), then you run the readiness check (F).
9. Publish 1.5.0 only after every release prerequisite is met (G). Physical tests (`verification/PHYSICAL_TEST_CHECKLIST.md`) follow in actual use; defects go to a possible 1.5.1, with your approval.
