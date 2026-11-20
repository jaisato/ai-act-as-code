# Native Docker rollout and recovery

Local development and the Linux destination use Docker Engine and Compose.
Production runs the API, worker, PostgreSQL, migrator and archive profiles with
the approved image digest. Analytics and the public portfolio use their own
images. Bind a Cloudflare Tunnel only after recording the destination and
confirming site/access policy with the operator.

1. Verify the Git checkout, destination, GHCR read scope and allocated disk.
   Generate an independent database credential bundle and provision isolated
   Compose volumes. Preserve retention and signer trust in separate storage.
2. Inspect the R2 original and checkpoint bucket retention rules and record the
   off-host checkpoint custody location. The archivist requires recent matching
   observations for the configured prefixes.
3. Retain an encrypted rollback snapshot and verify it on a disposable PostgreSQL
   project. Record the current application and schema digests.
4. Run the authorized migration and bring up the services by approved digest.
   Check PostgreSQL readiness, queue recovery, review persistence, archive backlog
   and verification against externally retained checkpoints.
5. Configure the public hostname to the static portfolio container only.
   Configure the private hostname with Cloudflare Access and the application
   bearer roles. Confirm the public site has no operational routes.
6. Record arrival latency, evidence freshness, storage/backup spend and job
   failures. Do a destination restore and rollback drill before marking remote
   operation verified.

## Backup and rollback

Build the runtime-based backup tool with `make backup-tool`. Use a 32-byte
random backup key stored in an owner-only file outside the git checkout. Give
the backup job a separate destination and keep the key in different custody.
Run `python3 scripts/backup_db.py --key FILE --output NEWFILE` from the
workspace with the Compose project running. The tool streams `pg_dump -Fc`
through an offline Docker process, writes an authenticated AES-256-GCM object
and refuses to overwrite an existing destination. Its 64 MiB dump limit is for
this synthetic installation. Choose a streaming backup workflow before using
it for a larger database.

Schedule the actual off-host transfer and key custody at the destination.
Measure the last successful off-host snapshot against the 24-hour RPO. Report
restore time against the two-hour RTO using an isolated clone on the target.
The local restore drill verifies bytes and app-level review/audit integrity;
its time excludes off-host transfer and disaster operations.

A previous image can be started against a compatible schema. After an
incompatible migration, recover the matching snapshot into a new PostgreSQL
project, verify it and switch routing after review. Preserve the newer volumes.
Before resuming exports after any rollback, reconcile the restored outbox
against external checkpoints and object inventories. Archive extension rejects
known divergence. Recovery from PostgreSQL alone cannot recreate externally
retained history that has since been checked out.

Run `make restore-drill` to exercise the two isolated PostgreSQL projects and
modified-backup rejection in native Docker. See the [local drill output](evaluations/operations/restore-local.json).

## Static portfolio

Run `docker compose -f portfolio/compose.yaml up --build -d` for the separate
loopback demo at port 18087. Its image contains the static page and three
selected synthetic reports. It has no route to the operational API, no mounted
credentials, and rejects write methods. Test with
`python3 scripts/verify_portfolio.py --seconds 30`. Use `--seconds 900` for
the 15-minute local load criterion. The [local report](evaluations/operations/static-load-local.json)
records 9,000 requests at 10/s, zero errors or artifact digest changes and 2.72 ms p95.

Remote deployment, external R2 custody, backup scheduling and actual
Cloudflare routes remain pending destination access and approval.
