# Project scope

## Title and goal

**NetVoice: Offline Wi-Fi Walkie-Talkie Communication System.**

Real-time push-to-talk voice between Android phones on an existing local Wi-Fi network, relayed by a Python server on a laptop. No internet or cellular service is required.

Target users: school staff and OJT trainees.

## Required functionality (submitted proposal)

1. Connect using a username and a manually entered local server IPv4 address.
2. Display connected users.
3. One-to-one (direct) voice communication.
4. Group voice communication.
5. Multiple simultaneous listeners.
6. Press-and-hold push-to-talk (PTT).
7. Display the current speaker.
8. Real-time voice transmission and reception.
9. Operation without internet or cellular service.
10. Use of existing 2.4 GHz and 5 GHz Wi-Fi networks.
11. Communication across interconnected local networks when routing and firewall rules permit it.

## Planned extension (lower priority than the proposal)

- Multiple independent communication sessions running concurrently.
- One active speaker per session.
- Each user participates in at most one active session at a time.
- Private-call invitations for online users in a group or private session, with server-authoritative, bounded switching after active speech finishes.
- Opt-in, LAN-only Android background voice reception and local notification controls. Background Listening defaults to off. Push-to-talk capture requires visible, deliberate user interaction.

### Global versus per-session speaking restriction

The submitted proposal describes a walkie-talkie in which only one person speaks at a time. The extension relaxes this to **one speaker per session**, so two separate sessions can each have a speaker simultaneously. To avoid misrepresenting the proposal, the server supports both behaviors and states which one is active in every `welcome` message:

| Server option | Behavior |
|---|---|
| `--floor session` (default) | One speaker per session. Independent sessions can speak concurrently. |
| `--floor global` | One speaker across the whole server, matching a strict single-channel walkie-talkie. |

When all users are in one group session, both modes behave identically.

## Approved technologies

- Native Kotlin Android application using platform APIs only (no AndroidX/Compose/third-party runtime libraries).
- Python standard-library server.
- IPv4 sockets: TCP port 6000 (control, length-prefixed JSON) and UDP port 6001 (voice, versioned binary packets); 5000/5001 until 2026-12-09 (see `DECISIONS.md`).
- Android `AudioRecord` and `AudioTrack`; PCM signed 16-bit little-endian, mono, 16 kHz, 20 ms frames.
- Gradle Wrapper, Git, ADB, Wireshark, and TShark for development and verification.
- JUnit 4 and the reference `org.json` implementation as **test-only** Android dependencies (see `DECISIONS.md`).

## Exclusions

Outside scope: network monitoring dashboard, RSSI interface, frequency/channel interface, latency/packet-loss dashboard, administrator dashboard or accounts, database, cloud services, voice message storage, text messaging, internet-based communication, background microphone capture, and unnecessary animations or frameworks. Internal diagnostic counters and Wireshark analysis are permitted. Automatic server discovery is optional and deferred.

NetVoice does **not** provide authentication, confidentiality, or encryption. The UDP token and resume token only bind packets and reconnections to a TCP session on a trusted LAN; they are not security controls.

## Frequency bands

NetVoice uses ordinary IP sockets. The 2.4 GHz or 5 GHz band is chosen by the phone's and router's Wi-Fi hardware; NetVoice neither generates nor controls radio frequencies. Operation on a given band is claimed only when physically tested on that band.

## Verification constraints

- One Samsung Galaxy A17 has been verified. A second physical phone is required for phone-to-phone voice verification.
- Three devices are required to physically demonstrate one speaker with multiple listeners; four devices to demonstrate two independent two-person sessions.
- Simulated Python clients may verify protocol behavior but are never reported as physical-device evidence.
