# Working on AI Act as Code

- Read docs/plan.md and docs/progress.md before choosing the next phase.
- Use native Docker Engine + Compose on WSL/Linux locally and Linux in production.
  Keep common/local/production overlays; production promotes an immutable image.
- Keep this project's networks, volumes and credentials isolated from other stacks.
- Use feature branches and reviewable phase PRs. Record actual checks and open gaps.
- Run `make lint test-unit` and `make test` for application/database/worker changes.
  `make test` uses a disposable database; never target a development/production DB.
- Contract changes require regenerated JSON Schemas and compatibility review.
- Only synthetic data. Never print/commit credentials, API headers or private payloads.
- Tests, fixtures and metadata validation are not model evaluation or legal certification.
- `make eval` must fail until genuine model evaluation exists. Pending controls remain
  unavailable. Do not claim chained audit, C2PA, OPA or remote deployment before verified.
