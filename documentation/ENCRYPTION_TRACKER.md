# NetVoice 1.5.0 communication encryption tracker (ENC-01 … ENC-18)

This tracker is separate from `IMPLEMENTATION_TRACKER.md` (32 IDs) and `UPDATER_TRACKER.md` (13 IDs), whose denominators and history are unchanged. The fixed denominator here is **18**. Implementation, automated verification, emulator verification, physical verification and deployment are tracked separately; source files existing or code compiling is not counted as verification. The design is in `SECURITY_ARCHITECTURE.md`.

Evidence labels: **[auto]** automated tests (Python, JVM, simulated clients, disposable keys), **[emulator]** an Android virtual device, **[1-phone]** one physical phone, **[N-phone]** several physical phones, **[owner]** owner-supplied, **[agent]** checked by the agent on this laptop.

Statuses: `Not started`, `In progress`, `Complete`, `Verified`, `Partially verified`, `Blocked`, `Awaiting approval`, `n/a`.

**Roles (owner direction, 2026-12-15).** Conversation 1 implements, integrates and fixes defects, and maintains the Implementation column. Conversation 2 independently tests committed snapshots in its own worktrees and keeps its own records (`verification/`). The verification columns change only on Conversation 2 evidence. Developer-level test results are recorded in the Implementation column and are not counted as verification.

Last updated 2026-12-15 at commit `91b22ef`. Baseline commit `478c0c1` (published 1.4.0). The owner approved the architecture (ENC-02, decisions D1–D5) on 2026-12-15.

| ID | Task | Implementation | Automated verification | Emulator verification | Physical verification | Deployment |
|---|---|---|---|---|---|---|
| ENC-01 | Repository inspection and baseline verification | **Complete.** Documents, protocol, server and Android networking reviewed; Git state verified; Task 1 recorded (`8b58a40`) | **Verified [auto]+[agent]** (baseline, before the role split): 232 tests (91 + 101 + 40); 1.4.0 artifacts re-verified; protocol-1 capture analysed (`TEST_REPORT.md`) | n/a | n/a | n/a |
| ENC-02 | Threat model and security architecture | **Complete.** `SECURITY_ARCHITECTURE.md` (threats, options, design); decisions D1–D5 approved by the owner 2026-12-15 | n/a (design task) | n/a | n/a | n/a |
| ENC-03 | Certificate and cryptographic key management | **Complete.** Server: `netvoice/pki.py`, owner tool `server/certificates.py` (create-ca, server-request, issue, issue-local, dev, inspect), startup certificate checks (`02352b9`). App: Communication CA compiled from `release/trust/netvoice-comm-ca.pem`; release builds refuse a missing, development, expired or non-CA certificate and any private key (`5eb3b00`). Withdrawn-key list `release/trust/netvoice-comm-denied-keys.txt` for compromise recovery, checked by the build and the release tool (`91b22ef`). Developer tests [auto]: 9 certificate-tool and 13 startup tests, `SecureChannelTest`, shared `withdrawn_key` vector, 4 release-tool tests | Independent: pending (Conversation 2) | n/a | n/a | **Not started.** The owner creates the production Communication CA (console password); the school certificate needs authorization |
| ENC-04 | Server-side TCP encryption | **Complete** (`02352b9`). TLS-only listener (TLS 1.2–1.3, ECDHE+AEAD), protocol-1 update notice, handshake and hello timeouts, pending-connection limit. Developer tests [auto]: TLS, downgrade, plaintext, record-tampering and flooding tests; 16 integration tests over TLS | Independent: in progress (Conversation 2, at `02352b9`) | n/a | n/a | Not started |
| ENC-05 | Android-side TCP encryption | **Complete** (`5eb3b00`, `91b22ef`). `net/SecureChannel.kt`: TLS 1.3, or TLS 1.2 with ECDHE+AEAD suites only; a fresh `SSLContext` per connection; trust only in the compiled CA; leaf checks (validity, serverAuth, not a CA, iPAddress SAN equal to the typed IPv4 address, key not withdrawn), never the common name; no SNI; nothing sent before every check passes; a protocol-1 server is reported as incompatible; no plaintext fallback. Developer tests [auto]: `SecureChannelTest` (14) | Independent: pending | Developer smoke test scheduled; independent: pending | Not started | n/a |
| ENC-06 | Authenticated session establishment | **Complete.** Server: `hello` accepted only inside verified TLS, voice keys only inside TLS, resume rotates every key (`02352b9`). App: protocol-2 `hello` only after every check; a `welcome` without protocol 2 and valid voice keys is fatal (`5eb3b00`) | Independent: pending | Developer smoke test scheduled | Not started | n/a |
| ENC-07 | UDP voice encryption | **Complete.** AES-256-GCM datagrams with the 16-byte header as associated data; per-listener re-encryption on the server (`netvoice/voicecrypto.py`, `02352b9`); app `protocol/VoiceCrypto.kt` and `net/VoiceSocket.kt` (`5eb3b00`); shared vectors on both sides. Audio datagram 686 bytes (+26), 714 bytes at the IP layer: about 285.6 kbps instead of 275.2 at 50 packets/s (calculated; to be measured in ENC-14) | Independent: pending | Developer smoke test scheduled | Not started | n/a |
| ENC-08 | Packet integrity and replay protection | **Complete.** Both sides verify the tag before any state change, keep a 128-packet replay window and drop unknown key ids. Server: endpoint ownership by key possession, sender binding (`02352b9`). App: a REGISTER_ACK must echo one of its last 8 REGISTER packet numbers; datagrams accepted only from the server's address (`5eb3b00`) | Independent: pending | n/a | n/a | n/a |
| ENC-09 | Session key lifecycle and rekeying | **Complete.** Fresh keys per connection, never persisted, forgotten on disconnect; rekey at 2^22 packets (`voice_keys` / `voice_keys_ack`), 10 s grace for the old uplink key, hard limit 2^23 on both sides (`02352b9`, `5eb3b00`) | Independent: pending | n/a | n/a | n/a |
| ENC-10 | Private and group communication integration | **In progress.** No session-specific code was needed: the server re-encrypts per listener and session routing is unchanged; server integration tests over TLS cover private calls, groups and invitations. Developer emulator check of private and group calls in the app pending (needs the shared emulator and ports) | Independent: pending | Not started | Not started (needs 2–4 phones) | n/a |
| ENC-11 | Connection lifecycle and background compatibility (includes the required BLR gate below) | **In progress.** Network and encryption failures retry with back-off while reconnecting; identity and incompatible-server failures stop retrying (`5eb3b00`). The BLR wake lock (`1afe03f`) is merged with the TLS client; `ListeningCpuHold` and the service's wake-lock handling are unchanged (only the `ListeningStatus` texts changed). Developer emulator smoke test of the 1.5.0 build pending | Independent: pending | BLR on 1.4.0 code + fix [emulator] (BLR session); 1.5.0 build: not started | Not started (BLR needs a physical phone) | n/a |
| ENC-12 | Security failure handling and UI | **Complete** (`5eb3b00`; wording `91b22ef`). "Connecting…", "Establishing secure connection…", "● Secure connection established" (only after TLS, the identity checks and a valid protocol-2 `welcome`), "Server identity verification failed: …" (reason, phone-date hint, no retry, no override), "Encryption establishment failed …", "Incompatible server version: …" (no retry, no fallback) and "Connection lost …" with reconnection. The voice indicator waits for an authenticated REGISTER_ACK | Independent: pending | Developer smoke test scheduled; independent: pending | Not started | n/a |
| ENC-13 | Wireshark before-and-after verification | **In progress.** Protocol-1 baseline captured and analysed (ENC-01); the simulator and capture scenario support TLS (`02352b9`). Encrypted captures are run by Conversation 2 | Baseline [auto] (loopback, simulated clients); encrypted: in progress (Conversation 2) | Not started | Not started | n/a |
| ENC-14 | Latency, bandwidth and scalability testing | Not started (overhead calculated in ENC-07; measurements by Conversation 2) | Not started | Not started | Not started | n/a |
| ENC-15 | Security and functional regression testing | **In progress.** Developer suites at `91b22ef` [auto]: server 139, Android JVM 132, release tools 44 (315 in total); Android lint 0 errors; server attack tests `test_security.py` (22); disposable-key signing self-test passed. Pending: dependency vulnerability check and repository secret scan | Independent: in progress (Conversation 2) | Not started | Not started | n/a |
| ENC-16 | Compatibility and migration testing | **In progress.** Matrix in `SECURITY_ARCHITECTURE.md` §7; M1 coordinated cutover approved (D5). Developer tests [auto]: protocol-1 client → `unsupported_protocol` (server); protocol-1 server → "Incompatible server version" (app). Migration and rollback runbook pending (`DEPLOYMENT.md`) | Independent: pending | Not started | Not started | n/a |
| ENC-17 | Secure release preparation | **In progress.** versionName 1.5.0, versionCode 12; release builds require the production Communication CA and compile the withdrawn-key list; the release tool verifies both; the disposable-key self-test covers both (`5eb3b00`, `91b22ef`). Pending: release plan `release/plans/1.5.0.json`, release notes, `RELEASE.md` steps | Developer [agent]: self-test passed; release build refused without the CA and the signing environment | n/a | n/a | Not started (the owner signs and publishes only after server readiness) |
| ENC-18 | Documentation, deployment and rollback preparation | **In progress.** Architecture, protocol specification and this tracker. Pending: `DEPLOYMENT.md` (school plan, local rehearsal, container dependency, certificates, rollback), README, ARCHITECTURE, DECISIONS, LIMITATIONS, USER_MANUAL, PROJECT_SCOPE, IMPLEMENTATION_TRACKER, UPDATER_TRACKER, AGENTS, TEST_REPORT | n/a | n/a | n/a | Not started (school deployment needs owner and administrator authorization) |

## Progress

| Measure | Result |
|---|---|
| Implementation | **10/18 (55.6%)** complete: ENC-01–09, ENC-12. In progress: ENC-10, 11, 13, 15, 16, 17, 18. Not started: ENC-14 |
| Automated verification (independent) | **1/18 (5.6%)**: ENC-01 (baseline, before the role split). No 1.5.0 component is independently confirmed yet; developer-level suites pass (ENC-15) but are not counted |
| Emulator verification | **0/18** |
| Physical verification | **0/18** |
| Deployment readiness | **Not ready.** Nothing is deployed; the school server was not accessed |
| Required BLR gate | **Open.** Fix committed (`1afe03f`) and merged (`5eb3b00`); verification on the 1.5.0 build (emulator, then physical) pending |

## Required acceptance gate: BLR — Background Listening regression

**Owner direction (2026-12-15):** the Background Listening issue is a **required** part of Task 2, not an optional improvement. Task 2 cannot be completed until its root cause is identified, any confirmed regression is fixed, and background connection persistence is verified on the 1.5.0 (encrypted) build. The owner also asked to verify wake-lock acquisition and release, battery consumption, background socket persistence and encrypted communication while the screen is locked. All approved encryption requirements and school-server restrictions apply unchanged.

**Acceptance criteria (1.5.0 build, Background Listening ON).** Each result must be labelled emulator or physical.

1. A second user keeps seeing the phone in the People list, and the phone keeps receiving voice and invitations, after Home, recent-app dismissal and screen lock, and through extended screen-off. Proposed physical minimum: **10 minutes** screen-off (pending owner confirmation); 15- and 30-minute runs are optional.
2. The wake lock is held only while the listening service owns the connection, and is released on Disconnect, when the setting is switched off, and when the service stops or is destroyed.
3. Background socket persistence: one unbroken TLS connection (no reconnection) and a registered voice link throughout the screen-off period.
4. Encrypted communication while locked: the control channel stays TLS and voice arrives as protocol-2 datagrams (captures on locally controlled networks only).
5. Battery consumption over the screen-off run is measured and reported, compared with the same run with the switch OFF. A pass threshold will be proposed from the first measurement and confirmed by the owner.
6. Force-stop, manual Disconnect and Wi-Fi loss still remove the user. The microphone never starts in the background.

**Findings** (evidence from the BLR session, recorded as received; emulator-5590, Android 17 / API 37 image, loopback server, simulated second user; no physical device was attached):

| Finding | Status and label |
|---|---|
| No client or service code changed between 1.3.0 and 1.4.0 that affects Background Listening (`git diff dc4ddc5 v1.4.0`); the updater never touches the listening service | **Confirmed** [code] + [emulator] (BLR session) |
| The 1.3.0 → 1.4.0 upgrade requires an uninstall (signing-key change), which resets the Background Listening switch to **OFF** (`allowBackup=false`). With the switch OFF, leaving the app disconnects by design, so the user disappears at once. This reproduces the reported symptom | **Confirmed** [emulator] (BLR session). Root cause of the reported symptom. Not a code regression; 1.4.0 → 1.5.0 updates in place with the same key and keeps the setting |
| 1.4.0 with the switch ON: Home, recent-app swipe, screen off with forced Doze (150/150 voice packets) and a background invitation all keep the user online; the microphone is never opened | **Confirmed** [emulator] (BLR session) |
| On a physical phone with the screen off, the CPU can suspend while playback is idle and no wake lock is held. The heartbeat (`Handler.postDelayed`, uptime-based) then stops and the server times the user out after 15 s. Pre-existing since 1.3.0 | **Hypothesis** (code analysis; the emulator does not suspend). Needs a physical phone |
| Fix: `NetVoiceService` holds a `PARTIAL_WAKE_LOCK` only while it owns the connection, released on stop and destroy (D-BLR-01) | **Committed** `1afe03f`; merged into the 1.5.0 client in `5eb3b00`. [emulator] on 1.4.0 code + fix: 9 checks passed, including 10 min screen-off with forced deep Doze (BLR session) |

| BLR verification | Status |
|---|---|
| Root cause | Reported symptom: confirmed (preference reset by the forced reinstall) [emulator]. Screen-off disconnect: hypothesis pending physical evidence |
| Fix | Committed `1afe03f`; integrated `5eb3b00` |
| Automated | 3 regression tests in `ListeningLifecycleTest` (7 tests in the class). The committed `1afe03f` tree fails 2 unrelated tests (defect V-01). Developer runs at `5eb3b00` and `91b22ef`: 128/128 and 132/132. Independent: pending |
| Emulator | 1.4.0 code + fix [emulator] (BLR session). 1.5.0 build: developer smoke test scheduled, then the independent BLR matrix (Conversation 2) |
| Physical | **Not started** (owner action: one phone with a second user observing; the proposed 10 min minimum awaits owner confirmation) |

## Defects and corrections

| ID | Found by | Affected | Defect | Correction | Retest |
|---|---|---|---|---|---|
| V-01 | Conversation 2 (confirmed) | `02352b9`, `1afe03f` | The Android JVM suite fails 2/104 (`ProtocolTest`: `udp_valid` not found; protocol-1 REGISTER accepted) because `02352b9` changed the shared `protocol/test_vectors.json` before the Android client | Fixed by `5eb3b00` (developer run 128/128). Those two commits must not be pushed or tagged on their own; history is not rewritten, because the verifier's worktrees use them | Independent retest of `5eb3b00` requested |
| V-02 | Conversation 2 (record correction) | `1afe03f` commit message | "104 JVM tests pass" applied to `8b58a40` plus the patch, not the committed tree | Recorded here; the commit message is not rewritten | n/a |
| I-01 | Conversation 1 (design review) | `5eb3b00` | `SECURITY_ARCHITECTURE.md` §8 handles a server-key compromise with a withdrawn-key list compiled into the app; none existed | `91b22ef` | Requested |
| I-02 | Conversation 1 (design review) | `5eb3b00` | §6.5 requires identity failures to point at the phone's date; the expired-certificate message did not | `91b22ef` | Requested |

## Confirmed security properties

None independently confirmed yet (Conversation 2 is verifying). The baseline shows that protocol 1 exposes all control messages, credentials and voice (`TEST_REPORT.md`, ENC-01).

## Tracker reconciliation

The 18 IDs proposed by the owner were kept without renaming (`SECURITY_ARCHITECTURE.md` §11). Certificate tooling is part of ENC-03, the protocol-1 rejection notice and TLS-only listener of ENC-04, connection-state UI of ENC-12, the compatibility matrix of ENC-16 and the school deployment plan of ENC-18.

## Local commits

None of these commits has been pushed.

| Commit | Content |
|---|---|
| `8b58a40` | Task 1 closure, ENC-01 baseline, ENC-02 proposal, this tracker |
| `02352b9` | Owner approval of D1–D5; protocol 2 server, simulator, PKI and certificate tool, pinned dependencies, 138 server tests; protocol specification; BLR gate |
| `1afe03f` | BLR: wake lock while Background Listening owns the connection, 3 tests, investigation record (BLR session) |
| `5eb3b00` | Android client: TLS control channel, AES-GCM voice, Communication CA trust anchor, security states; version 1.5.0 (12); release-tool CA checks |
| `91b22ef` | Withdrawn-key list (ENC-03); phone-date hint in the expired-certificate message (ENC-12) |
| (this commit) | Tracker: implementation status, role split, defects, BLR acceptance criteria |

## Owner actions

1. ~~Review `SECURITY_ARCHITECTURE.md` and decide D1–D5~~ (approved 2026-12-15).
2. Confirm or change the proposed 10-minute physical screen-off minimum for the BLR gate.
3. Later, after implementation:
   - Create the Communication CA in a local console (`server/certificates.py create-ca`) and commit `release/trust/netvoice-comm-ca.pem`.
   - Provide phones for the physical tests.
   - Sign 1.5.0, and publish it only after the server has been deployed.
   - Obtain school administrator authorization for the deployment.
