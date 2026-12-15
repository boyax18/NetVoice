# NetVoice 1.5.0 communication encryption tracker (ENC-01 … ENC-18)

This tracker is separate from `IMPLEMENTATION_TRACKER.md` (32 IDs) and `UPDATER_TRACKER.md` (13 IDs), whose denominators and history are unchanged. The fixed denominator here is **18**. Implementation, automated verification, emulator verification, physical verification and deployment are tracked separately; source files existing or code compiling is not counted as verification. The design is in `SECURITY_ARCHITECTURE.md`.

Evidence labels: **[auto]** automated tests (Python, JVM, simulated clients, disposable keys), **[emulator]** an Android virtual device, **[1-phone]** one physical phone, **[N-phone]** several physical phones, **[owner]** owner-supplied, **[agent]** checked by the agent on this laptop.

Statuses: `Not started`, `In progress`, `Complete`, `Verified`, `Partially verified`, `Blocked`, `Awaiting approval`, `n/a`.

Last updated 2026-12-15. Baseline commit `478c0c1` (published 1.4.0). **The architecture (ENC-02) awaits owner approval; no protocol, trust-model or dependency change has been made.**

| ID | Task | Implementation | Automated verification | Emulator verification | Physical verification | Deployment |
|---|---|---|---|---|---|---|
| ENC-01 | Repository inspection and baseline verification | **Complete.** Documents, protocol, server and Android networking reviewed; Git state verified; Task 1 recorded | **Verified [auto]+[agent]:** 232 tests (91 + 101 + 40); 1.4.0 artifacts re-verified; protocol-1 capture analysed (`TEST_REPORT.md`) | n/a | n/a | n/a |
| ENC-02 | Threat model and security architecture | **Awaiting approval.** `SECURITY_ARCHITECTURE.md` (threats, options, proposal, decisions D1–D5) | n/a | n/a | n/a | n/a |
| ENC-03 | Certificate and cryptographic key management | Not started | Not started | n/a | n/a | Not started (owner creates the CA; school certificate needs authorization) |
| ENC-04 | Server-side TCP encryption | Not started | Not started | n/a | n/a | Not started |
| ENC-05 | Android-side TCP encryption | Not started | Not started | Not started | Not started | n/a |
| ENC-06 | Authenticated session establishment | Not started | Not started | Not started | Not started | n/a |
| ENC-07 | UDP voice encryption | Not started | Not started | Not started | Not started | n/a |
| ENC-08 | Packet integrity and replay protection | Not started | Not started | n/a | n/a | n/a |
| ENC-09 | Session key lifecycle and rekeying | Not started | Not started | n/a | n/a | n/a |
| ENC-10 | Private and group communication integration | Not started | Not started | Not started | Not started (needs 2–4 phones) | n/a |
| ENC-11 | Connection lifecycle and background compatibility | Not started | Not started | Not started | Not started | n/a |
| ENC-12 | Security failure handling and UI | Not started | Not started | Not started | Not started | n/a |
| ENC-13 | Wireshark before-and-after verification | **In progress:** protocol-1 baseline captured and analysed | Baseline **[auto]** only (loopback, simulated clients); encrypted capture pending | Not started | Not started | n/a |
| ENC-14 | Latency, bandwidth and scalability testing | Not started | Not started | Not started | Not started | n/a |
| ENC-15 | Security and functional regression testing | Not started | Not started | Not started | Not started | n/a |
| ENC-16 | Compatibility and migration testing | Not started (matrix proposed in `SECURITY_ARCHITECTURE.md` §7) | Not started | Not started | Not started | n/a |
| ENC-17 | Secure release preparation | Not started | Not started | n/a | n/a | Not started (owner signs and publishes) |
| ENC-18 | Documentation, deployment and rollback preparation | In progress: architecture and tracker documents | n/a | n/a | n/a | Not started (school deployment needs owner and administrator authorization) |

## Progress

| Measure | Result |
|---|---|
| Implementation | **1/18 (5.6%)** complete (ENC-01). ENC-02 awaiting approval; ENC-13 and ENC-18 in progress |
| Automated verification | **1/18 (5.6%)** verified (ENC-01) |
| Emulator verification | **0/18** |
| Physical verification | **0/18** |
| Deployment readiness | **Not ready.** Nothing is deployed; the school server was not accessed |

## Confirmed security properties

None yet. The baseline shows that protocol 1 exposes all control messages, credentials and voice (`TEST_REPORT.md`, ENC-01).

## Tracker reconciliation

The 18 IDs proposed by the owner were kept without renaming (`SECURITY_ARCHITECTURE.md` §11). Certificate tooling is part of ENC-03, the protocol-1 rejection notice and TLS-only listener of ENC-04, connection-state UI of ENC-12, the compatibility matrix of ENC-16 and the school deployment plan of ENC-18.

## Local commits

| Commit | Content |
|---|---|
| (this commit) | Task 1 closure, ENC-01 baseline, ENC-02 proposal, this tracker |

## Owner actions

1. Review `SECURITY_ARCHITECTURE.md` and decide D1–D5.
2. Later (after implementation): create the Communication CA in a local console, approve rehearsal tests with phones, sign and publish 1.5.0, and obtain school administrator authorization for deployment.
