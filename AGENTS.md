# NetVoice development instructions created by developer.

## Required workflow

Follow this sequence for every task or coherent task batch:

**INSPECT → RECONCILE → PLAN → IMPLEMENT → TEST → VERIFY → COMMIT → REPORT**

Do not skip a phase. A task may stop before COMMIT if Git identity is not already configured.

## Continuous execution authorization

On 2026-12-09 the owner authorized continuous execution of the remaining tracker tasks, ENV-04 through FIN-03, using the checkpoints in `documentation/MASTER_WORKFLOW.md`. Proceed between authorized checkpoints without requesting approval after each successful task. Stop or request owner participation only for physical testing, security-sensitive configuration (such as firewall rules), destructive operations, external permissions, or a critical unresolved blocker. Commits of verified task changes inside this repository are authorized.

## NetVoice 1.4.0 authorization (2026-12-15)

The owner authorized continuous execution of the NetVoice 1.4.0 automatic-update and distribution tasks UPD-01 through UPD-13, tracked separately in `documentation/UPDATER_TRACKER.md`: source code, dependency configuration (WorkManager), security, automated tests, APK compilation and signing, documentation, local commits and local release preparation. Request owner participation only for secure password entry, physical device interaction, required external permissions, critical blockers or unexpected destructive operations.

**Manual publication policy (supersedes any earlier automatic-publication authorization).** The owner alone publishes:

- Do not push commits or tags to any remote, create or publish GitHub Releases, upload release artifacts, trigger publication workflows, or change remote repository settings (including enabling GitHub Pages).
- GitHub Actions may run tests and validation only. No workflow may sign, tag, upload or publish an application release.
- Read-only `gh` commands (authentication status, repository and release queries) are allowed; authentication does not authorize publication.
- Exact owner steps are in `documentation/RELEASE.md`.

**Signing keys.** Reuse `C:\Users\ronal\.netvoice-signing\netvoice-release.jks` (alias `netvoice`) and `netvoice-metadata.p12` (alias `netvoice-metadata`). Never regenerate, replace, delete, move or upload them. Passwords are typed by the owner into `release/tools/prepare_release.py` in a local console only: never ask for them in chat, print, log, commit or pass them on a command line. Only public trust material belongs in `release/trust/`.

**1.4.0 scope limits.** Do not modify SmartMic, change the Python communication backend unnecessarily, change TCP 6000/UDP 6001 or the protocol, modify Docker deployment, or touch firewall, router, DHCP, DNS, VLAN or routing configuration. No Firebase, paid services or new application database. Do not bypass Android security or implement silent installation. TCP/UDP communication encryption is reserved for NetVoice 1.5.0.

## NetVoice 1.5.0 authorization (2026-12-15)

Task 1 (NetVoice 1.4.0) is closed and accepted under the revised acceptance criteria. The owner authorized Task 2, communication encryption, as ENC-01 through ENC-18, tracked in `documentation/ENCRYPTION_TRACKER.md`: inspection, threat model and architecture, local implementation, automated, emulator and local security tests, documentation, local commits and local release and deployment preparation. Present the security architecture and obtain owner approval before any irreversible protocol, trust-model or dependency decision (`documentation/SECURITY_ARCHITECTURE.md`). Request owner participation only for material architecture decisions, sensitive credentials, required hardware, publication, deployment or genuine blockers.

- Use established protocols and maintained libraries only: no custom cryptographic primitives and no ad hoc key-exchange protocol. Never disable certificate verification, never add a plaintext fallback, and never claim end-to-end encryption or that the system is fully secure.
- Communication keys are separate from `netvoice-release.jks` and `netvoice-metadata.p12`, which must not be regenerated, replaced, exposed or repurposed. No private key, password or secret in Git, logs, command lines or GitHub Actions; automated tests use disposable credentials.
- The manual publication policy above applies unchanged to 1.5.0: do not publish 1.5.0 before the owner approves coordinated server deployment readiness.
- **Release decision (owner, 2026-12-16).** Physical-phone verification is not a mandatory gate for publishing 1.5.0; record it as deferred, not passed. The release prerequisites are listed in `documentation/ENCRYPTION_TRACKER.md` ("Release decision"). Defects found later are evaluated for a 1.5.1 corrective release; do not start 1.5.1 without owner approval.
- **School server (192.168.3.32) safety.** The server is school property hosting unrelated Docker applications. Do not access or deploy to it; do not modify, stop, restart, remove or replace containers or services; do not change firewall, router, DHCP, DNS, VLAN, routing or IP settings; do not use sudo, bypass access restrictions, expose ports or touch unrelated systems, databases or files; do not interrupt users. Rehearse deployment locally. Actual deployment requires separate owner and school administrator authorization.
- Keep TCP 6000 and UDP 6001 unless a change is technically necessary and separately approved. Capture packets only on locally controlled devices and networks, never unrelated school traffic.
- **Approved architecture (2026-12-15, decisions D1–D5 in `documentation/SECURITY_ARCHITECTURE.md` §10):**
  - TLS 1.2/1.3 on TCP 6000 and AES-256-GCM on UDP 6001 (protocol 2);
  - pinned, hash-checked pyca/cryptography as the server's only third-party package;
  - a private NetVoice Communication CA compiled into the app;
  - a coordinated cutover with no plaintext transition mode.
- **Required gate.** Background Listening (BLR in `documentation/ENCRYPTION_TRACKER.md`) is a required Task 2 acceptance condition (owner direction, 2026-12-15).
- **Roles (owner direction, 2026-12-15).** One session implements and fixes; a separate verification session tests committed snapshots in its own worktree and keeps its record in `verification/`. The implementation session does not modify the verifier's worktree or files, and records independent verification only from the verifier's evidence. Coordinate the shared emulator and loopback ports 6000/6001; otherwise use ports chosen by the operating system on 127.0.0.1.
- Run the server, its tests and the release tool with the repository's `.venv` Python (`pip install --require-hashes -r server/requirements.txt`). Never install `cryptography` globally.

## Engineering requirements

- Work within the authorized tasks (ENV-04 through FIN-03, UPD-01 through UPD-13, and ENC-01 through ENC-18) and the approved scope in `documentation/PROJECT_SCOPE.md`.
- Inspect the relevant workspace and current Git state before changing files. Preserve existing functionality and unrelated user data.
- Resolve conflicting requirements against the approved project scope and record material technical decisions in `documentation/DECISIONS.md`.
- Keep changes focused, maintainable, and consistent with the native Kotlin Android client and the Python server (standard library plus the approved pinned `cryptography` from 1.5.0).
- Do not add cloud services, databases, or frameworks without approval.
- Never modify global development configuration or install/downgrade global tools without authorization. Explain why any extra SDK component or JDK is needed before installing it.
- Keep secrets, local machine configuration, and unrelated packet captures out of version control.

## Evidence and reporting

- Report progress from workspace evidence, not estimates, elapsed time, or intended work.
- Distinguish implementation from verification. Code existing is not proof that it builds or works.
- Report the exact commands and actual test/build/device results. Identify owner-supplied evidence separately from agent-revalidated evidence.
- Do not fabricate metrics, test results, compatibility claims, or completion.
- State blockers and limitations plainly. Do not claim completion until the task's acceptance criteria have been verified.
- Use the 32 IDs in `documentation/IMPLEMENTATION_TRACKER.md` as the fixed overall progress denominator; do not add or rename task IDs without owner authorization. (The owner authorized replacing MON-01 … MON-04 with SES-01 … SES-04 and redefining UI-03 on 2026-12-09.) The 1.4.0 updater uses its own fixed denominator of 13 (UPD-01 … UPD-13) in `documentation/UPDATER_TRACKER.md`; report implementation, automated verification, physical verification, manual preparation and release readiness separately. The 1.5.0 encryption work uses a fixed denominator of 18 (ENC-01 … ENC-18) in `documentation/ENCRYPTION_TRACKER.md`; report implementation, automated, emulator and physical verification and deployment separately.
- Label evidence as automated (simulated clients), single physical phone, or multi-phone physical. Never present simulated or emulator results as physical-device verification.
- A second physical phone is required for end-to-end voice verification; three devices for one-speaker/multi-listener and four for two concurrent two-person sessions.
- Do not disable Windows Firewall. Request authorization before creating any narrowly scoped firewall rule.

## Git safety

- Work only inside the NetVoice repository.
- Verify `git rev-parse --show-toplevel` is exactly `C:\Users\ronal\Documents\NetVoice` before staging or committing.
- Review the complete in-scope diff before staging. Never stage parent-repository or other personal files.
- Do not create or publish a remote without explicit approval. The existing `origin` (github.com/boyax18/NetVoice) may be read but never pushed to by an agent.
- Commit verified task changes only when Git identity is already configured; never invent an identity.
