# Technical decisions

## ENV-03

| Decision | Rationale |
|---|---|
| Initialize an independent Git repository at the NetVoice workspace root | Explicitly authorized; prevents staging or committing the unrelated parent repository's existing personal changes. No remote is configured. |
| Use AGP 9.1.1 with Gradle Wrapper 9.3.1 | AGP 9.1.1 officially supports API 37 and requires Gradle 9.3.1 or newer. This stable pairing supports the installed SDK while avoiding unnecessary SDK installs. |
| Use existing Java 25.0.4.1 | Gradle 9.3.1 explicitly supports Java 25 as a runtime. No JDK downgrade or extra JDK is needed. |
| Use AGP built-in Kotlin (KGP runtime minimum 2.2.10) | AGP 9 enables built-in Kotlin and carries its Kotlin Gradle plugin runtime dependency. Applying the separate Kotlin Android plugin is incompatible with AGP 9's new DSL and unnecessary. |
| Compile and target API 37; minimum API 26 | Use the installed, metadata-verified API 37 platform and the connected API 37 device; retain a practical lower app baseline without needing more SDK packages. |
| Keep the starter activity platform-native and dependency-free | ENV-03 requires only a launchable name display. No UI, networking, or audio framework is needed. |
| Keep the Python entry point inert | Provide a successful executable foundation without implementing TCP or UDP services before authorization. |

## Scope boundary (historical, ENV-03)

ENV-03 ended at project initialization. Later tasks were authorized on 2026-12-09 (see ENV-04).

## ENV-04 — governance and protocol (2026-12-09)

| Decision | Rationale |
|---|---|
| Continuous execution of ENV-04 … FIN-03 with checkpoints | Owner authorization in the master implementation prompt; recorded in `AGENTS.md` and `MASTER_WORKFLOW.md`. |
| Replace MON-01 … MON-04 with SES-01 … SES-04; redefine UI-03 as the communication selection interface | Monitoring dashboards are now excluded; owner explicitly authorized the replacement. The denominator stays 32. The MON tasks had never started, so no evidence is lost. |
| Remove `WifiInfo` wireless measurement from the approved technologies | RSSI/frequency monitoring is excluded. Wi-Fi band use is a property of the hardware, not of NetVoice. |
| Per-session speaking floor by default, with `--floor global` server option | The proposal implies one speaker at a time; the extension requires one speaker per session. Supporting both keeps the proposal's behavior available and makes the active mode explicit in `welcome.floor_scope`. |
| Groups are server-configured channels (`--groups`, default `General,Staff,Trainees`) | Deterministic, matches walkie-talkie channels, needs no administrator UI or persistence. |
| Direct sessions connect immediately without an accept step, unless the peer is busy | Mirrors a radio private call and avoids an invitation state machine; a user can leave at any time. Busy = already in a direct session or currently speaking. |
| Full-snapshot `roster` and `session` messages instead of deltas | Small user counts; snapshots are idempotent and avoid client desynchronization. |
| UDP endpoint learned from the source address of a token-bearing REGISTER | Works through NAT and across routed subnets; the client never needs to know its own address. |
| Audio forwarded unchanged; server validates source endpoint, session, speaker, burst, rate, and replay window | Simple, low-latency relay that is server-authoritative and prevents stale bursts from leaking. |
| Server-wide monotonically increasing `burst_id` | Distinguishes every talk burst so receivers and the server can reject stale packets. |
| Reconnection via `resume_token` that replaces a stale connection with the same username | Avoids a 15-second `username_taken` window after Wi-Fi drops while preventing name hijacking by other clients. |
| Header big-endian, PCM little-endian | Network byte order for protocol fields; PCM kept in Android's native format to avoid per-sample conversion. |
| No secure authentication or encryption | Out of scope for the proposal; documented explicitly so nothing is over-claimed. |
