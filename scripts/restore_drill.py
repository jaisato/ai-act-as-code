"""Exercise backup and recovery against disposable native PostgreSQL databases."""

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from backup_db import CRYPTO_IMAGE, ROOT, ciphertext, crypto_command

# Restore integrity is checked by hashing the real synthetic rows, outside PostgreSQL.
QUERY = """SELECT jsonb_build_object(
    'systems',(SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY id),'[]') FROM app.systems x),
    'jobs',(SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY id),'[]') FROM app.jobs x),
    'reviews',(SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY job_id),'[]')
              FROM app.assessment_reviews x),
    'events',(SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY event_no),'[]')
              FROM app.domain_events x),
    'archive',(SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY batch_id),'[]')
              FROM app.archive_batches x)
)::text;"""


def main() -> None:
    docker = shutil.which("docker")
    if not docker:
        raise SystemExit("Native Docker is required")
    start = time.monotonic()

    def run(command: list[str], *, data: bytes | None = None) -> bytes:
        return subprocess.run(  # noqa: S603 - explicit Docker argv
            command, check=True, input=data, cwd=ROOT, capture_output=True
        ).stdout

    with tempfile.TemporaryDirectory(prefix="aac-restore-") as workspace:
        folder = Path(workspace)
        key = folder / "backup.key"
        key.write_bytes(secrets.token_bytes(32))
        key.chmod(0o600)
        salt = uuid4().hex[:10]
        projects = []
        for kind in ("source", "target"):
            name = "aac-restore-" + kind + "-" + salt
            materials = folder / kind
            run(
                [
                    shutil.which("python3") or "/usr/bin/python3",
                    "scripts/init_local.py",
                    "--directory",
                    str(materials),
                ]
            )
            projects.append(
                (
                    [docker, "compose", "-p", name, "-f", "compose.yaml"],
                    os.environ
                    | {
                        "AAC_SECRETS_DIR": str(materials / "secrets"),
                        "AAC_DB_NAME": "aac_restore_" + kind + "_" + salt,
                        "COMPOSE_PROFILES": "",
                        "AAC_IMAGE": CRYPTO_IMAGE,
                    },
                )
            )

        def compose(index: int, *args: str, data: bytes | None = None) -> bytes:
            command, env = projects[index]
            return subprocess.run(  # noqa: S603 - disposable project, explicit argv
                command + list(args),
                cwd=ROOT,
                env=env,
                check=True,
                input=data,
                capture_output=True,
            ).stdout

        def psql(index: int, query: str) -> bytes:
            return compose(
                index,
                "exec",
                "-T",
                "db",
                "sh",
                "-c",
                'exec psql -XqAt -v ON_ERROR_STOP=1 -U postgres -d "$POSTGRES_DB"',
                data=query.encode(),
            )

        try:
            run([docker, "build", "--target", "runtime", "-t", CRYPTO_IMAGE, "."])
            for index in range(2):
                compose(index, "up", "--wait", "--no-build", "--wait-timeout", "150", "migrator")
                compose(
                    index,
                    "run",
                    "--rm",
                    "--no-deps",
                    "-T",
                    "migrator",
                    "alembic",
                    "upgrade",
                    "head",
                )
            seed = (ROOT / "scripts/restore_fixture.py").read_bytes()
            compose(0, "run", "--rm", "--no-deps", "-T", "worker", "python", "-", "seed", data=seed)
            original = psql(0, QUERY)
            parsed = json.loads(original)
            if [len(parsed[key]) for key in ("systems", "jobs", "reviews", "events")] != [
                1,
                1,
                1,
                5,
            ]:
                raise SystemExit("Unexpected recovery fixture")
            backup = folder / "ciphertext.aac"
            source, environment = projects[0]
            # Apply the source project environment only to the dump command.
            prefix = [shutil.which("env") or "/usr/bin/env"] + [
                k + "=" + environment[k]
                for k in ("AAC_SECRETS_DIR", "AAC_DB_NAME", "COMPOSE_PROFILES")
            ]
            with backup.open("wb") as out:
                ciphertext(prefix + source, docker, key, out)
            archive = backup.read_bytes()
            bad = bytearray(archive)
            bad[-1] ^= 1
            rejected = subprocess.run(  # noqa: S603 - native isolated decrypt probe
                crypto_command(docker, key, "decrypt"),
                input=bytes(bad),
                capture_output=True,
            )
            if rejected.returncode != 1 or rejected.stdout:
                raise SystemExit("Tampered backup was not rejected before emitting a dump")
            restore_started = time.monotonic()
            plaintext = run(crypto_command(docker, key, "decrypt"), data=archive)
            compose(
                1,
                "exec",
                "-T",
                "db",
                "sh",
                "-c",
                "exec pg_restore --exit-on-error --single-transaction --clean --if-exists "
                '-U postgres --dbname="$POSTGRES_DB"',
                data=plaintext,
            )
            restored = psql(1, QUERY)
            if original != restored:
                raise SystemExit("Restored PostgreSQL rows differ")
            compose(
                1, "run", "--rm", "--no-deps", "-T", "worker", "python", "-", "verify", data=seed
            )
            revision = psql(1, "SELECT version_num FROM app.alembic_version;").decode().strip()
            print(
                json.dumps(
                    {
                        "scope": "disposable_native_postgresql_recovery",
                        "authenticated_backup_tamper_rejected": True,
                        "restore_rows_match": True,
                        "rows_digest": "sha256:" + hashlib.sha256(restored).hexdigest(),
                        "audit_events": len(parsed["events"]),
                        "human_reviews": len(parsed["reviews"]),
                        "schema_revision": revision,
                        "restore_seconds": time.monotonic() - restore_started,
                        "exercise_seconds": time.monotonic() - start,
                        "off_host_storage_measured": False,
                    },
                    sort_keys=True,
                )
            )
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or b"").decode(errors="replace")
            print(detail[-2000:])
            raise
        finally:
            for index in range(len(projects)):
                compose(index, "down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    main()
