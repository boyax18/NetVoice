# Known limitations

## By design

- **No security.** No authentication, confidentiality, or encryption. Use on trusted local networks only.
- **Foreground only.** The app disconnects when it leaves the screen (background voice is out of scope) and reconnects on return. The screen stays on while connected.
- **Half-duplex.** One speaker per session (default) or per server (`--floor global`). Maximum talk time 60 s by default.
- **Uncompressed audio.** PCM at 256 kbps per stream (~275 kbps on the network). The server sends one copy per listener.
- **Manual configuration.** IPv4 only; the server address is typed in. No automatic discovery.
- **Fixed groups.** Group channels are set when the server starts; users cannot create groups.
- **Private calls connect without acceptance.** A user already in a private call, or currently speaking, is reported as busy.
- **In-memory server.** A server restart clears sessions; phones reconnect and rejoin their last group, but private calls are not restored.
- **Simple loss concealment.** An isolated lost frame is replaced by an attenuated copy of the previous frame; longer gaps are skipped.
- **Reachability.** The laptop must be reachable from the phones (not behind NAT from their side), and TCP 5000/UDP 5001 must be allowed by its firewall and any routers in between.
- **Reconnection delay.** After a server restart or network loss, retries back off 1, 2, 4, 8, 8 … s. If the laptop firewall silently drops connection attempts while the server is down, each attempt also waits 5 s, so recovery after the server returns can take up to ~13 s (7.4 s measured on the A17).
- **Microphone source varies by phone.** NetVoice records from `MIC` (no echo cancellation or noise suppression), because on the Galaxy A17 `VOICE_COMMUNICATION` was about 40 dB quieter. Levels on other phones are untested. Hold the phone 10–30 cm from the mouth.
- **Wi-Fi stalls.** On a busy 2.4 GHz network the phone's Wi-Fi can pause for seconds (one ~3.2 s downlink stall observed in 10 minutes). To keep latency bounded, the jitter buffer drops audio that arrives too late or piles up after a stall, so words spoken during a stall can be lost.

## Verification gaps (update as tests are performed)

See `IMPLEMENTATION_TRACKER.md` and `TEST_REPORT.md` for current status. As of Checkpoint 6 (one physical phone plus the laptop simulated client):

- Speech captured through the `MIC` source has not yet been recorded from the owner (an acoustic test signal has).
- Offline operation (router internet disconnected, mobile data off) has not been demonstrated.
- The microphone-permission denial path has not been exercised on the phone.
- Phone-to-phone voice requires a second physical phone; one-speaker/multi-listener requires three phones; two concurrent sessions require four.
- End-to-end latency on phones has not been measured.
- Only 2.4 GHz (channel 7, one router) has been used. 5 GHz operation and cross-router operation have not been physically demonstrated.
- Wi-Fi loss and roaming on the phone have not been tested (server restart, app backgrounding and explicit disconnect have).
