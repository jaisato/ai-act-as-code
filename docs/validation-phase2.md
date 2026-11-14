# Phase 2 verification — 2026-11-14

Implemented on `feat/phase-2-synthetic-assessments`, based on phase 1 merged at
`108ce6718648cc6ef7eb3bff74024b9554cad82c`. This phase provides reproducible synthetic
assessments, real InferaGate extraction and retained-fact numeric replay.

## Environment and runtime

Native Docker Engine 29.9.3 and Compose 5.7.1 on Linux/WSL. The production overlay
continues to use an immutable application image, with no source builds or public
ports. No production host was deployed.

The local API, PostgreSQL, worker, isolated InferaGate and Ollama services are
healthy. Application/gateway/model services run as UID 10001 with read-only root
filesystems. Model cache is mounted read-only; inference services publish no
host port. API binds only `127.0.0.1:18086`. Gateway state has its own volume;
SQLite is confined to that optional local integration fixture. The application
and integration tests use real PostgreSQL.

InferaGate source: `ac0b3cc6b8fcee3c668e9cfe96699dd1f80e76a6`, archived from the
existing repo without copying untracked files. Frozen hashed dependencies and
source/archive metadata are retained. No existing gateway or portfolio stack was
started or reconfigured. The existing Qwen3:4B cache is reused read-only, with
weights digest:

`sha256:359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7`

The alias has one backend, no fallback and no semantic/exact cache. The adapter
checks identity, weights metadata, completion status, bounded JSON Schema output
and exact supporting quotes. Generation disables reasoning and caps output at
768 tokens. Local GPU runs used no paid provider credentials.

## Verification

- `make ci`: formatting, lint/types, **27 unit tests**, **21 real-PostgreSQL
  integration tests**, real HTTP smoke, worker restart recovery and genuine
  frozen-classifier holdout evaluation passed. The isolated test project was
  removed afterwards.
- JSON Schemas regenerated for `AssessmentRequest` and `CVExtraction`.
- `alembic check` against the migrated local database: no upgrade drift.
- Live API → PostgreSQL job → worker → reference extraction passed.
- Live API → PostgreSQL job → worker → InferaGate → Qwen3:4B passed. Returned
  proposal has exact citations, numeric explanation and pending human review.
- `aac replay --input .local/live-assessment.json` reproduced the retained live
  score without an LLM call. It checks numerical consistency and citations, not
  the authenticity of stored history.
- Locked application Python runtime dependency audit: no known vulnerabilities
  reported at this execution. This does not audit OS/model assets or certify
  application security.

GitHub runs the same default CI. Remote real-LLM workflow is manual/main-only and
needs a configured protected `live-evaluations` environment, budgeted key and
endpoint identity. That remote workflow has not been enabled or executed.

## Dataset, model and actual measurements

Dataset: 2,000 independent base identities, 6,000 ES/CA/EN variants, base-identity
partitions. Protected metadata is absent from CVs, model inputs and public case
views. Known synthetic skills rubric; no real applicant data.

Dataset digest:
`sha256:6e12b17dff26a1a30aac882856fd7fc76623676d9ce7f7e3cb94d83e7bd54a0e`

Frozen logistic-regression JSON artifact:
`sha256:8e26e0fb98c32c9def0d0c35439a0d3c2fa0eb3bf6603f9d1ad87c5cdeb749f8`

| Execution | Cases | Extracted / scored | Extraction field F1 | Classifier macro-F1 on scored cases | Result |
|---|---:|---:|---:|---:|---|
| Classifier on reference attributes | 417 base / 1,251 variants | Oracle inputs | Not measured | 1.0 | Pass for synthetic reference rubric |
| Validation, recipe v3 | 24 | 24 / 24 | 1.0 | 1.0 | Pass |
| First reserved real-LLM pilot, recipe v3 | 24 | 22 / 22 | 0.94898 | 1.0 | **Fail**, coverage 22/24 |
| Validation, corrected recipe v4 | 24 | 24 / 24 | 1.0 | 1.0 | Pass |
| Repeat of the same test cases, recipe v4 | 24 | 24 / 24 | 1.0 | 1.0 | Regression pass after test exposure |

The first reserved pilot rejected two Spanish data-profile CV responses because
they invented Python/SQL. Quote validation remained strict. Recipe v4 clarifies
that allowed vocabulary is not a checklist and profile names do not establish
skills. The failed pilot was retained byte-for-byte; the repeat is explicitly
regression evidence, **not fresh unseen acceptance**. Recipe v4 digest:

`sha256:4d732592430bed260b4d61f4f67f69b6c32ba494734927974d354bbdf192141f`

Earlier development reports also retain the single-class selector bug, explicit
zero returned as unknown, and incorrectly structured years. Unknown information
now remains unscored, while explicit supported zero is valid. Failing complete
coverage cannot pass even if the scored-subset classifier F1 is 1.0.

Original reports, exact v3/v4 recipes and file checksums are indexed in
[the evidence manifest](evaluations/manifest.json). Checksums do not establish
signed custody; that control is pending phase 3.

## Remaining scope

Fresh larger-sample LLM evaluation, group fairness, uncertainty, perturbations and
adversarial robustness belong to phase 4. These results establish a working
synthetic demonstrator, not hiring validity or legal conformity. All assessments
still require human review; the resolution UI belongs to phase 5.

Chained/signed audit, R2 retention/export and Iceberg projection are phase 3.
Dossiers/C2PA, OPA promotion and remote deployment remain pending. Remote host,
SSH and R2/Cloudflare access have not been supplied. No infrastructure was bought.
