from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from ai_act.archival import (
    archive_status,
    archive_system,
    deliver_batch,
    object_keys,
    prepare_batch,
    recover_exports,
)
from ai_act.archive_runtime import ArchiveSettings
from ai_act.audit import AuditError, append_event
from ai_act.db import ArchiveBatch, engine_for
from ai_act.object_store import ObjectStore, StoreError
from ai_act.settings import Settings
from ai_act.signatures import AuditBundle, TrustKey, TrustStore, key_id

from .test_foundation import system_and_job

pytestmark = pytest.mark.integration


@pytest.fixture
def archive_engine(settings: Settings) -> Engine:
    return engine_for(
        settings.model_copy(
            update={
                "db_user": "aac_archiver",
                "db_password_file": Path("/run/secrets/db_archiver_password"),
            }
        )
    )


class FailingCheckpoint:
    def __init__(self, delegate: ObjectStore):
        self.delegate = delegate

    def put_once(self, key: str, body: bytes) -> None:
        raise StoreError("injected_checkpoint_outage")

    def get(self, key: str) -> bytes:
        return self.delegate.get(key)

    def list_keys(self, prefix: str) -> list[str]:
        return self.delegate.list_keys(prefix)


def signed_setup(engine: Engine) -> tuple[UUID, Ed25519PrivateKey, TrustStore]:
    system_id, _ = system_and_job(engine)
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()
    trust = TrustStore(
        keys={
            key_id(public): TrustKey(
                public_hex=public.hex(), valid_from=datetime.now(UTC) - timedelta(days=1)
            )
        }
    )
    return system_id, private, trust


def test_checkpoint_outage_retries_same_persisted_bytes_without_lost_events(
    engine: Engine,
    archive_engine: Engine,
) -> None:
    system_id, private, trust = signed_setup(engine)
    originals, checkpoints = ArchiveSettings().stores("test")
    batch_id = prepare_batch(archive_engine, system_id, private, trust)
    assert batch_id
    with Session(archive_engine) as session:
        batch = session.get(ArchiveBatch, batch_id)
        assert batch
        initial = batch.body
    with pytest.raises(StoreError, match="checkpoint_outage"):
        deliver_batch(archive_engine, batch_id, originals, FailingCheckpoint(checkpoints), trust)
    with Session(engine) as session:
        backlog = archive_status(session, system_id)
        assert backlog["unarchived_events"] == 2 and backlog["archive_lag_seconds"] >= 0
    with Session(archive_engine) as session:
        batch = session.get(ArchiveBatch, batch_id)
        assert batch and batch.status == "pending" and batch.attempts == 1
        assert batch.body == initial
    assert len(originals.list_keys(f"systems/{system_id}/batches/")) == 1
    assert not checkpoints.list_keys(f"systems/{system_id}/checkpoints/")
    signed = deliver_batch(archive_engine, batch_id, originals, checkpoints, trust)
    with Session(archive_engine) as session:
        batch = session.get(ArchiveBatch, batch_id)
        assert batch and batch.status == "verified" and batch.attempts == 2
        assert batch.body == initial
    recovered = recover_exports(originals, trust, signed, system_id)
    assert len(recovered) == 2 and [event.body.sequence for event in recovered] == [1, 2]
    with Session(engine) as session:
        complete = archive_status(session, system_id)
        assert complete["unarchived_events"] == complete["archive_lag_seconds"] == 0


def test_concurrent_preparation_produces_one_durable_signature(
    engine: Engine,
    archive_engine: Engine,
) -> None:
    system_id, private, trust = signed_setup(engine)
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(
            pool.map(lambda _: prepare_batch(archive_engine, system_id, private, trust), range(8))
        )
    assert len(set(ids)) == 1
    with Session(archive_engine) as session:
        assert len(list(session.scalars(select(ArchiveBatch)))) == 1


def test_readback_rejects_admin_modified_existing_object(
    engine: Engine,
    archive_engine: Engine,
) -> None:
    system_id, private, trust = signed_setup(engine)
    originals, checkpoints = ArchiveSettings().stores("test")
    batch_id = prepare_batch(archive_engine, system_id, private, trust)
    assert batch_id
    with Session(archive_engine) as session:
        batch = session.get(ArchiveBatch, batch_id)
        assert batch
        bundle = AuditBundle.model_validate_json(batch.body)
    key, _ = object_keys(bundle.signed)
    # Root fixture can rewrite/delete: this is the tested admin boundary, not R2 retention.
    originals.client.put_object(
        Bucket=originals.bucket, Key=originals.prefix + key, Body=b"tampered"
    )
    with pytest.raises(StoreError, match="readback_mismatch"):
        deliver_batch(archive_engine, batch_id, originals, checkpoints, trust)
    with Session(archive_engine) as session:
        batch = session.get(ArchiveBatch, batch_id)
        assert batch and batch.status == "pending"


def test_external_frontier_detects_deleted_tail(
    engine: Engine,
    archive_engine: Engine,
) -> None:
    system_id, private, trust = signed_setup(engine)
    originals, checkpoints = ArchiveSettings().stores("test")
    first = archive_system(archive_engine, system_id, private, trust, originals, checkpoints)
    assert first
    with Session(engine) as session, session.begin():
        append_event(session, system_id, "later_fixture", "test", {"value": 2})
    frontier = archive_system(archive_engine, system_id, private, trust, originals, checkpoints)
    assert frontier
    assert len(recover_exports(originals, trust, frontier, system_id)) == 3
    key, _ = object_keys(frontier)
    originals.client.delete_object(Bucket=originals.bucket, Key=originals.prefix + key)
    with pytest.raises(AuditError, match="missing_or_wrong_frontier"):
        recover_exports(originals, trust, frontier, system_id)


def test_checkpoint_detects_database_owner_fork(
    engine: Engine,
    archive_engine: Engine,
    settings: Settings,
) -> None:
    system_id, private, trust = signed_setup(engine)
    originals, checkpoints = ArchiveSettings().stores("test")
    assert archive_system(archive_engine, system_id, private, trust, originals, checkpoints)
    owner = engine_for(
        settings.model_copy(
            update={
                "db_user": "aac_migrator",
                "db_password_file": Path("/run/secrets/db_migrator_password"),
            }
        )
    )
    with owner.begin() as connection:
        connection.execute(
            text(
                "UPDATE app.domain_events SET event_hash=:hash WHERE system_id=:id AND system_seq=2"
            ),
            {"hash": "sha256:" + "f" * 64, "id": system_id},
        )
    with Session(engine) as session, session.begin():
        append_event(session, system_id, "after_fork", "test", {})
    with pytest.raises(AuditError, match="database_fork"):
        archive_system(archive_engine, system_id, private, trust, originals, checkpoints)
    owner.dispose()


def test_database_roles_separate_archive_state_from_domain_writers(
    engine: Engine,
    archive_engine: Engine,
) -> None:
    for database, statement in [
        (engine, "UPDATE app.archive_batches SET status='verified'"),
        (archive_engine, "UPDATE app.domain_events SET actor='forged'"),
        (archive_engine, "INSERT INTO app.systems (id) VALUES (gen_random_uuid())"),
    ]:
        with pytest.raises(DBAPIError) as error, database.begin() as connection:
            connection.execute(text(statement))
        assert error.value.orig.sqlstate == "42501"


def test_one_broken_system_does_not_starve_healthy_archival(
    engine: Engine,
    archive_engine: Engine,
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ai_act import archive_runtime

    systems = sorted([system_and_job(engine)[0], system_and_job(engine)[0]])
    broken, healthy = systems
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()
    trust = TrustStore(
        keys={
            key_id(public): TrustKey(
                public_hex=public.hex(), valid_from=datetime.now(UTC) - timedelta(days=1)
            )
        }
    )
    private_file, trust_file = tmp_path / "private", tmp_path / "trust"
    private_file.write_text(private.private_bytes_raw().hex())
    trust_file.write_text(trust.model_dump_json())
    config = ArchiveSettings().model_copy(
        update={"private_key_file": private_file, "trust_file": trust_file}
    )
    original = archive_runtime.archive_system
    called = []

    def selective(database: Engine, system_id: UUID, *args: object) -> object:
        called.append(system_id)
        if system_id == broken:
            raise AuditError("persistent_fork_fixture")
        return original(database, system_id, *args)

    monkeypatch.setattr(archive_runtime, "archive_system", selective)
    first = archive_runtime.run_once(archive_engine, settings, config)
    second = archive_runtime.run_once(archive_engine, settings, config)
    assert first == {"exported": 1, "failed": 1}
    assert second == {"exported": 0, "failed": 1}
    assert called.count(healthy) == 1 and called.count(broken) == 2


def test_partially_rolled_back_ledger_cannot_resign_remote_ranges(
    engine: Engine,
    archive_engine: Engine,
    settings: Settings,
) -> None:
    system_id, private, trust = signed_setup(engine)
    originals, checkpoints = ArchiveSettings().stores("test")
    assert archive_system(archive_engine, system_id, private, trust, originals, checkpoints)
    with Session(engine) as session, session.begin():
        append_event(session, system_id, "later_fixture", "test", {})
    external_frontier = archive_system(
        archive_engine, system_id, private, trust, originals, checkpoints
    )
    assert external_frontier
    original_keys = originals.list_keys(f"systems/{system_id}/batches/")
    checkpoint_keys = checkpoints.list_keys(f"systems/{system_id}/checkpoints/")
    owner = engine_for(
        settings.model_copy(
            update={
                "db_user": "aac_migrator",
                "db_password_file": Path("/run/secrets/db_migrator_password"),
            }
        )
    )
    with owner.begin() as connection:
        connection.execute(
            text("DELETE FROM app.archive_batches WHERE system_id=:id AND first_sequence=3"),
            {"id": system_id},
        )
    with Session(engine) as session, session.begin():
        append_event(session, system_id, "after_restore_fixture", "test", {})
    with pytest.raises(AuditError, match="external_history_ahead"):
        archive_system(archive_engine, system_id, private, trust, originals, checkpoints)
    assert originals.list_keys(f"systems/{system_id}/batches/") == original_keys
    assert checkpoints.list_keys(f"systems/{system_id}/checkpoints/") == checkpoint_keys
    assert len(recover_exports(originals, trust, external_frontier, system_id)) == 3
    with Session(archive_engine) as session:
        assert len(list(session.scalars(select(ArchiveBatch)))) == 1
    owner.dispose()
