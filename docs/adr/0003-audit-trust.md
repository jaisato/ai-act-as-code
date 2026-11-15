# ADR 0003 — Audit encoding, signatures and independent trust

Accepted 2026-11-15. Each system has a contiguous sequence and a SHA-256 chain.
Domain mutations and audit insertion share a PostgreSQL transaction. Both the
application and a database insert trigger take a per-system transaction advisory
lock. The trigger enforces sequence, predecessor and agreement between typed
columns and canonical JSON, and recomputes the hash. Runtime cannot rewrite,
truncate or disable the trigger. A database owner can; this is a threat boundary.

Version-1 encoding is UTF-8 JSON, sorted keys, compact separators, Unicode literal,
no NaN, terminating newline. Timestamps are UTC with six fractional digits and Z.
Hash/signature domains separate event bytes and checkpoint bytes. Keep the v1
codec stable because migrations and retained evidence depend on these bytes.

Existing events are explicitly marked `legacy_backfill`: the migration anchors
their current contents without claiming how they looked before migration. New
completion events retain the actual result and request events retain frozen job
inputs. Synthetic data only; no model response body, reasoning or credentials.

Bounded event batches have an Ed25519 checkpoint over their range, predecessor,
last hash, content digest, system, signing time and key identity. Public keys are
read from operator-controlled external trust, never trusted from an export. Key
validity windows permit historical verification after rotation; revoked keys fail.
Signer private files are created only under a private host directory, never
overwritten, and are not mounted into API/worker services.

Offline verification requires an explicitly supplied signed checkpoint and
expected system. That checkpoint must come from independent custody; copying one
from an untrusted bundle is not an anti-rollback control. A valid old signed batch
cannot replace the expected later checkpoint. Signatures prove authenticated bytes,
not truthful events or legal compliance. An administrator with the signing key
and all external checkpoints can rewrite the evidence boundary.

R2 archival, checkpoints outside the VPS and analytics separation are subsequent
phase-3 features. Local tests or a local checkpoint directory do not establish
remote custody or R2 retention.

Sources: [Ed25519 API](https://cryptography.io/en/stable/hazmat/primitives/asymmetric/ed25519/),
[PostgreSQL advisory locks](https://www.postgresql.org/docs/17/explicit-locking.html#ADVISORY-LOCKS).
