# System architecture

## Overview

```
  Phone A (Kotlin app)                  Laptop (Python server)                 Phone B, C … (Kotlin app)
 ┌───────────────────────┐   TCP 6000   ┌────────────────────────┐  TCP 6000   ┌───────────────────────┐
 │ UI ─ NetVoiceClient ──┼──JSON in TLS─┼► Hub (users, sessions, ◄┼─JSON in TLS─┼── NetVoiceClient ─ UI │
 │ AudioRecord → UDP  ───┼──UDP 6001───►│  floor, relay rules)   │──UDP 6001──►│ UDP → jitter → Track  │
 └───────────────────────┘  (AES-GCM)   └────────────────────────┘  (AES-GCM)  └───────────────────────┘
                 all over an existing Wi-Fi router (2.4 GHz or 5 GHz); no internet required
```

The server is authoritative: it decides who is connected, who is in which session, who may speak, and which phones receive each voice packet. Phones never send audio to each other directly.

### Communication security (1.5.0, protocol 2)

Version 1.5.0 encrypts both channels; the design, threats and alternatives are in `SECURITY_ARCHITECTURE.md` and the wire format in `protocol/README.md`.

- **Control (TCP 6000):** TLS 1.3, or TLS 1.2 with ECDHE and an AEAD suite. The phone trusts only the NetVoice Communication CA compiled into the app and requires the typed server IPv4 address in the certificate. Nothing, not even the username, is sent before every check passes, and there is no plaintext fallback.
- **Voice (UDP 6001):** every datagram is sealed with AES-256-GCM; its 16-byte header is authenticated. Keys are random for each connection and direction, travel only inside TLS, are never stored, and are replaced on resume and rekey.
- **Transport, not end-to-end.** The server decrypts each speaker's audio and re-encrypts it for each listener under that listener's key. Anyone controlling the server can therefore hear voice. Usernames remain unverified (`LIMITATIONS.md`).
- A 1.4.0 app (protocol 1) gets one plaintext notice telling it to update; a 1.5.0 app reports a 1.3.0 server as incompatible. Both sides refuse to mix versions.

## Components

### Python server (`server/`)

| Module | Responsibility |
|---|---|
| `main.py` | Command-line options (including `--tls-cert`/`--tls-key`), logging, live IPv4 address display marking addresses the certificate does not name, Ctrl+C shutdown |
| `certificates.py` | Owner tool for the Communication CA and server certificates: `create-ca`, `server-request`, `issue`, `issue-local`, `dev`, `inspect` |
| `netvoice/security.py` | Server TLS context (TLS 1.2–1.3, ECDHE+AEAD, no tickets, renegotiation or compression) and certificate checks at startup |
| `netvoice/pki.py` | X.509 for the Communication CA and server certificates (ECDSA P-256) through pyca/cryptography |
| `netvoice/voicecrypto.py` | AES-256-GCM datagram sealing and opening, per-direction keys, replay window, rekey limits |
| `netvoice/adapters.py` | Read-only Windows IPv4 inventory, classified by adapter type and hardware flag |
| `netvoice/protocol.py` | Constants, TCP framing, message validation, UDP packet encode/decode, username rules |
| `netvoice/hub.py` | All state and rules, no I/O: registry, heartbeat timeout, group/direct sessions, direct-call invitations, speaking floor, UDP registration, validated relay, statistics |
| `netvoice/server.py` | asyncio transport: TCP accept, TLS through memory BIOs (`_TlsStream`), protocol-1 update notice, handshake and hello timeouts, pending-connection limit, UDP endpoint, 250 ms tick, slow-consumer protection |
| `netvoice/simclient.py`, `sim_client.py` | Simulated client for automated tests and single-phone testing |

All relay state and socket I/O run on one asyncio event loop. Adapter reads run on a worker thread. The only third-party package is pyca/cryptography, pinned with hashes in `server/requirements.txt` (decision D3). The `Hub` receives a clock and three callbacks (`send`, `close`, `sendto`), so its rules can be tested deterministically.

### Android app (`android/app/src/main/java/com/netvoice/app/`)

| Package/file | Responsibility |
|---|---|
| `MainActivity.kt` | Three screens: connection, channels & people (selection), push-to-talk |
| `ui/Ui.kt` | Dark palette and view helpers (platform views, no AndroidX) |
| `NetVoiceClient.kt` | Process-wide LAN controller for connection, reconnection, roster, invitations, playback, and PTT. Publishes immutable `UiState` to the Activity and service |
| `NetVoiceService.kt` | User-started, non-sticky `mediaPlayback` foreground service. Consumes the controller's state and routes local notification actions |
| `net/SecureChannel.kt` | TLS client (1.5.0): fresh `SSLContext` per connection, trust only in the compiled Communication CA, server identity checks (validity, serverAuth, not a CA, IP subjectAltName, withdrawn keys), failure classification |
| `net/ControlConnection.kt` | TCP socket wrapped in TLS, reader and writer threads, bounded send queue |
| `net/VoiceSocket.kt` | UDP socket: authenticated REGISTER/ACK keepalive, audio send, receive filter (server address/port, key, replay, authentication) |
| `net/NetworkHelper.kt` | Observes Wi-Fi IPv4 changes and selects a Wi-Fi link, including Wi-Fi without internet |
| `audio/AudioCapture.kt` | `AudioRecord` 16 kHz mono PCM16, 640-byte frames; source `MIC` (fallback `VOICE_COMMUNICATION`); logs per-burst RMS/peak level |
| `audio/JitterBuffer.kt` | Ordering, loss concealment, stale-burst rejection, bounded latency |
| `audio/AudioPlayer.kt`, `audio/PlaybackSession.kt` | Loudspeaker playback, session-aware UDP admission, and synchronized jitter and `AudioTrack` resets |
| `protocol/Protocol.kt` | Constants, packet codec, framing, input validation |
| `protocol/VoiceCrypto.kt` | AES-256-GCM (`javax.crypto`) for voice datagrams: nonces, replay window, rekey epochs, packet limits |
| `ui/UpdatePanel.kt` | Settings › Application Updates (1.4.0): versions, last check, notes, progress, verification and install states |
| `update/UpdateManager.kt` | Update state machine on its own executor; one check or download at a time (`SingleFlight`); publishes `UpdateUiState` |
| `update/UpdateConfig.kt`, `update/UpdateHttp.kt` | Fixed GitHub release URLs and limits; HTTPS-only transport that follows redirects manually and validates every hop (`UrlPolicy`) |
| `update/UpdateChecker.kt`, `update/VersionMetadata.kt`, `update/Trust.kt` | Fetch `version.json`, find the release tag from the redirect, fetch `version.json.sig` from that tag, verify ECDSA P-256 against compiled keys, validate fields |
| `update/ApkDownloader.kt` | Download to `noBackupFilesDir/updates` with size limit, progress, cancellation and `.part` cleanup; `ApkVerifier` checks SHA-256, package, version and signer |
| `update/UpdateInstall.kt` | `InstallGate` (voice protection), `PackageInstaller` session requiring user action, result and package-replaced receivers, internet network choice |
| `update/UpdateBackground.kt` | WorkManager periodic worker, unique scheduling, the separate `netvoice_updates` notification channel and its Update Now / Remind Me Later actions |
| `update/UpdateStore.kt`, `update/UpdateFailure.kt` | Preferences (auto-check toggle, last check, notified/reminded versions, rate-limit back-off) and user-facing failure messages |

Client threads:

| Thread | Work |
|---|---|
| main | UI rendering, touch input, service lifecycle, and local notifications |
| `nv-controller` | Every state change (one thread, no races); heartbeat, voice-link monitor, reconnect timer |
| `nv-tcp-read` / `nv-tcp-write` | Control socket I/O (TLS handshake first, then framed JSON) |
| `nv-udp-recv` / `nv-udp-register` | Voice receive; registration keepalive every 1 s until acknowledged, then every 5 s |
| `nv-capture` | Microphone → UDP while the floor is granted |
| `nv-playback` | Jitter buffer → `AudioTrack` |

Each connection has a generation number and one Wi-Fi link for both TCP and UDP. The client prefers a Wi-Fi subnet containing the server address when choosing among multiple links. If the selected link disappears or its IPv4 configuration changes, the client closes both sockets before selecting a link again. It ignores callbacks from older generations.

### Background Listening

Background Listening defaults to off. Enabling it while connected, or connecting with it enabled, starts the foreground service from visible user interaction. The service keeps the same LAN controller live when the Activity stops. Reopening the Activity adds a state listener to that controller. With the option off, the controller closes the LAN link on background entry and resumes on return. Disconnect stops retries, playback, and the service.

While Background Listening owns the connection, the service holds a partial wake lock (`NetVoice:BackgroundListening`) so the heartbeat continues with the screen off; it is released on Disconnect, when the option is switched off, and when the service stops (decision D-BLR-01). The ongoing notification reflects connection, session, and mute state. Mute stops playback while the TCP connection, UDP registration, and heartbeats continue. Each incoming invitation gets a local notification identified by its service instance, connection generation, and invitation ID. The client checks those identifiers and the deadline before sending an answer. The server checks the invitation role, ID, and deadline again. Accepting while speech continues clears the answer notification and shows waiting status in the app.

Only a focused and resumed Activity with a deliberate PTT press can start capture after a server grant. Losing focus releases the floor and stops capture. A session transition serializes UDP admission with clearing the jitter buffer and pausing and flushing `AudioTrack`. Reconnect discards the old connection's packets and audio before opening a new playback path.

### Application updates (1.4.0)

```
 GitHub Releases (published manually by the owner)            Phone (any internet: Wi-Fi or mobile data)
 /releases/latest/download/version.json ──302──► /releases/download/<tag>/version.json ──► asset host
 /releases/download/<tag>/version.json.sig  ◄── same tag ──  UpdateChecker ── verify (P-256, compiled key)
 /releases/download/<tag>/netvoice.apk      ◄── apk_url  ──  ApkDownloader ── SHA-256, package, signer
                                                              PackageInstaller ── user confirms ── in-place update
 GitHub Pages: boyax18.github.io/NetVoice ── reads api.github.com/…/releases/latest ── download button, QR target
```

The updater is independent of the LAN client. It never uses the NetVoice server, and it runs on its own executor and WorkManager thread. LAN sockets are bound per socket to the selected Wi-Fi `Network`; the process is never bound to a network. Update requests therefore use a validated internet network (`UpdateNetwork`): the default network or another with internet, for example mobile data while the Wi-Fi is a LAN without internet.

Trust anchors are compiled in at build time from `release/trust/`. `UPDATE_METADATA_KEYS` holds P-256 public keys (key id = SHA-256 of the DER SubjectPublicKeyInfo), and `UPDATE_APK_CERTIFICATES` holds signing-certificate SHA-256 fingerprints. A build without them reports "automatic updates unavailable", and the release build refuses to run. The build-time `UPDATE_CHANNEL` is `stable` (`/releases/latest`) or `test` (only the `update-test` prerelease, for controlled verification).

Triggers: app start and the connection screen (automatic, throttled to one check per 5 minutes), **Check for Updates**, and a unique periodic WorkManager job (15 minutes, network-connected constraint, exponential back-off from 15 minutes). A GitHub rate limit postpones automatic checks for 15 minutes to 6 hours. A version is announced once per notification; **Remind Me Later** hides it for 24 hours. Installation requires the Settings screen to be visible, PTT idle, and confirmation before it ends an active connection or call (`InstallGate`). After an update, the `MY_PACKAGE_REPLACED` receiver restores the schedule and confirms the installed version. Stored update files are deleted whenever the updater starts, and before each new download.

## Voice path and latency

1. Press and hold → `talk_request` (TCP, inside TLS). The server grants the floor with a new `burst_id`.
2. `AudioRecord` delivers 20 ms frames; each becomes one 686-byte UDP datagram: a 16-byte authenticated header, then the AES-256-GCM ciphertext of a 14-byte inner header (speaker, session, burst, sequence) and 640 bytes of PCM, then a 16-byte tag (1.4.0: 660 bytes in clear).
3. The server checks the key, replay window and tag, then the registered endpoint, session, speaker, burst and per-client rate, and re-encrypts the frame for each other session member under that member's key.
4. Receivers admit packets for their current session. A jitter buffer reorders packets, prebuffers three frames at a 20 ms cadence, rejects stale bursts, and conceals isolated losses.
5. Release → capture stops after its last frame → `talk_release`.

The latency target is below 150 ms mouth-to-ear on a normal LAN. Capture startup, jitter queueing, and the `AudioTrack` output contribute independently. Physical end-to-end measurements are pending.

## Bandwidth

Payload 256 kbps per speaker (PCM, no compression). At the IP layer a stream is about 285.6 kbps with encryption (714-byte packets at 50 per second; 1.4.0: about 275 kbps). The server sends one copy per listener, so a group with 1 speaker and N listeners uses about 286 × (N + 1) kbps on the laptop's Wi-Fi link. Example: 10 listeners ≈ 3.1 Mbps, well within ordinary 2.4 GHz or 5 GHz Wi-Fi. In the same capture scenario, 1.5.0 used 6.6 % more bytes than 1.4.0 (UDP +3.9 %, TCP +29 % from TLS handshakes and records; `ENCRYPTION_TRACKER.md`, ENC-14).

## Sessions and speaking permission

See `protocol/README.md` §4. The server opens a direct session for an idle receiver if the caller's floor is clear. A receiver in a group or private call receives an invitation. Both conversations remain active until acceptance, and an unanswered invitation expires after 30 s. Acceptance during speech reserves the affected floors for up to 60 s while their current bursts finish. The server then switches both users atomically and notifies any displaced private partner. A timeout releases those reservations and keeps the existing sessions. Each user has at most one session and one live invitation. Ending a private call or being displaced restores the original group or lobby even after repeated switches. The default floor applies per session, and `--floor global` limits speech to one speaker on the server.

## Failure handling

| Failure | Behavior |
|---|---|
| Selected Wi-Fi disappears or its IPv4 addresses change | Client closes both sockets and waits for usable Wi-Fi or reconnects using an available Wi-Fi link |
| Server stops or becomes unreachable | Client detects closure or heartbeat timeout, retries the saved IP with 1/2/4/8 s back-off after login, and rejoins its last group on success. Users can replace the saved IP from the retry screen |
| Phone disappears without closing TCP | Server times it out after 15 s, releases its floor, closes its pending invitation, and closes its direct call (the other user returns to their previous group) |
| Speaker holds the button too long | Server revokes after 60 s (`talk_revoked`) |
| Malformed, spoofed, stale, or flooding packets | Rejected and counted; never forwarded. Voice datagrams with an unknown key, a bad tag or a replayed packet number are dropped before any state changes |
| Server certificate untrusted, expired, withdrawn or not naming the typed IP | "Server identity verification failed: …". Nothing is sent, the app does not retry, and there is no override |
| TLS cannot be established (no common version or suite, handshake fault) | "Encryption establishment failed …"; retried with back-off while reconnecting, never in plaintext |
| Client and server versions differ (1.4.0 app and 1.5.0 server, or 1.5.0 app and 1.3.0 server) | 1.4.0 app: "This app version does not match the server version." 1.5.0 app: "Incompatible server version: …". Neither retries nor falls back |
| Server started without a usable certificate | Refuses to start with an explanation (expired, not yet valid, wrong IP, no serverAuth, key mismatch, and on Linux a private key readable by other users); warns 30 days before expiry |
| App goes to the background | Releases PTT. With Background Listening enabled, keeps the existing connection and session while the system permits network access. With it off, disconnects and reconnects on return |
| Actual TCP connection is lost | The server closes pending invitations and private calls. The client reconnects and rejoins its original group or the lobby |
| Android force-stops the app | Audio and notifications stop. The service requires another user-initiated start. Background update checks also stop until NetVoice is opened again |
| No internet, timeout, GitHub error or rate limit during an update check | The check fails with an explanatory state; voice on the LAN is unaffected. Background work retries with back-off; rate limits postpone automatic checks |
| Update metadata, signature or APK fails verification | Rejected and deleted; nothing is installed. The UI names the failed check |
| Download interrupted | The `.part` file is deleted; Update Now starts again |
