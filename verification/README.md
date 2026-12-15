# NetVoice 1.5.0 (Task 2): independent verification record

This folder holds the independent security review, test and verification evidence for Task 2 (communication
encryption). It is kept separately from the implementation and from `documentation/ENCRYPTION_TRACKER.md`.
Results are submitted to the owner for integration into the official tracker.

- **Roles.** Conversation 1 implements and fixes. This record is written by Conversation 2 (verification), which does
  not change production code, `documentation/` or `release/trust/`.
- **What was tested.** Only committed snapshots, each checked out as a detached Git worktree outside the repository.
  The verifier's own virtual environment holds the hash-locked server requirements. The tests used a disposable
  development CA and ports chosen by the operating system on 127.0.0.1. Loopback TCP 6000/UDP 6001 were used only
  for the packet captures, in an agreed time window.
- **What was not touched.** The school server (192.168.3.32), production signing keys, firewall or network settings,
  and remote repositories. Nothing was pushed or published.

Evidence labels: **[auto]** simulated clients or unit tests on this PC. **[emulator]** Android emulator.
**[physical]** real phones, which needs the owner. **[review]** reading the code; it is not a test.

## 1. Commits verified

| Commit | Content | Verified here |
|---|---|---|
| `02352b9` | Encrypted server (TLS control, AES-256-GCM voice, protocol 2) | Server and release suites; 31 independent server security tests; packet captures; code review |
| `1afe03f` | Background Listening wake lock (BLR fix) | Android JVM suite: **2 of 104 failed** (V-01). Emulator BLR matrix on the 1.4.0-based build, see `documentation/BACKGROUND_LISTENING_INVESTIGATION.md` |
| `5eb3b00` | Encrypted Android client | Android JVM suite and debug build with the verifier's CA: **128/128 passed** (V-01 resolved) |
| `91b22ef`, `b809a80`, `80343ef` | Withdrawn keys, tracker, server console | At `80343ef`: all suites passed; the same 31 server security tests gave the same result as at `02352b9`. The withdrawn-key retest on the emulator is pending |

## 2. How to reproduce

Run these from the repository root. Paths in angle brackets are local; nothing secret is passed on a command line.

```
git worktree add --detach <wt> <commit>
python -m venv <venv> && <venv>\Scripts\pip install --require-hashes -r <wt>\server\requirements.txt
<venv>\Scripts\python <wt>\server\certificates.py dev --dir <certs> --ip 127.0.0.1 --ip 10.0.2.2

# Server security (31 tests, about 100 s; free ports on 127.0.0.1 only)
<venv>\Scripts\python verification\security\server_security.py --server-dir <wt>\server --certs <certs> --out <out>

# Captures (loopback 6000/6001 must be free). The official scenario needs --ca BEFORE the positional arguments (V-03).
<venv>\Scripts\python <wt-02352b9>\protocol\capture\capture_scenario.py <wt-v1.4.0> before-v1.4.0.pcapng before.log
<venv>\Scripts\python <wt-02352b9>\protocol\capture\capture_scenario.py --ca <certs>\dev-ca.pem <wt-02352b9> after-02352b9.pcapng after.log -- --tls-cert <certs>\server.pem --tls-key <certs>\server.key
<venv>\Scripts\python verification\captures\capture_keylog.py --server-dir <wt-02352b9>\server --certs <certs> --out verification\captures
<venv>\Scripts\python verification\captures\analyze_confidentiality.py --before ... --after ... --keylog-capture ... --keylog ... --out <out>

# Android (offline, verifier's CA; debug builds only)
cd <wt>\android && gradlew.bat --offline --no-daemon -Pnetvoice.devCommCa=<certs>\dev-ca.pem :app:testDebugUnitTest :app:assembleDebug
```

`verification/lib/nv2client.py` is an independent protocol-2 client. It was written only from `protocol/README.md`
and `documentation/SECURITY_ARCHITECTURE.md`, not from the server's simulator, so a defect that the server and its
simulator share is not hidden. It uses Python `ssl` and pyca/cryptography AES-GCM and implements no cryptographic
primitive itself.

Captures, TLS key logs and raw logs are kept out of Git (`verification/.gitignore`). Their SHA-256 values are in
`results/wireshark/SHA256SUMS`.

## 3. Automated suites [auto]

| Commit | Suite | Result |
|---|---|---|
| `02352b9` | Server unit tests (`unittest discover -s server/tests`) | 138 OK |
| `02352b9` | Release tools (`release/tools/tests`) | 40 OK |
| `02352b9` | `protocol/make_test_vectors.py` regenerated `test_vectors.json` | byte-identical (deterministic) |
| `1afe03f` | Android JVM + debug build | **FAILED: 2 of 104** (V-01) |
| `5eb3b00` | Android JVM + debug build | 128/128, BUILD SUCCESSFUL (`results/android/jvm-5eb3b00.txt`) |
| `80343ef` | Android JVM + debug build + lint | 132/132, BUILD SUCCESSFUL, lint 0 errors / 40 warnings (`results/80343ef/suites.txt`) |
| `80343ef` | Server unit tests / release tools | 140 OK / 44 OK |

## 4. Server security tests at `02352b9` [auto]

Script: `security/server_security.py`. Every server-side claim is backed by the server's own statistics counter,
read before and after each step. Full evidence: `results/02352b9/server-security-results.txt`.

| Area | Tests | Result |
|---|---|---|
| TLS | S-TLS-01…06 | TLS 1.3 by default (TLS_AES_256_GCM_SHA384), no compression. TLS 1.2 only with ECDHE-ECDSA and AES-GCM or ChaCha20. The server refuses TLS 1.0 and 1.1 (protocol_version alert) and the CBC and NULL suites (handshake_failure). TLS 1.3 issues no session tickets. TLS 1.2 session-ID resumption does happen (a documented residual), but the resumed connection still gets a new token and new voice keys |
| No plaintext fallback | S-PT-01…08 | A protocol-1 client gets one fixed `unsupported_protocol` notice, then FIN, and no session. Non-TLS bytes are closed silently. Protocol 1 inside TLS is rejected. The first message must be `hello`. Oversized frames are refused. Handshake and `hello` timeouts are 10.0 s. The pending-connection limit and `server_full` hold, and a connected user keeps working |
| UDP integrity and replay | S-UDP-01…03, 06, 12 | REGISTER and ACK are authenticated with separate keys per direction. Replays, flipped tag or header bits, changed key ids, wrong type, version or length, and wrong magic are each dropped at the documented step. A forgery does not consume the genuine packet number. The 128-packet window holds. 3 000 forged datagrams were dropped before decryption |
| Isolation and binding | S-UDP-04, 05, 07, 08 | Audio reaches only members of the session, intact, and re-encrypted for each member: no other key opens it. A former speaker or a member of another session cannot inject audio. Private calls reach only the peer. Inner speaker id and registered endpoint are both enforced |
| Nonces and keys | S-UDP-09, 11, S-KEY-01, 02 | No (key id, packet number) pair repeats; packet numbers rise; key ids are unique. Resuming rotates the token and keys, and the old keys die. Rekey (limits lowered to 8 and 16 in-process): a wrong epoch is ignored, the downlink switches only on `voice_keys_ack`, and the old uplink key works only during the grace period. A client that never acknowledges is disconnected with `protocol_error` exactly when its downlink key reaches the limit |
| Certificates | S-CERT-01, 02 | The server refuses to start (exit 1, clear message) with an expired, not-yet-valid, non-serverAuth, IP-less or wrong-IP certificate, a mismatched key, or a non-certificate. A certificate expiring within 30 days gives a warning |

Result: **29 PASS, 0 FAIL, 2 OBSERVATION**. The result was the same in 3 consecutive runs at `02352b9`
(`results/02352b9/stability-runs.txt`) and at `80343ef` (`results/80343ef/`). The two observations are documented
limitations; they are not defects:

- **S-UDP-10, endpoint race** (protocol/README.md §4.2). A copy of a fresh REGISTER that arrives first from another
  address moves the voice endpoint until the phone's next REGISTER (at most 5 s). The observer receives only
  datagrams that the phone's key opens, so confidentiality and integrity hold; availability is affected.
- **S-SES-01, no user authentication.** A connected name cannot be taken over without its token, but anyone can use
  any free name.

## 5. Packet captures: unencrypted 1.4.0 against encrypted 1.5.0 [auto]

All three captures were made on the Npcap loopback adapter with the capture filter `tcp port 6000 or udp port 6001`
and analysed with the display filter `tcp.port == 6000 or udp.port == 6001` (tshark 4.6.8). The first two use the
identical official scenario (5 simulated users, 2 s group tone, a 1 s private call after an invitation).
Analysis: `captures/analyze_confidentiality.py`; output: `results/wireshark/capture-analysis.json`.

| Measure | 1.4.0 (`478c0c1`) | 1.5.0 (`02352b9`) |
|---|---|---|
| Readable JSON control messages | all of them: 15 message types (hello, welcome, roster, session, invite, call_accept…) | 0 |
| Usernames found in the bytes (JSON-quoted) | 279 (e.g. "Ana" 68 times) | 0 |
| Session tokens / UDP tokens readable | 5 / 5 | 0 / 0 |
| Voice datagrams carrying the 440 Hz tone in clear | 400 of 400 | 0 of 400 (largest tone share 0.038; the tone gives about 1.0) |
| Voice header fields readable | speaker, session, burst, sequence | only type, key id, packet number |
| TCP connections starting with a TLS handshake | none | 5 of 5, all TLS 1.3 / TLS_AES_256_GCM_SHA384 |
| (key id, packet number) repeats | not applicable | 0 of 410 |
| Bytes on the wire for the scenario | 322 351 | 343 713 (+6.6 %) |
| UDP payload (400 voice + 10 registration datagrams) | 264 240 (voice 660 B) | 274 760 (voice 686 B, +3.9 %) |
| TCP payload | 32 855 | 42 465 (+29 %: TLS handshakes and record overhead) |

Unreadable bytes alone do not prove encryption, so a third, key-logged capture proves what the ciphertext is. Two
TLS 1.3 clients and one TLS 1.2 client took part, and 50 known tone frames were sent:

- **Without the clients' TLS secrets**, tshark decrypts 0 bytes and the known-plaintext search finds nothing.
- **With the TLS secrets**, the decrypted streams show all 3 `hello` and 3 `welcome` messages. The `welcome`
  messages hold the AES-256-GCM voice keys.
- **With those keys**, all 106 captured UDP datagrams authenticate and decrypt. 50 of 50 uplink frames and 50 of 50
  downlink frames equal the tone that was sent, byte for byte.
- **Negative controls:** the wrong key opens 0 of 50 datagrams, and flipping one ciphertext bit leaves 0 of 50
  decryptable.

This confirms that voice is protected by AES-256-GCM with keys that travel only inside TLS. It also confirms the
documented residuals (SECURITY_ARCHITECTURE.md §10):

- **Not end-to-end.** The server holds every key and re-encrypts voice for each listener (S-UDP-05).
- **Metadata stays visible.** IP addresses, ports, timing, sizes and key ids can be seen.
- **TLS 1.2 shows the server certificate.** It is visible in the clear on the TLS 1.2 connection, as documented.

Compatibility check: a 1.4.0 server answers a TLS ClientHello with the plaintext frame
`{"type":"error","code":"frame_too_large",…}` and closes, so a TLS client fails at once with
`WRONG_VERSION_NUMBER`. The Android client classifies that text as INCOMPATIBLE and does not retry. The emulator
check is in section 8.

## 6. Code review notes, Android client at `80343ef` [review]

- **`net/SecureChannel.kt`: trust and identity.**
  - Trust comes only from the compiled Communication CA certificates; no system or user CAs.
  - Each connection uses a new SSLContext, so there is no session reuse.
  - Only TLS 1.3 and 1.2 with AEAD suites are allowed, and the negotiated protocol and suite are re-checked
    after the handshake.
  - Certificate checks run in this order: validity first (so an expired certificate or wrong clock is reported as
    such), then PKIX, then serverAuth, not-a-CA, and an exact IPv4 iPAddress subjectAltName. The common name is not
    used.
  - The identity checks run again on the established session.
  - Withdrawn keys are refused as the server key, and a withdrawn CA is dropped from the anchors. The generated CA
    has `pathLenConstraint 0` (`server/netvoice/pki.py`), so leaf plus anchor covers every valid chain.
  - Every failure throws an exception and closes the socket; there is no plaintext path.
- **`protocol/VoiceCrypto.kt`: voice crypto.**
  - The nonce is the IV XOR the packet number. The packet number is consumed before sealing.
  - Checks run in this order: limit, replay, authentication, then the replay window is marked. Authentication
    failures do not move the window.
  - Rekeys accept only epoch + 1. The previous downlink key is kept for datagrams in flight.
- **`net/VoiceSocket.kt`: datagram source.** Datagrams are accepted only from the server's address and UDP port,
  then key, limit, replay and authentication are checked.

## 7. Findings (failure report format)

### V-01: Android JVM tests fail at `02352b9` and `1afe03f`. Severity: Medium (build and CI). Status: resolved in `5eb3b00`
- **Affected commits:** `02352b9`, `1afe03f`. **Files:** `protocol/test_vectors.json`,
  `android/app/src/test/java/com/netvoice/app/ProtocolTest.kt`.
- **Expected:** every commit on `main` passes the Android JVM suite (CI runs it).
- **Actual:** `validUdpVectorsDecodeAndReencodeExactly` fails (`JSONObject["udp_valid"] not found`), and
  `invalidUdpVectorsAreRejectedWithReason` fails (`protocol1_register accepted`): 2 of 104 tests.
- **Cause:** `02352b9` changed the shared test vectors to protocol 2 before the Android client was converted.
- **Reproduce:** at `1afe03f`, run `gradlew.bat --offline --no-daemon :app:testDebugUnitTest`.
- **Correction:** `5eb3b00` converts the client and replaces those tests. Do not push or tag `02352b9` or `1afe03f`
  on their own.
- **Retest:** done. At `5eb3b00`, 128/128 passed and the build succeeded [auto].

### V-02: record correction for `1afe03f`
That commit message says "104 JVM tests pass". That was measured on `8b58a40` with the patch applied, not on the
committed tree; at `1afe03f`, 2 of 104 fail (V-01). History is not rewritten. This record is the correction.

### V-03: the documented usage of `protocol/capture/capture_scenario.py` fails. Severity: Low (test tooling). Status: open
- **Affected commit:** `02352b9` (unchanged since). **File:** `protocol/capture/capture_scenario.py`.
- **Expected:** the protocol-2 usage in its docstring (`… after.pcapng server.log --ca dev-ca.pem -- --tls-cert …`)
  produces a capture.
- **Actual:**
  - `argparse.REMAINDER` also takes `--ca …`, so the server fails with
    `unrecognized arguments: --ca`, and the script exits with "port 6000 not open".
  - That exit leaves tshark running for its full 45 s, so the capture file also records whatever uses
    6000/6001 next. Here it recorded the next scenario, and the file was discarded.
- **Workaround:** put `--ca <file>` before the positional arguments.
- **Recommended correction:**
  - Document (or enforce) `--ca` before the positional arguments, or parse the server arguments only after `--`.
  - Stop tshark in a `finally` block when the scenario fails.
- **Retest:** run the documented command and confirm a clean capture, and that a failing server leaves no tshark
  running.

### Test-harness note (not a product finding)
In one run, S-TLS-06 failed once. The server log showed that the verifier's own client sent a TLS alert right after
`welcome`. The cause was the verifier's client using one Python `SSLSocket` from a reader thread and a writer
thread at the same time, which OpenSSL does not support. The server behaved correctly: it closed the connection.
`lib/nv2client.py` now serialises all TLS I/O. Every re-run reported in section 4 was made with that fix.

## 8. Progress (verification only; the official tracker is `documentation/ENCRYPTION_TRACKER.md`)

| Category | Status |
|---|---|
| Automated | `02352b9`: server and release suites. `1afe03f`: Android JVM suite failed (V-01). `5eb3b00`: Android passed. `80343ef`: Android, lint, server and release all passed |
| Security | Server: 31 tests at `02352b9` (3 runs) and at `80343ef`, each 29 pass and 2 documented observations; captures and decryption proof done; Android code review done. Pending: withdrawn key and CA on the emulator (`91b22ef`); wrong CA, wrong IP and expired certificate on the emulator |
| Emulator | 1.5.0: not started (the emulator was allocated to Conversation 1's smoke test) |
| Physical | 0, needs the owner and phones |
| Performance | Bandwidth only (section 5). Pending: handshake time, PTT response, latency and jitter, CPU and memory, concurrency |
| Background Listening | 1.4.0 with the fix: emulator matrix done (see the investigation record). On 1.5.0: not started. Physical: 0 of 9 |
| Blockers | None for automated or emulator work. Physical verification needs the owner |
