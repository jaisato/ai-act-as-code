# Implementation plan — AI Act as Code

Approved in conversation 2026-11-14. Native Docker Engine + Compose on WSL/Linux
for local development and Linux production; no Docker Desktop dependency.

## Product and decisions

Reusable technical-control core and a synthetic CV demonstrator: extraction →
classification → human review → verifiable audit → evaluations → Annex IV dossier
→ OPA release decision. This produces evidence of technical controls, not legal
certification. One organization, two professional profiles (backend/data),
synthetic Spanish/Catalan/English CVs. Protected attributes are evaluation-only.

- Private repository `jaisato/ai-act-as-code`; public read-only demo and private operations.
- InferaGate for LLM calls; OTel to a configurable receiver, without requiring Observatory.
- Existing VPS with isolated Compose resources. No infrastructure purchase is authorized.
- R2 retention and integrity verification; administrators can remove locks (not strict WORM).
- Incremental budget <= EUR 30/month: initial caps 10 LLM, 5 storage/backup, 15 reserve.
- Proposed domains `ai-act.jasato.com` and `ai-act-admin.jasato.com`; confirmation pending.
- Remote host/SSH, R2/Cloudflare scopes, GHCR read and InferaGate access remain prerequisites.

## Architecture

Python 3.12, FastAPI/Pydantic, PostgreSQL 17/SQLAlchemy/Alembic, persistent leased
PostgreSQL worker queue, scikit-learn/Fairlearn, Jinja/HTMX ES/EN UI, OPA/Rego v1,
Jinja HTML/JSON/PDF dossier and C2PA PDF provenance. R2 original evidence and
separate PyIceberg analytic projections; OTel and OpenLineage with optional Marquez.
Pin dependencies in uv.lock and base images by digest. Promote the tested image
by digest; generate evidence packages outside the image to avoid circular identity.

Versioned contracts: SystemDescriptor, EvidenceEnvelope, ControlResult,
ReleaseManifest and trusted EvidenceProvider. `/v1` APIs register systems,
create/query assessments, review results, collect evidence, build dossiers,
evaluate policies and verify audit bundles. Async jobs return 202 and job ID;
idempotency keys guard writes and stale reviews return 409. CLI supports offline
verification. Schema validation is not evidence authentication or a compliance check.

### Data and models

Reproducible generator with objective professional-skill rubric, fixed seeds,
train/validation/test partitions separated by base-case identity (including all
variants). Initial logistic regression over professional features; explain feature
contributions. LLM extraction must cite input spans and pass strict schema/range
checks; unknown remains unknown. Use a dedicated InferaGate alias without semantic
cache and record the actual evaluated model, prompt and extraction. Reject an
unevaluated fallback. Replay from retained extraction/model, not LLM regeneration.

### Audit, dossier and policy

Atomic domain changes + events, per-system sequences and canonical chained hashes.
Runtime role cannot edit/delete audit events. Signed unique export batches to R2,
read-back verification, checkpoints outside the VPS, separated signing/config
credentials, configurable initial 365-day retention. Iceberg is rebuildable and
cannot compact/delete original retained evidence. Demonstrate limits against admins.

Annex IV sections: purpose, design, data, tests, oversight, risks, changes, reference
standards and monitoring. Numbers come from structured evidence; LLM prose is a
reviewed draft. Validate citations' existence/integrity/subject, without treating
that as proof of semantic truth. Missing human statements remain pending. C2PA PDF
uses project trust anchors and does not attest legal correctness. All demo
classifications need human resolution; preserve the original proposal and reason.

OPA denies promotion for missing mandatory evidence, critical failures, required
pending reviews, invalid signatures or stale/mismatched release subjects. Pipeline:
build → evaluate same image → collect evidence → human review → OPA → promote digest.

## Phases and exit criteria

| Phase | Scope | Exit |
|---|---|---|
| 0 | Contracts, requirements matrix, threats, ADRs, pinned foundations | Each control has source, actor, check and evidence; schemas tested |
| 1 | Native Compose, API, database, migrations, auth/roles, durable worker | One-command start; persistent job survives worker loss; isolated real-DB tests |
| 2 | Synthetic generator, model, InferaGate extraction, explanations | Complete reproducible assessment and frozen dataset/model identities |
| 3 | Chained audit, signatures, R2 export/retention, Iceberg projection | Detect tampering and recover exports without lost events |
| 4 | Fairness, robustness, uncertainty, faulty model fixtures | Injected regressions trigger verified failures |
| 5 | Human queue, overrides, transparency, Annex IV dossier, C2PA | Reconstruct review and verify dossier/provenance |
| 6 | Rego gates, provenance checks, CI/image promotion | Reject incomplete release; promote the tested digest |
| 7 | Remote operation, backups, rollback, public demo and portfolio | Verify destination, restore and rollback |

Use reviewable feature PRs per phase, record checks and limitations. CI begins in
phase 1; real-LLM evaluations from phase 2 run only in protected budgeted workflows.
Estimated total 90–120 hours (8–12 part-time weeks), not a delivery promise.

## Acceptance

- Classifier holdout macro-F1 >= .85; extraction field F1 >= .95, reported separately.
- Benign perturbation macro-F1 loss <= .05; equalized-odds difference <= .10 in fixed groups.
- Demographic parity, pre/post human decisions, per-group/language errors, 95% bootstrap CIs.
- At least 100 observations and 30 of each class per gated group; insufficient data blocks.
- These are engineering demo thresholds, not statutory limits or real-candidate validity.
- Every finalized decision reconstructible. Every mandatory negative scenario detected.
- Dossier generation <5 minutes with evaluations already computed. Normal archive lag <60s.
- 10 public-read requests/s for 15 minutes; no authorization or integrity failures.
- Test mutation/drop/reorder/truncate against checkpoint, signature substitution/rotation,
  concurrent/idempotent requests, PG failure atomicity, R2 outage/retry/recovery, LLM
  timeout/invalid JSON/budget exhaustion/injection, role violations/stale review, missing
  citations/wrong release subjects, absent policies/evaluation errors, altered PDFs.
- No public mutation or LLM invocation. Explicit artifacts from fixtures vs real executions.

## Operations and deliverables

Local origin 127.0.0.1:18086; production Compose with unprivileged processes, separate
migrator, internal DB, health/resource limits and Cloudflare Tunnel/Access plus app auth.
Public demo is an approved static package, not a view over operational tables.
Metrics: queue, failures, export lag, integrity, spend. Encrypted daily off-host backup;
initial operational RPO 24h / RTO 2h, independent recovery of already archived events.
Remote is pending until destination validation, not complete when templates exist.

Deliver README/spec, contracts/generator, make test/eval/audit/dossier commands,
control matrix, JSON/HTML/PDF dossier + verifiable download, ADRs, honest eval report,
3–5 minute video and measured technical article. Real CVs, multitenancy and external
certification are outside this version.
