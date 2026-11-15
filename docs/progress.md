# Progress

| Phase | State | Evidence |
|---|---|---|
| 0 Contracts/specification | complete | main c13f073; versioned schemas and scoped catalogue with expected evidence |
| 1 Native Docker foundation | merged | PR #1, main 108ce67; 22 tests and CI passed |
| 2 Synthetic CV system | merged | PR #2, main 192f4fe; 6,000 CV variants, frozen model, live extraction and replay; 48 tests and CI passed |
| 3 Verifiable audit/R2/Iceberg | in progress | PR #3 audit/signatures merged at 42b46e8; object archival and Iceberg/recovery feature PRs follow |
| 4 Fairness/robustness | pending | Classifier/extraction baseline measured in phase 2; group fairness, robustness and uncertainty pending |
| 5 Oversight/dossier/C2PA | pending | No generated dossier or certification |
| 6 OPA release gate | pending | No release authorization implemented |
| 7 Remote/portfolio | pending | Destination/access not supplied |

This file records actual checks and limitations. The accepted scope is in plan.md.

Phase-2 baseline is merged. Native local Docker stack is
running, including isolated optional InferaGate/Ollama. The reference classifier
holdout macro-F1 is 1.0 (417 base identities). The first reserved real-LLM pilot
failed (22/24 complete, field F1 .94898); corrected-prompt validation and regression
passed 24/24 with F1 1.0. Regression after test exposure does not establish unseen
acceptance. See [verification](validation-phase2.md) and [model card](model-card.md).

Next phase: chained audit, signing, external export/retention and rebuildable
analytics. R2/Cloudflare and remote destination access remain external prerequisites.
