# AI Act as Code

Technical controls, verifiable evidence and human oversight for a synthetic CV
demonstrator. Portfolio project; no real applicant data or automated legal
certification. The reusable core connects evidence to the exact system release.

See [the approved plan](docs/plan.md), [phase status](docs/progress.md),
[control catalogue](docs/controls.json) and [source register](docs/sources.md).

## Run locally

Requirements: native Docker Engine on WSL2/Linux, Compose >= 2.24.4, Python 3 and
Make. Docker Desktop is not required. From this directory:

```bash
make up
make smoke
```

Open **http://127.0.0.1:18086**. Local OpenAPI UI: `/docs`. PostgreSQL is internal;
API, worker and migrator run as UID 10001 with read-only filesystems. Credentials
are generated once and retained in ignored `.local/`; the API sees token hashes,
and plaintext local tokens are in `.local/api-tokens.json` (0600). Do not commit
or share that file. `make up` preserves credentials and the database volume.

`make down` stops the project without deleting its volume. The smoke creates
synthetic registry entries, verifies auth/roles/idempotency, and runs a persistent
snapshot job. A snapshot is registry data, not a model assessment or dossier.

## Current API

Bearer credentials identify an operator, reviewer or auditor. All authenticated
roles can read; only operators can register systems or request jobs. Writes
require `Idempotency-Key`; matching retries return the same resource, changed
payloads return 409. No public write endpoint or model invocation exists.

| Route | Purpose |
|---|---|
| `GET /health/live`, `/health/ready` | Process and migrated-database readiness |
| `GET /v1/me` | Authenticated identity and roles |
| `POST /v1/systems` | Register an immutable synthetic system version |
| `GET /v1/systems`, `/v1/systems/{id}` | Read registered system versions |
| `POST /v1/systems/{id}/snapshots` | Queue an asynchronous registry snapshot |
| `GET /v1/jobs/{id}` | Inspect persistent status and result |

Jobs use PostgreSQL row locks, expiring leases, fencing tokens and bounded retries.
An expired worker cannot renew or finish a lease taken over by another worker.
Runtime cannot create schema objects, modify migrations or rewrite foundation
events. Phase 3 adds per-system chains and signed checkpoints; external archival
and analytics integration are tracked in `docs/progress.md`.

## Development and verification

Python 3.12 and uv 0.13.7. Native Docker Engine and Docker Compose on WSL/Linux
are the environment for both local runtime and production. Subsequent phases add
verifiable audit, human review and release controls.

```bash
uv sync --frozen
uv run --frozen pytest tests/unit
uv run --frozen ruff check .
uv run --frozen mypy
uv run --frozen aac contracts --output contracts
make test
```

`make test` builds an isolated temporary Docker project with a fresh PostgreSQL
database, performs live HTTP checks and real-database integration tests, then
removes only that project's volumes. It also verifies restart recovery. It never
uses the development database. GitHub Actions runs formatting/types/unit tests,
schema drift checks and the same Docker tests without repository secrets.

`make eval` runs the frozen logistic-regression classifier on reserved synthetic
reference features in the native Docker trainer. It fails below macro-F1 0.85.
This does not measure LLM extraction or fairness. `make train` explicitly replaces
the numeric model artifact using train/validation only; it never consults holdout.

## Synthetic assessments (phase 2)

The reproducible generator produces 6,000 ES/CA/EN CV variants from 2,000 base
identities. A base identity and all its translations share one partition. Gender
and age-band metadata are evaluation-only and excluded from CV text, model
features and the case API. The published dataset and model digests bind each job
to its versions; stale work fails instead of silently using a different model.

New authenticated routes:

| Route | Purpose |
|---|---|
| `GET /v1/dataset`, `/v1/model` | Dataset and frozen numeric model metadata |
| `GET /v1/cases`, `/v1/cases/{case_id}` | Generated CVs, without protected attributes or labels |
| `POST /v1/systems/{id}/assessments` | Queue `{case_id, source}`; sources `synthetic_reference` / `inferagate_live` |
| `GET /v1/jobs/{id}` | Persisted extraction, citations, score and log-odds explanation |
| `GET /v1/evaluations/reference` | Measured classifier baseline, distinct from LLM extraction |

Only generated case IDs are accepted; arbitrary text/file uploads are rejected.
Both modes require human review. Reference mode is labelled and calls no LLM.
Unknown experience or missing skills produce an abstention, not imputed zeroes.

```bash
python3 scripts/assessment_smoke.py            # real API/worker, reference extraction
make eval                                     # genuine classifier holdout measurement
make up-inference                             # optional isolated local InferaGate + Ollama
python3 scripts/assessment_smoke.py --live     # real API/worker/InferaGate/model path
make eval-live                                # explicitly invokes a 24-case real-LLM pilot
python3 scripts/assessment_smoke.py --live --output .local/assessment.json
uv run --frozen aac replay --input .local/assessment.json
```

`up-inference` snapshots InferaGate commit `ac0b3cc6b8fcee3c668e9cfe96699dd1f80e76a6`
from the existing local repo and installs a hashed dependency lock. It mounts an
existing Qwen3:4B model cache **read-only**, with new gateway state and identity.
No paid provider keys are loaded. NVIDIA container support is required; this
optional overlay was verified with Docker Compose 5.7.1. Override
`--gateway-source`, `--model-volume`, `--model` in `scripts/prepare_inference.py`
for another machine, then use the explicit three Compose files shown in Makefile.
SQLite is confined to this optional local gateway fixture; the core always uses
real PostgreSQL. No other portfolio stack is started or modified.

The dedicated gateway alias has no fallback and both caches are disabled. Client
validation additionally rejects cache hits, unexpected backend/model/weights,
truncated responses and unsupported citations. JSON Schema is sent through
`response_format`, with bounded output and reasoning disabled. Replaying a score
uses the retained extraction and numeric artifact, without regenerating the LLM output.

`eval-live.yml` is manual, restricted to main, and references the `live-evaluations`
environment. It requires an explicitly configured budgeted gateway key plus
endpoint/backend/model variables; it never runs on PRs. Configure environment
branch restrictions/reviewers before enabling remote use. Local GPU pilots are
separate from default CI. See `docs/model-card.md` for evaluation limits and failures.

Measured reference classifier macro-F1: **1.0**, on 417 reserved synthetic base
identities (1,251 language variants), using oracle features. The first 24-case
real-LLM reserved pilot failed: 22/24 completed, extraction F1 **0.94898**. A prompt
correction passed validation and regression on the same 24 test cases (F1 **1.0**,
full coverage). This is regression evidence, not a fresh unseen acceptance result.
See [phase-2 verification](docs/validation-phase2.md) and the original JSON reports.

To stop the inference installation while preserving data/model cache:

```bash
docker compose --env-file .local/inference/runtime.env -f compose.yaml -f compose.override.yaml -f compose.inference.yaml down
```

## Production boundary

Phase-3 archive runtime: `make up-archive` starts a separated signer/archivist and
private native S3 fixture. It persists signed batches before writing, requires
create-only writes and exact read-back, then publishes separate checkpoints.
See [archive operations](docs/archive-operations.md). This tests the S3 adapter,
not Cloudflare retention; real R2 access is still pending. Production requires
separate checkpoint credentials and recent 365-day retention inspections.

`compose.yaml` is the common native Docker definition. `compose.override.yaml`
adds only a loopback local port. Production uses an explicit overlay and the
same built application image, selected by immutable digest:

```bash
# Set AAC_REGISTRY_IMAGE, AAC_IMAGE_DIGEST and AAC_SECRETS_DIR.
# Analytics: AAC_ANALYTICS_REGISTRY_IMAGE and AAC_ANALYTICS_IMAGE_DIGEST.
docker compose -f compose.yaml -f compose.production.yaml config --quiet
```

The production overlay removes source builds and published ports and sets resource
limits. Use a distinct project name/secret bundle at the destination. Actual remote
deployment, Cloudflare identity/tunnel, external backup custody and recovery drills
belong to phase 7 and require destination access. No remote deployment is claimed.

Only checked-in synthetic fixtures are allowed in tests or public artifacts.
Secrets stay outside Git. No remote deployment exists until validated at its target.

## Verified audit and rebuildable analytics (phase 3)

`GET /v1/systems/{id}/audit` returns the authenticated per-system chain. Job requests
and results commit with canonical hashes; a PostgreSQL trigger enforces ordering.
Legacy history is labelled explicitly. Offline Ed25519 verification needs external
trust, expected system and an independently held checkpoint. Key rotation and
revocation have distinct verification behavior.

```bash
make up-archive
make audit
make test-analytics
```

`make audit` exercises the actual local API/worker/archivist/S3 path, recovers every
event of a synthetic assessment against its checkpoint, then builds/rebuilds an
Iceberg projection and expires old derived snapshots. It checks that original and
checkpoint bytes remain unchanged. Results are saved in `.local/phase3-drill.json`.
This is a local S3 fixture, not evidence of R2 deployment or off-host custody.

The analytics tool runs with no network or credentials. Only its own warehouse is
writable; recovered evidence/public trust are mounted read-only. OpenLineage JSON
binds the verified source checkpoint to the resulting Iceberg snapshot. SQLite is
used for this rebuildable catalogue; the core remains PostgreSQL. See the
[analytics decision](docs/adr/0005-rebuildable-iceberg.md).

For inspection outside the drill, run `aac project-audit --help` inside the native
Docker analytics image. Production promotes this separately tested analytics image
by immutable digest using `AAC_ANALYTICS_REGISTRY_IMAGE` / `AAC_ANALYTICS_IMAGE_DIGEST`.
Audit signing and retention
configuration credentials never reach the analytics service or application API.

## Human review

Open `/review` on the local application and use the reviewer token from the
local credential bundle. The queue shows completed assessments awaiting a
decision. Reviewers can inspect the synthetic CV, extraction citations,
recommendation and numeric explanation. A resolution requires a reason.
Tokens are kept in page memory for the current session.

`GET /v1/assessments/{job_id}/review` returns a proposal and its digest.
`POST /v1/assessments/{job_id}/review` requires the reviewer role, that digest,
a decision, a reason and `Idempotency-Key`. The initiating operator cannot
resolve their own assessment, including when assigned both roles.
An identical retry returns the existing resolution. A stale digest or competing
resolution returns 409. Human decisions and overrides have independent audit
events in the same transaction as the review. The original result remains
available via the job endpoint as the historical model proposal.

## Technical dossier and PDF provenance

Build the isolated native Docker tool with `make dossier`. Run `aac dossier-build`
inside that image with a release subject, signed evidence index, local evidence
files, public release trust and the project's C2PA certificate chain and key.
The corresponding `--help` lists the file arguments. Each evidence file is named
by its envelope UUID followed by `.bin` and resolved under the supplied directory.
The evidence authority signs a release-scoped descriptor, control outcomes and
evidence envelopes with `aac evidence-seal`. Keep its private key separate from
the archived audit signer, the C2PA signer and the verifying tool.

Generation checks the evidence signature, subject, freshness, references and
artifact hashes before rendering the Annex IV working draft in JSON, HTML and PDF.
Absent control results display as unavailable. The PDF carries an embedded C2PA
manifest signed under explicit project trust and binds the JSON and HTML digests.
`aac dossier-verify` checks that binding and the expected release using only the
public trust root. Responsible reviewers still determine the validity of technical
claims and standards applicability.

`make test-dossier` exercises native PDF signing, validation and tampering in a
network-disabled Docker container.

## Optional operational metrics

Set `AAC_OTEL_BASE_URL` to an OTLP HTTP collector base URL. The API, worker
and archivist export bounded metrics when configured. They report route-template
latency and status, job attempts and outcomes, input/output token counts,
archived/failed batches, and backlog age observed on archive status reads.
The metrics omit CV text, IDs, request bodies, credentials and model replies.

The optional `compose.telemetry.local.yaml` overlay starts a pinned native
collector with an internal OTLP listener and local diagnostic output. Combine
it with `compose.yaml`, the loopback override and any archive/inference overlays
already in use. The collector publishes no host ports.

`AAC_TEST_OTEL=1 make test` exercises native PostgreSQL, the archive fixture and
read-back of API, worker and archive metric names from the collector.
Actual provider costs, sustained-volume limits and remote alert delivery require
destination validation.

## License

[MIT](LICENSE).
