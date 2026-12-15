# NetVoice 1.5.0 communication security architecture (ENC-02)

**Status: approved by the owner on 2026-12-15** (decisions D1–D5 in section 10, as proposed). This is the normative security design; `protocol/README.md` holds the protocol-2 wire format. Implementation status is tracked in `ENCRYPTION_TRACKER.md`.

## 1. Current state (verified at `478c0c1`)

| Item | Protocol 1 (server 1.3.0, app 1.4.0) |
|---|---|
| Control | TCP 6000, 4-byte length + UTF-8 JSON, **plaintext** |
| Voice | UDP 6001, 20-byte cleartext header + 640 bytes PCM, **plaintext** |
| Server role | Authoritative for users, sessions, speaking floor and forwarding. Forwards each accepted AUDIO datagram **unchanged** to the other members. It does not mix audio |
| Credentials | `session_token` (128-bit, used as the reconnect `resume_token`) and `udp_token` (64-bit, proves UDP endpoint ownership). Both are bearer tokens sent in the clear |
| User identity | Self-chosen username, unique per server. No accounts, passwords or user authentication |

Baseline capture (`documentation/evidence/ENC-13/baseline-protocol1-analysis.txt`, loopback, simulated clients that implement the 1.4.0 app's protocol 1):

- 127 of 127 control messages readable, including 5 usernames, 5 `session_token` and 5 `udp_token` values, rosters, invitations and floor grants.
- 5 of 5 UDP REGISTER datagrams carry the `udp_token` read from the matching `welcome`.
- 400 of 400 audio datagrams carry the 440 Hz test tone as directly playable PCM.

Consequences today: anyone who can capture LAN traffic can listen to every conversation and read the roster. With a captured `udp_token` they can re-register another user's voice endpoint (diverting that user's audio to themselves). With a captured `session_token` they can take over that user's name on reconnection. Wi-Fi encryption does not prevent this on a shared-password (WPA2/WPA3-Personal) network whose password every student knows, and it does nothing on the wired side of the router.

## 2. Assets

| Asset | Why it matters |
|---|---|
| Voice content | The communication itself |
| Control metadata | Usernames, who is online, group membership, who calls whom, who is speaking |
| Session credentials | Resume token, UDP registration proof and (new) voice keys; theft enables hijacking |
| Server identity | Phones must reach the real NetVoice server, not an impostor |
| Service availability | Staff and trainees depend on the relay during school hours |
| Existing signing keys | `netvoice-release.jks` and `netvoice-metadata.p12` protect app updates and must stay separate from communication keys |

## 3. Adversaries and assumptions

| ID | Adversary | Capability | In scope |
|---|---|---|---|
| A1 | Passive LAN eavesdropper | Captures Wi-Fi or wired traffic (for example a student with Wireshark on the shared network) | Yes |
| A2 | Active on-path attacker | ARP spoofing, rogue access point, evil twin; can drop, modify, inject, replay and redirect packets | Yes |
| A3 | Off-path LAN host | Sends forged TCP/UDP packets with spoofed source addresses | Yes |
| A4 | Insider with the public app | Installs the public APK and connects with any free username | Partly: they cannot read other users' private calls or forge their packets, but they can join groups (section 9) |
| A5 | Compromised NetVoice server or its host administrator | Reads server memory and keys | **No** (transport encryption trusts the server; section 5.5) |
| A6 | Radio jamming, Wi-Fi deauthentication, volumetric flooding | Denial of service | Only bounded server resource use; availability cannot be guaranteed |

Assumptions: the phone runs a genuine NetVoice APK (protected by Android's signature check and the signed update channel); the phone's Android platform and clock are reasonably correct; the server host is trustworthy (A5 out of scope); the owner keeps the communication CA private key offline.

## 4. Threats and proposed mitigations

| Threat (task requirement) | Proposed mitigation | Residual risk |
|---|---|---|
| Network eavesdropping | TLS on TCP 6000; AES-256-GCM on every UDP datagram, keys delivered only inside TLS | Traffic analysis: who connects, when and how much someone speaks (packet timing and sizes) |
| Unauthorized packet modification | TLS record authentication; GCM tag over the UDP header (as associated data) and payload | None known beyond implementation defects |
| Server impersonation | Certificate chain to the NetVoice Communication CA compiled into the app, IP address in the certificate's subjectAltName equal to the address the user typed, validity and serverAuth checks | Compromise of the CA key or of a server private key (section 8) |
| Man-in-the-middle | Same as impersonation; no user-overridable certificate warnings; no plaintext fallback | Same |
| Packet replay | TLS (built in); per-key 64-bit packet numbers with a sliding replay window on both sides, plus the existing per-burst sequence window | A delayed packet older than the window is dropped (audible only as loss) |
| Session impersonation | Resume token sent only inside TLS; UDP keys bound to one TLS connection; old keys deleted on reconnection | **Usernames are not verified identities** (section 9) |
| Cross-session packet injection | Per-client keys; session id, burst id and speaker id inside the authenticated ciphertext; server still enforces membership, speaker and burst | None known |
| Unauthorized UDP endpoint registration | REGISTER must decrypt under the client's own uplink key with a fresh packet number; the plaintext `udp_token` disappears. A new address must also answer an encrypted challenge before the endpoint moves, and the current endpoint is probed (S-UDP-10, §4.2 of `protocol/README.md`) | An on-path attacker who can already drop traffic can delay or block audio (no decryption possible) |
| Encryption downgrade | The 1.5.0 app has no plaintext code path; TLS 1.2 limited to ECDHE + AEAD suites, TLS 1.3 preferred (RFC 8446 downgrade protection); protocol 2 required inside TLS; the default server mode has no plaintext listener | Transition mode, if the owner chooses it (section 7) |
| Exposure of session credentials | Tokens and keys never logged, never stored on disk, never shown in the UI; server key file readable only by the service account; no secrets in Git or CI | Server host compromise (A5) |

## 5. Options evaluated

Sources: RFC 8446 (TLS 1.3), RFC 9147 (DTLS 1.3), RFC 3711 and RFC 7714 (SRTP, AES-GCM for SRTP), RFC 4568 (SDES keying over a secured signalling channel), RFC 5116 (AEAD interface), RFC 9001 §6.6 (AEAD usage limits), RFC 9525 (service identity in TLS), Android 10 behaviour changes (TLS 1.3 enabled by default from API 29), Android `SSLSockets.exportKeyingMaterial` (API 31+), Python `ssl` documentation, pyca/cryptography documentation. Local checks: Python 3.13.7 `ssl` uses OpenSSL 3.0.16 with TLS 1.3 and has no keying-material exporter; `cryptography` is not installed.

### 5.1 TCP control channel

| Option | Assessment |
|---|---|
| **TLS 1.3, TLS 1.2 (ECDHE + AEAD) allowed** | Python standard library `ssl` (server, simulator, tests) and Android platform `SSLSocket` (Conscrypt). No new library. TLS 1.3 is enabled by default from Android 10 (API 29); Android 8–9 (API 26–28, still within the app's minSdk 26) support only up to TLS 1.2. **Proposed** |
| TLS 1.3 only | Cleaner, but would require raising minSdk to 29 and would strand Android 8–9 phones on 1.4.0, which cannot connect to an encrypted server. Owner choice (decision D2) |
| Noise protocol or a custom handshake | No maintained library common to Python and Android; an ad hoc handshake is prohibited. Rejected |

### 5.2 UDP voice

| Option | Assessment |
|---|---|
| DTLS 1.2/1.3 | No DTLS in Python's standard library or in Android's public platform API. Would need pyOpenSSL (no asyncio datagram integration) and BouncyCastle `bctls` on Android (several MB). Gives no extra protection over option (d) in this server-trusted design. Rejected |
| SRTP (RFC 3711/7714) with DTLS-SRTP or SDES keying | Needs libsrtp or an equivalent on both sides; none in the approved stacks. NetVoice does not use RTP. Rejected |
| Voice carried inside the TLS connection | No new dependency, but TCP head-of-line blocking turns every Wi-Fi loss into a delay; a 3.2 s Wi-Fi stall was already measured on the A17. It would also abandon UDP 6001. Rejected |
| Network-layer VPN (WireGuard, IPsec) | Requires VPN configuration on phones and on the school server or network; outside the permitted scope. Rejected |
| **(d) Per-datagram AEAD (AES-256-GCM, RFC 5116) with fresh per-connection keys sent inside the authenticated TLS channel** | Standard AEAD, standard nonce construction (RFC 8446 §5.3), keys transported over TLS as in SDES (RFC 4568) and Mumble's TLS-keyed UDP voice. Keeps UDP's latency and loss behaviour. Needs an AEAD implementation on the server, which Python's standard library lacks. **Proposed** |

A TLS keying-material exporter (RFC 5705/8446 §7.5) would derive UDP keys without sending them, but Python's `ssl` has no exporter and Android has one only from API 31. Key transport inside TLS is the portable alternative and is not a new key-exchange protocol: the key agreement is TLS's own.

### 5.3 Cryptographic libraries

| Side | Library | Notes |
|---|---|---|
| Server, simulator, tests | Python `ssl` (standard library) for TLS; **pyca/cryptography** (pinned with hashes) for AES-GCM and, in tests and tooling, X.509 generation | `cryptography` is the maintained, OpenSSL-backed Python cryptography library with Windows and Linux wheels. It would be the server's **first third-party dependency** (decision D3). Calling OpenSSL through `ctypes` was rejected as an unmaintained interface |
| Android | Platform `javax.net.ssl` (Conscrypt) and `javax.crypto` `AES/GCM/NoPadding` | No new dependency. ChaCha20-Poly1305 needs API 28, so AES-GCM is used on every supported version |
| Certificate tooling | OpenSSL command line (bundled with Git for Windows and present on Linux) or JDK `keytool`, wrapped by a new `release/tools` script | The owner types passwords into a console only, as for the release tool |

### 5.4 Server identity and trust anchor

| Option | Assessment |
|---|---|
| **T1. Private NetVoice Communication CA** | Owner-held offline CA key (separate from both signing keys); its public certificate is committed and compiled into the app; server certificates carry the server's IP address(es) in subjectAltName. Server certificates can be renewed or replaced without an app update. Phones receive the trust anchor inside the signed APK, so there is no trust-on-first-use step. **Proposed** |
| T2. Pin the server's public key in the app | Simple, but every server key change (renewal, compromise, rehearsal server) needs an app release. Rejected as the primary mechanism |
| T3. Trust on first use with fingerprint confirmation | The first connection is open to MITM, and users must compare fingerprints. Rejected |
| T4. Public web CA | Public CAs do not issue certificates for private IP addresses. Not possible offline |
| T5. Pre-shared key in the app | The APK is public, so the key would be public. Rejected |

### 5.5 Transport encryption versus end-to-end encryption

| | Transport (hop-by-hop) encryption — proposed | End-to-end voice encryption |
|---|---|---|
| Who can decrypt voice | Each phone and **the server**: the server decrypts each uplink packet and re-encrypts it separately for every listener | Only the communicating phones |
| Compatibility with server forwarding | Full. The server keeps validating session, speaker, burst, replay and rate on decrypted metadata | Forwarding without mixing would still work, but the server could no longer inspect or re-encrypt voice |
| Key agreement | TLS, one key set per phone–server link | Each group member needs authenticated public keys of all others, and the group key must change at every membership change (as in MLS, RFC 9420; no maintained Kotlin and Python implementation in the approved stacks) |
| Peer authentication | Server authenticated by certificate; users not authenticated | Requires verified user identity keys. NetVoice has none, so the server would distribute the keys and could substitute its own (server-mediated impersonation) unless users compared safety numbers |
| Group membership changes | No group rekey needed: each link has its own keys and the server stops forwarding to a member who leaves | Rekey of every remaining member at every join and leave |

**Conclusion:** with self-asserted usernames and a server that distributes all keys, end-to-end encryption cannot be achieved honestly, so it will not be claimed. NetVoice 1.5.0 proposes transport encryption: it protects voice and control **on the network** against A1–A3, and **the server and anyone who controls the server host can hear voice and read control traffic.**

## 6. Proposed protocol 2

### 6.1 Control channel

1. The phone opens TCP to `server:6000` on the selected Wi-Fi network (unchanged socket binding) and immediately starts TLS. The app sends **nothing** before the handshake and identity checks succeed.
2. TLS parameters: TLS 1.3 preferred; TLS 1.2 only with ECDHE key exchange and AES-GCM or ChaCha20-Poly1305 suites; no compression, renegotiation, session tickets or 0-RTT. Handshake timeout 10 s; the server limits concurrent unfinished handshakes (existing pending-connection cap). *Implementation note (2026-12-15):* TLS 1.3 connections therefore always run a full ECDHE handshake. Python's `ssl` module keeps OpenSSL's in-memory TLS 1.2 session-ID cache and offers no switch to disable it, so a TLS 1.2 client (Android 8–9) may resume a session it established earlier with the same server process. A resumed session reuses the master secret of that earlier, fully authenticated ECDHE handshake (standard TLS 1.2 behaviour); every connection still receives fresh voice keys and a fresh session token (tested in `test_security.py`).
3. Identity check: standard PKIX validation against a trust store that contains **only** the NetVoice Communication CA (validity period, signature, CA constraints, serverAuth extended key usage), and the TLS endpoint identity check for the typed IPv4 address against the certificate's iPAddress subjectAltName entries (RFC 9525). Any failure aborts the connection; the user cannot override it.
4. Inside TLS the existing framing and validation are unchanged (4-byte length, client frames ≤ 8 192 bytes, server frames ≤ 65 536 bytes, invalid-message limits, rate limits). `hello.protocol` becomes **2**; the server rejects other values with `unsupported_protocol`.
5. `welcome` (protocol 2) no longer contains `udp_token`. It adds `voice` with the cipher name, the uplink and downlink key ids, 32-byte keys and 12-byte IVs (base64), and a key epoch. `session_token` is unchanged but now travels only inside TLS.
6. New control messages: `voice_keys` (server → client, rekey, section 6.4) and `voice_keys_ack` (client → server).
7. A protocol-1 client connecting to the default server (first byte `0x00`, which a TLS record never starts with) receives one plaintext protocol-1 frame `error` / `unsupported_protocol` / fatal, and the connection closes. NetVoice 1.4.0 already shows "This app version does not match the server version." for that code and stops retrying. The notice contains no secret and no other plaintext is ever accepted.

### 6.2 UDP datagram format (version 2)

All fields big-endian; PCM inside the ciphertext stays little-endian.

```
Offset  Size  Field
0       2     magic          0x4E56 ("NV")
2       1     version        2
3       1     type           1 REGISTER, 2 REGISTER_ACK, 3 AUDIO, 4 CHALLENGE, 5 RESPONSE
4       4     key_id         uint32, chosen by the server per key and direction, unique among live keys
8       8     packet_number  uint64, 0 for the first packet under each key, +1 per packet sent
16      N     ciphertext     AES-256-GCM encryption of the inner plaintext
16+N    16    tag            GCM authentication tag; associated data = bytes 0-15
```

Nonce = the key's 12-byte IV XOR (4 zero bytes ‖ packet_number), the construction of RFC 8446 §5.3. Each key is fresh per connection and per direction, and a sender never reuses a packet number under one key, so a (key, nonce) pair is never repeated: not across reconnections, app restarts or server restarts, because keys are never persisted or reused.

| Type | Direction | Inner plaintext | Datagram (v2) | Protocol 1 |
|---|---|---|---|---|
| REGISTER | client → server | empty (the tag proves possession of the uplink key) | 32 B | 28 B |
| REGISTER_ACK | server → client | packet_number of the acknowledged REGISTER (8 B) | 40 B | 20 B |
| AUDIO | both | speaker client_id (4), session_id (4), burst_id (4), sequence (2), PCM (640) | **686 B** | 660 B |
| CHALLENGE | server → client | packet_number of the REGISTER that caused it (8 B), 16 random bytes | 56 B | none |
| RESPONSE | client → server | the 16 challenge bytes | 48 B | none |

Overhead: +26 bytes per audio datagram (+3.9 %). At the IP layer an audio stream grows from 688 to 714 bytes per packet, about 275.2 → 285.6 kbps at 50 packets/s (to be confirmed by measurement in ENC-14). The receive buffer stays 2 048 bytes.

Receiver rules (server and phone): look up `key_id` among the live keys for that direction; drop unknown ids; verify the tag **before** touching any state; drop packet numbers already seen or older than a 128-packet window; only then apply the existing checks. The server keeps the protocol-1 order of checks for AUDIO (registered endpoint, current session, current speaker and burst, burst sequence window, rate limit) using the authenticated inner fields. The inner `client_id` of uplink AUDIO must equal the key owner. Phones still accept datagrams only from the server's address and port.

Endpoint registration: a REGISTER that authenticates under a client's uplink key with a fresh packet number is acknowledged when it comes from the client's validated endpoint. From any other address it starts a challenge-response validation (CHALLENGE type 4, RESPONSE type 5; owner decision S-UDP-10, 2026-12-16; `protocol/README.md` §4.2). The endpoint moves only after the new address returns a random challenge that only the downlink key opens, sealed with the uplink key. The current endpoint is probed at the same time, and if it still answers, the endpoint stays there. AUDIO from any other source address is dropped.

### 6.3 Forwarding

The server decrypts an accepted uplink AUDIO datagram once and encrypts it separately under each listener's downlink key with that listener's next packet number. Private calls reach only their two members, and groups only their current members, exactly as in protocol 1. Expected server cost: one AES-GCM operation per listener per 20 ms frame, measured in ENC-14.

### 6.4 Key lifecycle and rekeying

| Event | Behaviour |
|---|---|
| Connection established | Server draws two 256-bit keys and two 96-bit IVs from `secrets` (operating-system CSPRNG) and two unused random key ids |
| Reconnection, replacement (`bye replaced`), disconnect, timeout | All keys and tokens of the old connection are deleted immediately; packets under them are dropped as unknown |
| Group join or leave, private call start or end | No rekey: keys belong to the phone–server link; the server simply changes who it forwards to |
| 2²² packets sent under one key (≈ 23 h of continuous audio) | Server sends `voice_keys` with a new epoch. The phone switches its uplink at once, accepts both downlink keys, and replies `voice_keys_ack`; the server then switches the downlink and drops each old key after 10 s. RFC 9001 §6.6 sets 2²³ packets as the AES-GCM confidentiality limit; both sides refuse to exceed it |
| Server or app restart | New connection, new keys. No key is ever written to disk |

### 6.5 Failure handling and user interface

| State shown | When |
|---|---|
| Connecting… | TCP connection in progress |
| Establishing secure connection… | TLS handshake and identity checks |
| Secure connection established (lock indicator) | Only after the handshake, certificate chain, IP identity and a valid protocol-2 `welcome` all succeed. The voice indicator additionally waits for an authenticated REGISTER_ACK |
| Server identity verification failed | Untrusted or expired certificate, wrong IP address, or the phone's date and time out of range. No automatic retry; the message tells the user to check the server address and phone date, and never offers to continue anyway |
| Encryption could not be established | Other handshake failures. Retried with the existing back-off while they may be transient |
| Incompatible server version | The server answered without TLS (protocol-1 server) or rejected protocol 2. No retry and **no plaintext fallback** |
| Connection lost | Existing behaviour: reconnect with back-off, rejoin the previous group |

Security failures never crash the app, never log tokens or keys, and never reconnect without TLS. Malformed, oversized or unauthenticated packets are counted and dropped on both sides.

## 7. Compatibility and migration

| App \ server | Server 1.3.0 (protocol 1, deployed today) | Server 1.5.0 (default, TLS only) |
|---|---|---|
| App 1.3.0 and earlier | Works, unencrypted | Refused with `unsupported_protocol`: "This app version does not match the server version." |
| App 1.4.0 | Works, unencrypted | Same as above. Stops retrying; the user updates from Settings › Application Updates or the website |
| App 1.5.0 | **Refused by the app**: "Incompatible server version". No plaintext fallback | Works, encrypted |

Proposed migration (M1, coordinated cutover):

1. Rehearse locally: server 1.5.0 with a disposable or rehearsal certificate, 1.5.0 on the native emulator and, when available, phones; confirm that 1.4.0 receives the update notice.
2. The owner creates the Communication CA once and issues the school server certificate for `192.168.3.32` (preferably from a certificate request generated on the server, so the server key never leaves it).
3. Keep 1.5.0 unpublished. In one maintenance window approved by the school administrator: deploy server 1.5.0 with its certificate, verify with a 1.5.0 test phone, then the owner publishes 1.5.0 as the latest release. 1.4.0 users see the version message and the update banner; updating takes about a minute and needs internet.
4. Rollback: Android cannot downgrade, and 1.5.0 apps never fall back to plaintext, so after publication the server must not return to 1.3.0. Server faults are fixed forward (restore the previous 1.5.0 build or configuration). Before publication, rollback is simply restarting server 1.3.0.

Alternative (M2, transition mode): a server option, off by default, that also accepts protocol-1 apps during a time-boxed window. 1.5.0 phones stay encrypted, but every channel that contains a 1.4.0 user exposes the voice of that channel on the unencrypted hop, so 1.5.0 phones would show "This channel includes users of an older, unencrypted version". It avoids locking out users who have not updated, at the cost of extra code and a plaintext path on the server.

TCP 6000 and UDP 6001 are unchanged in both plans.

## 8. Certificates and keys

| Item | Proposal |
|---|---|
| Communication CA | ECDSA P-256, SHA-256, 10-year validity, `CA:true, pathlen:0`, key usage certificate signing only. Private key in a new password-protected `C:\Users\ronal\.netvoice-signing\netvoice-comm-ca.p12`, created and used only by the owner through a console password prompt, backed up with the existing keys. Public certificate committed as `release/trust/netvoice-comm-ca.pem` and compiled into release builds, which refuse to build without it |
| Server certificate | ECDSA P-256, 1-year default validity, subjectAltName = the server's IPv4 address(es), extended key usage serverAuth. Private key generated on the server host (certificate request) and stored there only, readable only by the NetVoice service account; mounted read-only if NetVoice runs in a container |
| Server options | `--tls-cert` and `--tls-key`. The server refuses to start without them, with an unreadable key, or with an expired certificate, and warns 30 days before expiry |
| Rotation | Issue a new server certificate before expiry and restart the NetVoice process; phones need no update. A new CA is introduced by shipping both CA certificates in an app release before switching servers to it |
| Compromise or loss | Server key compromised: issue a new certificate and add the old certificate's public-key hash to a denylist compiled into the next app release (there is no online revocation on an offline LAN). CA key lost: create a new CA and ship it in an app update. CA key compromised: same, plus removal of the old CA from the app. *Implementation note (2026-12-15):* the denylist is `release/trust/netvoice-comm-denied-keys.txt` (optional; one lowercase hex SHA-256 of a DER SubjectPublicKeyInfo per line, printed by `server/certificates.py inspect`). The app refuses a listed server key and drops a listed CA from its trust anchors. A malformed line stops the build, and the release tool checks that the APK holds exactly the listed keys |
| Development and CI | Tests generate disposable CAs and certificates at run time. Debug builds may trust an additional developer CA from a local, uncommitted file. No production communication key ever enters GitHub Actions |
| Separation | The communication keys are never derived from, stored with the passwords of, or used for the same purpose as `netvoice-release.jks` or `netvoice-metadata.p12` |

## 9. Limitations that remain after 1.5.0

- **No user authentication.** Anyone with the public app and a path to the server can connect with any unused username and join any group channel. Encryption stops covert interception by A1–A3; it does not stop an A4 user from joining openly (they appear in the roster). Private calls remain limited to their two members.
- **Not end-to-end.** The server, and anyone controlling its host, can decrypt voice and control traffic (section 5.5).
- **Metadata.** IP addresses, ports, packet timing, sizes and key ids remain visible, so an observer can tell when and how long a phone transmits. With TLS 1.2 (Android 8–9) the server certificate is also visible.
- **No online revocation.** Compromised server keys are handled by certificate expiry and app-release denylists.
- **Clock dependence.** A phone whose date is far outside the certificate's validity cannot connect until its clock is corrected.
- **Availability.** Flooding and Wi-Fi jamming can still disrupt service; the server only bounds its own resource use.

## 10. Owner decisions (approved 2026-12-15)

| ID | Decision | Approved choice |
|---|---|---|
| D1 | Architecture | TLS on TCP 6000 plus AES-256-GCM UDP datagrams keyed through TLS; transport (hop-by-hop) encryption, server can decrypt; protocol version 2; no end-to-end claim |
| D2 | Minimum TLS version and Android support | TLS 1.3 preferred, TLS 1.2 (ECDHE + AEAD only) accepted so Android 8–9 keep working (minSdk stays 26). Alternative: TLS 1.3 only with minSdk 29 |
| D3 | Server dependency | Add pinned, hash-checked `cryptography` to the server, simulator, CI and the container; amend "Python standard-library server" |
| D4 | Trust model | Private NetVoice Communication CA held offline by the owner, compiled into the app; server certificates bound to IP addresses |
| D5 | Migration | M1 coordinated cutover. M2 (transition mode) was not chosen and is not implemented |

## 11. Tracker reconciliation

The 18 proposed IDs (ENC-01 … ENC-18) fit the repository without renaming. Adjustments: certificate tooling belongs to ENC-03; the protocol-1 rejection notice and the server's TLS-only listener to ENC-04; the UI states of section 6.5 to ENC-12; the migration matrix to ENC-16; the deployment plan for the school server to ENC-18 (planning only — deployment itself needs separate owner and administrator authorization). Status is tracked in `ENCRYPTION_TRACKER.md`.
