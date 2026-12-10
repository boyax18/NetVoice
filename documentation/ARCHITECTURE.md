# System architecture

## Overview

```
  Phone A (Kotlin app)                  Laptop (Python server)                 Phone B, C … (Kotlin app)
 ┌───────────────────────┐   TCP 6000   ┌────────────────────────┐  TCP 6000   ┌───────────────────────┐
 │ UI ─ NetVoiceClient ──┼─────JSON─────┼► Hub (users, sessions, ◄┼────JSON─────┼── NetVoiceClient ─ UI │
 │ AudioRecord → UDP  ───┼──UDP 6001───►│  floor, relay rules)   │──UDP 6001──►│ UDP → jitter → Track  │
 └───────────────────────┘   (voice)    └────────────────────────┘   (voice)   └───────────────────────┘
                 all over an existing Wi-Fi router (2.4 GHz or 5 GHz); no internet required
```

The server is authoritative: it decides who is connected, who is in which session, who may speak, and which phones receive each voice packet. Phones never send audio to each other directly.

## Components

### Python server (`server/`)

| Module | Responsibility |
|---|---|
| `main.py` | Command-line options, logging, live IPv4 address display, Ctrl+C shutdown |
| `netvoice/adapters.py` | Read-only Windows IPv4 inventory, classified by adapter type and hardware flag |
| `netvoice/protocol.py` | Constants, TCP framing, message validation, UDP packet encode/decode, username rules |
| `netvoice/hub.py` | All state and rules, no I/O: registry, heartbeat timeout, group/direct sessions, direct-call invitations, speaking floor, UDP registration, validated relay, statistics |
| `netvoice/server.py` | asyncio transport: TCP accept/read (`readexactly` handles partial reads), UDP endpoint, 250 ms tick, slow-consumer protection |
| `netvoice/simclient.py`, `sim_client.py` | Simulated client for automated tests and single-phone testing |

All relay state and socket I/O run on one asyncio event loop. Adapter reads run on a worker thread. The `Hub` receives a clock and three callbacks (`send`, `close`, `sendto`), so its rules can be tested deterministically.

### Android app (`android/app/src/main/java/com/netvoice/app/`)

| Package/file | Responsibility |
|---|---|
| `MainActivity.kt` | Three screens: connection, channels & people (selection), push-to-talk |
| `ui/Ui.kt` | Dark palette and view helpers (platform views, no AndroidX) |
| `NetVoiceClient.kt` | Process-wide LAN controller for connection, reconnection, roster, invitations, playback, and PTT. Publishes immutable `UiState` to the Activity and service |
| `NetVoiceService.kt` | User-started, non-sticky `mediaPlayback` foreground service. Consumes the controller's state and routes local notification actions |
| `net/ControlConnection.kt` | TCP socket with reader and writer threads, bounded send queue |
| `net/VoiceSocket.kt` | UDP socket: REGISTER/ACK keepalive, audio send, receive filter (server address/port, packet validity) |
| `net/NetworkHelper.kt` | Observes Wi-Fi IPv4 changes and selects a Wi-Fi link, including Wi-Fi without internet |
| `audio/AudioCapture.kt` | `AudioRecord` 16 kHz mono PCM16, 640-byte frames; source `MIC` (fallback `VOICE_COMMUNICATION`); logs per-burst RMS/peak level |
| `audio/JitterBuffer.kt` | Ordering, loss concealment, stale-burst rejection, bounded latency |
| `audio/AudioPlayer.kt`, `audio/PlaybackSession.kt` | Loudspeaker playback, session-aware UDP admission, and synchronized jitter and `AudioTrack` resets |
| `protocol/Protocol.kt` | Constants, packet codec, framing, input validation |

Client threads:

| Thread | Work |
|---|---|
| main | UI rendering, touch input, service lifecycle, and local notifications |
| `nv-controller` | Every state change (one thread, no races); heartbeat, voice-link monitor, reconnect timer |
| `nv-tcp-read` / `nv-tcp-write` | Control socket I/O |
| `nv-udp-recv` / `nv-udp-register` | Voice receive; registration keepalive every 1 s until acknowledged, then every 5 s |
| `nv-capture` | Microphone → UDP while the floor is granted |
| `nv-playback` | Jitter buffer → `AudioTrack` |

Each connection has a generation number and one Wi-Fi link for both TCP and UDP. The client prefers a Wi-Fi subnet containing the server address when choosing among multiple links. If the selected link disappears or its IPv4 configuration changes, the client closes both sockets before selecting a link again. It ignores callbacks from older generations.

### Background Listening

Background Listening defaults to off. Enabling it while connected, or connecting with it enabled, starts the foreground service from visible user interaction. The service keeps the same LAN controller live when the Activity stops. Reopening the Activity adds a state listener to that controller. With the option off, the controller closes the LAN link on background entry and resumes on return. Disconnect stops retries, playback, and the service.

The ongoing notification reflects connection, session, and mute state. Mute stops playback while the TCP connection, UDP registration, and heartbeats continue. Each incoming invitation gets a local notification identified by its service instance, connection generation, and invitation ID. The client checks those identifiers and the deadline before sending an answer. The server checks the invitation role, ID, and deadline again. Accepting while speech continues clears the answer notification and shows waiting status in the app.

Only a focused and resumed Activity with a deliberate PTT press can start capture after a server grant. Losing focus releases the floor and stops capture. A session transition serializes UDP admission with clearing the jitter buffer and pausing and flushing `AudioTrack`. Reconnect discards the old connection's packets and audio before opening a new playback path.

## Voice path and latency

1. Press and hold → `talk_request` (TCP). The server grants the floor with a new `burst_id`.
2. `AudioRecord` delivers 20 ms frames; each becomes one 660-byte UDP datagram (20-byte header + 640 bytes PCM).
3. The server checks the registered endpoint, session, speaker, burst, replay window and per-client rate, then forwards the unchanged datagram to the other session members.
4. Receivers admit packets for their current session. A jitter buffer reorders packets, prebuffers three frames at a 20 ms cadence, rejects stale bursts, and conceals isolated losses.
5. Release → capture stops after its last frame → `talk_release`.

The latency target is below 150 ms mouth-to-ear on a normal LAN. Capture startup, jitter queueing, and the `AudioTrack` output contribute independently. Physical end-to-end measurements are pending.

## Bandwidth

Payload 256 kbps per speaker (PCM, no compression); about 275 kbps per stream at the IP layer. The server sends one copy per listener, so a group with 1 speaker and N listeners uses about 275 × (N + 1) kbps on the laptop's Wi-Fi link. Example: 10 listeners ≈ 3 Mbps, well within ordinary 2.4 GHz or 5 GHz Wi-Fi.

## Sessions and speaking permission

See `protocol/README.md` §4. The server opens a direct session for an idle receiver if the caller's floor is clear. A receiver in a group or private call receives an invitation. Both conversations remain active until acceptance, and an unanswered invitation expires after 30 s. Acceptance during speech reserves the affected floors for up to 60 s while their current bursts finish. The server then switches both users atomically and notifies any displaced private partner. A timeout releases those reservations and keeps the existing sessions. Each user has at most one session and one live invitation. Ending a private call or being displaced restores the original group or lobby even after repeated switches. The default floor applies per session, and `--floor global` limits speech to one speaker on the server.

## Failure handling

| Failure | Behavior |
|---|---|
| Selected Wi-Fi disappears or its IPv4 addresses change | Client closes both sockets and waits for usable Wi-Fi or reconnects using an available Wi-Fi link |
| Server stops or becomes unreachable | Client detects closure or heartbeat timeout, retries the saved IP with 1/2/4/8 s back-off after login, and rejoins its last group on success. Users can replace the saved IP from the retry screen |
| Phone disappears without closing TCP | Server times it out after 15 s, releases its floor, closes its pending invitation, and closes its direct call (the other user returns to their previous group) |
| Speaker holds the button too long | Server revokes after 60 s (`talk_revoked`) |
| Malformed, spoofed, stale, or flooding packets | Rejected and counted; never forwarded |
| App goes to the background | Releases PTT. With Background Listening enabled, keeps the existing connection and session while the system permits network access. With it off, disconnects and reconnects on return |
| Actual TCP connection is lost | The server closes pending invitations and private calls. The client reconnects and rejoins its original group or the lobby |
| Android force-stops the app | Audio and notifications stop. The service requires another user-initiated start |
