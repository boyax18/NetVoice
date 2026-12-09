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

## Verification gaps (update as tests are performed)

See `IMPLEMENTATION_TRACKER.md` and `TEST_REPORT.md` for current status. At the time of writing:

- No physical-phone test of the new client has been performed (no device attached).
- Phone-to-phone voice requires a second physical phone; one-speaker/multi-listener requires three phones; two concurrent sessions require four.
- End-to-end latency on phones has not been measured.
- 2.4 GHz vs 5 GHz operation and cross-router operation have not been physically demonstrated.
- The protection level of `ACCESS_LOCAL_NETWORK` on the test device has not been confirmed.
