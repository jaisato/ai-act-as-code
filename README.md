# AI Act as Code

Technical controls, verifiable evidence and human oversight for a synthetic CV
demonstrator. Private portfolio project; no real applicant data or automated legal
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
roles can read; only operators can register systems or request snapshots. Writes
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
events. Hash chains, signatures and external archival are **pending phase 3**.

## Development and verification

Python 3.12 and uv 0.13.7. Native Docker Engine and Docker Compose on WSL/Linux
are the environment for both local runtime and production. Subsequent phases add
the CV system, human review and release controls.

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

`make eval` deliberately exits nonzero until model evaluations are implemented;
foundation tests are not substitutes for quality/fairness results.

## Production boundary

`compose.yaml` is the common native Docker definition. `compose.override.yaml`
adds only a loopback local port. Production uses an explicit overlay and the
same built application image, selected by immutable digest:

```bash
# Set AAC_REGISTRY_IMAGE, AAC_IMAGE_DIGEST and AAC_SECRETS_DIR for the destination.
docker compose -f compose.yaml -f compose.production.yaml config --quiet
```

The production overlay removes source builds and published ports and sets resource
limits. Use a distinct project name/secret bundle at the destination. Actual remote
deployment, Cloudflare identity/tunnel, external backup custody and recovery drills
belong to phase 7 and require destination access. No remote deployment is claimed.

Only checked-in synthetic fixtures are allowed in tests or public artifacts.
Secrets stay outside Git. No remote deployment exists until validated at its target.
