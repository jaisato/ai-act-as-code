# Phase 3 verification — 2026-11-15

Implemented as separate reviewed feature PRs: [#3 audit/signatures](https://github.com/jaisato/ai-act-as-code/pull/3),
[#4 durable archival/recovery](https://github.com/jaisato/ai-act-as-code/pull/4),
and a dedicated [#5 stale-frontier correction](https://github.com/jaisato/ai-act-as-code/pull/5).
Iceberg, OpenLineage artifacts and the integrated local drill complete the
implementation. Real R2 deployment/off-host custody remains unverified because
destination/access has not been supplied.

## Implemented controls

- Per-system contiguous audit sequences, canonical SHA-256 chains and database
  insert enforcement. Domain state and audit commit/rollback together. Runtime
  cannot rewrite events or disable the trigger.
- Exact frozen job inputs and actual results retained in new events. Twelve
  pre-existing local events were migrated with explicit `legacy_backfill` origin;
  no pre-migration integrity claim is made. A pre-upgrade dump is retained locally.
- Ed25519 signed batch ranges, external public-key trust, key rotation/revocation
  and explicit expected checkpoints. Mutation, dropping, reordering, truncation,
  malicious rehashing and substitution of an older valid history are detected.
- Separated archivist role/key/store credentials. A durable pending outbox keeps
  signed bytes identical across retries. Originals and checkpoints are create-only
  and read back before the batch is marked verified.
- Unknown external history or missing verified objects blocks further signing,
  including after a partial local PostgreSQL rollback. One broken stream does not
  starve unrelated systems. Recovery needs original-store read access, public trust
  and the held frontier; it does not depend on write-time retention reports.
- Production requires separate original/checkpoint credentials by actual key
  identity, TLS and current matching retention inspections, initially 365 days.
  R2 configuration tooling preserves unrelated rules. R2 admins can remove locks;
  strict WORM is not claimed.
- Rebuildable Iceberg tables verify their complete input chain and frontier before
  creating a warehouse. Incremental/idempotent/concurrent runs, damaged projection
  detection, rebuild and derived snapshot expiration are tested.
- Analytics runs without network, signing/store/database credentials or writable
  original mounts. OpenLineage JSON binds the verified checkpoint version to an
  actual Iceberg snapshot; no remote lineage collector is claimed.

## Actual checks

`make ci` passed locally: formatting/types, schemas, **52 unit tests**, **34 real
PostgreSQL/native-S3 integration tests**, real HTTP/restart checks, unchanged
reference-classifier holdout evaluation, and **8 actual Iceberg/Arrow tests** in
native Docker without network/credentials. Total: **94 tests**.

The production overlay is checked with archive and analytics profiles active:
immutable image references, no source builds/published ports, no archive/admin
credentials in API/worker, and no network/secrets in analytics. The migrated local
database passes `alembic check` with no drift.

`make audit` exercised actual local API → reference assessment → PostgreSQL queue
and audit → signer/archivist → native S3 fixture → anchored recovery → Iceberg.
It recovered all **3 events** of the new synthetic assessment. Observed archival
wait after job completion was **5.074 seconds**; this is one observation, not a
load/SLA claim. Rebuilding the table and expiring previous snapshots left original
and checkpoint object bytes unchanged. The projection contains 3 verified rows.

The existing real local InferaGate/Qwen3 assessment path also passed after the
audit migrations and retains pending human review. This is an integration smoke,
not a new unseen model-quality evaluation.

Verified tool versions: PyIceberg 0.11.1, PyArrow 26.0.1 and OpenLineage Python
1.55.0. Application Python dependency advisory scan reports no known
vulnerabilities at execution time; this excludes OS/model/analytics-image auditing
and does not certify application security.

Actual artifacts and checksums: [phase-3 manifest](evaluations/phase3/manifest.json).
Default GitHub CI includes the isolated analytics tests; private feature PRs retain
the review discussion and validation history.

## Review findings and corrections

Review identified that a persistent failure in one stream could stop the cycle,
and that write-time retention requirements unnecessarily blocked read-only
recovery. Both were corrected in #4 and covered by regressions.

A further finding arrived around #4's merge: an older local outbox could overlook
newer remote ranges. #5 adds complete remote inventory reconciliation before
signing, and a real native-S3/PostgreSQL partial-rollback regression. Its review
and CI passed before merge; the original review thread is resolved against that
follow-up. No known blocking finding is intentionally left unresolved.

## Remaining deployment boundaries

The object server used in local checks is a pinned, isolated MinIO fixture. Its
administrative rewrite/delete capability is deliberately used by negative tests;
it is not evidence of Cloudflare bucket-lock enforcement. No R2 bucket or paid
infrastructure was created, and no actual R2 configuration/custody drill ran.

Real R2 endpoint, buckets, object credentials, configuration-token file paths and
independent checkpoint custody remain prerequisites to verify that deployment.
Local `.local/` copies are not off-host custody. Operational PostgreSQL restore,
unarchived-event RPO/RTO, Cloudflare/SSH access and remote rollout remain phase 7.
Fairness/robustness/uncertainty, human resolution/dossiers/C2PA and OPA release
gates remain phases 4–6. Technical evidence is not legal certification.
