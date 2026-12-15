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

## Engineering requirements

- Work within the authorized tasks (ENV-04 through FIN-03, and UPD-01 through UPD-13) and the approved scope in `documentation/PROJECT_SCOPE.md`.
- Inspect the relevant workspace and current Git state before changing files. Preserve existing functionality and unrelated user data.
- Resolve conflicting requirements against the approved project scope and record material technical decisions in `documentation/DECISIONS.md`.
- Keep changes focused, maintainable, and consistent with the native Kotlin Android client and Python standard-library server.
- Do not add cloud services, databases, or frameworks without approval.
- Never modify global development configuration or install/downgrade global tools without authorization. Explain why any extra SDK component or JDK is needed before installing it.
- Keep secrets, local machine configuration, and unrelated packet captures out of version control.

## Evidence and reporting

- Report progress from workspace evidence, not estimates, elapsed time, or intended work.
- Distinguish implementation from verification. Code existing is not proof that it builds or works.
- Report the exact commands and actual test/build/device results. Identify owner-supplied evidence separately from agent-revalidated evidence.
- Do not fabricate metrics, test results, compatibility claims, or completion.
- State blockers and limitations plainly. Do not claim completion until the task's acceptance criteria have been verified.
- Use the 32 IDs in `documentation/IMPLEMENTATION_TRACKER.md` as the fixed overall progress denominator; do not add or rename task IDs without owner authorization. (The owner authorized replacing MON-01 … MON-04 with SES-01 … SES-04 and redefining UI-03 on 2026-12-09.) The 1.4.0 updater uses its own fixed denominator of 13 (UPD-01 … UPD-13) in `documentation/UPDATER_TRACKER.md`; report implementation, automated verification, physical verification, manual preparation and release readiness separately.
- Label evidence as automated (simulated clients), single physical phone, or multi-phone physical. Never present simulated or emulator results as physical-device verification.
- A second physical phone is required for end-to-end voice verification; three devices for one-speaker/multi-listener and four for two concurrent two-person sessions.
- Do not disable Windows Firewall. Request authorization before creating any narrowly scoped firewall rule.

## Git safety

- Work only inside the NetVoice repository.
- Verify `git rev-parse --show-toplevel` is exactly `C:\Users\ronal\Documents\NetVoice` before staging or committing.
- Review the complete in-scope diff before staging. Never stage parent-repository or other personal files.
- Do not create or publish a remote without explicit approval. The existing `origin` (github.com/boyax18/NetVoice) may be read but never pushed to by an agent.
- Commit verified task changes only when Git identity is already configured; never invent an identity.
