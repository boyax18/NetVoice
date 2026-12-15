# Known limitations

## By design

- **No user authentication.** Usernames are display names, not verified identities. Anyone with the public app and a path to the server can connect with any unused name and join any group channel. A connected name cannot be taken over without its session token. Private calls stay limited to their two members.
- **Up to 1.4.0: no encryption.** Versions 1.4.0 and earlier send control messages and voice in clear. 1.5.0 encrypts them; see "Communication encryption (1.5.0)" below.
- **Background Listening is opt-in.** With it off, leaving the app disconnects it and returning starts a reconnect. With it on, the foreground service receives voice and invitations over the local Wi-Fi connection when Android permits. A completely powered-off phone cannot receive live voice. Force-stop ends the service, and deep Doze or device battery restrictions can interrupt LAN access. Notification controls depend on Android notification and lock-screen settings.
- **Half-duplex.** One speaker per session (default) or per server (`--floor global`). Maximum talk time 60 s by default.
- **Uncompressed audio.** PCM at 256 kbps per stream (~275 kbps on the network; about 286 kbps with 1.5.0 encryption). The server sends one copy per listener.
- **Manual configuration.** IPv4 only. The Windows console updates its address list, and users replace an outdated server IP on the phone. A server listening on one explicitly selected IP needs a restart if that IP disappears.
- **Fixed groups.** Group channels are set when the server starts; users cannot create groups.
- **Private calls and invitations.** A call to an idle receiver starts if the caller's floor is clear. Receivers in groups and private calls can accept or decline. Each user can have one pending invitation, which expires after 30 s. An accepted switch can wait up to 60 s for active transmissions. The client discards any still-buffered audio from the old session at the switch.
- **In-memory server.** A server restart clears sessions and invitations; phones reconnect and rejoin their last group (the group before a private call), but private calls are not restored.
- **Simple loss concealment.** An isolated lost frame is replaced by an attenuated copy of the previous frame; longer gaps are skipped.
- **Older versions.** Apps before 1.2.0 lack invitation controls. APK 1.2.2 can read and answer existing invitation messages, but it has no waiting display or Background Listening. Use server and APK 1.3.0 for the complete workflow.
- **Reachability.** Without internet, NetVoice still requires a permitted IPv4 path to the laptop for TCP 6000 and bidirectional UDP 6001. An isolated network without that path cannot join. Behind NAT, each client's UDP endpoint needs a distinct mapping. On a multi-adapter server the UDP reply must arrive from the server IP entered in the app.
- **Reconnection delay.** After the selected Wi-Fi loses its IPv4 address, NetVoice waits for usable Wi-Fi. Server connection failures after login back off 1, 2, 4, 8, 8 … s. An unanswered TCP attempt also waits up to 5 s (7.4 s recovery was measured on the A17 during an earlier server-restart test).
- **Microphone source varies by phone.** NetVoice records from `MIC` (no echo cancellation or noise suppression), because on the Galaxy A17 `VOICE_COMMUNICATION` was about 40 dB quieter. Levels on other phones are untested. Hold the phone 10–30 cm from the mouth.
- **Wi-Fi stalls.** On a busy 2.4 GHz network the phone's Wi-Fi can pause for seconds (one ~3.2 s downlink stall observed in 10 minutes). To keep latency bounded, the jitter buffer drops audio that arrives too late or piles up after a stall, so words spoken during a stall can be lost.

## Application updates (1.4.0)

- **Not instantaneous.** Background checks are requested every 15 minutes, the shortest period WorkManager allows. Android defers them in Doze, in app-standby buckets, under battery saver and on devices with aggressive vendor battery management, so a notification can arrive hours after publication. Opening NetVoice, the connection screen, or tapping **Check for Updates** checks immediately (automatic checks are throttled to one per 5 minutes).
- **Force-stop.** Force-stopping NetVoice cancels its scheduled checks until the app is opened again. A powered-off phone does not check.
- **Internet required.** Update checks need Wi-Fi with internet or mobile data. A LAN-only Wi-Fi network cannot reach GitHub; captive portals that need a sign-in cause a secure-connection failure. Voice on the LAN is unaffected either way.
- **GitHub rate limits.** Anonymous GitHub requests are limited per public IP address, which a school's NAT may share among many phones. A rate limit postpones automatic checks for 15 minutes to 6 hours. The website's version display uses the GitHub API and falls back to the permanent download link if the API is unavailable.
- **User confirmation.** Android always asks the user to confirm the installation, and "Install unknown apps" must be allowed for NetVoice once. Updates never install silently or during a transmission.
- **Notifications.** On Android 13 and later, update notifications need the notification permission; users can turn them off in the app or in Android settings, and checks inside the app still work.
- **1.3.0 and earlier.** These were debug-signed, have no updater, and must be uninstalled once and reinstalled from the website (their saved username, server address and options are lost). See `DECISIONS.md` (D-UPD-02).
- **No downgrade.** The updater accepts only higher versionCodes, and Android cannot downgrade in place. A faulty release is corrected by publishing a newer version (`RELEASE.md`).
- **Single trust root.** Losing the APK signing key would prevent in-place updates for all installations; losing the metadata key stops automatic updates until users install a new version manually. Backups and recovery are described in `RELEASE.md`.
- **1.4.0 communication is unencrypted.** Update downloads are protected by HTTPS and signatures, but 1.4.0 voice and control traffic are not. 1.5.0 encrypts them.

## Communication encryption (1.5.0)

- **Not end-to-end.** The server decrypts each speaker's voice and re-encrypts it for every listener. The server, and anyone who controls its host or its private key, can hear voice and read control messages.
- **Metadata stays visible.** An observer on the network can still see addresses, ports, packet sizes and timing (when and for how long someone talks), and key ids. With TLS 1.2 (Android 8–9) the server certificate is visible too.
- **Server identity depends on the owner's CA.** Phones trust only the Communication CA compiled into the app. If its private key or a server key is compromised, the fix is a new app release that lists the key as withdrawn, and phones are protected only once they update. There is no online revocation.
- **Certificates name IP addresses.** Phones refuse an address that the server's certificate does not name. If the server's IP changes, a new certificate must be issued (no app update needed).
- **Clock dependence.** A phone whose date is outside the certificate's validity shows "Server identity verification failed" until its date and time are corrected.
- **Coordinated cutover.** App 1.5.0 works only with server 1.5.0, and app 1.4.0 only with server 1.3.0. Users who have not updated cannot connect after the server is upgraded until they install 1.5.0 (internet needed once). There is no plaintext transition mode. Android cannot downgrade an app, so a rollback after publication means another release (`DEPLOYMENT.md` §5).
- **Voice address changes (S-UDP-10, corrected).** A copied voice registration no longer redirects a phone's voice: a new address must answer an encrypted challenge first, and the phone's current address is checked at the same time (`protocol/README.md` §4.2). Someone on the network path who relays that challenge and can also block the phone's own packets can still interrupt its voice, as anyone who can block packets can. The voice stays encrypted. A new address costs one extra round trip before voice moves to it.
- **TLS 1.2 session resumption.** Android 8–9 phones using TLS 1.2 can resume a TLS session from the server's memory cache. Each connection still receives a new session token and new voice keys.
- **Older Android versions.** Android 8–9 have no TLS 1.3 and may lack current security updates for their TLS libraries.
- **Server platform.** The deployed server's Python must use an OpenSSL release that still receives security fixes (OpenSSL 3.0 reached end of life on 2026-09-07; `DEPLOYMENT.md`).
- **Availability.** Encryption does not prevent flooding or Wi-Fi jamming. The server only bounds its own resource use: connection limits, timeouts, and dropping forged datagrams before decryption.
- **End of a transmission.** If a voice frame reaches the server after the speaker's release, the frame is dropped (at most the last 20–40 ms of a burst, `protocol/README.md` §4.3). This is not new in 1.5.0.
- **Performance thresholds are local.** The ENC-14 thresholds were approved for controlled local tests (loopback, simulated clients). They are not guarantees of latency, loss or capacity on the campus Wi-Fi or on phones.
- **Upgrade interruption.** The deployment tool stops the old server before starting the new one on the same ports: about 13–15 s from 1.3.0 and about 3 s between 1.5.0 containers in the local rehearsal. Connected users are disconnected; 1.5.0 phones reconnect, 1.4.0 phones need the update.

## Verification gaps (update as tests are performed)

- **1.5.0 encryption:** the server and wire format were verified independently with automated tests and simulated clients on loopback (Conversation 2). That covers the TLS policy, no plaintext fallback, modified, replayed and cross-session datagrams, certificate checks, and before-and-after captures with a key-logged decryption proof. The app was verified independently on the Android emulator (`bc166df`): server identity and compatibility, group and private voice, reconnection and Background Listening, including a 10 min 40 s locked-screen run. Performance was measured on loopback against 1.4.0. The S-UDP-10 correction (`0f9df04`) and the V-04 message fix (`e4f5bef`) still await independent retesting, and performance is to be measured again on them. **Physical-phone testing of 1.5.0 is deferred by the owner until after the release: it has not been run and is not passed.** The emulator does not suspend its CPU or drain a battery, so the screen-off wake lock and battery use remain unconfirmed on phones. See `ENCRYPTION_TRACKER.md` and `verification/PHYSICAL_TEST_CHECKLIST.md`.

- **Deployment tool:** rehearsed only locally (WSL2 Docker on the development laptop, development certificates), including a check through published ports on the Docker bridge. It has not run on the school server, with its firewall, Docker configuration and network, or with the production CA. Only one standalone NetVoice container is supported: Compose- or Swarm-managed containers, remapped host ports (rehearsals only, because the server tells phones its own UDP port), and non-Docker installations are deployed by hand (`DEPLOYMENT.md` §8.6). If the readiness check cannot reach the public address from inside the container, the tool rolls back; `--no-rollback` and the external check from a LAN computer are the documented fallback.

- **1.4.0 updater:** 1.4.0 is published and the website and QR destination are live. The public APK was installed on one physical phone (owner report). Automatic update installation was verified on the native Windows emulator with an isolated signed feed; it has not been tested on a physical phone, and no update has yet been delivered to a phone by the live GitHub release. The hosted CI emulator diagnostic still fails before installer confirmation. See `UPDATER_TRACKER.md`.

See `IMPLEMENTATION_TRACKER.md` and `TEST_REPORT.md` for current status.

- The 1.3.0 multi-phone call-switching, lock-screen and extended screen-off playback, local notification actions, battery-saving behavior, and audio performance comparisons require physical testing. The 1.3.0 phone install and Docker host port publishing remain unverified.
- The following observations apply to earlier releases (A17 instrumented in Checkpoints 6–7, and the owner multi-phone session observed on the server only).

- **Idle-call retest.** After the server was updated to 1.2.3, the owner confirmed that fresh idle calls, channel invitations, and calling again after a receiver leaves with an invitation pending all passed on phones. See `TEST_REPORT.md` for the supporting automated and server-log evidence.
- The owner reports that multi-device communication (up to 5 phones, 1.1.0) was successful, and the server log confirms two-way direct calls, group calls with up to 4 listeners per frame, busy denials and concurrent sessions. The phones were not instrumented. Intelligibility is the owner's judgment, and phone models, playback statistics and latency were not recorded.
- During that session the server counted 516 rate-limited frames (about 0.8% relative to 62,789 accepted). Tests confirm that 50 paced frames/s pass and that bunching can exhaust the 25-frame allowance. Duplicate audio previously consumed allowance before rejection. The aggregate counters do not establish the cause of those 516 drops.
- Offline operation was shown on the A17 during a ≈52 s internet outage with no cellular service. It was not captured with TShark, and playback on the receiving phone was not instrumented.
- Owner speech through `MIC` has not been recorded and measured by a simulated client (AUD-01). Loud speech close to the A17 peaked at full scale (possible clipping).
- The A17 trimmed ~8 % of the audio received from a second phone to bound latency. The cause (sender pacing or Wi-Fi bunching) has not been analysed.
- The microphone-permission denial path has not been exercised on a phone.
- End-to-end latency on phones has not been measured.
- Bands: Checkpoints 6–7 used 2.4 GHz (channel 7, router `192.168.100.0/24`). In the owner's session the laptop used 5 GHz (channel 36, another router, `172.28.53.0/24`), but the phones' bands were not recorded, so 5 GHz phone operation is not demonstrated. Cross-router operation (phones and laptop on different routers) has not been tested.
- Wi-Fi loss and roaming on the phone have not been tested (server restart, app backgrounding and explicit disconnect have).
