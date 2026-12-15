# Test report

Evidence labels: **[auto]** automated/simulated clients, **[emulator]** Android virtual device, **[1-phone]** one physical phone, **[N-phone]** several physical phones, **[owner]** owner-supplied, **[agent]** checked by the agent on this laptop.

## NetVoice 1.5.0 client, independent verification and developer checks (ENC-03 … ENC-17; 2026-12-15 to 2026-12-16)

Status per task: `ENCRYPTION_TRACKER.md`. Two sources are kept apart. **Independent** results come from the verification session (Conversation 2). It tested committed snapshots in its own worktrees with its own development CA and its own protocol-2 client (`verification/lib/nv2client.py`), and its record is `verification/README.md`, committed as `45eaa45`. **Developer** results come from the implementation session; they are not counted as verification.

### Independent results (Conversation 2) [auto]

| Commit | Check | Result |
|---|---|---|
| `02352b9` | 31 server security tests (`verification/security/server_security.py`; ports chosen by the OS on 127.0.0.1) | **29 PASS, 0 FAIL, 2 OBSERVATION**, the same in 3 consecutive runs |
| `80343ef` | The same 31 tests | 29 PASS, 0 FAIL, 2 OBSERVATION |
| `80343ef` | Server, release tools, Android JVM + debug build + lint | 140 OK; 44 OK; **132/132**, BUILD SUCCESSFUL, lint 0 errors / 40 warnings |
| `5eb3b00` | Android JVM + debug build | 128/128 (defect V-01 of `02352b9`/`1afe03f` resolved) |
| `bc166df` | Android JVM + lint; withdrawn-key build checks | 132/132, lint 0 errors. A list with a comment and a duplicate compiled one key; a listed CA compiled its hash; an uppercase value stopped the build |
| `bc166df` | Capture scenario retest (V-03) | Both `--ca` positions pass with real tshark (all frames delivered, 0 non-6000/6001 packets, 0 plaintext markers). The busy-port refusal passes. Partial-file deletion failed in 7 of 10 runs (V-03a) → fixed in `d221b45`, retest pending |

Observations, both documented limitations rather than defects:

- **S-UDP-10, endpoint race.** A copied fresh REGISTER that arrives first moves the voice endpoint for up to 5 s. Confidentiality and integrity hold. The owner decided to correct it (2026-12-16): challenge-response endpoint validation in `0f9df04`, independent retest pending.
- **S-SES-01, no user authentication.** Anyone can use any free name.

**Packet captures** (Npcap loopback, capture filter `tcp port 6000 or udp port 6001`, display filter `tcp.port == 6000 or udp.port == 6001`, tshark 4.6.8; the same 5-user scenario for 1.4.0 at `478c0c1` and 1.5.0 at `02352b9`):

| Measure | 1.4.0 | 1.5.0 |
|---|---|---|
| Readable control message types | 15 | 0 |
| Usernames found in the bytes | 279 | 0 |
| Session / UDP tokens readable | 5 / 5 | 0 / 0 |
| Voice datagrams carrying the 440 Hz tone | 400 of 400 | 0 of 400 |
| TCP connections that start with a TLS handshake | 0 | 5 of 5 (TLS 1.3, TLS_AES_256_GCM_SHA384) |
| Total bytes for the scenario | 322 351 | 343 713 (+6.6 %) |

A third capture was key-logged (two TLS 1.3 clients and one TLS 1.2 client). It shows what the ciphertext is, because unreadable bytes alone prove nothing:

- With the TLS secrets, tshark decrypts the `welcome` messages that carry the voice keys.
- With those keys, 50/50 uplink and 50/50 downlink frames decrypt to exactly the tone that was sent.
- With the wrong key, or with one ciphertext bit flipped, 0 of 50 decrypt.

The captures, key logs and raw logs are kept out of Git; their SHA-256 values are in `verification/results/wireshark/SHA256SUMS`.

### Independent results (Conversation 2), `b2719d7` [emulator] and [auto]

Full record: `verification/README.md` §6–§9. Emulator results use the `bc166df` debug build on emulator-5590 (Android 17 / API 37) with the verifier's disposable test CA and a loopback server. They are not physical results.

| Area | Result |
|---|---|
| Server identity and compatibility [emulator] | Expired, not yet valid, wrong IP, no EKU, other CA, withdrawn key (two certificates) and withdrawn CA: one attempt each, the specific message, nothing sent after the handshake, service stopped. Server 1.3.0: "Incompatible server version", no retry. Published 1.4.0 app against server 1.5.0: version message, no retry. A clientAuth-only certificate got the generic message (V-04, fixed in `e4f5bef`) |
| Communication [emulator] | TLS 1.3; group voice 150/150; phone push-to-talk 197/197 while a second request got `talk_denied busy`; invitation, accept, private call 150/150; session isolation; reconnection after a 15 s server outage; Wi-Fi off 14 s and back |
| Background Listening [emulator] | Home, recent-app dismissal, forced-Doze screen-off, 10 min 40 s screen-off (4 × 150/150), background invitation; one TLS connection throughout; wake lock released on Disconnect, on switching off and after identity failures; locked-screen capture encrypted only; no background microphone; CPU about 0.3 % of one core. Battery not measurable |
| Performance [auto] | 1.4.0 against 1.5.0 on loopback, server code identical to `3a9d863`, before the S-UDP-10 correction: 0 loss in every phase; one-way voice latency unchanged within 0.1 ms (1→1), +0.3–0.5 ms median at fan-out 40; TLS handshake 2.4 ms median, 3.3–3.8 ms p95; push-to-talk grant about +0.6 ms; server CPU per forwarded datagram about +15–25 %; memory about +7–8 MB; voice overhead +3.9 %. Thresholds: `ENCRYPTION_TRACKER.md` |
| Suites at `3a9d863` [auto] | Server 140 OK, release tools 44 OK, 31 server security tests 29 PASS / 0 FAIL / 2 observations |
| V-03a retest at `d221b45` [auto] | 10/10 failure-path runs pass; T1, T2, T4 pass |
| Physical | **Deferred by the owner (2026-12-16); not run and not passed** (`verification/PHYSICAL_TEST_CHECKLIST.md`) |

### Developer checks (Conversation 1)

| Check | Command or method | Result |
|---|---|---|
| Server suite | `.venv\Scripts\python -m unittest discover -s server/tests` at `80343ef` | **140 OK** |
| Android JVM, debug build, lint | `gradlew.bat --no-daemon :app:testDebugUnitTest :app:assembleDebug :app:lintDebug` at `2af0033` | **132/132**, BUILD SUCCESSFUL, lint 0 errors, 42 warnings |
| Release tools, QR and website | `.venv\Scripts\python -m unittest discover -s release/tools/tests` at `3efde22` | **44 OK** |
| Disposable-key signing self-test | `prepare_release.py check --plan release/plans/1.4.0.json --skip-keystores --signing-selftest` at `91b22ef` | CHECK PASSED (v2+v3, withdrawn keys: none) |
| 1.5.0 release plan | `prepare_release.py check --plan release/plans/1.5.0.json --skip-keystores` at `3efde22` | CHECK PASSED. A release build is refused while `release/trust/netvoice-comm-ca.pem` is missing |
| Dependency vulnerabilities | OSV.dev batch query for the 3 pinned server packages (cryptography 51.0.1, cffi 2.1.1, pycparser 3.12) and the 38 Maven libraries resolved into the APK (including WorkManager 2.12.0, kotlin-stdlib 2.2.10, coroutines 1.9.0) | **0 advisories** for 41 package versions |
| Secret scan | Tracked files searched for private-key markers, keystore and key-file extensions and password assignments | No private key, keystore or password tracked. The two tracked PEM files are public certificates. Private-key marker strings appear only in scanner code and fake test fixtures. `.netvoice-dev/` (development CA) is ignored |
| Server suite, S-UDP-10 correction | `.venv\Scripts\python -B -m unittest discover -s server/tests` on the `0f9df04` content | **146 OK** (6 new hub tests and 1 attack test for the challenge). Intermittent I-04: one session-isolation test missed 1 of 10 frames in 2 of about 8 full runs while other loopback servers were busy |
| Android JVM, debug build, lint, V-04 | `gradlew.bat --no-daemon :app:testDebugUnitTest :app:assembleDebug :app:lintDebug` at `e4f5bef` | **134/134**, BUILD SUCCESSFUL, lint 0 errors, 42 warnings |
| Shared test vectors | `protocol/make_test_vectors.py` run twice | Byte-identical; 6 valid, 6 unauthentic, 9 invalid datagrams |
| Capture scenario failure path (V-03, V-03a) | Stand-in for tshark, with a child process holding the file as dumpcap does; nothing captured, ports 6000/6001 not used | Both `--ca` positions parse. File held 3 s: deleted after retries. Held 15 s: plain message, original error kept, no traceback |
| I-04 investigation | The session-isolation test alone, 30 runs per tree, without other load | `0f9df04` content: **5/30** failures; `3a9d863` worktree: **2/30** (pre-existing). Every failure: 29 frames accepted, 1 `audio_drop_not_speaker`: the TCP release was handled before the last UDP frame. After the 0.1 s settle (`10eee2a`): **0/60**; full server suite **146 OK** three times |
| Server suite with the deployment tool | `.venv\Scripts\python -B -m unittest discover -s server/tests` at the deployment-tool commit | **167 OK** (21 new in `test_deploy.py`: OpenSSL policy, certificate checks, container recognition including Compose and Swarm refusal, Docker command allow-list, readiness, container plan) |
| Release tools, QR and website | `.venv\Scripts\python -B -m unittest discover -s release/tools/tests` at the deployment-tool commit | **44 OK** |
| Runtime check on the development laptop | `python -m netvoice.deploycheck --runtime-only` (from `server/`) | **NOT READY**, as intended: OpenSSL 3.0.16 is past end of life (D-ENC-11). Python 3.13.7, `cryptography` 51.0.1 and AES-256-GCM: OK |

**Developer emulator smoke test** [emulator, developer]. Setup: emulator-5590, Android 17 / API 37 image; 1.5.0 debug build with a disposable development CA; server bound to 127.0.0.1 and reached from the emulator as 10.0.2.2; a TLS simulated client as the second user. Results:

- **Secure connection and voice:** TLS 1.3, "● Secure connection established", "Encrypted voice link ready". Group downlink 150/150 frames, with 0 authentication failures and 0 replays. Every captured uplink frame was forwarded.
- **Private call:** invitation → accept → private call (150/150) → return to General.
- **Background Listening:** with the switch ON, the wake lock was acquired. Home and a forced-Doze screen-off kept the user online and the lock held, and 150/150 frames arrived with the screen off. Disconnect released the lock and stopped the service. One TLS connection throughout.
- **Untrusted server:** "Server identity verification failed …", with no retry.
- **S-UDP-10 correction** (`0f9df04` content): the voice endpoint was validated 136 ms after connecting, with one challenge per connection and none for keepalives; 150/150 frames; Background Listening ON through Home and a forced-Doze screen-off on one connection; Disconnect released the wake lock.
- **Version mismatches:** the 1.5.0 app against server 1.3.0 showed "Incompatible server version …", with no retry, after fixing I-03 (`2af0033`). The published 1.4.0 APK against server 1.5.0 showed "This app version does not match the server version.", with no retry.

These are emulator results from the implementation session. They are not independent verification and not physical evidence. The emulator does not suspend its CPU, so the screen-off wake-lock hypothesis still needs a physical phone.

**Deployment tool rehearsal** [local Docker, developer]. WSL2 Ubuntu 26.04 on this laptop, Docker 29.6.1, Python 3.14 on the host. Old server: an image of 1.3.0 (`dc4ddc5`) running as `nvrehearsal-netvoice` with restart `unless-stopped`, published on 127.0.0.1:26000/tcp and 26001/udp (loopback only; the school server and ports 6000/6001 were not used). Disposable development certificates for 127.0.0.1, with `--allow-test-ca`. A decoy container `nvrehearsal-unrelated` ran beside it. Image built from `python:3.13-slim-trixie`: Python 3.13.18, OpenSSL 3.5.9, `cryptography` 51.0.1.

| Step | Result |
|---|---|
| Refusals before any change | Refused, each with no container, image or file changed: the decoy and one of the owner's own WSL containers (not NetVoice; inspected only); remapped host ports without `--allow-port-remap`; production mode without `release/trust/netvoice-comm-ca.pem`; a key with mode 644; a missing `--confirm`; a certificate that does not name the requested `--public-ip` (checked inside the built image) |
| Upgrade 1.3.0 → 1.5.0 | Passed. Interruption **13 s** (old container stopped → new one ready). Readiness from inside the new container: TLSv1.3, server identity verified, `netvoice-server/1.5.0`, UDP voice endpoint registered. `record.json` named the old version 1.3.0 |
| First run, before two fixes | Interruption was 23 s: the 1.3.0 server runs as PID 1 and ignores SIGTERM, so Docker waited 20 s. New containers now run with `--init`, and the stop timeout defaults to 10 s. A failing upgrade also waited the full 30 s readiness timeout while Docker restarted the crashing server; readiness now fails at once on a restarting container |
| Rollback to 1.3.0 | Without `--before-publication`: refused. With it: 1.3.0 restored under its name, running, restart policy `unless-stopped` |
| Deliberately failing upgrade (`--server-arg=--max-clients=0`) | Rolled back automatically after **7 s**; the same old container ID running again; the failed container kept as `…-failed-<time>` for diagnosis |
| Offline build | `pip download` of the wheels (two `--platform` tags; the documented single-tag command failed for `cffi` and was corrected in `DEPLOYMENT.md` §2), then `build --wheels` with `--network none`: passed |
| 1.5.0 → 1.5.0 and rollback | Interruption about **3 s**; rollback between 1.5.0 containers needs no flag |
| Readiness through the published ports | In the runs above the check address 127.0.0.1 is the container's own loopback. A second rehearsal published the 1.3.0 container on the Docker bridge gateway with the real ports (`172.17.0.1:6000/tcp`, `172.17.0.1:6001/udp`, inside the WSL VM only) and used a certificate for 172.17.0.1, so the check crossed the host's published ports as it will through 192.168.3.32. Upgrade passed in **12 s** of interruption; a separate client container then connected through the same ports: TLSv1.3, identity verified for 172.17.0.1, `netvoice-server/1.5.0`, UDP voice endpoint registered. Rollback before publication restored 1.3.0. No `--allow-port-remap` |
| Unrelated containers | Configuration of the decoy and the owner's WSL containers identical before and after; `deploy.log` names no other container. Docker commands used: build, commit, create, exec, inspect, logs, rename, run (throwaway checks), start, stop, update |
| `request` (key and CSR on the host) | Key mode 600, folder 700; CSR signature valid with IP 192.168.3.32 and the key's public key; a second request into the same folder refused |

Cleanup: every rehearsal container, image and folder was removed; the image list matched the baseline. Starting WSL also started the owner's unrelated WSL containers through their own restart policies; the tool did not act on them.

**Not yet performed:**

- independent retest of `0f9df04` (S-UDP-10), `e4f5bef` (V-04), `10eee2a` (I-04) and the deployment tool, and performance measured again on them;
- any physical-phone test of 1.5.0, including battery measurement: deferred by the owner, not passed;
- deployment with the production CA and a server certificate issued by it (the CA does not exist yet), and any run on the school server (needs authorization).

## NetVoice 1.5.0 server-side encryption tests (ENC-03, 04, 06–09, 15; 2026-12-15)

**[auto]** Windows 11, Python 3.13.7 (OpenSSL 3.0.16) in the repository's `.venv` with `server/requirements.txt` installed by `python -m pip install --require-hashes -r server/requirements.txt` (cryptography 51.0.1, cffi 2.1.1, pycparser 3.12). Every certificate and key is disposable and generated at test time (`server/tests/support.py`). The server runs on 127.0.0.1 with ephemeral ports; the clients are simulated, not phones. These results cover the server and the simulator only: the Android app does not yet speak protocol 2.

| Suite | Command (repository root) | Result |
|---|---|---|
| Whole server suite | `.venv\Scripts\python -m unittest discover -s server/tests` | **138 tests OK** (17.7 s): hub 57, protocol and voice crypto 22, integration over TLS 16, startup 13, security 22, certificate tooling 8 |
| Security suite | `… -p test_security.py` (three consecutive runs) | **22 OK** each time |
| Release tooling, QR and website | `.venv\Scripts\python -m unittest discover -s release/tools/tests` | **40 OK** (unchanged by this work) |

What the security suite demonstrates (each a specific attack rejected, not proof that the system is secure):
- **TLS:** TLS 1.3 by default; TLS 1.2 only with ECDHE-ECDSA AEAD suites; no compression and no TLS 1.3 tickets. TLS 1.0–1.1 and CBC-only TLS 1.2 clients are refused.
- **Server identity:** clients reject a server whose certificate comes from another CA, names another IP address, has expired, is not yet valid, or lacks serverAuth. Each rejection happens before any message is sent. A client trusting another CA, or the operating-system store, rejects the real server.
- **Plaintext:** a protocol-1 hello receives only the plaintext `unsupported_protocol` notice. HTTP and other non-TLS input is closed. Protocol 1 and 3 inside TLS are refused.
- **TLS records:** a modified, replayed or cross-connection record ends the connection.
- **UDP forgeries:** modified ciphertext, tag, packet number or key id, and the wrong key, all fail authentication without consuming the genuine packet number. Unknown key ids and bad version, magic, type or length are dropped. Replays, duplicates and packets older than the 128-packet window are dropped, while reordering is accepted.
- **Endpoint ownership and sessions:** an observed REGISTER cannot move an endpoint, and a forged one is rejected. Cross-session, wrong-sender and non-speaker audio is dropped.
- **Keys across connections:** keys are unique per connection. Reconnection replaces keys, invalidates the old ones and requires a new registration. A closed session's keys are rejected.
- **Rekeying:** 50 frames cross several key epochs without loss. Retired keys expire after the grace period. A peer that never rekeys is disconnected (downlink) or cut off (uplink) at the key limit.
- **Robustness:** 1,500 malformed datagrams leave the server working with no error logged. Unfinished handshakes are bounded and expire. 32 concurrent TLS clients all connect. Three simultaneous sessions stay isolated.
- **Secrets:** no session token, voice key or IV appears in DEBUG logs.

TLS 1.2 session resumption: Python's `ssl` server keeps OpenSSL's in-memory session-ID cache (it cannot be disabled), so a TLS 1.2 client may resume within the cache lifetime; TLS 1.3 never resumes because no tickets are issued. Resumed connections still receive fresh voice keys and session tokens (tested).

Background Listening regression (required Task 2 gate BLR): investigation and evidence by the parallel session in `BACKGROUND_LISTENING_INVESTIGATION.md` (added by that session); status in `ENCRYPTION_TRACKER.md`.

## NetVoice 1.5.0 Task 2 baseline (ENC-01, 2026-12-15)

Repository `C:/Users/ronal/Documents/NetVoice`, branch `main` at `478c0c1`, clean working tree, identical to `origin/main` and to the published tag `v1.4.0` (`git ls-remote origin`). Windows 11, Python 3.13.7 (`ssl`: OpenSSL 3.0.16, TLS 1.3 available, no keying-material exporter), pyca/cryptography not installed, TShark/dumpcap with the Npcap loopback adapter. Task status: `ENCRYPTION_TRACKER.md`.

| Check | Command (repository root) | Observed result |
|---|---|---|
| Python server | `python -m unittest discover -s server/tests` | **91 tests OK** (6.4 s). A first attempt from inside `server\` failed to import `test_main` (85 tests, 1 error); the documented command runs from the root |
| Release tooling, QR and website | `python -m unittest discover -s release/tools/tests` | **40 tests OK** |
| Android JVM | `gradlew.bat --no-daemon -q testDebugUnitTest` (from `android\`) | **101 tests, 0 failures, 0 errors, 0 skipped** (20 result files) |
| Baseline total | — | **232 tests passed**, matching the reported 91 + 101 + 40 |
| Committed 1.4.0 artifacts | `python release/tools/prepare_release.py verify release --channel stable --tag v1.4.0` | **VERIFIED**: checksums, metadata signature (key `d1e4547f…8b0c`), size and SHA-256, v2+v3 with single signer `c7f55711…903c`, `com.netvoice.app` 1.4.0 (11), no key material |
| Protocol-1 packet capture **[auto]** | `python protocol/capture/capture_scenario.py <repo> documentation/evidence/ENC-13/baseline-protocol1-loopback.pcapng <log>` then `python protocol/capture/analyze_capture.py …` | Server 1.3.0 bound to 127.0.0.1; capture filter `tcp port 6000 or udp port 6001` on the loopback adapter only. Two group listeners each received 100/100 frames of a 2 s tone; the private call delivered 50/50. Capture SHA-256 `ba108b85…97b1` (347,280 bytes, kept out of Git). **127/127** control messages readable, including 5 usernames, 5 `session_token` and 5 `udp_token` values; **5/5** REGISTER datagrams carry the matching `udp_token`; **400/400** audio datagrams carry the 440 Hz tone as playable PCM (tone-power ratio 1.0000; random bytes score about 0.004). Full output: `documentation/evidence/ENC-13/baseline-protocol1-analysis.txt` |

The simulated clients implement the same protocol 1 as the 1.4.0 app; this is not a capture of a phone. The first capture attempt showed a pre-existing simulator defect: printing a private-call name containing "↔" to a non-UTF-8 pipe raises `UnicodeEncodeError` on Windows. The scenario now runs the simulator with UTF-8 output. The defect does not affect the protocol, the server or the app.

## NetVoice 1.4.0 closure (Task 1, accepted 2026-12-15)

The owner accepted Task 1 under the revised acceptance criteria. Items marked **[owner]** were reported by the owner and not independently observed by the agent; **[agent]** items were rechecked read-only on 2026-12-15.

| Item | Evidence | Result |
|---|---|---|
| Publication | **[agent]** `gh release list` / `gh release view v1.4.0 -R boyax18/NetVoice` | "NetVoice 1.4.0", tag `v1.4.0`, **Latest**, not draft or prerelease, published 2026-12-15T09:52:14Z. Asset digests equal the committed `release/SHA256SUMS.txt` (APK `8547943a…e123`, 2,281,866 bytes) |
| Production APK v2+v3 and signed metadata | **[agent]** `prepare_release.py verify` (above) | Verified |
| Local regression | **[agent]** baseline above | 232 passed (91 + 101 + 40) |
| Mandatory CI on the publication commit | **[agent]** `gh run view 49500426547` | Both jobs **success** on `478c0c1` |
| GitHub Pages | **[agent]** `gh run list` (Deploy download website `49510632553` success); HTTPS GET `https://boyax18.github.io/NetVoice/` | **200** |
| Public release validation | **[agent]** `gh run view 49513704908` ("Verify published artifacts") | **success** |
| Permanent update path | **[agent]** HTTPS HEAD `…/releases/latest/download/version.json` | 302 to `…/releases/download/v1.4.0/version.json` |
| Public download and installation on a physical phone | **[owner]** | Succeeded on a classmate's Android phone (device model and Android version not recorded) |
| Automatic update installation | **[emulator]** native Windows AOSP Android 17 with the isolated signed HTTPS fixture (recorded below) | Passed: 9 → 10 with confirmation, settings kept |
| Hosted emulator diagnostic | **[agent]** `gh run view 49500426644 --log-failed` | **Failed**: `INSTRUMENTATION_ABORTED: System has crashed` before installer confirmation. Diagnostic only, not a release gate |
| Physical automatic update | — | **Not performed** (deferred by the owner) |
| Automatic update delivered by the live GitHub release to a physical phone | — | **Not demonstrated**: needs a newer published version and a phone running 1.4.0 |

## NetVoice 1.4.0 application updates and distribution (2026-12-15)

This baseline predates production signing and the first hosted CI run. It records automated checks on Windows 11, Python 3.13.7, Android Studio JBR 25.0.4.1, Gradle 9.3.1, AGP 9.1.1 and Build Tools 36.0.0. `adb devices -l` listed no devices. Later subsections record production signing and release verification. Task status is in `UPDATER_TRACKER.md`.

| Check | Command (from the repository root unless noted) | Observed result |
|---|---|---|
| Repository and remote state (read-only) | `git rev-parse --show-toplevel`; `git status`; `gh auth status`; `gh repo view boyax18/NetVoice --json visibility,viewerPermission,latestRelease`; `gh api repos/boyax18/NetVoice/pages` | Root `C:/Users/ronal/Documents/NetVoice`, branch `main` at `2b09082`, 4 commits ahead of `origin/main` before this work. gh 2.106.1, account boyax18 (keyring), scopes include `repo` and `workflow`. Repository public, permission ADMIN, no releases, Pages not enabled (404). Nothing was pushed or published |
| Baseline at `2b09082` | `python -m unittest discover -s server\tests`; Android JVM tests on a clean export of HEAD | 91 Python tests OK; 32 Android JVM tests, 0 failures |
| Communication server regression | `python -m unittest discover -s server\tests` | **91 tests OK** (server unchanged) |
| Android JVM tests | `android\gradlew.bat --console=plain :app:testDebugUnitTest :app:assembleDebug` (from `android\`) | **101 tests, 0 failures, 0 errors** (32 existing + 69 updater tests), final run 2026-12-15 06:05 UTC after the last code change; debug APK built |
| Android lint | `.\gradlew.bat --console=plain :app:lintDebug` | First run: 3 errors (2 × `NewApi`: WorkManager's network read on API 26–27; 1 × `GestureBackNavigation` on the pre-existing API < 33 back handler). After the fix and a documented suppression: **0 errors**, 41 warnings (mostly hard-coded UI strings, an existing app-wide pattern) |
| Release build guard | `.\gradlew.bat --console=plain :app:assembleRelease` without the release tool | **Refused** at `verifyReleaseConfiguration`: keystore password not set, metadata public keys missing. `:app:compileReleaseKotlin` alone succeeds |
| Release tooling, QR and website | `python -m unittest discover -s release\tools\tests -v` | **33 tests OK**. Throwaway keytool keys (EC P-256 PKCS12, RSA JKS) are used for signing, verification, untrusted-key, P-384, wrong-password, tamper and trust-export tests. ISO/IEC 18004 reference values cover Reed–Solomon (HELLO WORLD 1-M), format and version bits. Also covered: committed QR files against the generator, website content and Content Security Policy, and secret scanning. The real `release/trust/` was unchanged afterwards |
| Cross-language signature fixture | `ReleaseToolFixtureTest` (Android) and `GoldenFixtureTest` (Python) | `version.json`/`.sig` produced by the release tool with a throwaway key (deleted afterwards) verify in the app's own `UpdateChecker`; changing one byte gives `BAD_SIGNATURE` |
| Release plan pre-flight | `python release\tools\prepare_release.py check --plan release\plans\1.4.0.json` (also `--skip-keystores`) | **CHECK PASSED**, no passwords requested; both keystores present (not opened); trusted APK certificate `c7f55711…903c`; metadata key "none yet" |
| Password input safety | `prepare_release.py build … < NUL` and `keys < NUL` | Initially `build` waited for console input (Windows `NUL` claims to be a terminal); fixed. Both now **refuse** with exit 1 and never open a keystore. A hidden real console is recognised as interactive (`True`). Passwords are accepted only from the hidden prompt |
| QR decode | zxing-cpp 3.2.2 in an isolated scratch virtual environment (not a project dependency) | PNG, website PNG and rasterized SVG decode to exactly `https://boyax18.github.io/NetVoice/`, EC level H, version 5. 45/45 variants decode across masks, levels and versions 3–10 |
| Website rendering | Headless Microsoft Edge screenshots of `website/index.html` and `print.html` (360, 412, 1280 px; A4 width) | Renders correctly. The live GitHub API returned 404, so the page showed the no-release state with the download disabled. The printable sheet's address overflowed its box at A4 width and was fixed |
| Workflows | Parsed with PyYAML; action tags resolved with `gh api repos/<action>/git/ref/tags/<tag>` | 3 workflows parse; every action pinned to a full commit SHA matching its release tag; `contents: read` default; `pages`/`id-token: write` only in the manual Pages deploy job. **Not executed** (nothing pushed) |
| Secret scan | `releaselib.scan_for_secrets` over every file Git would commit (114 at the final scan) plus the debug APK, and a pattern scan for password assignments and tokens | No private key, keystore, password value or token. Hits are only the scanner's own marker strings, a dummy test PEM and Gradle reading variable names. No keystore-like entries in the APK |
| 1.3.0 archive | `Get-FileHash release\archive\1.3.0\NetVoice-1.3.0.apk` | `ba72a1cd…9cff`, unchanged after the move |

Not yet performed: production signing and artifact generation (owner passwords), GitHub Actions runs, website and release publication, and every physical check in `UPDATER_TRACKER.md` (UPD-13).

### Release-signing correction: APK Signature Scheme v3 (2026-12-15)

**[owner]** The owner's first `prepare_release.py build` passed the preceding regression tests and built 1.4.0-test.1 with the production key. The release tool then refused the APK. `apksigner verify` reported Verifies, v2 true, **v3 false**, signer `c7f55711…903c`, RSA 3072. **[agent]** The leftover `app-release.apk` (versionCode 9) gave the same result: v1, v3, v3.1 and v4 false. The archived 1.3.0 APK verifies with v2 and v3. No release artifact was kept, and the exported metadata public key (`d1e4547f…8b0c`) is a valid P-256 SubjectPublicKeyInfo whose SHA-256 matches its key id.

**Root cause.** The release signing configuration left `enableV3Signing` unset. In AGP 9.1.1, unset means off (`SigningConfigImpl`: v3 is the DSL value, default false; v2 defaults to on when minSdk < 28). 1.3.0 carried v3 only because it was re-signed by hand with `apksigner`, whose defaults include v3. No earlier automated test ran a Gradle release build with a key.

**Correction.** Explicit `enableV2Signing = true` and `enableV3Signing = true` (v1 and v4 off), plus two guards:
- `verifyReleaseConfiguration` refuses a configuration without v2 and v3.
- `verifyReleaseApkSignatures` checks the packaged APK with apksig.

`prepare_release.py` gained a disposable-key self-test, which `build` runs before requesting any password and CI runs too. The shared release-tool check (`require_signature_schemes`) and its v2+v3 requirement are unchanged in strictness. The production keys and trust files were not opened or changed.

| Check | Command | Observed result |
|---|---|---|
| Disposable-key release build (corrected configuration) | `python release\tools\prepare_release.py check --plan release\plans\1.4.0.json --signing-selftest` | **CHECK PASSED**: "disposable-key build verified with APK Signature Scheme v2 and v3"; the disposable APK and keystore were deleted afterwards |
| Same, with `apksigner` output (scratch copy of `android/`, disposable RSA 3072 key) | `gradlew.bat --no-daemon :app:assembleRelease`, then `apksigner verify --verbose --print-certs` | BUILD SUCCESSFUL; Gradle logged "app-release.apk: APK Signature Scheme v2 and v3 verified"; apksigner: Verifies, v1 false, **v2 true, v3 true**, v4 false, signer = the disposable certificate, RSA 3072; package `com.netvoice.app` 1.4.0 (11) |
| Negative: v3 disabled (scratch copy) | `enableV3Signing = false`, then `:app:assembleRelease` | **Refused** before packaging: "release signing must enable APK Signature Scheme v3" |
| Negative: v3 disabled and configuration guard removed (scratch copy) | as above, guard condition replaced by `false` | **Failed** at `verifyReleaseApkSignatures`: "app-release.apk failed APK signature checks: v3" |
| Scheme regression tests | `python -m unittest release/tools/tests/test_release_tools.py -k SignatureScheme -k ApkSignatureScheme -v` | **5 tests OK**: the recorded v2-only production output is rejected; v2 and v3 are each required. Real aapt2-built APKs signed with throwaway keys: v2+v3 passes, v2-only and v3-only are rejected, and full `verify_release_dir` accepts v2+v3 and rejects v2-only |
| Release-tool suite | `python -m unittest discover -s release\tools\tests` | **38 tests OK** (33 before) |
| Communication server regression | `python -m unittest discover -s server\tests` | **91 tests OK** |
| Android regression after the change | `.\gradlew.bat --console=plain :app:testDebugUnitTest :app:assembleDebug :app:lintDebug` (from `android\`) | **101 tests, 0 failures, 0 errors**; debug APK built; lint **0 errors**, 43 warnings. The 2 new warnings are online "newer version available" notices (Gradle 9.9.4, `org.json` 20261213), not caused by this change; no upgrade was made |
| Unsigned release build | `.\gradlew.bat --console=plain :app:assembleRelease` with no `NETVOICE_*` variables | Still **refused** at `verifyReleaseConfiguration` ("NETVOICE_KEYSTORE_PASSWORD is not set") |
| Keys and trust files | `sha256sum release\trust\*`; keystore timestamps | Metadata public key files unchanged since the owner's run (`42a7d8a1…`, `1428ccd8…`); committed trust files unchanged; both production keystores not modified (last written 11:24 and 11:31 local, at creation). The production keys were not opened by any of these checks |

The corrected production build was then run by the owner (next subsection). The physical-device and CI results are still pending; the workflows run only after the owner pushes.

### Production release artifacts: independent re-verification (2026-12-15)

**[owner]** The owner's second `prepare_release.py build --plan release\plans\1.4.0.json` completed: the self-test, then the regression tests, then all three targets. It reported v2+v3, production certificate, metadata signature, SHA-256 and secret-scan checks passing for each. **[agent]** The agent re-checked every artifact afterwards with public material only; no production key or password was used.

| Build | Location | versionCode | APK bytes | APK SHA-256 | Metadata URL |
|---|---|---|---|---|---|
| 1.4.0-test.1 | `release\update-test\1.4.0-test.1\` (ignored by Git) | 9 | 2,281,946 | `7d1263900ace46bdbb520102ac22a06c9c3c01cf7d3b343d7a143d584bcce15d` | `…/releases/download/update-test/netvoice.apk` |
| 1.4.0-test.2 | `release\update-test\1.4.0-test.2\` (ignored by Git) | 10 | 2,281,950 | `fede50445b07de9b02270848bd1e214391cddb752a6f270ce90bb332b0f0279f` | `…/releases/download/update-test/netvoice.apk` |
| 1.4.0 (stable) | `release\` (committed) | 11 | 2,281,866 | `8547943a080b52c77b51edfb3ecd350517bd597266ac4d0d84fdf583e461e123` | `…/releases/download/v1.4.0/netvoice.apk` |

| Check (each build) | Tool | Result |
|---|---|---|
| Checksums | `sha256sum -c SHA256SUMS.txt` | netvoice.apk, version.json, version.json.sig, RELEASE_NOTES.md: **OK** (all three) |
| Metadata signature, independent implementation | `openssl dgst -sha256 -verify release\trust\netvoice-metadata-public-key.pem` over the raw `version.json` bytes | **Verified OK** (all three); the PEM's DER SHA-256 equals key id `d1e4547f…8b0c` named in every `.sig` |
| Metadata fields | Python | channel, version name/code, minSdk 26, package `com.netvoice.app`, version-specific URL, size and SHA-256 match the APK, certificate `c7f55711…903c` |
| APK signing | `apksigner verify --verbose --print-certs` (build-tools 36.0.0) | Verifies; v1 false, **v2 true, v3 true**, v4 false; 1 signer `c7f55711…903c`, RSA 3072 (all three) |
| APK contents | `aapt2 dump badging`; `unzip -l` | Expected package/version; minSdk 26, targetSdk 37; INTERNET, REQUEST_INSTALL_PACKAGES, POST_NOTIFICATIONS; no keystore or key files inside |
| Trust anchors compiled into the app | search of `classes*.dex` | Metadata key id and APK certificate present once in each APK; no self-test material (the only "disposable" strings are `kotlinx.coroutines` class names) |
| Release tool, public trust only | `prepare_release.py verify release --channel stable --tag v1.4.0`; same for both test folders with `--channel test --tag update-test` | **VERIFIED** (all three); the stable folder checked as `test` channel is refused |
| App's own verifier | scratch-only JVM test (not committed) calling `UpdateChecker.verify` with `release/trust/metadata-public-keys.txt` | **4 tests OK**: all three accepted with the expected version, URL, size, SHA-256 and certificate; stable metadata refused on the test channel |
| Tamper rejection | copies in a scratch folder | `version_code` changed in `version.json`: OpenSSL "Verification failure", release tool "checksum mismatch for version.json"; one APK bit flipped: "checksum mismatch for netvoice.apk" |
| Secret scan | `releaselib.scan_for_secrets` over 134 files (all tracked, the 6 new stable files, both test folders); token and password-assignment patterns | No key, keystore, password or token. Only the two known hits (the scanner's marker constant and a dummy test string) |

**Report note.** The committed `release\release-report.txt` says "working tree had uncommitted changes". The only changes were the stable files the run had just written into `release\`, which Git tracks. The test reports, written to the ignored `update-test` folder one and two minutes earlier, record a clean tree at the same commit `6fbcba3`. The generated report is kept unedited. `git_state` now ignores a run's own output files, covered by a new test (39 release-tool tests OK).

### Hosted CI failure and release preparation recheck (2026-12-15)

**[owner]** Reported 231 automated tests passing and pushed the existing commits. **[agent]** Confirmed that `main` on GitHub was `2a95215` and read [CI run 49484049937](https://github.com/boyax18/NetVoice/actions/runs/49484049937). Its server tests, Android JVM/debug build and unsigned release guard passed. Two release-tool cases and the disposable signing self-test failed after APK verification. Build Tools 37.0.0 reported `V3.0 Signer:` and the old parser expected `Signer #1`. The old parser reproduced the failure against the original stable APK. The new parser hashes the certificate emitted by `--print-certs-pem` and checks the reported signer count. Verification still requires one trusted signer and APK Signature Scheme v2 and v3.

| Check | Command or fixture | Observed result |
|---|---|---|
| Hosted CI logs | `gh run view 49484049937 --repo boyax18/NetVoice --log-failed` | Both jobs failed in the Python signer check. The hosted run predates these corrections |
| Communication server | `python -m unittest discover -s server/tests -q` | **91 passed** |
| Release tools, QR and website | `python -m unittest discover -s release/tools/tests -v` with `NETVOICE_BUILD_TOOLS_VERSION=37.0.0`; repeated with local Build Tools 36.0.0 | **40 passed** on each version, including real v2+v3 APKs and rejection of v2-only and v3-only APKs |
| Android JVM / debug / lint | `gradlew.bat --no-daemon --console=plain :app:testDebugUnitTest :app:assembleDebug :app:lintDebug` in an isolated copy | **101 passed**, 0 failed or skipped. Debug APK built. Lint reported 0 errors and 42 warnings |
| Disposable Gradle release signing | `python release/tools/prepare_release.py check --plan release/plans/1.4.0.json --skip-keystores --signing-selftest` with Build Tools 37.0.0 | **Passed** with v2 and v3 and one disposable signer. No production passwords requested |
| Unsigned release guard | `gradlew.bat --no-daemon --console=plain :app:assembleRelease` outside the release tool | Correctly refused the build because the signing password was unavailable |
| Production artifacts | `python release/tools/prepare_release.py verify release --channel stable --tag v1.4.0` and `verify` on each test folder with `--channel test --tag update-test` with Build Tools 37.0.0. Separately `openssl dgst -sha256 -verify release/trust/netvoice-metadata-public-key.pem -signature <decoded signature> <version.json>` | **3/3 passed.** Checksums, ECDSA metadata, APK SHA-256, v2 and v3, trusted signer, package, version and compiled public anchors matched. Stable SHA-256 `8547943a080b52c77b51edfb3ecd350517bd597266ac4d0d84fdf583e461e123`. All five stable asset files remain byte-identical to `2a95215` |
| Workflow syntax | `actionlint -no-color` (1.7.12) | All three workflows passed static validation |
| Website JavaScript and QR | Node `vm` with simulated GitHub API responses, zxing-cpp 3.2.2 on both PNGs and rasterized SVGs | All six cases passed (stable, missing release, prerelease, draft, missing APK, rate limiting). All four QR copies decoded to `https://boyax18.github.io/NetVoice/` |
| Public state | `gh api repos/boyax18/NetVoice/pages`, `gh api repos/boyax18/NetVoice/releases/latest`, and HTTPS GETs for the Pages URL and permanent APK link | **404** for each. Corrected hosted CI and live download, signature and QR destination verification await the owner's push and publication |

**[emulator]** `python release/tools/emulator_update.py --serial emulator-5580 --openssl "C:/Program Files/Git/usr/bin/openssl.exe"` passed locally on a fresh Android 17 (API 37) AOSP x86_64 image with Build Tools 37.0.0. The shared update checker followed the fixture's GitHub-style redirects, detected versionCode 10 over 9 and returned up to date when asked about 10. The test rejected modified metadata, rejected a modified APK and cleaned up the partial file, then streamed a valid APK over TLS and verified its package signer and version. Android had versionCode 9 installed when the confirmation appeared. After accepting the system confirmation, ADB reported versionCode 10 and both the saved username and server address were preserved. Android terminated the instrumentation process during self-replacement. `am instrument` printed `Process crashed`, and the host command returned success after independently checking the installed version and retained settings.

The preliminary run with the Play Store image reached confirmation and then paused at a Google Play Protect scan prompt for the disposable APK. The passing run and CI configuration use the stock AOSP image. The emulator checks use a loopback feed with disposable keys. Public GitHub update delivery, startup and WorkManager timing, and physical-phone checks remain outside this result.

**[emulator]** As a separate production artifact smoke check, `adb -s emulator-5580 install release/update-test/1.4.0-test.1/netvoice.apk`, then `adb -s emulator-5580 install -r` with the test-2 and stable APKs, each reported success. `dumpsys package com.netvoice.app` confirmed versionCodes 9 → 10 → 11 and final versionName 1.4.0. This exercised Android package replacement through ADB with the actual production-signed files.

### Hosted emulator setup correction (2026-12-15)

**[agent]** Retrieved the complete logs with `gh run view 49490348408 --repo boyax18/NetVoice --log` and `gh run view --job 152355223976 --repo boyax18/NetVoice --log`. The [run](https://github.com/boyax18/NetVoice/actions/runs/49490348408) at `557c92c` passed the server, release-tool, production-artifact, Android build and signing checks. The [emulator job](https://github.com/boyax18/NetVoice/actions/runs/49490348408/job/152355223976) downloaded the emulator and AOSP system image. Preparation reported success after ABI selection without showing an AVD registration. At launch, `adb` was missing from `PATH` and the emulator could not find `NetVoice_CI.ini`. The old polling loop hid the failed ADB probes and ran for 300 seconds after the emulator exited. The original run did not reach a usable-KVM check or the signed HTTPS test.

The job now checks the SDK's `adb` executable for installation and PATH visibility in separate steps. It shares one `ANDROID_AVD_HOME`, verifies KVM, and checks the AVD descriptor, configuration and emulator listing. It verifies the system and vendor images at the path selected by the AVD. The boot loop reports startup exits with the emulator log. The guest gets 3 GiB of RAM for the installer test, and fixture failures print guest diagnostics. The emulator job still runs the signed HTTPS fixture, and the other jobs enforce the release signing guards.

| Check | Observed result |
|---|---|
| `actionlint -no-color` and `bash -n` on the three emulator steps | Passed |
| Emulator workflow shell checks with simulated command outputs on Ubuntu WSL | Eight cases passed. A simulated emulator exit surfaced its status and error in about two seconds. The successful branch read a suffixed system image path from the AVD and invoked the signed HTTPS test command with `emulator-5580` |
| `emulator -accel-check` on Ubuntu WSL | Emulator 37.3.10 returned 0 with KVM access and 11 without access, using WSL's existing device permissions |
| Real emulator workflow SDK and AVD steps on Ubuntu WSL | SDK Manager installed the requested packages. ADB 37.0.3 resolved from the SDK directory in a separate Bash step. `avdmanager` registered `NetVoice_CI.ini` in the shared `ANDROID_AVD_HOME`, the emulator listed `NetVoice_CI`, and its configured system and vendor images were present |
| Workflow boot step with a deliberately missing AVD on Ubuntu WSL | The real emulator reported `Unknown AVD name`; the step printed the startup log and returned failure within two seconds |
| Real emulator workflow boot with the configured AVD on Ubuntu WSL | AOSP Android 17 booted with KVM in 41 seconds. The step reached `python release/tools/emulator_update.py --serial emulator-5580` |
| First Linux signed HTTPS fixture run with the device profile's 1.5 GiB of RAM | Built both disposable APKs and verified update detection, TLS download, signature and tamper rejection. The guest UI automation command exited with status 137 at installer confirmation |
| Linux retry with the workflow's 3 GiB guest | The AVD booted in 33 seconds and the same signed checks passed. Android reported `INSTRUMENTATION_ABORTED: System has crashed` before installer confirmation. The guest crash cause remains unconfirmed |
| Native Windows AOSP emulator with 3 GiB, `python release/tools/emulator_update.py --serial emulator-5582 --openssl "C:/Program Files/Git/usr/bin/openssl.exe"` | The full signed HTTPS fixture passed. Android required confirmation, upgraded versionCode 9 to 10, and kept the test username and server address |
| `python release/tools/prepare_release.py verify release --channel stable --tag v1.4.0` (Build Tools 37.0.0) | The existing production APK, APK Signature Scheme v2/v3, single trusted signer, signed metadata and checksums verified |

### Release acceptance and hosted emulator diagnostic (2026-12-15)

**[agent]** GitHub Actions run `49497974032` on `c28c737` passed the Python server, release-tool, QR and website job and the Android unit test, debug build and signing guard job. It also passed verification of the committed production APK and the disposable signing self-test. [GitHub Actions run](https://github.com/boyax18/NetVoice/actions/runs/49497974032)

The hosted emulator job passed SDK setup, KVM, AVD creation, signed update detection, TLS download, and APK verification. It ended with `INSTRUMENTATION_ABORTED: System has crashed` before Android installer confirmation. Host logs establish the failure point. The crash cause remains unconfirmed and the hosted result remains failed. [Hosted emulator job](https://github.com/boyax18/NetVoice/actions/runs/49497974032/job/152380824733)

The hosted emulator now has an independent `emulator-diagnostic.yml` result. The owner directed that further hosted emulator troubleshooting stop and that the passing native Windows AOSP run above be used as the alternative emulator acceptance evidence, subject to approval before publication. The Windows result covers detection, download, verification, installer confirmation, and settings retention using a signed loopback fixture. UPD-13 physical testing is deferred, and public delivery remains subject to post-publication verification.

**[agent]** Re-ran the mandatory checks locally. The two mandatory jobs and the diagnostic test body match the definitions from run `49497974032`. The new workflow files passed `actionlint` and all PowerShell blocks in `RELEASE.md` parsed successfully. The hosted result on the publication commit awaits the owner's push.

| Mandatory check | Command | Local result |
|---|---|---|
| Python server | `python -m unittest discover -s server/tests -q` | **91 passed** |
| Security, release tooling, QR and website | `python -m unittest discover -s release/tools/tests -q` | **40 passed**, including rejection when either required APK signature scheme was missing |
| Android JVM and debug build | `gradlew.bat --no-daemon --console=plain :app:testDebugUnitTest :app:assembleDebug` in an isolated copy | **101 passed**, zero failures, errors or skips. Debug APK built |
| Gradle wrapper | `Get-FileHash android/gradle/wrapper/gradle-wrapper.jar -Algorithm SHA256` compared with the published Gradle 9.3.1 wrapper checksum | Matched `b3a875ddc1f044746e1b1a55f645584505f4a10438c1afea9f15e92a7c42ec13` |
| Unsigned release guard | `gradlew.bat --no-daemon --console=plain :app:assembleRelease` in the isolated copy, outside the release tool | Refused the unsigned build at `verifyReleaseConfiguration` |
| Disposable release signing | `python release/tools/prepare_release.py check --plan release/plans/1.4.0.json --skip-keystores --signing-selftest` with Build Tools 37.0.0 | Passed with APK Signature Scheme v2 and v3 and one disposable signer |
| Production APK and signed metadata | `python release/tools/prepare_release.py verify release --channel stable --tag v1.4.0` with Build Tools 37.0.0 | **VERIFIED**. The existing APK and signed assets matched the committed files and required trust anchors |

## Background Listening and connection requests (2026-12-10)

**Phase 1 [auto, simulated clients]**. `python -B -m unittest discover -s server/tests` from the repository root with the installed CPython passed **91 tests**. The suite covered immediate and consent-based starts, pending conversation continuity, waiting for active speech, deadline and cancellation cleanup, conflicting and reciprocal requests, both floor modes, repeated restoration, and old-session UDP isolation. The real-socket scenario held a private burst open across acceptance and verified that the new participant received audio only from the new session. Physical results for this extension are pending.

**Phase 2 [auto, Android JVM]**. From `android/`, cached Gradle 9.3.1 ran `gradle.bat --gradle-user-home .gradle/netvoice-reliability --offline --no-daemon --console=plain --no-problems-report '-Pkotlin.compiler.execution.strategy=in-process' :app:testDebugUnitTest :app:assembleDebug`. All **32 JVM tests** passed and the debug APK built. New tests exercised service request ownership, foreground-only capture admission, stale invitation actions and deduplication, and reset of a simulated output queue with delayed packets across membership changes. The run issued an SDK XML toolchain warning. The Android framework service, notification drawer, and hardware audio path require device checks.

### Phase 3 release and Linux checks

| Check | Observed result |
|---|---|
| Windows backend [auto] | `python -B -m unittest discover -s server/tests` passed all **91 tests**. `python -B server/main.py --version` reported **1.3.0**. |
| Android release build [auto] | Cached Gradle 9.3.1 ran `gradle.bat --gradle-user-home .gradle/netvoice-reliability --offline --no-daemon --console=plain --no-problems-report '-Pkotlin.compiler.execution.strategy=in-process' :app:testDebugUnitTest :app:assembleRelease`. Release assembly and vital lint passed. The JVM task was up to date from the Phase 2 run. |
| APK metadata and signing [auto] | `aapt2 dump badging` reported `com.netvoice.app`, version 1.3.0, versionCode 8, min SDK 26, and target SDK 37. The sandbox used a different default debug certificate. The release APK was signed again with the existing development key. `apksigner verify --verbose --print-certs` passed v2 and v3 and matched the previous certificate SHA-256 `60afc201…d167`. See `release/SHA256SUMS.txt`. |
| Linux environment | `wsl.exe --list --verbose` reported Ubuntu on **WSL2**. `/etc/os-release` reported **Ubuntu 26.04 LTS (Resolute Raccoon)** and `uname -r` reported `6.18.33.1-microsoft-standard-WSL2`. Docker client and server reported **29.6.1** and `docker compose version` reported **v5.2.0**. |
| Direct Ubuntu WSL2 [auto, simulated clients] | `wsl.exe -d Ubuntu --exec python3 -B -m unittest discover -s server/tests` passed all **91 tests** using Python 3.14.4. The disposable smoke script (`wsl.exe -d Ubuntu --exec python3 -B server/__pycache__/linux-port-smoke.py`) started `python3 -B server/main.py --host 127.0.0.1 --stats-interval 0`. Two simulated clients connected on **TCP 6000**, registered with acknowledgements on **UDP 6001**, received each other's PCM frames, and exited cleanly. |
| Isolated Docker on Ubuntu WSL2 [auto, simulated clients] | `wsl.exe -d Ubuntu --exec /usr/bin/timeout 45 /bin/sh server/__pycache__/linux-docker-smoke.sh` ran the same suite and port smoke in containers using Ubuntu's Python 3.14.4 with read-only mounts and `--network none`. All **91 tests** passed. The server handled control on **TCP 6000** and relayed PCM in both directions on **UDP 6001** before shutting down cleanly. The isolated container could not resolve its hostname for the optional address display. Host port publishing and LAN reachability were outside this smoke test. |
| Physical devices | `adb devices -l` listed no devices. Physical installation, audio, notifications, original-to-new mixed APKs, and device lifecycle remain pending. |

### Pending physical verification for 1.3.0

Use the signed APK and server 1.3.0 on an existing permitted LAN. Record the server version, device models, Android versions, and each phone's Wi-Fi band. Keep earlier test evidence in its original version context.

| Required setup | Checks |
|---|---|
| Three phones | Idle-to-idle and group-to-idle immediate calls, idle-to-group and group-to-group invitations, third-party invitation to a private session, existing speech while pending, accept during speech, decline, expiry, cancel, simultaneous and reciprocal requests, disconnect during invitation, repeated group and lobby restoration, exclusive membership, and no cross-session audio |
| Two or more phones, with one receiver minimized or locked | Group and private reception in another app, screen-off reception after 1, 5, 15, 30, and 60 minutes, mute and unmute, the incoming caller name and both notification actions, expiration cleanup, and explicit disconnect |
| Same devices in operating-system and link failure scenarios | Compare Background Listening on and off, force-stop, Doze and battery saver, Wi-Fi interruption and restoration, internet and mobile data unavailable with LAN intact, and server restart. Observe PTT release, microphone activity, reconnection, and TCP/UDP registration count |
| Four phones | Two simultaneous private sessions with independently paced speakers, and no audio forwarding between sessions |
| Matching foreground and background measurements | Compare mouth-to-ear and PTT response times, losses and sequence gaps, jitter trims, first and last words, echo and feedback, playback stalls and audio-focus conflicts, CPU, memory, battery, stability, and reconnect time. Record distributions and the fraction at or above 150 ms. The sub-150 ms physical target remains unverified |

## Audio latency investigation (server 1.2.3, Android 1.2.2, baseline fbc3083, 2026-12-09)

The server was running 1.2.3 on TCP 6000 and UDP 6001. The release APK metadata identifies Android 1.2.2. The server baseline ran on a separate loopback instance. `adb devices -l` listed no phones, and the workspace had no acoustic recording for this release. The sub-150 ms mouth-to-ear target therefore has no physical baseline. This investigation changed no implementation, protocol, packet validation, or network and security settings.

### Automated baseline

NetVoice's normal server transport ran on ephemeral loopback ports using Python 3.12.14. In each case, the simulator issued 40 talk requests and sent 25 unique frames per grant at nominal 20 ms intervals. It injected the first PCM frame immediately after receiving the grant. The server callback timer started when Python handed off an incoming audio datagram and ended after validation, forwarding calls, and counter updates. This timer excludes time before Python dequeued the datagram. The control and recipient timers include host socket and thread scheduling. All columns are milliseconds except sample count. P95 uses nearest rank.

| Scenario | Measurement boundary | Samples | Min | Average | Median | P95 | Max |
|---|---|---:|---:|---:|---:|---:|---:|
| Private, one listener | Simulated TCP request to observed grant | 40 | 0.194 | 0.692 | 0.564 | 1.350 | 1.586 |
| Private, one listener | Simulated request to first received UDP frame | 40 | 0.449 | 1.225 | 1.132 | 2.149 | 3.005 |
| Private, one listener | Full server audio callback | 1,000 | 0.023 | 0.141 | 0.122 | 0.298 | 0.891 |
| Private, one listener | UDP send to receiver thread | 1,000 | 0.088 | 0.633 | 0.580 | 1.155 | 1.919 |
| Group, three listeners | Simulated TCP request to observed grant | 40 | 0.225 | 0.860 | 0.718 | 2.072 | 2.185 |
| Group, three listeners | Simulated request to first received UDP frame, per listener | 120 | 0.815 | 2.081 | 1.919 | 4.267 | 5.251 |
| Group, three listeners | Full server audio callback | 1,000 | 0.031 | 0.172 | 0.155 | 0.345 | 0.890 |
| Group, three listeners | UDP send to receiver thread, per listener | 3,000 | 0.234 | 0.926 | 0.879 | 1.618 | 3.461 |
| Jitter buffer, paced model | Enqueue to dequeue, five poll phases | 1,000 | 40 | 42 | 42 | 44 | 44 |

Both loopback runs delivered every expected frame (1,000/1,000 private and 3,000/3,000 group copies), with zero duplicates, reordering, or rate-limit drops. Sender packet gaps averaged about 20.0 ms in both cases. The jitter measurement used the compiled release Kotlin class with a virtual clock, 20 ms spaced arrivals, 5 ms poll phases, and a consumer limited to one frame per 20 ms. It isolates queue residence before `AudioTrack`. Network timing uses the Windows performance counter; an initial run with a coarse Windows monotonic clock was discarded.

Measurement commands from the repository root were bundled CPython with `-u server/__pycache__/audio-latency-baseline/socket_baseline.py`, and `java JitterRunner.java <release Kotlin classes directory> <kotlin-stdlib-2.2.10.jar>` using the temporary Java driver in the same ignored directory. The socket and jitter results are saved there. The existing `python -m unittest discover -s server/tests` suite passed **86 tests**.

### Historical audio drops and likely bottlenecks

- **Receiver trimming.** The prior A17 counters show 26 trims among 332 frames accepted into its jitter buffer (7.83%), with 306 real frames dequeued. The receiver trims when more than 10 frames are queued, retaining the newest 3. On the unchanged Kotlin class, both an 11-frame arrival batch and an isolated 170 ms consumer stall with normally paced arrivals dropped 8 of 200 frames. Neither run recorded a late frame, duplicate, overflow, or concealment. A missing sequence in a separate run caused one concealed frame and zero trims. The historical counters cannot distinguish compressed arrivals from a blocked playback consumer.
- **Server rate limit.** The historical 516 was about 0.82% relative to 62,789 accepted packets. The unchanged limiter accepted all 500 frames at 20 ms spacing, rejected 1 of 26 and 15 of 40 distinct frames presented at the same instant, and rejected 39 replays without charging them to the allowance before accepting the next distinct frame. The older server charged replays before checking them. The historical run has no per-packet arrival or sequence trace, so neither bunching nor replays can be assigned as the cause of those 516 drops.
- **Capture and playback.** After a grant, Android opens `AudioRecord`, starts it on the capture thread and reads one 20 ms PCM frame before sending. At the receiving end, the third paced packet arrives about 40 ms after the first. If that threshold is unmet, the jitter-buffer startup timeout is 80 ms. Playback requests at least 2,560 bytes (80 ms of PCM) from `AudioTrack`. Capture requests at least 5,120 bytes (160 ms of PCM). Those values are buffer capacities. Actual queue residence, start threshold, resampling, and speaker output delay need device measurements. Measure the first audible frame after an idle pause separately from steady speech. [Android AudioTrack](https://developer.android.com/reference/android/media/AudioTrack#getStartThresholdInFrames()), [Android AudioRecord](https://developer.android.com/reference/android/media/AudioRecord#getTimestamp(android.media.AudioTimestamp,%20int)).

### Physical baseline and approval gates

| Requested condition | Usable timing evidence for 1.2.3 / 1.2.2 |
|---|---|
| Two-phone private call | Pending a synchronized acoustic recording and phone timing evidence |
| Channel with multiple listeners | Loopback with three listeners completed. Physical test needs one speaker phone and at least two receiving phones |
| 2.4 GHz and 5 GHz Wi-Fi | Pending separate phone measurements on each band. Older Wi-Fi evidence contains no mouth-to-ear measurements |
| Offline LAN | Historical voice relay confirmed during an outage. Physical latency still needs an existing approved offline LAN |
| Permitted cross-router | Pending an existing permitted TCP/UDP path and physical timing evidence |

Use a single recording clock for both the original cue at the sending phone and the corresponding sound from the receiving speaker. Prefer two microphone tracks recorded together. Collect at least 30 valid samples per direction and condition and record the device models, Wi-Fi bands, path, and whether the playback track was warm. Report min, average, median, P95, max, lost cues, and the fraction above 150 ms. Record finger contact and the first receiver sound together for press-to-first-audible. Exact press-to-grant and actual Android queue residence require device timing. On approval, use one monotonic clock per device to timestamp touch, grant receipt, first capture and UDP send, queue entry and dequeue, and correlate playback writes to `AudioTrack.getTimestamp()`. Confirm the actual route's buffer size, start threshold and underruns. Pair burst and sequence IDs at sender, server and receiver to separate loss, queue stalls and trimming. [Android playback timestamps](https://developer.android.com/reference/android/media/AudioTrack#getTimestamp(android.media.AudioTimestamp)).

Keep the transport and rate limit as the control for any approved comparison. Based on this baseline, measure capture startup and playback queueing first. If playback dominates, test a smaller device-appropriate start threshold while watching underruns. If receiver queueing dominates, compare a smaller or adaptive prebuffer against the current three-frame default. If captures show bunching at the source, test pacing or dropping stale queued frames before sending. Repeat the same acoustic tests after each change.

## Idle receiver diagnosis (server 1.2.3, baseline 1da279c, 2026-12-09)

**[owner]** The physical test of the 1.2.2 release showed a request to a receiver believed to be outside every channel. No packet trace or phone logs were supplied for the failed call.

| Check | Agent observation |
|---|---|
| Running server and packaged APK | A loopback hello to TCP 6000 returned `netvoice-server/1.2.0`, UDP 6001. The running Python process started before the 1.2.2 commit. The CLI source reported 1.2.2 before the patch, and `aapt2 dump badging release/NetVoice.apk` verified package 1.2.2 / versionCode 7. The APK checksum and existing v2 signing certificate matched. `adb devices -l` listed no devices, so the installed version could not be independently checked. |
| Fresh idle receiver | A newly connected probe appeared with `session_id: null` on the live listener. On disposable loopback instances, archived 1.2.0 sent an `invite` for a fresh idle receiver and baseline 1.2.2 sent a direct `session` instead. Server login starts in the lobby. Android can rejoin a previously joined group after a reconnect, and the **Channels** navigation button keeps membership. |
| Channel departure with an existing invitation | On baseline 1.2.2, the roster and session messages showed the receiver had entered the lobby. The server kept the original invitation and re-sent it to the caller on a new request. The receiver never got a closure and kept the original banner. |
| Android request source | Source inspection found that the banner is rendered from invitation state populated by `invite`. A direct `session` message does not create an invitation. The existing `invite_closed` handler clears the matching invitation even when the closure reason has no display text. The APK was not changed. |
| Regression | The two new lobby-transition checks failed on the 1.2.2 behavior with missing `invite_closed`. With 1.2.3, `python -m unittest discover -s server/tests` passed **86 tests** with the live server's Python 3.13.7. The new real-socket test checks invitation closure on entering the lobby, immediate subsequent call, `peer_busy` for a receiver in a private call, and `unknown_user` after disconnect. |
| Android regression | From `android/`, cached Gradle 9.3.1 ran `gradle.bat --gradle-user-home .gradle/netvoice-reliability :app:testDebugUnitTest --rerun-tasks --offline --no-daemon -Pkotlin.compiler.execution.strategy=in-process`. All **25 JVM tests passed**. |
| Authorized restart and live recheck | Restarted the existing process with the same Python installation and `server\main.py --stats-interval 10`. The ready line and `python server\sim_client.py --server 127.0.0.1 --name VersionCheck` confirmed live 1.2.3, TCP 6000 and successful UDP 6001 registration. No firewall, router or network settings were changed. |

**[owner] [N-phone] Physical retest passed.** The owner confirmed all three cases, then reconfirmed that leaving a channel with an invitation pending cleared the banner and the next call started immediately. The agent independently observed three direct starts before any invitation, plus declined and accepted invitations, in the live 1.2.3 server log. The observed log did not contain a matching `callee_idle` event, so the physical result for that case comes from the owner. The automated socket test independently verified the exact pending-invitation sequence. Phone package versions were not independently read through ADB.

## Private-call routing (1.2.2, baseline e81e0d7, 2026-12-09)

| Check | Command or method | Agent result |
|---|---|---|
| Server regression | Bundled CPython, `-m unittest discover -s server/tests` | **84 passed**. Includes 45 simulated seconds of lobby heartbeats without membership, real TCP/UDP registration and private voice with an idle receiver, explicit acceptance for channel members, decline/cancel/expiry, no reciprocal auto-accept, and restoration of the previous channel or lobby. Active group bursts block a private call from starting. An active private burst blocks voluntary call end. A group join while in a private call is refused. |
| Android regression and release build | Cached Gradle 9.3.1, `gradle.bat --gradle-user-home .gradle/netvoice-reliability :app:testDebugUnitTest :app:assembleRelease --offline --no-daemon -Pkotlin.compiler.execution.strategy=in-process` from `android/` | **25 JVM tests passed**, including the invitation, networking, protocol and jitter-buffer suites. Release build succeeded. |
| APK verification | Build Tools 36.0.0 `apksigner.bat verify --print-certs --verbose` on both APKs and `aapt2.exe dump badging` on the new APK | Both APKs passed v2 verification with the same certificate (`60afc201…d167`). Package `com.netvoice.app`, version 1.2.2, versionCode 7. Checksum recorded in `release/SHA256SUMS.txt`. |

`adb devices -l` listed no physical devices. The 1.2.2 setup and UI have no new physical verification. No firewall or network configurations were changed.

## Networking reliability (1.2.1, baseline d6f59a1, 2026-12-09)

| Check | Command / method | Agent result |
|---|---|---|
| Python regression and networking tests | Bundled CPython, `-m unittest discover -s server/tests` | **78 passed**. Fake Windows snapshots cover active hardware and virtual classifications, filtering and live address removal/replacement. Real sockets cover two IPv4 sources and clients sharing one IPv4 with distinct UDP ports (as seen after NAT). Tests exercise group relay, direct invitations and session isolation. |
| Audio rate-limit investigation | `UdpTests` in the Python suite | 500 frames at 20 ms spacing were all accepted. A same-instant burst of 40 unique frames admitted 25 and dropped 15. After replay validation moved ahead of the limiter, 39 duplicates were rejected without preventing either of two distinct frames from passing. |
| Native Windows inventory and listener | Read-only IP Helper inventory cross-checked with `ipconfig`; launched `server/main.py --stats-interval 0 --tcp-port 0 --udp-port 0` and used two simulated clients targeting the reported physical Wi-Fi IPv4 | Physical Wi-Fi was correctly distinguished from software adapters. No physical Ethernet address was active. Both clients registered, a raw probe confirmed the UDP ACK came from the advertised IP and port, and group audio and consent-based direct audio passed. Clients ran on the laptop. |
| Default port availability | `python server/main.py --stats-interval 0` with the bundled interpreter, then `netstat -ano -p tcp` and `netstat -ano -p udp` | Windows reported address in use (10048). An existing process held TCP 6000 and UDP 6001. The temporary smoke test ran independently. Regression tests assert the original defaults. |
| Android regression and build | Cached `gradle.bat --gradle-user-home .gradle/netvoice-reliability :app:testDebugUnitTest :app:assembleRelease --offline --no-daemon` from `android/` | **25 JVM tests passed**, including 4 Wi-Fi selection tests. Release build succeeded. The Kotlin daemon could not write its cache in the sandbox, so Gradle used its in-process fallback. |
| APK signing | Build Tools 36.0.0 `apksigner.bat verify --print-certs --verbose` on the previous and new APKs; checked output metadata and SHA-256 | Both APKs verified with v2 and the same certificate (`60afc201…d167`). New package `com.netvoice.app` is 1.2.1 (versionCode 6), min SDK 26. See `release/SHA256SUMS.txt`. |

The owner-run 1.1.0 session recorded 516 rate-limit drops and 62,789 accepted packets. Arrival timing was unavailable for those drops. Buffered frames arriving together can exhaust the allowance, and duplicate frames could previously consume tokens. Neither cause can be confirmed for that session from aggregate counters.

`adb devices -l` listed no devices during this work. No new physical same-router, routed cross-router, NAT, offline, Wi-Fi transition, DHCP change or invitation/voice session was performed with 1.2.1. The same-host Windows check and loopback tests used simulated clients. Earlier owner-supplied and single-phone evidence remains recorded below. School deployment and physical testing require an approved network. No firewall, network profile, router, VLAN, DHCP, DNS, routing or other security settings were changed.

## Checkpoint 8 — owner multi-phone session; consent-based invitations (2026-12-09)

### Owner multi-phone session (owner-performed, agent-analysed from the server log)

The owner tested several Android phones running 1.1.0 against the agent's server (`python -u server\main.py --stats-interval 10`, TCP 6000/UDP 6001). The laptop was on `172.28.53.0/24` (5 GHz, channel 36). The owner reported: "Physical communication testing across multiple Android devices was successful", and found one session-management issue (below). The phones were not instrumented: there was no ADB access, no capture, and phone models were not recorded. Evidence is the server log, analysed by the agent with ad-hoc Python log parsing (log and scripts kept out of Git).

| Item | Server-log evidence (12:15–13:30) |
|---|---|
| Clients | 42 TCP connections / 42 UDP registrations from 5 client names (A17, Clydeszz, Jo Mama, Sphinx0945, sheena) on `172.28.53.x`; up to **5 connected at once** (12:44:51). No simulated client was connected after 12:01 |
| Two-way voice (AUD-04/TST-01) | 507 talk bursts (363 group, 144 direct); 44 direct calls in both directions between phones (e.g. A17 → Clydeszz ×9, Clydeszz → A17 ×7, Sphinx0945 → Jo Mama ×7); 62,789 frames accepted, 112,100 forwarded |
| One speaker → many listeners (SES-02) | 67 ten-second windows in which every accepted General frame was forwarded to ≥ 2 phones; at 12:45:32, 353 frames → 1,412 copies (4 listeners each) with 5 phones connected |
| Competing speakers (TST-03) | 802 `talk_denied busy`; one speaker per session at all times |
| Independent sessions (SES-03) | 44 grants while another session had an active speaker (e.g. 12:31:49 General speaker A17 while direct session 1006 speaker Clydeszz) |
| Other counters | `audio_drop_rate_limited` 516 (0.8 % of accepted), `audio_drop_wrong_session` 79, `audio_drop_stale_burst` 24, `heartbeat_timeouts` 7, `reconnect_replaced` 1 |
| Issue found by the owner | Starting a one-to-one call moved the selected user out of General without consent. Fixed below |

Intelligibility and audio quality are the owner's assessment. The agent did not listen to or record this session.

### Consent-based direct-call invitations (SES-01, SES-04, UI-03, TST-06)

The implementation follows `protocol/README.md` §4.3 and `DECISIONS.md` "Direct-call invitations". Protocol version stays 1; UDP, audio and ports are unchanged. All results below are **[auto]** (laptop only).

| Check | Command / method | Result |
|---|---|---|
| Python regression | `python -m unittest discover -s server\tests` (repo root) | **72 tests OK** (was 59). 16 new hub tests (12 `InvitationTests`, 4 `SessionTests`) replace 3 immediate-call tests and cover invitation delivery while both users stay in General, accept, decline, cancel, 30 s expiry (pending at 29.9 s, expired at 30.0 s), role checks (`unknown_invite`), `unknown_user`/`self_call`, speaker and direct-session protection (`peer_busy`), `already_in_call`, one invitation per user (`invite_pending`), accept refused while either user speaks (`speaking`, invitation kept), crossed invitations, caller/callee disconnect, return to previous group after leave/peer leave/peer switch/peer disconnect, return to lobby, group audio resuming. The real-socket integration test checks that General audio still reaches both users while the invitation is pending and that both return to General after the call |
| Android regression and build | `gradlew.bat --no-daemon :app:testDebugUnitTest :app:assembleRelease --rerun-tasks` | BUILD SUCCESSFUL; JVM tests **21/21** (new `InvitationsTest` 3: message parsing, malformed input, closing notices) |
| Signature and metadata | `apksigner verify --print-certs -v`, `aapt dump badging` | v2 verified, 1 signer, certificate SHA-256 `60afc201…d167` (unchanged); versionCode **5**, versionName **1.2.0**, min SDK 26, target SDK 37, permissions unchanged |
| Artifact | `release/NetVoice.apk` | 701,510 bytes, SHA-256 `c66f28edd61ffe3a7ec6e70d0ce7656cc953b7ff3f612c2822208f18ee19aa6c` (`sha256sum -c` OK) |
| Live server, CLI | Server 1.2.0 with default options; `sim_client.py --call Ana` against `--group 1 --answer decline` / `--answer accept --listen 6` / no answer | Decline: both told `declined`. Accept: direct session 1000, 100/100 frames, 0 missing. No answer: invitation 3 sent 13:58:07.750, **expired 13:58:37.861** (30.1 s; 250 ms server tick) |
| Live server, scripted | `invite_live2.py` (scratch, SimClient over the laptop's Wi-Fi address, loopback in practice) | **10/10**: invitation delivered; invited user still hears General; accept refused while a party speaks; call opens on accept; private-call and speaking users cannot be invited; call end returns Ana to General and Ben to Staff; crossed invitations open one call; caller disconnect closes the invitation; peer disconnect returns the other user to General. Server log lines `invitation … refused: speaking/peer_busy` and `returned to General/Staff` confirm each step |

**Not yet verified (physical).** The 1.2.0 APK has not been installed on any phone. The laptop is now on `10.222.197.0/24`, and the A17 is not reachable over wireless ADB. The Accept/Decline/Cancel banner, vibration, People labels and return-to-group behaviour have not been seen on a phone.

## Default port change to TCP 6000 / UDP 6001 (2026-12-09)

Owner request: change the default ports from TCP 5000/UDP 5001 to TCP 6000/UDP 6001. All evidence in this section is **[auto]** (laptop only). No phone has run the 1.1.0 app yet.

| Check | Command / method | Result |
|---|---|---|
| Ports free before the change | `Get-NetTCPConnection -LocalPort 6000`, `Get-NetUDPEndpoint -LocalPort 6001`, `netsh int ipv4 show excludedportrange protocol=tcp\|udp` | No listener and no reserved range on 6000/6001. A later recheck found an owner-started server (`python server\main.py --tcp-port 6000 --udp-port 6001`, 11:47); it had exited before the agent's server was started |
| Firewall | `Get-NetFirewallRule` for `python.exe` | Existing inbound Allow rules for `python.exe` (TCP and UDP, any local port, Public profile) already cover 6000/6001; no rule was added or changed |
| Python regression | `python -m unittest discover -s server	ests` (repo root) | **59 tests OK**, including `test_every_default_uses_the_protocol_ports` (protocol, `ServerConfig`, `HubConfig`, `SimClient` defaults) and `test_port_options` (`--tcp-port 5000 --udp-port 5001` still works) |
| Android regression and build | `gradlew.bat --no-daemon :app:testDebugUnitTest :app:assembleRelease` | BUILD SUCCESSFUL; JVM tests **18/18** (ProtocolTest 8 incl. `defaultControlPortMatchesServer`, JitterBufferTest 10) |
| Signature | `apksigner verify --print-certs -v` | v2 verified, 1 signer, certificate SHA-256 `60afc2013edf2c3665ac12cc6a23887477c6281796717b24a77111b8d6add167` (unchanged, so in-place updates still work) |
| Metadata | `aapt dump badging` | `com.netvoice.app`, versionCode **4**, versionName **1.1.0**, min SDK 26, target SDK 37; permissions unchanged (INTERNET, ACCESS_NETWORK_STATE, RECORD_AUDIO, ACCESS_LOCAL_NETWORK) |
| Artifact | `release/NetVoice.apk` | 697,330 bytes, SHA-256 `67263af3dd0bf69b64b7f859985df66a9e967b7fc9c7a7d8400cedf57794be33` (`release/SHA256SUMS.txt`, `sha256sum -c` OK) |
| Server defaults (live) | `python -u server\main.py --stats-interval 10` with **no port options** | Banner `NetVoice server 1.1.0 ready: TCP 6000, UDP 6001`; `listening on TCP 0.0.0.0:6000 and UDP 0.0.0.0:6001`; no listener on 5000/5001 |
| Connectivity on the new ports | Two simulated clients (`server\sim_client.py --server 172.28.53.239 --group 1`; one with `--talk-tone 2 --repeat 2`, one with `--listen 12`), run twice | Both connected on TCP 6000 and registered on UDP 6001; listener received 4/4 bursts at 100/100 frames, 0 missing/duplicate/reordered, −15.3 dBFS tone. Server: `audio_accepted 200, audio_forwarded 200` per run. The clients used the laptop's Wi-Fi address, but Windows delivers that traffic internally (loopback), so it did not cross the radio |
| Capture on the new ports | TShark 4.6.8 on the Npcap loopback adapter, filter `tcp port 6000 or udp port 6001`, 30 s, 502 packets; `pcap_analyze.py` with `-d tcp.port==6000,data -d udp.port==6001,data` (capture kept out of Git) | **TCP 6000:** 2 connections, 0 undecodable frames, largest JSON body 400 bytes; `hello`/`welcome`/`join`/`roster`/`session`/`talk_request`/`talk_granted`/`talk_release`/`ping`/`pong`/`bye`. **UDP 6001:** 404 datagrams, 0 malformed; REGISTER 28 B, REGISTER_ACK 20 B, AUDIO 660 B; 4 bursts at 49.9–50.0 pps, 0 missing/dup/reordered. 0 frames on 5000/5001. Without Decode As, TShark labels 35 TCP 6000 segments as **X11**, which is why the documents now give the Decode As setting. An earlier capture file was damaged because two captures overlapped on one file name; it was discarded |

**Physical use of the new ports (owner-performed, server-side evidence).** At 11:33 the laptop moved from the test router (`192.168.100.0/24`) to another Wi-Fi network (`172.28.53.0/24`, 5 GHz, channel 36); the Galaxy A17 then left wireless ADB, so the agent could not install the APK. Between 12:15 and 13:30 the owner ran a multi-phone session against the agent's default-port server (`python -u server\main.py --stats-interval 10`): 42 TCP connections on 6000 and 42 UDP registrations on 6001 from five client names on `172.28.53.x`. The app has no port setting and only the 1.1.0 build uses TCP 6000, so those phones ran the new APK. The owner reported the physical testing as successful. Phone models, app logs and capture are not available for this session (no ADB, no capture). Phones still running 1.0.0 connect to TCP 5000 and need the new APK (or a server started with `--tcp-port 5000`).

## Checkpoint 7 — offline operation, second phone, final APK (2026-12-09)

**Devices.** Galaxy A17 (`192.168.100.64`, ADB-instrumented) and a second NetVoice client named "Lisa" at `192.168.100.22`. The owner reports two physical phones, the Galaxy A17 and a TECNO SPARK 20; "Lisa" is assumed to be the TECNO until it is connected to ADB. The TECNO is **not instrumented**: there is no ADB access, so its app logs, build version and playback statistics are unknown. Phone times are phone clock (~4 s behind the laptop); server times are laptop clock.

### Offline operation (TST-02): owner-performed, agent-analysed

The owner disconnected the internet and reported "Done with the offline testing". No packet capture of this window exists: there are no new capture files on the laptop and Wireshark/TShark was not running. Evidence is from the A17's logs and the server log.

| Time | Source | Evidence |
|---|---|---|
| phone 10:33:04.6 | A17 `WifiConnectivityMonitor` | Wi-Fi network 132 still `VALIDATED` (internet reachable) |
| phone 10:33:06.7 | A17 `ConnectivityService` / `NetworkMonitor` | `[132 WIFI] validation failed` → `-VALIDATED`. DNS probes `ETIMEDOUT`, HTTP/HTTPS/fallback probes fail (`UnknownHostException`); `play.googleapis.com` connect timeout. Validation keeps failing at 10:33:17, :19, :23 and :42 |
| phone 10:33:19–10:33:31 | A17 `NetVoice` | **No connection loss**, the TCP session stayed up (client 16 since 10:29:27). Bursts 26/27/28 captured from `MIC`: 38 + 35 + 66 = **139 frames**, RMS −15.8/−21.1/−22.1 dBFS |
| 10:33:23–10:33:36 | server | Grants and releases for bursts 26–28 in General; `audio_accepted` 2728 → 2867 (+139) and `audio_forwarded` +139, i.e. every frame was relayed to the one other user (`192.168.100.22`) |
| phone 10:33:58.3 | A17 `ConnectivityService` | `validation passed` → `+VALIDATED`. Outage observed by the phone: **≈ 52 s** |
| — | A17 telephony | SIM present, voice/data `OUT_OF_SERVICE`, `mDataConnectionState=0` (no cellular data path). The Mobile data *setting* was still on (`mobile_data=1`) |

Result: [1-phone] (A17 instrumented) NetVoice kept its control connection and relayed voice over the LAN while the Wi-Fi network had no internet and no cellular path existed. Not shown: playback on the receiving phone (not instrumented; the owner has not yet described what was heard), the TECNO's mobile-data state, and a capture of the window. The outage lasted under a minute.

### Two-phone traffic seen on the server (owner-initiated, 10:22–10:30)

| Evidence | Detail |
|---|---|
| Second client | `Lisa` from `192.168.100.22` (10:22:52 and 10:29:36), UDP endpoint registered both times |
| Direct calls between the phones | Session 1001 (Lisa → A17): Lisa bursts 7–11 and 16–17, A17 bursts 12–15. Session 1003 (Lisa → A17): A17 bursts 18–22. Session 1004 (A17 → Lisa): A17 bursts 23–24. Session 1002 was Lisa → the laptop simulated client |
| A17 capture (`MIC`) | 11 bursts in these calls (12–15, 18–24) at RMS −19.1 to −22.7 dBFS. Bursts 12 and 13 (11.2 s and 6.0 s), and later bursts 26 and 29, peaked at −0.1 to 0.0 dBFS, so loud close speech may clip |
| A17 playback of Lisa | Cumulative jitter statistics for the A17 process: received 332, played 306, concealed 0, late 0, duplicate 2, **latency-trimmed 26 (~8%)**. All received audio came from Lisa. Laptop → A17 streams earlier showed no trimming, so the TECNO's send pacing or Wi-Fi bunching should be examined with a capture |
| Background behaviour | 10:27:50–10:29:23 the A17 went to the home screen/recents several times; NetVoice disconnected on each stop and reconnected on each start, as designed (client ids 13–16); no `connection lost`, no crash. A second NetVoice copy in another Android profile on the A17 (user 95) showed permission prompts but never connected |

This is server-side evidence of two physical devices exchanging voice in both directions. **Intelligibility has not been confirmed by the owner**, so AUD-04/TST-01 are not marked verified.

### Final APK (FIN-01)

| Check | Command/method | Result |
|---|---|---|
| Build | `.\gradlew.bat --no-daemon --console=plain :app:testDebugUnitTest :app:assembleRelease` | `BUILD SUCCESSFUL`; JVM tests pass. (A first attempt named the nonexistent `:app:testReleaseUnitTest` task and failed before building.) |
| Signature | `apksigner verify --verbose --print-certs` (Build-Tools 36.0.0) | Exit 0; APK Signature Scheme v2 verified; 1 signer `CN=Android Debug, O=Android, C=US`, certificate SHA-256 `60afc2013edf2c3665ac12cc6a23887477c6281796717b24a77111b8d6add167` (this laptop's debug key, so the APK updates the tested installs in place) |
| Metadata | `aapt dump badging` | `com.netvoice.app`, versionCode **3**, versionName 1.0.0, min SDK 26, target SDK 37, not debuggable; permissions INTERNET, ACCESS_NETWORK_STATE, RECORD_AUDIO, ACCESS_LOCAL_NETWORK |
| Artifact | `release/NetVoice.apk` | 697,338 bytes, SHA-256 `8b12e49e007344afef1cf19917e6c194b2618ded202ea6ad79412aa569618951` (`release/SHA256SUMS.txt`) |
| Install | `adb -s 192.168.100.64:42767 install -r` | [1-phone] `Success`; versionCode 3; `firstInstallTime 2026-12-08 22:18:35` preserved; both permissions still granted; launch `Status: ok`; connected to the server (client 18) |

Test-process note: at 10:40:56 an injected "Connect" tap matched the "Disconnect" button (substring match) 3.6 s after the owner had connected by hand, which disconnected the owner. The scratch UI helper now prefers exact matches; it is not part of the product.

## Checkpoint 6 — single-phone physical verification (2026-12-09)

**Setup.** One physical phone: Samsung Galaxy A17 (SM-A176B), Android 17/API 37, wireless ADB. Wi-Fi `192.168.100.64/24` on SSID `HUAWEI-2.4G-7Gqp`, 2442 MHz (2.4 GHz, channel 7). Server on the laptop at `192.168.100.46` (`python -u server\main.py --stats-interval 10`). The second party is always the **laptop simulated client** (`netvoice.simclient`), never a second phone. Results are therefore labelled **[1-phone]** (+ simulated peer) and are **not phone-to-phone verification**. Owner observations are labelled **[owner]**. The phone clock ran ~4 s behind the laptop; times below are laptop time unless marked "phone".

**Installation.** `adb install -r` (in-place update) only; the app was never uninstalled and its data was never cleared. `firstInstallTime 2026-12-08 22:18:35` was preserved across every update; versionCode 2. Cold launch `TotalTime` 572 ms. Initial state: `RECORD_AUDIO` and `ACCESS_LOCAL_NETWORK` not granted.

### Results

| Area | Method | Result |
|---|---|---|
| Permissions | Connect pressed on a fresh install | [1-phone] Runtime prompts for `ACCESS_LOCAL_NETWORK` ("Allow NetVoice to find, connect to and determine the relative position of nearby devices?") and `RECORD_AUDIO`. [owner] allowed both. `dumpsys package` shows `ACCESS_LOCAL_NETWORK` protection `dangerous` (runtime). The **denial path is not verified**: in a later attempt (`pm revoke RECORD_AUDIO`), the owner tapped "While using the app" on the phone (a physical touch, without an `Inject motion` log entry) before the injected "Don't allow" tap arrived. Permission state was left as originally granted. |
| Connection screen (UI-01) | uiautomator dumps and screenshots | [1-phone] Screen renders; empty username and `192.168.100.300` are rejected with field-specific messages; the Wi-Fi line shows the phone's address. |
| TCP + UDP connectivity (NET-02/03/04) | App log, server log, capture | [1-phone] `connecting to 192.168.100.46:5000 (wifi bound=true)` → `welcome: client_id=1`; server: `client 1 connected as 'A17'` from `192.168.100.64:35600`, UDP voice endpoint registered 19 ms later; app diagnostics `registered=true`. Heartbeat seen in the capture (121 `ping` / 117 `pong`). |
| Playback (AUD-03) | Laptop client sends 3 s and 1.5 s tones in General | [1-phone] Jitter statistics for a 3 s tone: received 150, played 150, concealed 0, late 0, duplicate 1. Cumulative played 675 = 150 + 7 × 75 after seven 1.5 s beeps. `audio_flinger` showed the NetVoice track active (usage MEDIA, content SPEECH) at media volume 15/15 on the speaker. [owner] heard the beeps clearly and saw "Laptop is speaking". |
| Transmission (AUD-02) | PTT held 4 s by injected touch; laptop client records | [1-phone] Burst 5: 166/166 frames, 0 missing, 0 reordered, inter-arrival jitter 4.8 ms; sender counter rose by ~50/s. Capture: phone burst 19 at 49.9 pps, 660-byte datagrams, contiguous sequence numbers. |
| Microphone capture (AUD-01), first build | Owner pressed PTT and spoke; laptop recorded | [1-phone]+[owner] Capture source `VOICE_COMMUNICATION`: room noise −61.5 dBFS RMS (peak −40.3); two owner speech bursts −68 dBFS (peak −51.3) and −59.4 dBFS (peak −42.2), with no speech envelope. Speech was effectively inaudible. |
| Microphone A/B (AUD-01) | `ab_test.py`: the laptop loudspeaker plays a pulsed 800/1250 Hz signal (160 ms on / 90 ms off) while PTT is held over ADB; the source is switched with `--es nv_audio_source` | [1-phone] **Acoustic test signal, not speech.** `VOICE_COMMUNICATION`: RMS −61.0 / −59.2 dBFS, peak −37.1 / −41.2 dBFS. `MIC`: RMS −20.9 / −20.0 dBFS, peak −0.5 / −3.9 dBFS, 0 clipped samples (max 30,999). Tone on/off contrast ~30–34 dB for both, so the signal is present in both but ~40 dB lower with `VOICE_COMMUNICATION`. The default changed to `MIC`. **Owner speech with `MIC` is still to be recorded.** |
| PTT button (PTT-01, UI-02) | Injected holds; owner presses | [1-phone] Press → `talk_request` → grant → capture → release on lift. A system pointer cancel (`ACTION_CANCEL`, logged by InputDispatcher during an injected swipe) released the floor immediately (1-frame burst 32), as designed. [owner] completed two transmission attempts and saw the BUSY state. |
| Busy denial (PTT-02/03, TST-03 partial) | `busy_test.py`: the laptop holds the General floor for 5 s; phone PTT pressed for 1.5 s | [1-phone] Server `talk_denied_busy`; phone shows "🔊 Laptop is speaking", button "BUSY / listening", notice "Laptop is speaking. Wait until the channel is clear."; 0 audio packets from the phone. After the fix below, the notice clears when the channel is clear (verified). |
| Direct call from the phone (UI-03, SES-01) | `direct_test.py`: phone taps "Laptop" in People | [1-phone] Direct session 1000 created with members A17 and Laptop; phone shows "A17 ↔ Laptop · Private call (one-to-one)". Laptop → phone: 100 frames received, 100 played, 0 concealed. Phone → laptop: 119 frames, sequence 0–118, all in session 1000. When the laptop left, the phone showed "Private call ended" and the server closed session 1000. |
| Group channel (UI-03, SES-02 partial) | Tap General | [1-phone] Joins General; members and speaker shown. Multi-listener with phones still needs three phones. |
| Disconnect / reconnect (TST-04) | Disconnect button, then Connect | [1-phone] Server logs a clean disconnect (client 7); reconnect becomes client 9 with a new UDP endpoint; rejoin of General works. |
| Server restart (TST-04) | Stop the server process while the phone is in General; restart it 20 s later | [1-phone] Loss detected immediately (`Connection reset`); the app showed "Reconnecting (attempt n)…" with backoff 1, 2, 4, 8 s (each attempt timing out after 5 s while the port was closed). Server back up at 09:56:24.6; the phone reconnected on attempt 4 at 09:56:32.0 (7.4 s later) and **rejoined General automatically**. |
| Background / foreground (TST-04) | During a first restart test, another app (Messenger) came to the front on the phone | [1-phone] NetVoice `onStop` → reconnect loop paused, no background connection (by design). After `am start`, it reconnected within 116 ms to the restarted server (new client id 1) and rejoined General without input. |
| Packet capture (TST-05) | TShark on the laptop Wi-Fi interface, 597 s, 2,306 packets, `pcap_analyze.py` decoder (capture file kept out of Git) | [1-phone] **TCP 5000:** 10 connections, every frame decodes as uint32-BE length + UTF-8 JSON (0 undecodable, largest body 394 bytes); `hello`/`welcome`/`roster`/`session`/`join`/`talk_request`/`talk_granted`/`talk_release`/`ping`/`pong`/`bye` observed. **UDP 5001:** 1,650 datagrams, 0 malformed (magic `NV`, version 1, length consistent); `REGISTER` 28 bytes (20 + 8-byte token), `REGISTER_ACK` 20 bytes, `AUDIO` 660 bytes. 17 server→phone bursts (1,325 packets) at 50.0 pps, 0 missing/duplicate/reordered, inter-arrival SD mostly < 1 ms, worst gap 41 ms. The laptop simulated client uses loopback and is not in the capture. Payload rate: 50 × 640 B = 256 kbps (264 kbps with the NetVoice header). One downlink stall: a 540-byte control segment was retransmitted 4 times (09:39:46.7–48.8) until the phone acknowledged at 09:39:49.9 (~3.2 s); TCP recovered on the same connection. RST at 09:42:45 = app process killed by `adb install -r`. |
| Regression (TST-06) | `python -m unittest discover -s server\tests`; `gradlew :app:testDebugUnitTest --rerun-tasks` | [auto] Python 57/57 OK; Android JVM `ProtocolTest` 7/7 and `JitterBufferTest` 10/10. |

### Defects found on the phone and fixed (TST-06)

| # | Defect | Fix | Re-verified |
|---|---|---|---|
| 1 | After a notification relaunched the task (`NEW_TASK\|CLEAR_TASK`), the old activity's late `onStop` cleared the new activity's listener; the UI stayed on the connect screen while connected | Per-instance listener with identity check plus a started-instance counter (`activityStarted/activityStopped`) | [1-phone] `am start -f 0x10008000` over a running instance: connection kept (no new client id), lobby displayed |
| 2 | `VOICE_COMMUNICATION` capture ~40 dB too quiet on the A17 | Default source `MIC`, fallback `VOICE_COMMUNICATION` | [1-phone] acoustic A/B above; owner speech pending |
| 3 | Reconnect notice always said "attempt 0" (Kotlin receiver shadowing inside `update {}`) | Local copy of the counter | [1-phone] notice showed attempts 2, 3 |
| 4 | Busy notice stayed after the channel cleared | Cleared when the roster/session shows no speaker | [1-phone] `busy_test.py` rerun |
| 5 | `FLAG_KEEP_SCREEN_ON` set on every state update, causing a window relayout each time | Flag changed only on transitions | Code review + phone runs above |

### Not verified in this checkpoint

- Owner speech captured through `MIC` (AUD-01 acceptance requires speech).
- Offline operation with the router's internet disconnected and mobile data off (TST-02).
- Microphone-permission denial path on the phone.
- Wi-Fi loss/roaming on the phone; end-to-end latency; 5 GHz; cross-router operation.
- Anything needing two or more phones (AUD-04, TST-01, TST-03 physical, SES-02 physical, FIN-03).

## Checkpoints 2–5 — server, Android client, audio, PTT, sessions, UI (2026-12-09)

All results below are agent-run on the development laptop. **At the time of this checkpoint no physical-device test had been run** (see Checkpoint 6 for later phone results): `adb devices -l` listed no device and `adb mdns services` discovered no wireless-debugging service.

| Check | Command/method | Result |
|---|---|---|
| Python server suite | `python -m unittest discover -s server\tests` (also with `PYTHONWARNINGS=default`) | [auto] **57 tests OK** in ~4 s, no warnings: protocol vectors and framing (11), hub logic (32: registry, UDP, floor, sessions, primitives), real-socket integration on loopback (11), CLI options (3) |
| LAN smoke test, three processes | `python server\main.py`; `python server\sim_client.py --server 192.168.100.46 --name Listener --group 1 --listen 5 --record …`; `python server\sim_client.py --server 192.168.100.46 --name Talker --group 1 --talk-tone 2` | [auto] Listener received burst 1: **100/100 frames**, 0 missing, 0 duplicates, 0 reordered, inter-arrival jitter 0.4 ms, RMS −15.3 dBFS (matches the 8000-amplitude test tone). Server log shows connect, UDP endpoint registration, grant, release, disconnect. Same host, so this is not a phone test. |
| Android unit tests + debug APK | `.\gradlew.bat --no-daemon --console=plain :app:testDebugUnitTest :app:assembleDebug` | `BUILD SUCCESSFUL`. JUnit XML: `ProtocolTest` 7/7, `JitterBufferTest` 10/10, 0 failures. One earlier run failed to compile a test (`JSONObject.similar` is absent from the android.jar stub used at compile time); the test was rewritten. Gradle prints a non-fatal "SDK XML version 4" toolchain warning. |
| APK metadata | `aapt dump badging app-debug.apk` (Build-Tools 36.0.0) | `com.netvoice.app`, versionCode 2, versionName 1.0.0, min SDK 26, target/compile SDK 37; permissions INTERNET, ACCESS_NETWORK_STATE, RECORD_AUDIO, ACCESS_LOCAL_NETWORK; launcher `MainActivity`. APK 922,546 bytes. |
| Physical phone | `adb devices -l`; `adb mdns services` | **Blocked**: no device available. NET-04, AUD-01/03 playback/capture, UI-01…03 remain unverified on hardware. |

## ENV-04 — protocol and scope (2026-12-09)

Baseline before changes (agent-run): `python -m unittest discover -s server\tests -v` → 1 test OK; `.\gradlew.bat --no-daemon --console=plain :app:assembleDebug` → `BUILD SUCCESSFUL` (all tasks up-to-date). ADB `devices -l` listed no attached device at that time.

| Check | Command/method | Result |
|---|---|---|
| Vector generation is deterministic | `python protocol/make_test_vectors.py` twice; SHA-256 compared | [auto] Identical (`07583673…998c`) |
| Valid vectors match their declared fields | Independent `struct` reference parser | [auto] 4/4 UDP and 2/2 TCP frames matched |
| Invalid vectors rejected for the declared reason | Same reference parser | [auto] 8/8 rejected with the expected reason |
| Tracker shape | Regex over the tracker table | [auto] 32 IDs, 32 unique, no MON IDs |
| Firewall precondition (read-only) | `Get-NetFirewallApplicationFilter` / port filters | Existing inbound Allow rules for `python313\python.exe` (TCP and UDP, Public profile). No firewall change made. |

## ENV-03

All required ENV-03 automated checks and physical-device checks below were executed. Implementation and verification remain distinct in `IMPLEMENTATION_TRACKER.md`.

## Environment prechecks

Agent-revalidated before implementation:

- Python 3.13.7 and Git 2.52.0 available.
- OpenJDK 25.0.4.1 available in Android Studio JBR.
- SDK API 37.0 and Build-Tools 36.0.0 metadata and required platform jar present.
- ADB 37.0.3 connected to the authorized Samsung A17 at `192.168.100.64:34621`.
- TShark 4.6.8 available.

See `ENVIRONMENT.md` for owner-supplied evidence and compatibility references.

## Required ENV-03 verification

| Check | Command/method | Result |
|---|---|---|
| Python entry point | `C:\Users\ronal\AppData\Local\Programs\Python\Python313\python.exe server\main.py` | Passed; printed `NetVoice server foundation ready; network services are not implemented.` and exited 0. |
| Python unit test | `python -m unittest discover -s server\tests -v` | Passed; 1 test, 0 failures. |
| Tracker shape | Python regex check of `documentation\IMPLEMENTATION_TRACKER.md` | Passed; 32 IDs, 32 unique. |
| Gradle Wrapper version | `.\gradlew.bat --version` from `android\` | Passed; Gradle 9.3.1, Launcher JVM 25.0.4.1. Wrapper distribution SHA-256 verified against the official published checksum. |
| Android dependency resolution | `.\gradlew.bat --no-daemon --console=plain :app:dependencies` | Passed; `BUILD SUCCESSFUL` (27 seconds). |
| Debug APK compilation | `.\gradlew.bat --no-daemon --console=plain :app:assembleDebug` | Passed; `BUILD SUCCESSFUL` (1 minute 9 seconds); Kotlin compile task executed. APK: `android\app\build\outputs\apk\debug\app-debug.apk` (841,688 bytes). |
| APK metadata | Build-Tools 36.0.0 `aapt dump badging <apk>` | Passed; package `com.netvoice.app`, label `NetVoice`, compile/target SDK 37, minimum SDK 26, launcher activity `MainActivity`. |
| Device endpoint revalidation | `adb devices -l`; `adb -s 192.168.100.64:34621 get-serialno`; selected-device `getprop` and `ip -4 addr show wlan0` | Passed at deployment time; selected serial connected as SM-A176B, Android 17/API 37, Wi-Fi `192.168.100.64/24`. |
| Existing package check | `adb -s 192.168.100.64:34621 shell pm path com.netvoice.app` | No package path returned (exit 1); package was not installed before deployment. |
| APK installation | `adb -s 192.168.100.64:34621 install <apk>` (no `-r`) | Passed; `Success`. No existing package data was replaced. |
| Application launch | `adb -s 192.168.100.64:34621 shell am start -W -n com.netvoice.app/.MainActivity` | Passed; status `ok`, completion reported, activity process PID 23708. `dumpsys activity` confirmed `MainActivity` resumed and focused. |
| Startup log inspection | `adb -s 192.168.100.64:34621 logcat -d --pid=23708 -t 300 -v threadtime` | Passed; no fatal exception, AndroidRuntime error, or process-death line. A non-fatal HWUI `Unknown dataspace 0` warning appeared. |
| Git root and status | `git -C C:\Users\ronal\Documents\NetVoice rev-parse --show-toplevel`; repository-scoped status/diff review | Passed; root exactly matches NetVoice workspace. No remote configured. Parent repository was not staged or committed. |

## Commands executed

- `python server\main.py`
- `python -m unittest discover -s server\tests -v`
- `.\gradlew.bat --version`
- `.\gradlew.bat --no-daemon --console=plain :app:dependencies`
- `.\gradlew.bat --no-daemon --console=plain :app:assembleDebug`
- `aapt dump badging android\app\build\outputs\apk\debug\app-debug.apk`
- `adb devices -l`
- `adb -s 192.168.100.64:34621 shell getprop ...`
- `adb -s 192.168.100.64:34621 shell pm path com.netvoice.app`
- `adb -s 192.168.100.64:34621 install android\app\build\outputs\apk\debug\app-debug.apk`
- `adb -s 192.168.100.64:34621 shell am start -W -n com.netvoice.app/.MainActivity`
- `adb -s 192.168.100.64:34621 shell dumpsys activity activities`
- `adb -s 192.168.100.64:34621 logcat -d --pid=23708 -t 300 -v threadtime`
- `git -C C:\Users\ronal\Documents\NetVoice rev-parse --show-toplevel`

The foreground activity and process launch were verified through ADB state/logs; no screenshot or visual usability review was performed. No second-phone, network, or audio behavior was tested, as those belong to later tasks.
