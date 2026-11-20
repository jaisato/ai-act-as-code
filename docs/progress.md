# Progress

| Phase | State | Evidence |
|---|---|---|
| 0 Contracts/specification | complete | main c13f073; versioned schemas and scoped catalogue with expected evidence |
| 1 Native Docker foundation | merged | PR #1, main 108ce67; 22 tests and CI passed |
| 2 Synthetic CV system | merged | PR #2, main 192f4fe; 6,000 CV variants, frozen model, live extraction and replay; 48 tests and CI passed |
| 3 Verifiable audit/R2/Iceberg | implemented; local verification complete | PRs #3/#4/#5/#6 merged; signed durable archives, anchored recovery, Iceberg/OpenLineage; 94 tests. Real R2/off-host verification pending access |
| 4 Fairness/robustness | verified on synthetic data | 417 reference identities, 36 fresh real-LLM pairs, fixed cohorts, bootstrap intervals and faulty-decision rejection. Verified post-review evaluator in PR #11; reviewed cohort collection pending |
| 5 Oversight/dossier/C2PA | verified locally | PRs #8 and #9, append-only review and overrides, JSON/HTML dossier, and embedded C2PA PDF under project trust |
| 6 OPA release gate | verified in Docker | Rego and signed-evidence gate; production promotion awaits a reviewed candidate and environment trust |
| 7 Remote/portfolio | local recovery and portfolio verified | Encrypted PostgreSQL restore, 9,000-request static Docker test, local OTLP and rollout runbook. Remote destination and approvals pending |

This file records actual checks and limitations. The accepted scope is in plan.md.

Phase-2 baseline is merged. Native local Docker stack is
running, including isolated optional InferaGate/Ollama. The reference classifier
holdout macro-F1 is 1.0 (417 base identities). The first reserved real-LLM pilot
failed (22/24 complete, field F1 .94898); corrected-prompt validation and regression
passed 24/24 with F1 1.0. Regression after test exposure does not establish unseen
acceptance. See [verification](validation-phase2.md) and [model card](model-card.md).

Phase-3 results: [verification](validation-phase3.md), [archive operations](archive-operations.md).
The local stack includes the isolated archivist/object store; analytics has no
network or store authority. The integrated drill recovered 3/3 events and left
originals/checkpoints unchanged after projection rebuild and snapshot expiration.

Phase 4 results: [verification](validation-phase4.md). Actual R2 bucket
inspection/off-host custody and remote destination access remain external prerequisites.
