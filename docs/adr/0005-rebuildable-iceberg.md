# ADR 0005 — Rebuildable analytics with no original-store authority

Accepted 2026-11-15. PyIceberg projects verified recovered audit events, never raw
job tables or unverified export JSON. The caller supplies public trust, the
expected system and a separately held signed frontier. Verify the frontier's
batch and the entire event chain from genesis before touching a warehouse.

Each system has an Iceberg v2 table. Its rows retain event IDs, sequences,
timestamps, actors, origins, hashes and canonical payload JSON. A dedicated SQL
catalog (SQLite) stores only rebuildable analytics metadata. Operational state
and audit/outbox transactions remain in PostgreSQL. Append requires exact agreement
with an already projected prefix. Repeating the same input produces no new rows
or snapshot; older or changed inputs fail unless the operator explicitly rebuilds.
Independent tool invocations serialize on a warehouse lock.

Rebuild overwrites only the derived table from verified source facts. Snapshot
expiry uses Iceberg maintenance and preserves the current snapshot. It does not
constitute deletion or compaction authority over retained original evidence.
No original-evidence storage path, store credential, signing key or operational
database credential is mounted into the analytics container. Its network mode is
`none`, its root filesystem is read-only, and only its own warehouse and tmpfs are
writable. This process boundary is enforced even if a library attempts remote I/O.

Reports bind the source signed-checkpoint digest to the actual Iceberg snapshot
and measured row counts. OpenLineage's Python SDK serializes a COMPLETE RunEvent,
with the input checkpoint version and output snapshot version. Events are saved
as JSON artifacts; no collector or Marquez deployment is claimed.

Tests use actual PyIceberg/Arrow in native Docker with no network/credentials.
They cover incremental/idempotent and concurrent execution, corrupt or stale
input, damaged projection detection, rebuild and snapshot expiration. The local
end-to-end drill additionally hashes original/checkpoint objects before and after
rebuilding and expiring derived snapshots. Local S3 is a fixture; physical off-host
R2 custody remains a separate deployment verification.

Sources: [PyIceberg API](https://py.iceberg.apache.org/api/),
[PyIceberg configuration](https://py.iceberg.apache.org/configuration/),
[OpenLineage Python SDK](https://github.com/OpenLineage/OpenLineage/tree/main/client/python).
