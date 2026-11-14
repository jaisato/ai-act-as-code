# AI Act as Code

Technical controls, verifiable evidence and human oversight for a synthetic CV
demonstrator. Private portfolio project; no real applicant data or automated legal
certification. The reusable core connects evidence to the exact system release.

See [the approved plan](docs/plan.md), [phase status](docs/progress.md),
[control catalogue](docs/controls.json) and [source register](docs/sources.md).

## Development

Python 3.12 and uv 0.13.7. Native Docker Engine and Docker Compose on WSL/Linux
are the environment for both local runtime and production. Executable foundation
is implemented in phase 1; subsequent phases add the CV system and controls.

```bash
uv sync --frozen
uv run --frozen pytest tests/unit
uv run --frozen ruff check .
uv run --frozen mypy
uv run --frozen aac contracts --output contracts
```

Only checked-in synthetic fixtures are allowed in tests or public artifacts.
Secrets stay outside Git. No remote deployment exists until validated at its target.
