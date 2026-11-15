# Archive operations

Local runtime and production use native Docker Engine/Compose. No cloud resources
are created by normal startup. `make up-archive` prepares isolated development
signing/store credentials without overwriting existing files, then starts the
application, separated archivist and a private native MinIO fixture. Both buckets
and the MinIO volume are specific to this project. No host object-store port is
published. The core database remains PostgreSQL.

```bash
make up-archive
docker compose -f compose.yaml -f compose.override.yaml -f compose.archive.local.yaml --profile archive ps
```

Authenticated `GET /v1/systems/{id}/archive` reports backlog and the last locally
recorded verified sequence. It explicitly requires external reverification. The
poller normally exports new events every five seconds. No remote requests are
made for idle, fully archived systems.

For a one-shot export, use the separated archivist service, never the API worker:

```bash
docker compose -f compose.yaml -f compose.override.yaml -f compose.archive.local.yaml --profile archive run --rm archiver aac archive-once --system-id SYSTEM_UUID
```

Keep public-key trust and expected signed frontiers in independent custody. The
offline verifier accepts explicit files, not an automatically trusted embedded key
or a guessed latest object. To recover, mount those files into an isolated
archivist/verifier container and run `aac archive-recover --system-id UUID
--frontier frontier.json --output recovered.json`. It validates all batch ranges
through that exact checkpoint and recovers exported events without calling a model.
Files in the host's `.local/` directory alone are not independent external custody.
Recovery uses an original-store reader, public trust and the supplied frontier;
it needs neither signing/checkpoint credentials nor current write-time retention
reports. Use a read-only original-bucket credential for disaster recovery.

## R2 production configuration

Use an existing original-evidence bucket and a distinct checkpoint bucket. Keep
their object credentials, signing key, trust and administrative configuration token
separate. The configuration token is used only by an operator's configuration
process. No credentials are accepted on command lines or printed.

The credential files contain `access_key_id` and `secret_access_key`; point the
Docker secret mounts at a destination-specific private bundle. Set
`AAC_ARCHIVE_ENDPOINT`, `AAC_ARCHIVE_BUCKET`, `AAC_ARCHIVE_PREFIX`, and the matching
`AAC_ARCHIVE_CHECKPOINT_*` variables. Endpoints use TLS in production. API/worker
services receive none of these keys.

Use the configuration process to inspect both bucket prefixes, initially for 365
days. The commands below refer to file paths, not secret values:

```bash
aac r2-retention-inspect --account-id ACCOUNT_ID --bucket EXISTING_BUCKET --prefix originals/ --days 365 --token-file /run/secrets/r2_config_token --output archive-retention.json
aac r2-retention-inspect --account-id ACCOUNT_ID --bucket CHECKPOINT_BUCKET --prefix anchors/ --days 365 --token-file /run/secrets/r2_config_token --output checkpoint-retention.json
```

`r2-retention-configure` with the same arguments can add a missing rule while
preserving unrelated rules. It does not create buckets or remove rules. Coordinate
configuration changes with other administrators. A successful write is read back;
an insufficient rule causes a failing exit status.

Mount the resulting snapshots as `archive_retention` and `checkpoint_retention`
secrets. Production refuses archival when a report is stale (>24 hours), for the
wrong account/bucket/prefix or below the required retention. Refresh observations
from the configuration process. Separate bucket credentials are also mandatory.
This does not prevent an administrator from removing locks after observation.

Promote the tested immutable application image with `compose.production.yaml` and
the archive profile. Actual remote R2 inspection, off-host custody, operational
backup and disaster recovery are recorded only when executed with supplied access.
At this feature's implementation, R2 destination/credentials have not been supplied.

## Key rotation and failures

Generate a new private key under a private directory with `aac audit-keygen` using
new file names. Add its public TrustKey to externally maintained trust with a
validity start; retain the old public key and its retirement window for history.
Switch only the archivist's private key. Pending outbox batches keep their original
signed bytes and require historical public trust for retry. Revoking a key blocks
verification, including pending batches; handle compromised history explicitly.

Storage outage or failed read-back leaves the batch pending. Other healthy systems
continue exporting; per-system failures and cycle counts
are logged separately without private error content. Once storage recovers,
retry the exact outbox record. Never delete history to clear an error. A detected
fork, changed object or lost local ledger requires investigation/recovery against
externally held checkpoints. R2 administrator-removable retention is not strict WORM.
Before signing, the archivist compares the complete remote object/checkpoint key
sets with its local outbox, including known pending writes. Unknown remote history
or missing verified objects blocks extension. After a partial PostgreSQL rollback,
reconcile against external checkpoints rather than signing overlapping ranges.
