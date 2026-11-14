# ADR 0002 — Initial authentication and durable jobs

Accepted 2026-11-14. Initial local/private API authentication uses 256-bit random
Bearer tokens with only SHA-256 digests mounted in the API. Separate identities
have operator, reviewer or auditor roles. No auth-disable switch or default token.
Operator writes, all three roles read in this single-organization version. No
private operational data is included in the public landing page. Cloudflare
identity validation and browser review UI arrive before remote publication.

Credentials are created atomically in an ignored private directory and never
overwritten on normal startup. Secret files are readable in unprivileged bind
mounts; their host parent directories are 0700 and plaintext token file 0600.
Production must use an independent destination bundle and TLS/Access at the edge.

The only phase-1 job is a registry snapshot. A short transaction claims a row with
FOR UPDATE SKIP LOCKED and records a random fencing token and expiry using the
database clock. Work occurs outside that transaction. Completion, retry or renewal
requires the same unexpired token. Expired claims can be recovered; old workers
cannot overwrite the result. Attempts are bounded and errors expose only codes.
Long model jobs will require a renewal loop in phase 2, using the existing renewal
primitive. Worker health is a per-instance database heartbeat, not just a live PID.

Registration/request/completion events are atomic with domain state. PostgreSQL
roles disallow runtime UPDATE/DELETE/TRUNCATE on the event table; a DB owner still
can rewrite it. This is not yet a hash chain or a verifiable external archive.
