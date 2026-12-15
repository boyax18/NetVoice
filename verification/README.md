# NetVoice 1.5.0 (Task 2): independent verification record

This folder holds the independent security review, test and verification evidence for Task 2 (communication
encryption). It is kept separately from the implementation and from `documentation/ENCRYPTION_TRACKER.md`.
Results are submitted to the owner for integration into the official tracker.

- **Roles.** Conversation 1 implements and fixes. This record is written by Conversation 2 (verification), which does
  not change production code, `documentation/` or `release/trust/`.
- **What was tested.** Only committed snapshots, each checked out as a detached Git worktree outside the repository.
  The verifier's own virtual environment holds the hash-locked server requirements. Disposable test CAs only.
  Automated tests use ports chosen by the operating system on 127.0.0.1. Loopback TCP 6000/UDP 6001 were used only
  for captures and emulator sessions, in agreed time windows.
- **What was not touched.** The school server (192.168.3.32), production signing keys, firewall or network settings,
  and remote repositories. Nothing was pushed or published.
- **Physical phones: DEFERRED.** On 2026-12-16 the owner deferred physical-phone verification until after the 1.5.0
  release. It is recorded as **deferred, not passed**. The checklist for that later use is
  `PHYSICAL_TEST_CHECKLIST.md`.

Evidence labels: **[auto]** simulated clients or unit tests on this PC. **[emulator]** Android emulator.
**[physical]** real phones, which needs the owner (none so far). **[review]** reading code or documents; it is not
a test.

## 1. Commits verified

| Commit | Content | Verified here |
|---|---|---|
| `02352b9` | Encrypted server (TLS control, AES-256-GCM voice, protocol 2) | Server and release suites; 31 independent server security tests; packet captures; code review |
| `1afe03f` | Background Listening wake lock (BLR fix) | Android JVM suite: **2 of 104 failed** (V-01). Emulator BLR matrix on the 1.4.0-based build (`documentation/BACKGROUND_LISTENING_INVESTIGATION.md`) |
| `5eb3b00` | Encrypted Android client | Android JVM suite and debug build: **128/128 passed** (V-01 resolved) |
| `91b22ef`, `b809a80`, `80343ef` | Withdrawn keys, tracker, server console | At `80343ef`: all suites passed; the 31 security tests gave the same result as at `02352b9`; performance comparison (section 6) |
| `2af0033`, `bc166df` | I-03 (non-TLS server reported as incompatible); V-03 capture-script fix | At `bc166df` (Android identical to `2af0033` and `3a9d863`): JVM, lint and withdrawn-key build checks; **emulator verification of 1.5.0** (section 7); V-03 retest (partial, V-03a) |
| `d221b45` | V-03a (retry deleting an incomplete capture) | Retest passed (section 9) |
| `3efde22`, `3a9d863` | Deployment, cutover and rollback procedure; ENC-18 documentation | At `3a9d863` (current `main`): server and release suites, the 31 security tests; review of migration, rollback and the publication gate (section 8) |

The S-UDP-10 correction (authenticated challenge-response endpoint validation) is announced by Conversation 1 but
**not committed yet**. Everything above was measured before it. Section 10 lists what must be repeated on it.

## 2. How to reproduce

Run these from the repository root. Paths in angle brackets are local; nothing secret is passed on a command line.

```
git worktree add --detach <wt> <commit>
python -m venv <venv> && <venv>\Scripts\pip install --require-hashes -r <wt>\server\requirements.txt
<venv>\Scripts\python <wt>\server\certificates.py dev --dir <certs> --ip 127.0.0.1 --ip 10.0.2.2

# Server security (31 tests, about 100 s; free ports on 127.0.0.1 only)
<venv>\Scripts\python verification\security\server_security.py --server-dir <wt>\server --certs <certs> --out <out>

# Captures (loopback 6000/6001 must be free). Since bc166df, --ca may stand before or after the positional arguments.
<venv>\Scripts\python <wt>\protocol\capture\capture_scenario.py <wt-v1.4.0> before-v1.4.0.pcapng before.log
<venv>\Scripts\python <wt>\protocol\capture\capture_scenario.py --ca <certs>\dev-ca.pem <wt> after.pcapng after.log -- --tls-cert <certs>\server.pem --tls-key <certs>\server.key
<venv>\Scripts\python verification\captures\capture_keylog.py --server-dir <wt>\server --certs <certs> --out verification\captures
<venv>\Scripts\python verification\captures\analyze_confidentiality.py --before ... --after ... --keylog-capture ... --keylog ... --out <out>

# Performance (both servers on free ports; emulator off)
<venv>\Scripts\python verification\performance\perf_compare.py --v1-server <wt-v1.4.0>\server --v2-server <wt>\server --certs <certs> --out <out> --repeat 2
<venv>\Scripts\python verification\performance\control_rtt.py --v1-server <wt-v1.4.0>\server --v2-server <wt>\server --certs <certs> --out <out> --repeat 2

# Android (offline; debug builds only, trusting the verifier's test CA)
cd <wt>\android && gradlew.bat --offline --no-daemon -Pnetvoice.devCommCa=<pki>\ca.pem :app:testDebugUnitTest :app:lintDebug :app:assembleDebug
bash verification/emulator/build_variants.sh <wt> <pki> <apk dir> <log dir>     # normal, denied-k1, denied-ca, malformed

# Emulator (AVD on emulator-5590; loopback 6000/6001 free)
<venv>\Scripts\python verification\emulator\make_test_pki.py <pki>
set NV_WORK=<evidence dir> & set NV_APKS=<apk dir>
<venv>\Scripts\python verification\emulator\observer2.py <pki>\ca.pem %NV_WORK%\observer.log %NV_WORK%\observer.cmd Observer
<venv>\Scripts\python verification\emulator\drive.py <step> [args]     # install, bl, connect, join, home, recents, sleep, voice, invite, ...
<venv>\Scripts\python verification\emulator\identity_matrix.py --pki <pki> --server <wt>\server --old-server <wt-1.3.0>\server --published-apk netvoice-1.4.0.apk
```

`verification/lib/nv2client.py` is an independent protocol-2 client, and `nv1client.py` a protocol-1 client for the
baseline. Both were written from `protocol/README.md` and `documentation/SECURITY_ARCHITECTURE.md`, not from the
server's simulator, so a defect that the server and its simulator share is not hidden. They use Python `ssl` and
pyca/cryptography AES-GCM and implement no cryptographic primitive themselves.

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
| `80343ef` | Android JVM + debug build + lint | 132/132, lint 0 errors / 40 warnings (`results/80343ef/suites.txt`) |
| `80343ef` | Server unit tests / release tools | 140 OK / 44 OK |
| `bc166df` | Android JVM + lint + four debug variants | 132/132, lint 0 errors / 40 warnings. Withdrawn-key build: a list with a comment and a duplicate compiled exactly the k1 hash; a listed CA compiled its hash; an uppercase value stopped the build ("line 1 is not a lowercase 64-digit hexadecimal SHA-256 value") |
| `3a9d863` | Server unit tests / release tools | 140 OK / 44 OK. The Android sources are identical to `2af0033`/`bc166df` |

## 4. Server security tests [auto]

Script: `security/server_security.py`. Every server-side claim is backed by the server's own statistics counter,
read before and after each step. Full evidence: `results/02352b9/`, `results/80343ef/`, `results/3a9d863/`.

| Area | Tests | Result |
|---|---|---|
| TLS | S-TLS-01…06 | TLS 1.3 by default (TLS_AES_256_GCM_SHA384), no compression. TLS 1.2 only with ECDHE-ECDSA and AES-GCM or ChaCha20. The server refuses TLS 1.0 and 1.1 (protocol_version alert) and the CBC and NULL suites (handshake_failure). TLS 1.3 issues no session tickets. TLS 1.2 session-ID resumption does happen (a documented residual), but the resumed connection still gets a new token and new voice keys |
| No plaintext fallback | S-PT-01…08 | A protocol-1 client gets one fixed `unsupported_protocol` notice, then FIN, and no session. Non-TLS bytes are closed silently. Protocol 1 inside TLS is rejected. The first message must be `hello`. Oversized frames are refused. Handshake and `hello` timeouts are 10.0 s. The pending-connection limit and `server_full` hold, and a connected user keeps working |
| UDP integrity and replay | S-UDP-01…03, 06, 12 | REGISTER and ACK are authenticated with separate keys per direction. Replays, flipped tag or header bits, changed key ids, wrong type, version or length, and wrong magic are each dropped at the documented step. A forgery does not consume the genuine packet number. The 128-packet window holds. 3 000 forged datagrams were dropped before decryption |
| Isolation and binding | S-UDP-04, 05, 07, 08 | Audio reaches only members of the session, intact, and re-encrypted for each member: no other key opens it. A former speaker or a member of another session cannot inject audio. Private calls reach only the peer. Inner speaker id and registered endpoint are both enforced |
| Nonces and keys | S-UDP-09, 11, S-KEY-01, 02 | No (key id, packet number) pair repeats; packet numbers rise; key ids are unique. Resuming rotates the token and keys, and the old keys die. Rekey (limits lowered to 8 and 16 in-process): a wrong epoch is ignored, the downlink switches only on `voice_keys_ack`, and the old uplink key works only during the grace period. A client that never acknowledges is disconnected with `protocol_error` exactly when its downlink key reaches the limit |
| Certificates | S-CERT-01, 02 | The server refuses to start (exit 1, clear message) with an expired, not-yet-valid, non-serverAuth, IP-less or wrong-IP certificate, a mismatched key, or a non-certificate. A certificate expiring within 30 days gives a warning |

Result: **29 PASS, 0 FAIL, 2 OBSERVATION**, the same in 3 consecutive runs at `02352b9`
(`results/02352b9/stability-runs.txt`), at `80343ef` and at `3a9d863`. The two observations are documented
limitations, not defects:

- **S-UDP-10, endpoint race** (protocol/README.md §4.2). A copy of a fresh REGISTER that arrives first from another
  address moves the voice endpoint until the phone's next REGISTER (at most 5 s). The observer receives only
  datagrams that the phone's key opens, so confidentiality and integrity hold; availability is affected.
  **Owner decision 2026-12-16: to be corrected** with authenticated challenge-response endpoint validation
  (Conversation 1). Retest pending (section 10).
- **S-SES-01, no user authentication.** A connected name cannot be taken over without its token, but anyone can use
  any free name. Documented 1.5.0 limitation (SECURITY_ARCHITECTURE.md §9).

## 5. Packet captures: unencrypted 1.4.0 against encrypted 1.5.0 [auto]

All captures were made on the Npcap loopback adapter with the capture filter `tcp port 6000 or udp port 6001`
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

The V-03 retest captures at `bc166df` and `d221b45` repeat the official scenario: 0 occurrences of `"username"`,
`"Ana"`, `"type"` or `"hello"` (the 1.4.0 capture has 10, 68, 125 and 5), and 0 packets outside 6000/6001.

**Emulator, screen locked [emulator]** (`captures/emulator-locked-bc166df.pcapng`, SHA-256 `96c0db9e…a3a26362`):
the 1.5.0 app with Background Listening on, screen off in forced Doze, receiving a 3 s burst. Its TCP flow carried
only TLS application-data records (12); its UDP flow carried 146 voice datagrams of 686 B, 5 REGISTER keepalives of
32 B and 5 acknowledgements of 40 B, all starting `4e 56 02` (protocol 2). 0 plaintext markers. (The app counted
150 received; the loopback capture missed 4.)

This confirms that voice is protected by AES-256-GCM with keys that travel only inside TLS. It also confirms the
documented residuals (SECURITY_ARCHITECTURE.md §9):

- **Not end-to-end.** The server holds every key and re-encrypts voice for each listener (S-UDP-05).
- **Metadata stays visible.** IP addresses, ports, timing, sizes and key ids can be seen.
- **TLS 1.2 shows the server certificate.** It is visible in the clear on the TLS 1.2 connection, as documented.

## 6. Performance, 1.4.0 against 1.5.0 (ENC-14) [auto]

**Conditions.** One Windows 11 PC, loopback only, emulator off. Python simulated clients
(`performance/perf_compare.py`, `performance/control_rtt.py`). 1.4.0 server `478c0c1`; 1.5.0 server `80343ef`,
whose `server/` and `protocol/README.md` are identical to `3a9d863`. Both servers ran with the same groups and
limits. Two runs each; both values are shown. Raw results: `results/performance/80343ef/`.

**These numbers were measured before the S-UDP-10 correction.** That correction changes UDP endpoint
registration on both sides, so every measurement below must be repeated on the corrected commit (section 10).

| Measure | 1.4.0 | 1.5.0 | Difference |
|---|---|---|---|
| TLS handshake, median (p95) | none | 2.36 / 2.38 ms (3.32 / 3.78); synchronous probe 3.90 / 3.03 ms | +2–4 ms per connection |
| `hello` → `welcome`, median, synchronous probe | 1.47 / 1.46 ms | 1.07 / 0.99 ms | none measurable |
| `talk_request` → `talk_granted`, median (p95), synchronous probe | 1.13 / 0.92 ms (2.33 / 1.89) | 1.66 / 1.54 ms (2.95 / 2.86) | about +0.6 ms |
| Voice 1→1, 500 frames: one-way latency median (p95) | 0.52 / 0.69 ms (1.06 / 1.31) | 0.53 / 0.68 ms (0.71 / 1.16) | none measurable |
| Voice 1→1: RFC 3550 jitter | 0.21 / 0.30 ms | 0.17 / 0.28 ms | none measurable |
| Loss, every phase (1→1, fan-out 10 and 40, 3 groups × 10) | 0 of 20 500 per run; all intact | 0 of 20 500 per run; all intact | none |
| Fan-out to 40 listeners: latency median (p95) | 1.08 / 1.16 ms (1.88 / 2.42) | 1.63 / 1.43 ms (4.03 / 2.85) | about +0.3–0.5 ms median |
| 3 groups × (1 speaker + 10 listeners) at once: latency median (p95) | 0.57 / 0.47 ms (0.86 / 1.14) | 0.68 / 0.65 ms (1.20 / 1.40) | about +0.1–0.2 ms |
| Server CPU per forwarded datagram, fan-out 40 (10 000 deliveries) | 46.9 / 37.5 µs | 53.1 / 46.9 µs | about +15–25 % |
| Server CPU per forwarded datagram, 3 × 10 concurrent (7 500) | 41.7 / 62.5 µs | 60.4 / 66.7 µs | within the timer resolution |
| Server working set: idle / peak | 26.7 / 33.0–33.8 MB | 33.6–33.7 / 40.9–42.2 MB | about +7–8 MB |
| Voice datagram size / UDP payload per stream at 50 packets/s | 660 B / 33.0 kB/s | 686 B / 34.3 kB/s | +26 B (+3.9 %) |
| Control traffic, official scenario (section 5) | 32 855 B | 42 465 B | +29 % (TLS handshakes, record overhead) |

**Limitations.**

- Loopback on one PC: no Wi-Fi, no phone, no radio delay or loss. The absolute numbers say nothing about phone
  latency; the differences show the cost of the encryption in the server and the protocol.
- Windows reports process CPU time in 15.6 ms steps, so CPU per delivery carries an error of about ±1.6 µs at
  10 000 deliveries and ±6 µs at 2 500. Only the fan-out-40 figure is precise enough to compare.
- `perf_compare.py`'s own protocol-2 client polls TLS in 10 ms steps under a lock (OpenSSL allows only one thread
  per SSL object). That inflated its 1.5.0 `hello` (about 20 ms) and push-to-talk (7–12 ms) results; those two
  rows are a harness artefact and are replaced by the synchronous probe `control_rtt.py`, which uses the same
  blocking client for both versions.
- The client's CA loading is inside the synchronous probe's "total" connection time, so the total is not reported.
- Two runs per version. No result is a pass or fail on its own: the tracker has no ENC-14 threshold yet.

**Suggested ENC-14 thresholds for the owner** (verifier input, from these measurements on loopback):
loss 0 in every phase; added one-way voice latency ≤ 1 ms median; TLS handshake ≤ 50 ms p95; UDP voice overhead
≤ 5 %; server CPU per forwarded datagram ≤ 1.5 × 1.4.0; server memory ≤ 2 × 1.4.0. The 1.5.0 build meets all of
them as measured here.

## 7. Emulator verification of 1.5.0 [emulator]

Setup: AVD `Medium_Phone_API_37.0` (Android 17, API 37) on `emulator-5590`. The app was the `bc166df` debug build
(versionCode 12), trusting the verifier's disposable test CA (`emulator/make_test_pki.py`). The server was `bc166df`
on 127.0.0.1:6000/6001 (the emulator reaches it as 10.0.2.2) with a test certificate. A protocol-2 simulated second
user (`emulator/observer2.py`) logged the People list and audio, and sent calls and 3 s bursts (150 frames). The
driver was `emulator/drive.py`. **No result here is physical.**

### 7.1 Server identity and compatibility (`emulator/identity_matrix.py`)

Method: the app first connects to the genuine server (k2 certificate). Then the server is replaced on the same
ports by the bad endpoint, and the app reconnects by itself. TCP attempts are counted for 30 s; then Connect is
pressed once.

| Case | App build | Message shown | Attempts (auto / manual) | Bytes after handshake |
|---|---|---|---|---|
| Expired certificate | normal | "…its certificate has expired, or this phone's date and time are wrong…" | 1 / +1 | 0 |
| Not yet valid | normal | "…its certificate is not valid yet (check this phone's date and time)…" | 1 / +1 | 0 |
| Wrong IP (10.0.2.99) | normal | "…its certificate is not issued for the address 10.0.2.2…" | 1 / +1 | 0 |
| No EKU extension | normal | "…its certificate is not a NetVoice server certificate…" | 1 / +1 | 0 |
| clientAuth-only EKU | normal | "…it is not a trusted NetVoice server…" (V-04) | 1 / +1 | 0 |
| Certificate from another CA | normal | "…it is not a trusted NetVoice server…" | 1 / +1 | 0 |
| Withdrawn key, certificate k1-a | denied-k1 | "…its key has been withdrawn by the NetVoice administrator…" | 1 / +1 | none (handshake failed) |
| Withdrawn key, other certificate k1-b | denied-k1 | the same | 1 / +1 | none |
| Withdrawn CA, genuine server | denied-ca | "…this NetVoice build has no trusted server certificate authority…" | 1 (fresh connect; no retry in 30 s) | none |
| Positive control: k1-a on the normal build | normal | "● Secure connection established"; one connection, kept | 1 | — |
| Server 1.3.0 (unencrypted) | normal | "Incompatible server version: the server at 10.0.2.2 does not use the encrypted protocol of NetVoice 1.5.0…" (I-03 confirmed) | 1 / +1 | — |
| Published 1.4.0 app (`8547943a…`) against server 1.5.0 | 1.4.0 | "This app version does not match the server version."; server `legacy_protocol_rejected` 1 | 1; no retry in 30 s | — |

Every identity message ends with "Your username was not sent", and no server log showed a `connected as` line for
a failed case. After each failure the listening service had stopped (`service=absent`). In the cases still in
the device's wake-lock history (withdrawn key, withdrawn CA, no EKU extension), the lock was released within 0.5 s
of being acquired for the failed attempt.

### 7.2 Communication

| Check | Result |
|---|---|
| Secure connection | TLS 1.3; "● Secure connection established", "Phone · server 10.0.2.2 · TLS 1.3", "Encrypted voice link ready" |
| Group voice to the phone | 150/150 frames in every burst where the phone shared the speaker's session |
| Phone push-to-talk, floor control | The phone held PTT 4 s: 197 frames sent, 197 accepted by the server, 197 opened by the observer. The observer's request during that burst got `talk_denied` `busy`. RECORD_AUDIO ran 3.999 s, only while the button was held |
| Invitation and private call | Invitation while in a channel → Accept → private session 1000; 150/150 frames |
| Session switching and isolation | General → Staff seen by the observer; observer speaking in General → phone in Staff received 0; both in Staff → 150/150 |
| Reconnection after server restart | 15 s outage: "Reconnecting… (attempt 5)"; reconnected about 1 s after the restart, back in Staff, 150/150 |
| Wi-Fi off 14 s / on | Removed from the People list after 14 s; back 4 s after Wi-Fi returned, in its channel; 150/150 |

### 7.3 Background Listening gate on 1.5.0 (BLR criteria, `ENCRYPTION_TRACKER.md`)

| Criterion | Check | Result |
|---|---|---|
| 1 | Home 60 s; recent-app dismissal 60 s; screen off with forced deep Doze 60 s | Stayed in the People list throughout; 150/150 frames after each; the service stayed foreground after the task was removed |
| 1 | Extended: screen off with forced Doze, 10 min 40 s, a burst every 150 s | Never left the People list; 4 × 150/150 frames |
| 1 | Invitation with the app behind Home | Notification "Observer invites you to a private call"; Accept from the shade started the call |
| 1 | Notifications denied, then connected and sent Home | Stayed visible 60 s; 150/150 frames; the invitation reached the app (shown in the app, no notification, as expected without the permission) |
| 2 | Wake lock | `PARTIAL_WAKE_LOCK 'NetVoice:BackgroundListening'` held while listening (Home, recents, Doze). Released on Disconnect, on switching Background Listening OFF while connected (the connection stayed up in the foreground), and after the identity failures in 7.1 |
| 3 | One unbroken connection | One `connected as 'Phone'` at 00:30:14, no disconnect or reconnect through Home, recents, Doze and the 10 min run (until 00:46:39); voice endpoint unchanged |
| 4 | Encrypted while locked | Capture in section 5: TLS only, protocol-2 datagrams only, no plaintext |
| 5 | Battery | Not measurable on an emulator. Process CPU over the 640 s run: 2.13 s (about 0.3 % of one core, including 600 received frames); memory 59.9 → 56.3 MB PSS, threads 48 → 49, file descriptors 142 → 147 |
| 6 | Force-stop, Disconnect, Wi-Fi loss | Removed within 1 s, at once (service stopped, wake lock released), and after 14 s respectively |
| 6 | Microphone | Never active in the background: no recording entries at any background check; RECORD_AUDIO ran only during the held PTT |
| — | Switch OFF, then Home | Removed at once (`bye`), as designed: the original 1.4.0 symptom after the reinstall reset the switch |

Revoking the Notifications permission while connected makes Android kill the process, which removes the user;
that is the operating system's normal behaviour, not the regression.

**Observation (minor, not 1.5.0-specific).** The incoming-invitation banner says "The invitation expires after
29 s." while about 13 s remained. It shows the invitation's total timeout as a fixed sentence (unchanged since
`d6f59a1`, 1.2.0); it is not a countdown. The banner was replaced by "You missed a private call invitation" when
the server expired it.

## 8. Reviews [review]

### 8.1 Android client at `80343ef` (unchanged at `3a9d863`)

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

### 8.2 Migration, rollback and publication gate at `3a9d863`

- `DEPLOYMENT.md` §5 has a compatibility matrix that matches the emulator results in 7.1 (1.5.0 app with server
  1.3.0: "Incompatible server version"; 1.4.0 app with server 1.5.0: the version message, no retry).
- **Premature publication is explicitly not acceptable.** DEPLOYMENT.md §5 ("Publishing 1.5.0 before the server is
  upgraded is not an acceptable deployment strategy"), RELEASE.md (1.5.0 section: "Do not publish 1.5.0, push its
  tag or upload its assets until the school server runs 1.5.0 and has passed its post-deployment checks"), the plan
  `release/plans/1.5.0.json` and the recovery table all say so. The reason holds technically: the 1.4.0 updater
  would offer 1.5.0, an updated phone cannot use server 1.3.0 (7.1), and Android cannot downgrade.
- The gate is procedural, not technical: nothing in the tools stops the owner from publishing. Supporting facts:
  the 1.5.0 candidate builds into the ignored `release/candidate/1.5.0` (`git check-ignore` confirms), and the
  committed offline copy `release/netvoice.apk` is still 1.4.0 (`8547943a…`, `release/SHA256SUMS.txt`).
- Rollback: before publication, back to the saved 1.3.0 server; after publication, only forward (another 1.5.0
  server build or a new certificate; app fixes by a higher versionCode with the same key). Consistent with the
  no-plaintext-fallback rule.
- No 1.5.0 release artifact exists yet (no Communication CA, no candidate), so release artifacts are not verified.

## 9. Findings (failure report format)

### V-01: Android JVM tests fail at `02352b9` and `1afe03f`. Severity: Medium (build and CI). Status: resolved in `5eb3b00`
- **Affected commits:** `02352b9`, `1afe03f`. **Files:** `protocol/test_vectors.json`,
  `android/app/src/test/java/com/netvoice/app/ProtocolTest.kt`.
- **Expected:** every commit on `main` passes the Android JVM suite (CI runs it).
- **Actual:** `validUdpVectorsDecodeAndReencodeExactly` fails (`JSONObject["udp_valid"] not found`), and
  `invalidUdpVectorsAreRejectedWithReason` fails (`protocol1_register accepted`): 2 of 104 tests.
- **Cause:** `02352b9` changed the shared test vectors to protocol 2 before the Android client was converted.
- **Correction:** `5eb3b00` converts the client and replaces those tests. Do not push or tag `02352b9` or `1afe03f`
  on their own.
- **Retest:** done. At `5eb3b00`, 128/128 passed and the build succeeded [auto].

### V-02: record correction for `1afe03f`
That commit message says "104 JVM tests pass". That was measured on `8b58a40` with the patch applied, not on the
committed tree; at `1afe03f`, 2 of 104 fail (V-01). History is not rewritten. This record is the correction.

### V-03 / V-03a: `protocol/capture/capture_scenario.py`. Severity: Low (test tooling). Status: resolved in `d221b45`
- **V-03 (`02352b9`):** the documented `--ca` position after the positional arguments was passed to the server,
  which exited; tshark then kept recording for 45 s. Fixed in `bc166df` (server arguments only after `--`,
  busy-port refusal, tshark stopped on failure).
- **V-03a (`bc166df`):** on failure, deleting the partial capture raised `PermissionError [WinError 32]` in 7 of 10
  runs because tshark's dumpcap child still held the file; a traceback replaced the message and the file (the
  script's own SYN probe) was left. Fixed in `d221b45` (retried deletion).
- **Retest at `d221b45`:** failure path 10/10 (file deleted, message printed, original error kept, no traceback, no
  capture process left, about 2 s each); both `--ca` positions give complete captures (5/5 simulated users,
  0 packets outside 6000/6001); the busy-port refusal starts no capture [auto].

### V-04: a clientAuth-only certificate gets the generic identity message. Severity: Low (message accuracy). Status: open, reported
- **Affected:** `bc166df` (= `3a9d863`), `android/.../net/SecureChannel.kt` (`check`: `base.checkServerTrusted`
  before `ServerIdentity.problem`).
- **Expected:** a server certificate without the serverAuth extended key usage gets "its certificate is not a
  NetVoice server certificate" (IdentityProblem.NOT_A_SERVER_CERTIFICATE).
- **Actual:** with an EKU of clientAuth only, Android's platform trust manager rejects the chain first, and the app
  shows "it is not a trusted NetVoice server". The specific message appears only when the EKU extension is absent.
  Security is unaffected: one attempt, nothing sent.
- **Reproduce:** `identity_matrix.py --cases noeku,noekuext`.
- **Recommended correction:** classify the platform's EKU failure as NOT_A_SERVER_CERTIFICATE, or accept and
  document it. **Retest:** the same two cases.

### Test-harness notes (not product findings)
- S-TLS-06 once failed because the verifier's client used one `SSLSocket` from two threads; `lib/nv2client.py`
  now serialises all TLS I/O.
- `perf_compare.py`'s TLS client inflated protocol-2 control round trips (section 6); `control_rtt.py` replaces
  those rows.
- `identity_matrix.py`: a first run counted the readiness probe as an attempt and judged the genuine connection
  from a stale observer log; a later run had a forwarder with a 5 s read timeout that cut idle connections. All
  three were fixed and the affected cases re-run; the results in 7.1 are from the corrected runs.
- `observer2.py` once replayed earlier commands after a restart; it now runs only commands appended after start-up.

## 10. Progress and blockers (verification only; the official tracker is `documentation/ENCRYPTION_TRACKER.md`)

| Category | Status |
|---|---|
| Automated | Done for every commit up to `3a9d863` (section 3) |
| Security | Server: 31 tests, 29 pass and 2 documented observations, at `02352b9`, `80343ef`, `3a9d863`. Captures and decryption proof done. Android identity and compatibility on the emulator done (7.1). **Pending: the S-UDP-10 correction** |
| Emulator | 1.5.0 done: identity, compatibility, communication, BLR (section 7). **Pending: smoke on the corrected commit** |
| Performance | Measured (section 6). **Pending: repeat on the corrected commit**; thresholds are an owner decision |
| Background Listening | Emulator: every criterion except battery (not measurable) passed on 1.5.0. Physical: deferred |
| Physical | **Deferred by the owner until after the 1.5.0 release; not passed.** Checklist: `PHYSICAL_TEST_CHECKLIST.md` |
| Release artifacts | Not available (no Communication CA, no 1.5.0 candidate) |

**To repeat on the S-UDP-10 correction commit:** server unit tests, release tools, Android JVM and lint, the server
security suite with new tests for the challenge-response (a copied REGISTER from another address must not move
the endpoint; a replayed or forged challenge response must be refused; audio keeps flowing to the genuine
endpoint during validation), the capture analysis of the new messages, `perf_compare.py` and `control_rtt.py`,
and an emulator voice, reconnection and Background Listening smoke.
