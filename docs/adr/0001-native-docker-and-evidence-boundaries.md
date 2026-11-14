# ADR 0001 — Native Docker and explicit evidence boundaries

Accepted 2026-11-14. Run the same OCI application image on native Docker Engine
in WSL/Linux development and Linux production. Common Compose base, local and
production overlays; no Docker Desktop paths/socket aliases or host networking.
Separate project name, networks, volumes and secrets from other portfolio stacks.

Start with PostgreSQL leased jobs instead of another broker. Short transactions
use FOR UPDATE SKIP LOCKED. Lease tokens fence stale workers; deterministic jobs
may be retried. Migration owner is separate from the restricted execution role.

In phase 3, preserve original signed evidence separately from mutable Iceberg
projections. R2 locks are admin-removable; hash chains are tamper-evident relative
to a retained trusted checkpoint, not protection against every privileged actor.
OTel is diagnostic, not the authoritative audit ledger. Data stays synthetic.

Contract validation checks shape, not provenance. Until a control is implemented
and evaluated, it remains unavailable. Fixtures, manual assertions and live
evidence must be distinguishable in reports. The service never declares legal certification.
