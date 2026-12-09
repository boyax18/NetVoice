# Known limitations

## By design

- **No security.** No authentication, confidentiality, or encryption. Use on trusted local networks only.
- **Foreground only.** The app disconnects when it leaves the screen (background voice is out of scope) and reconnects on return. The screen stays on while connected. Invitations reach only phones that have NetVoice open; a phone that goes to the background closes its pending invitation (`disconnected`).
- **Half-duplex.** One speaker per session (default) or per server (`--floor global`). Maximum talk time 60 s by default.
- **Uncompressed audio.** PCM at 256 kbps per stream (~275 kbps on the network). The server sends one copy per listener.
- **Manual configuration.** IPv4 only. The Windows console updates its address list, and users replace an outdated server IP on the phone. A server listening on one explicitly selected IP needs a restart if that IP disappears.
- **Fixed groups.** Group channels are set when the server starts; users cannot create groups.
- **Private calls need acceptance, one invitation at a time.** Each user can have only one pending invitation (sent or received), and an unanswered invitation expires after 30 s. Users who are speaking, in a private call, or answering another invitation cannot be invited. Accepting is refused while either user is speaking. There is no ringtone: the invitation is a banner with a short vibration.
- **In-memory server.** A server restart clears sessions and invitations; phones reconnect and rejoin their last group (the group before a private call), but private calls are not restored.
- **Simple loss concealment.** An isolated lost frame is replaced by an attenuated copy of the previous frame; longer gaps are skipped.
- **Older apps.** Apps before 1.2.0 ignore invitations (an invitation to them expires after 30 s), and their private-call taps become invitations that the other user must accept. Update every phone to the current release.
- **Reachability.** Without internet, NetVoice still requires a permitted IPv4 path to the laptop for TCP 6000 and bidirectional UDP 6001. An isolated network without that path cannot join. Behind NAT, each client's UDP endpoint needs a distinct mapping. On a multi-adapter server the UDP reply must arrive from the server IP entered in the app.
- **Reconnection delay.** After the selected Wi-Fi loses its IPv4 address, NetVoice waits for usable Wi-Fi. Server connection failures after login back off 1, 2, 4, 8, 8 … s. An unanswered TCP attempt also waits up to 5 s (7.4 s recovery was measured on the A17 during an earlier server-restart test).
- **Microphone source varies by phone.** NetVoice records from `MIC` (no echo cancellation or noise suppression), because on the Galaxy A17 `VOICE_COMMUNICATION` was about 40 dB quieter. Levels on other phones are untested. Hold the phone 10–30 cm from the mouth.
- **Wi-Fi stalls.** On a busy 2.4 GHz network the phone's Wi-Fi can pause for seconds (one ~3.2 s downlink stall observed in 10 minutes). To keep latency bounded, the jitter buffer drops audio that arrives too late or piles up after a stall, so words spoken during a stall can be lost.

## Verification gaps (update as tests are performed)

See `IMPLEMENTATION_TRACKER.md` and `TEST_REPORT.md` for current status. As of Checkpoint 8 (A17 instrumented in Checkpoints 6–7; owner multi-phone session observed on the server only):

- **Consent-based invitations (1.2.0) have only been tested with simulated clients.** No phone has run 1.2.0. The Accept/Decline/Cancel banner, vibration, 30 s expiry, refusal messages and return to the previous group have not been seen on a phone.
- The owner reports that multi-device communication (up to 5 phones, 1.1.0) was successful, and the server log confirms two-way direct calls, group calls with up to 4 listeners per frame, busy denials and concurrent sessions. The phones were not instrumented. Intelligibility is the owner's judgment, and phone models, playback statistics and latency were not recorded.
- During that session the server counted 516 rate-limited frames (about 0.8% relative to 62,789 accepted). Tests confirm that 50 paced frames/s pass and that bunching can exhaust the 25-frame allowance. Duplicate audio previously consumed allowance before rejection. The aggregate counters do not establish the cause of those 516 drops.
- Offline operation was shown on the A17 during a ≈52 s internet outage with no cellular service. It was not captured with TShark, and playback on the receiving phone was not instrumented.
- Owner speech through `MIC` has not been recorded and measured by a simulated client (AUD-01). Loud speech close to the A17 peaked at full scale (possible clipping).
- The A17 trimmed ~8 % of the audio received from a second phone to bound latency. The cause (sender pacing or Wi-Fi bunching) has not been analysed.
- The microphone-permission denial path has not been exercised on a phone.
- End-to-end latency on phones has not been measured.
- Bands: Checkpoints 6–7 used 2.4 GHz (channel 7, router `192.168.100.0/24`). In the owner's session the laptop used 5 GHz (channel 36, another router, `172.28.53.0/24`), but the phones' bands were not recorded, so 5 GHz phone operation is not demonstrated. Cross-router operation (phones and laptop on different routers) has not been tested.
- Wi-Fi loss and roaming on the phone have not been tested (server restart, app backgrounding and explicit disconnect have).
