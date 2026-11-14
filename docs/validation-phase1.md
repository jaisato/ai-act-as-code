# Foundation validation — 2026-11-14

This is a foundation test report, not model evaluation or legal compliance evidence.
CI status is available on the feature PR; the observations below are local executions.

## Environment

- Native Docker Engine 29.9.3, Linux (Ubuntu 24.04.5 LTS), Compose 5.7.1.
- Python container 3.12.16 and PostgreSQL 17.12; base images pinned by digest.
- uv 0.13.7 with frozen lockfile; development Python 3.12.3.
- Local API at http://127.0.0.1:18086; internal PostgreSQL, separate migrator/worker.
- API/worker use UID 10001, read-only root filesystem, tmpfs and no extra capabilities.

## Results

`make ci` passed:

- Ruff lint and formatting, mypy (11 source files).
- 5 unit tests: contract versions/shape/time/hash validation, evidence expectations,
  catalogue responsibilities and credential-store identity uniqueness.
- 17 tests against a disposable real PostgreSQL database: API authentication/roles,
  unknown/bad inputs, idempotency/conflicts, transaction rollback, concurrent identical
  registrations, concurrent claims, lost-worker recovery, stale-worker fencing,
  retry exhaustion, explicit/redacted database failure and runtime SQL privileges.
- Live HTTP smoke before and after worker restart, including a job queued while
  the worker was stopped and completed after it restarted.
- Production overlay renders immutable image references, no source builds and
  no published application/database ports. This was configuration validation.
- Test stack `aac-test-a76313fde6ef` removed with its own volumes; local stack retained.

`docker compose run --rm --no-deps migrator alembic check`:
No new upgrade operations detected.

Runtime dependency audit using pip-audit on the frozen non-development export:
no known vulnerabilities found at this check. This is an advisory database lookup,
not a guarantee of absence. The later test-client switch affected dev dependencies only.

Generated local credentials were checked against publishable files and remained
excluded from Git. Local tokens are not reproduced in this report.

## Boundaries

- Registry snapshots are persistent jobs, not assessments, dossiers or control passes.
- Foundation events are transactional and runtime-append-only; owner tampering is
  possible. Chaining, signatures, external checkpoints, R2 and Iceberg are phase 3.
- No CV classifier, InferaGate calls, fairness/robustness results, human review UI,
  C2PA dossier or OPA gate has been implemented in this delivery.
- Production overlay prepared; no remote deployment or recovery drill yet.
- Public landing is informational. Operational endpoints require private credentials.
