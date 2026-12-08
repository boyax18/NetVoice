# Master workflow

## Mandatory execution order

**INSPECT → RECONCILE → PLAN → IMPLEMENT → TEST → VERIFY → COMMIT → REPORT**

1. **INSPECT** — Check the task boundary, workspace contents, existing behavior, toolchain, and Git state.
2. **RECONCILE** — Compare the request with project scope, prior decisions, and the tracker. Preserve existing work.
3. **PLAN** — Define the smallest implementation and measurable acceptance checks for the authorized task.
4. **IMPLEMENT** — Make only in-scope changes and update directly related documentation.
5. **TEST** — Run focused automated checks and record their exact results.
6. **VERIFY** — Confirm the requested behavior/build/device result independently; distinguish this from implementation.
7. **COMMIT** — Review the in-scope diff, verify the repository root, and commit only if authorized and a Git identity is configured.
8. **REPORT** — State implementation and verification status, commands/results, blockers, limitations, and next authorized task.

## Progress accounting

`IMPLEMENTATION_TRACKER.md` is the canonical list of exactly 32 task IDs and the fixed denominator for overall progress. Every task has distinct implementation and verification status. Report the numerator and denominator, not just a rounded percentage. A task is not verified by implementation alone.

ENV-01 and ENV-02 include owner-supplied environment evidence and separate agent revalidation notes. The available single phone does not satisfy later two-phone end-to-end testing.

## Evidence standard

Record only observed results. Identify the command, outcome, and whether evidence was owner-supplied or agent-revalidated. Do not infer success from a command being configured or a file existing. Do not claim task completion while required tests remain blocked or unrun.

## Task boundary

Stop after the authorized task. The next planned task after ENV-03 is ENV-04, TCP/UDP protocol specification.
