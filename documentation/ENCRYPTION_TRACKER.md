# NetVoice 1.5.0 communication encryption tracker (ENC-01 … ENC-18)

This tracker is separate from `IMPLEMENTATION_TRACKER.md` (32 IDs) and `UPDATER_TRACKER.md` (13 IDs), whose denominators and history are unchanged. The fixed denominator here is **18**. Implementation, automated verification, emulator verification, physical verification and deployment are tracked separately; source files existing or code compiling is not counted as verification. The design is in `SECURITY_ARCHITECTURE.md`.

Evidence labels: **[auto]** automated tests (Python, JVM, simulated clients, disposable keys), **[emulator]** an Android virtual device, **[1-phone]** one physical phone, **[N-phone]** several physical phones, **[owner]** owner-supplied, **[agent]** checked by the agent on this laptop.

Statuses: `Not started`, `In progress`, `Complete`, `Verified`, `Partially verified`, `Blocked`, `Awaiting approval`, `n/a`.

Last updated 2026-12-15. Baseline commit `478c0c1` (published 1.4.0). The owner approved the architecture (ENC-02, decisions D1–D5) on 2026-12-15.

| ID | Task | Implementation | Automated verification | Emulator verification | Physical verification | Deployment |
|---|---|---|---|---|---|---|
| ENC-01 | Repository inspection and baseline verification | **Complete.** Documents, protocol, server and Android networking reviewed; Git state verified; Task 1 recorded | **Verified [auto]+[agent]:** 232 tests (91 + 101 + 40); 1.4.0 artifacts re-verified; protocol-1 capture analysed (`TEST_REPORT.md`) | n/a | n/a | n/a |
| ENC-02 | Threat model and security architecture | **Complete.** `SECURITY_ARCHITECTURE.md` (threats, options, design); decisions D1–D5 approved by the owner 2026-12-15 | n/a (design task) | n/a | n/a | n/a |
| ENC-03 | Certificate and cryptographic key management | **In progress.** Server side done: `netvoice/pki.py`, owner tool `server/certificates.py` (create-ca, server-request, issue, issue-local, dev, inspect), startup certificate checks (`netvoice/security.py`). App trust anchor pending | Server side **[auto]**: 8 certificate-tool and 13 startup tests | n/a | n/a | Not started (owner creates the CA; school certificate needs authorization) |
| ENC-04 | Server-side TCP encryption | **Complete.** TLS-only listener (TLS 1.2–1.3, ECDHE+AEAD), protocol-1 update notice, handshake and hello timeouts, pending-connection limit | **Verified [auto]:** TLS, downgrade, plaintext, record-tampering and flooding tests; 16 integration tests over TLS | n/a | n/a | Not started |
| ENC-05 | Android-side TCP encryption | Not started | Not started | Not started | Not started | n/a |
| ENC-06 | Authenticated session establishment | **In progress.** Server: `hello` accepted only inside verified TLS, voice keys only inside TLS, resume rotates every key; simulator verifies like the app. Android pending | Server side **[auto]** | Not started | Not started | n/a |
| ENC-07 | UDP voice encryption | **In progress.** Server and simulator: AES-256-GCM datagrams, per-listener re-encryption (`netvoice/voicecrypto.py`, protocol 2). Android pending | Server side **[auto]**: vectors, crypto and relay tests | Not started | Not started | n/a |
| ENC-08 | Packet integrity and replay protection | **In progress.** Server: authenticated header, 128-packet replay window, endpoint ownership by key possession, sender binding. Android pending | Server side **[auto]**: forgery, replay, hijack and cross-session tests | n/a | n/a | n/a |
| ENC-09 | Session key lifecycle and rekeying | **In progress.** Server: per-connection keys, rekey at 2^22, acknowledgement, 10 s grace, 2^23 hard limit, keys forgotten on disconnect. Android pending | Server side **[auto]**: rekey, expiry and key-limit tests | n/a | n/a | n/a |
| ENC-10 | Private and group communication integration | Not started | Not started | Not started | Not started (needs 2–4 phones) | n/a |
| ENC-11 | Connection lifecycle and background compatibility (includes the required BLR gate below) | Not started for TLS; BLR fix in progress (Background Listening regression session) | Not started | BLR on 1.4.0 code **[emulator]** (BLR session); not yet on the 1.5.0 build | Not started (BLR needs a physical phone, 30+ min screen off) | n/a |
| ENC-12 | Security failure handling and UI | Not started | Not started | Not started | Not started | n/a |
| ENC-13 | Wireshark before-and-after verification | **In progress:** protocol-1 baseline captured and analysed; capture scenario accepts TLS options | Baseline **[auto]** only (loopback, simulated clients); encrypted capture pending (loopback ports shared with the BLR session) | Not started | Not started | n/a |
| ENC-14 | Latency, bandwidth and scalability testing | Not started | Not started | Not started | Not started | n/a |
| ENC-15 | Security and functional regression testing | **In progress.** `server/tests/test_security.py` (22 attack tests), certificate and startup tests | Server **[auto]**: 138 tests; dependency audit, secret scan and Android suites pending | Not started | Not started | n/a |
| ENC-16 | Compatibility and migration testing | Not started (matrix proposed in `SECURITY_ARCHITECTURE.md` §7) | Not started | Not started | Not started | n/a |
| ENC-17 | Secure release preparation | Not started | Not started | n/a | n/a | Not started (owner signs and publishes) |
| ENC-18 | Documentation, deployment and rollback preparation | In progress: architecture and tracker documents | n/a | n/a | n/a | Not started (school deployment needs owner and administrator authorization) |

## Progress

| Measure | Result |
|---|---|
| Implementation | **2/18 (11.1%)** complete (ENC-01, ENC-02). ENC-13 and ENC-18 in progress |
| Automated verification | **1/18 (5.6%)** verified (ENC-01) |
| Emulator verification | **0/18** |
| Physical verification | **0/18** |
| Deployment readiness | **Not ready.** Nothing is deployed; the school server was not accessed |
| Required BLR gate | **Open.** Root cause of the reported symptom confirmed [emulator]; screen-off fix pending commit, 1.5.0 emulator verification and physical verification |

## Required acceptance gate: BLR — Background Listening regression

**Owner direction (2026-12-15):** the Background Listening issue is a **required** part of Task 2, not an optional improvement. Task 2 cannot be completed until its root cause is identified, any confirmed regression is fixed, and background connection persistence is verified on the 1.5.0 (encrypted) build. All approved encryption requirements and school-server restrictions apply unchanged.

**Acceptance criterion:** with the switch ON, a second user stays in the People list and still receives voice and invitations after Home, recent-app dismissal, screen lock and 30+ min screen-off; force-stop, manual Disconnect and Wi-Fi loss still remove the user; the microphone never starts in the background. Evidence must be labelled emulator vs physical.

The investigation and fix run in the parallel "Background Listening regression" session, which owns `AndroidManifest.xml`, `ListeningLifecycle.kt`, `NetVoiceService.kt`, `ListeningLifecycleTest.kt` and `BACKGROUND_LISTENING_INVESTIGATION.md` until it commits them. Its reported evidence (emulator-5590, Android 17 / API 37 image, loopback server, simulated second user; **no physical device was attached**) is recorded here as received and was not re-run by this session:

| Finding | Status and label |
|---|---|
| No client or service code changed between 1.3.0 and 1.4.0 that affects Background Listening (`git diff dc4ddc5 v1.4.0`); the updater never touches the listening service | **Confirmed** [code] + [emulator] (BLR session) |
| The 1.3.0 → 1.4.0 upgrade requires an uninstall (signing-key change), which resets the Background Listening switch to **OFF** (`allowBackup=false`); with the switch OFF, leaving the app disconnects by design, so the user disappears at once — this reproduces the reported symptom | **Confirmed** [emulator] (BLR session). Root cause of the reported symptom. Not a code regression; 1.4.0 → 1.5.0 updates in place with the same key and keeps the setting |
| 1.4.0 with the switch ON: Home, recent-app swipe, screen off with forced Doze (150/150 voice packets) and a background invitation all keep the user online; the microphone is never opened | **Confirmed** [emulator] (BLR session) |
| On a physical phone with the screen off, the CPU can suspend while playback is idle and no wake lock is held; the heartbeat (`Handler.postDelayed`, uptime-based) then stops and the server times the user out after 15 s. Pre-existing since 1.3.0 | **Hypothesis** (code analysis; the emulator does not suspend). Needs a physical phone |
| Fix: `NetVoiceService` holds a `PARTIAL_WAKE_LOCK` only while it owns the connection, released on stop and destroy (D-BLR-01) | Implemented in the BLR session; **[emulator]** pass; 104 JVM tests and lint pass in its worktree. Not yet committed |

| BLR verification | Status |
|---|---|
| Root cause | Reported symptom: confirmed (preference reset by the forced reinstall). Screen-off disconnect: hypothesis pending physical evidence |
| Fix | In progress (BLR session); to be merged with the 1.5.0 TLS client |
| Automated | BLR session: 104 JVM tests [auto]; to be repeated on the 1.5.0 build |
| Emulator | 1.4.0 code + fix [emulator] (BLR session); **1.5.0 build: not started** |
| Physical | **Not started** (owner action: one phone, 30+ min screen off, second user observing) |

## Confirmed security properties

None yet. The baseline shows that protocol 1 exposes all control messages, credentials and voice (`TEST_REPORT.md`, ENC-01).

## Tracker reconciliation

The 18 IDs proposed by the owner were kept without renaming (`SECURITY_ARCHITECTURE.md` §11). Certificate tooling is part of ENC-03, the protocol-1 rejection notice and TLS-only listener of ENC-04, connection-state UI of ENC-12, the compatibility matrix of ENC-16 and the school deployment plan of ENC-18.

## Local commits

| Commit | Content |
|---|---|
| `8b58a40` | Task 1 closure, ENC-01 baseline, ENC-02 proposal, this tracker |
| (this commit) | Owner approval of D1–D5; protocol 2 server, simulator, PKI and certificate tool, pinned dependencies, 138 server tests; protocol specification; BLR gate |

## Owner actions

1. ~~Review `SECURITY_ARCHITECTURE.md` and decide D1–D5~~ (approved 2026-12-15).
2. Later (after implementation): create the Communication CA in a local console, approve rehearsal tests with phones, sign and publish 1.5.0, and obtain school administrator authorization for deployment.
