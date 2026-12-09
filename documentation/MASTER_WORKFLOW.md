# Master workflow

## Mandatory execution order

**INSPECT → RECONCILE → PLAN → IMPLEMENT → TEST → VERIFY → COMMIT → REPORT**

Apply the sequence to each task or to a coherent batch of closely related tasks. Batching never merges acceptance criteria: each task keeps its own implementation and verification status.

1. **INSPECT** — Check the task boundary, workspace contents, existing behavior, toolchain, and Git state.
2. **RECONCILE** — Compare the request with project scope, prior decisions, and the tracker. Preserve existing work.
3. **PLAN** — Define the smallest implementation and measurable acceptance checks.
4. **IMPLEMENT** — Make only in-scope changes and update directly related documentation.
5. **TEST** — Run focused automated checks and record their exact results.
6. **VERIFY** — Confirm the requested behavior/build/device result independently; distinguish this from implementation.
7. **COMMIT** — Review the in-scope diff, verify the repository root, and commit when a Git identity is configured.
8. **REPORT** — State implementation and verification status, commands/results, blockers, limitations, and progress out of 32.

## Continuous execution (authorized by the owner on 2026-12-09)

The owner authorized continuous execution of ENV-04 through FIN-03. Work proceeds automatically through these checkpoints in dependency order without requesting approval after each successful task:

| Checkpoint | Tasks |
|---|---|
| 1 — Protocol and scope | ENV-04 |
| 2 — Networking | NET-01 … NET-04 |
| 3 — Audio | AUD-01 … AUD-04 |
| 4 — Push-to-talk and sessions | PTT-01 … PTT-04, SES-01 … SES-04 |
| 5 — Mobile interface | UI-01 … UI-03 |
| 6 — Integration and verification | TST-01 … TST-06 |
| 7 — Finalization | FIN-01 … FIN-03 |

Stop or request owner participation only for: physical testing that requires the owner's hands or devices, security-sensitive configuration (for example firewall rules), destructive operations, external permissions, or a critical unresolved blocker. When a physical check is blocked, continue independent work where safe and leave that verification incomplete.

Priority order when trade-offs are needed: (1) actual offline voice, (2) reliable one-to-one and group communication, (3) speaking permissions and recipient isolation, (4) stable mobile interface, (5) independent concurrent sessions, (6) documentation and demonstration.

## Progress accounting

`IMPLEMENTATION_TRACKER.md` is the canonical list of exactly 32 task IDs and the fixed denominator. Every task has distinct implementation and verification status. Report numerator and denominator, not only a percentage. A task is not verified by implementation alone. On 2026-12-09 the owner authorized replacing MON-01 … MON-04 with SES-01 … SES-04 and redefining UI-03; the denominator remains 32.

## Evidence standard

Record only observed results. Identify the command, outcome, and whether evidence was owner-supplied or agent-revalidated. Label evidence as **automated (simulated clients)**, **single physical phone**, or **multi-phone physical**. Do not infer success from a command being configured or a file existing. Do not claim task completion while required tests remain blocked or unrun.

## Continuation

If a session approaches its execution limit, record a continuation report in `TEST_REPORT.md` naming the current commit, completed and remaining tasks, test results, and blockers.
