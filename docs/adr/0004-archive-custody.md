# ADR 0004 — Durable exports and separated custody

Accepted 2026-11-15. A dedicated archivist database role can read audit events and
write an export outbox, but cannot create domain events or modify systems. API and
worker cannot write the outbox and receive no signing or object-store credentials.
A one-shot bootstrap, isolated from normal services, creates the database role.
The migrator grants only the required table privileges.

Prepare a bounded batch under a per-system archive transaction lock. Validate the
existing ledger and predecessor against already archived history, sign once, and
commit the exact signed bytes in a pending outbox row before any network write.
Retries reuse these bytes and object names. Publish originals with `If-None-Match:
*`, read back exact bytes, then publish/read back a separate signed checkpoint.
Only then mark the row verified. A failed request, lost response, checkpoint outage
or final database failure leaves retryable state. Never fall back to overwriting.

R2 bucket locks can return `ObjectLockedByBucketPolicy` before the conditional
header check. This is treated like a potential existing object: identical read-back
bytes are required, and mismatched content fails. SHA-256/signature verification
does not rely on ETags. Keys bind system, range and signed-checkpoint digest; there
is no mutable latest pointer.

Before extending a stream, reverify its current external checkpoint and original.
A local ledger loss with existing external history blocks a fresh stream. Offline
recovery requires a caller-supplied expected frontier from independent custody.
It verifies signatures, system/range binding, every event and sequence continuity
from genesis, ending at that exact frontier. Missing tail objects cannot silently
be accepted as complete. Recovery restores exported event data; operational
PostgreSQL restore and unarchived crash loss remain phase-7 backup concerns.

Original and checkpoint buckets are separate. Production additionally requires
different store credentials and current retention inspection snapshots for both
R2 subjects. The snapshots must cover the configured prefix for at least the
configured 365 days and be no older than 24 hours. They are operator-held
configuration observations, not proof that administrators cannot later change
rules. Configuration tokens are never mounted in API, worker or archivist.
Serialize administrative configuration updates: the R2 API replaces a collection
of rules. This tool preserves unrelated rules and refuses to replace an existing
owned rule requiring changes, but does not claim a cross-admin compare-and-swap.

The poller queries PostgreSQL backlog first and makes no store requests for idle,
fully archived systems. Independent custody checks should be scheduled separately;
the ledger/status endpoint is not continuous remote integrity monitoring.

Native local tests use pinned MinIO with fresh project volumes and two buckets.
Root fixture credentials can rewrite/delete objects, which enables negative tests.
This fixture does not implement or prove Cloudflare's bucket-lock policy. Only a
successful actual R2 configuration inspection/drill may establish R2 deployment.
R2 administrators can remove locks; strict WORM is explicitly not claimed.

Sources: [R2 conditional operations](https://developers.cloudflare.com/r2/api/s3/conditional-operations/),
[R2 consistency](https://developers.cloudflare.com/r2/reference/consistency/),
[R2 bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/),
[R2 lock inspection API](https://developers.cloudflare.com/api/resources/r2/subresources/buckets/subresources/locks/methods/get/).
