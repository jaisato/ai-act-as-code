"""Local API → archive → anchored recovery → isolated Iceberg, preserving originals."""

import hashlib
import json
import shutil
import subprocess
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
READ_ARCHIVE = """
import os,json
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.orm import Session
from ai_act.archive_runtime import ArchiveSettings
from ai_act.archival import load_batch,object_keys,recover_exports
from ai_act.audit import read_events
from ai_act.db import ArchiveBatch,engine_for
from ai_act.dataset import canonical
from ai_act.object_store import bytes_digest
from ai_act.settings import Settings
from ai_act.signatures import TrustStore,SignedCheckpoint
sid=UUID(os.environ['AAC_DRILL_SYSTEM_ID'])
config=ArchiveSettings()
originals,checkpoints=config.stores(Settings().environment)
trust=TrustStore.model_validate_json(config.trust_file.read_bytes())
engine=engine_for(Settings())
with Session(engine) as session:
    last=session.scalar(select(ArchiveBatch).where(ArchiveBatch.system_id==sid,
        ArchiveBatch.status=='verified').order_by(ArchiveBatch.last_sequence.desc()).limit(1))
    if last is None: raise SystemExit('missing_verified_batch')
    bundle=load_batch(last,trust,sid)
    anchor=SignedCheckpoint.model_validate_json(checkpoints.get(object_keys(bundle.signed)[1]))
    if anchor!=bundle.signed: raise SystemExit('unexpected_remote_checkpoint')
    recovered=recover_exports(originals,trust,anchor,sid)
    current=read_events(session,sid)
    if recovered!=current: raise SystemExit('recovery_differs_from_database')
result={'recovery':{'events':[i.model_dump(mode='json') for i in recovered],
    'frontier':anchor.model_dump(mode='json'),
    'scope':'archived_events_only_not_operational_database_restore'},
    'digests':{name:{key:bytes_digest(store.get(key))
    for key in store.list_keys(f'systems/{sid}/{prefix}/')}
    for name,store,prefix in [('originals',originals,'batches'),
                             ('checkpoints',checkpoints,'checkpoints')]}}
print(canonical(result).decode(),end='')
engine.dispose()
"""


def main() -> None:
    docker = shutil.which("docker")
    if not docker:
        raise SystemExit("Native Docker is required")
    token = json.loads((ROOT / ".local/api-tokens.json").read_text())["operator"]
    origin = "http://127.0.0.1:18086"

    def request(path: str, body: dict[str, object] | None = None) -> dict:
        req = urllib.request.Request(  # noqa: S310 - fixed loopback demonstration
            origin + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
                "Idempotency-Key": uuid4().hex,
            },
        )
        with urllib.request.urlopen(req, timeout=10) as response:  # noqa: S310
            return json.load(response)

    system = request(
        "/v1/systems",
        {
            "name": "Archive drill " + uuid4().hex,
            "owner": "portfolio",
            "version": "1",
            "intended_purpose": "Synthetic audit and recovery verification",
            "components": ["extractor", "classifier"],
            "control_ids": ["LOG-12"],
        },
    )
    system_id = str(UUID(system["system_id"]))
    job = request(f"/v1/systems/{system_id}/assessments", {"case_id": "cv-00000.es"})
    for _ in range(120):
        result = request("/v1/jobs/" + job["job_id"])
        if result["status"] == "succeeded":
            break
        if result["status"] == "failed":
            raise SystemExit("synthetic_assessment_failed")
        time.sleep(0.5)
    else:
        raise SystemExit("synthetic_assessment_timeout")
    started = time.monotonic()
    for _ in range(120):
        status = request(f"/v1/systems/{system_id}/archive")
        if status["unarchived_events"] == 0 and status["last_verified_sequence"] >= 3:
            break
        time.sleep(0.5)
    else:
        raise SystemExit("archive_not_verified_within_60_seconds")
    delay = time.monotonic() - started
    compose = [
        docker,
        "compose",
        "-f",
        "compose.yaml",
        "-f",
        "compose.override.yaml",
        "-f",
        "compose.archive.local.yaml",
    ]

    def run(command: list[str], code: str | None = None) -> str:
        result = subprocess.run(command, cwd=ROOT, input=code, text=True, capture_output=True)  # noqa: S603 - explicit native Docker argv
        if result.returncode:
            details = ROOT / ".local/archive-drill-failure.log"
            details.write_text(result.stderr)
            details.chmod(0o600)
            raise SystemExit("archive_drill_container_failed: see .local/archive-drill-failure.log")
        return result.stdout

    def retained() -> dict:
        return json.loads(
            run(
                compose
                + [
                    "--profile",
                    "archive",
                    "exec",
                    "-T",
                    "-e",
                    "AAC_DRILL_SYSTEM_ID=" + system_id,
                    "archiver",
                    "python",
                    "-",
                ],
                READ_ARCHIVE,
            )
        )

    before = retained()
    folder = ROOT / ".local/recovery"
    folder.mkdir(mode=0o755, exist_ok=True)
    for name, data in [
        ("recovered.json", before["recovery"]),
        ("frontier.json", before["recovery"]["frontier"]),
    ]:
        path = folder / name
        temporary = path.with_suffix("." + uuid4().hex + ".tmp")
        temporary.write_text(json.dumps(data, sort_keys=True, ensure_ascii=False) + "\n")
        temporary.chmod(0o444)
        temporary.replace(path)
    base = compose + [
        "--profile",
        "analytics",
        "run",
        "--build",
        "--rm",
        "analytics",
        "aac",
        "project-audit",
        "--input",
        "/evidence/recovered.json",
        "--frontier",
        "/evidence/frontier.json",
        "--trust-file",
        "/trust/trust.json",
        "--system-id",
        system_id,
        "--warehouse",
        "/warehouse/demo",
        "--report",
        "/warehouse/projection-report.json",
        "--lineage",
        "/warehouse/openlineage.json",
    ]
    first = json.loads(run(base).strip().splitlines()[-1])
    expiry = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    rebuilt = json.loads(
        run(base + ["--rebuild", "--expire-before", expiry]).strip().splitlines()[-1]
    )
    after = retained()
    if before != after:
        raise SystemExit("retained_objects_changed_after_projection")
    report = {
        "scope": "native_docker_s3_fixture_not_remote_r2",
        "system_id": system_id,
        "archived_events": len(before["recovery"]["events"]),
        "recovered_events": first["rows"],
        "observed_archive_delay_seconds_after_job_completion": delay,
        "originals_unchanged_after_projection_rebuild_and_expiry": True,
        "analytics_network": "none",
        "analytics_has_store_credentials": False,
        "source_sha256": hashlib.sha256((folder / "recovered.json").read_bytes()).hexdigest(),
        "projection": rebuilt,
        "remote_r2_verified": False,
        "generated_at": datetime.now(UTC).isoformat(),
    }
    (ROOT / ".local/phase3-drill.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n"
    )
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
