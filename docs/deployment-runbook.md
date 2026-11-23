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

## Prepare the Linux destination and verify the inputs

Use a dedicated Compose project named ai-act-as-code-prod. Keep credentials in
destination-owned directories with restricted permissions. Generate a new set of
database credentials and operator/reviewer tokens on the destination.

    python3 scripts/init_local.py --directory /path/to/private/database-bundle

The destination environment file can be prepared before starting any service.
Set these variables, using the exact approved digest when authorization finishes.

    AAC_REGISTRY_IMAGE=ghcr.io/jaisato/ai-act-as-code
    AAC_IMAGE_DIGEST=sha256:APPROVED_MANIFEST_DIGEST
    AAC_SECRETS_DIR=/path/to/private/database-bundle/secrets
    AAC_ARCHIVE_SECRETS_DIR=/path/to/private/archive-bundle
    AAC_ARCHIVE_ENDPOINT=https://ACCOUNT_ID.r2.cloudflarestorage.com
    AAC_ARCHIVE_BUCKET=ORIGINALS_BUCKET
    AAC_ARCHIVE_PREFIX=originals/
    AAC_ARCHIVE_CHECKPOINT_ENDPOINT=https://ACCOUNT_ID.r2.cloudflarestorage.com
    AAC_ARCHIVE_CHECKPOINT_BUCKET=CHECKPOINT_BUCKET
    AAC_ARCHIVE_CHECKPOINT_PREFIX=anchors/

Use one bucket-scoped R2 Object Read & Write credential for each bucket. Keep
the separate Cloudflare configuration credential outside the runtime bundle.
Generate the destination signing key and its public trust with aac audit-keygen.
Use the retention inspector from [archive operations](archive-operations.md) to
record both matching 365-day bucket-lock rules. Place the generated trust and
retention reports in the archive bundle alongside the two scoped credentials.

    python3 scripts/check_production.py --env-file /path/to/deploy.env --host-tunnel

This renders the stack, checks the Linux engine, expected image references,
published-port rules, two R2 HTTPS origins and required nonempty secret files.
Add --config-only to check the configuration while the credential bundles are
being provisioned. This check runs without creating a service or contacting R2.
The runtime validates the credentials, freshness and retention policy separately.

For a same-host Cloudflare connector, include compose.production.tunnel.yaml as
the final Compose file. It binds the private API to IPv4 loopback at port 18086.
A connector in a native Linux Docker container can use host networking to
reach the two loopback origins. Mount its tunnel token as a read-only file and
configure the connector separately from the application. The public hostname
points to http://127.0.0.1:18087 and the private hostname to
http://127.0.0.1:18086. Create and test the Cloudflare Access policy for the
authorized accounts before adding the private published route. The private API
also requires its application bearer roles.

Start the production services only after the candidate's release has been
authorized. Use the same env file and Compose project as the preflight.

    docker compose -p ai-act-as-code-prod --env-file /path/to/deploy.env \
      -f compose.yaml -f compose.production.yaml -f compose.production.tunnel.yaml \
      --profile archive up --wait --wait-timeout 180

Omit the tunnel overlay and the --host-tunnel flag when an existing connector
can reach the API via a dedicated Docker network. The analytics process is an
explicit opt-in with compose.production.analytics.yaml, the analytics profile,
and its own AAC_ANALYTICS_REGISTRY_IMAGE and AAC_ANALYTICS_IMAGE_DIGEST.
The production runtime can start independently of the analytics image.
