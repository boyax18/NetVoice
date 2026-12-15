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

## NetVoice 1.4.0: application updates and distribution (approved 2026-12-15)

Purpose: NetVoice lets faculty and school personnel directly contact OJT trainees when classrooms need televisions, computers, equipment setup, troubleshooting or other technical help, reducing unnecessary visits to the computer laboratory. Version 1.4.0 makes the app easy to install and keep current. Tasks UPD-01 … UPD-13 are tracked in `UPDATER_TRACKER.md`, separately from the 32 original IDs.

- Existing users are notified about, and can install, a new stable version after the owner manually publishes it as a GitHub Release. Checks run at app start, on the connection screen (before connecting to a server), on demand, and periodically in the background (WorkManager, about every 15 minutes, internet required). The comparison uses the numeric versionCode.
- Updates are verified before installation: ECDSA P-256 signed metadata, trusted signing key, SHA-256, package name, APK signing certificate, newer versionCode and Android compatibility. Android's installer always asks the user to confirm. Installation never interrupts a transmission and warns before ending an active connection or call.
- New users install from a permanent website (`https://boyax18.github.io/NetVoice/`, GitHub Pages) or a printed QR code pointing to it. The official file name is `netvoice.apk`.
- Update traffic uses the internet over Wi-Fi or mobile data and is independent of the NetVoice server and of the Wi-Fi-bound LAN voice sockets. Voice communication still needs no internet.
- Publication is manual and owner-only (see `AGENTS.md` and `RELEASE.md`).
- Out of scope for 1.4.0: TCP/UDP communication encryption (planned for 1.5.0), silent installation, Firebase or other push services, paid services, and any server, protocol or port change.

## NetVoice 1.5.0: communication encryption (authorized 2026-12-15)

Authenticated encryption of TCP control and UDP voice traffic on the offline LAN, tracked as ENC-01 … ENC-18 in `ENCRYPTION_TRACKER.md`. The proposed architecture (`SECURITY_ARCHITECTURE.md`) awaits owner approval: TLS on TCP 6000, AES-GCM-protected UDP 6001 datagrams keyed through TLS, server identity from a private NetVoice certificate authority compiled into the app. It is transport (hop-by-hop) encryption: the server can decrypt voice, and end-to-end encryption is not claimed. Usernames remain unverified. No internet is needed for communication. Deployment to the school server requires separate owner and school administrator authorization.

### Global versus per-session speaking restriction

The submitted proposal describes a walkie-talkie in which only one person speaks at a time. The extension relaxes this to **one speaker per session**, so two separate sessions can each have a speaker simultaneously. To avoid misrepresenting the proposal, the server supports both behaviors and states which one is active in every `welcome` message:

| Server option | Behavior |
|---|---|
| `--floor session` (default) | One speaker per session. Independent sessions can speak concurrently. |
| `--floor global` | One speaker across the whole server, matching a strict single-channel walkie-talkie. |

When all users are in one group session, both modes behave identically.

## Approved technologies

- Native Kotlin Android application using platform APIs only (no Compose or third-party UI libraries). The single approved runtime library is **AndroidX WorkManager 2.12.0** (owner-approved for 1.4.0 background update checks; it brings its own internal scheduling database and its AndroidX dependencies). NetVoice itself stores no new database.
- GitHub Releases (APK and signed update metadata) and GitHub Pages (static download website) for distribution, published manually by the owner. Release preparation uses the Python standard library and a JDK single-file Java tool.
- Python standard-library server.
- IPv4 sockets: TCP port 6000 (control, length-prefixed JSON) and UDP port 6001 (voice, versioned binary packets); 5000/5001 until 2026-12-09 (see `DECISIONS.md`).
- Android `AudioRecord` and `AudioTrack`; PCM signed 16-bit little-endian, mono, 16 kHz, 20 ms frames.
- Gradle Wrapper, Git, ADB, Wireshark, and TShark for development and verification.
- JUnit 4 and the reference `org.json` implementation as **test-only** Android dependencies (see `DECISIONS.md`).

## Exclusions

Outside scope: network monitoring dashboard, RSSI interface, frequency/channel interface, latency/packet-loss dashboard, administrator dashboard or accounts, database, cloud services (GitHub Releases and Pages are used only to distribute the app), voice message storage, text messaging, internet-based communication (the internet is used only to check for and download app updates), background microphone capture, and unnecessary animations or frameworks. Internal diagnostic counters and Wireshark analysis are permitted. Automatic server discovery is optional and deferred.

NetVoice does **not** provide authentication, confidentiality, or encryption for voice or control traffic. The UDP token and resume token only bind packets and reconnections to a TCP session on a trusted LAN; they are not security controls. (Application updates are the exception: they use HTTPS and signed metadata. Communication encryption is planned for 1.5.0.)

## Frequency bands

NetVoice uses ordinary IP sockets. The 2.4 GHz or 5 GHz band is chosen by the phone's and router's Wi-Fi hardware; NetVoice neither generates nor controls radio frequencies. Operation on a given band is claimed only when physically tested on that band.

## Verification constraints

- One Samsung Galaxy A17 has been verified. A second physical phone is required for phone-to-phone voice verification.
- Three devices are required to physically demonstrate one speaker with multiple listeners; four devices to demonstrate two independent two-person sessions.
- Simulated Python clients may verify protocol behavior but are never reported as physical-device evidence.
