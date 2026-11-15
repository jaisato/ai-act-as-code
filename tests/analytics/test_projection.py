from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pyiceberg.catalog.sql import SqlCatalog

from ai_act.audit import GENESIS, AuditBody, AuditError, AuditEvent, event_hash
from ai_act.dataset import canonical
from ai_act.projection import arrow_schema, event_rows, project
from ai_act.projection_contracts import RecoveredAudit
from ai_act.signatures import TrustKey, TrustStore, key_id, sign_bundle


def evidence(count: int = 3) -> tuple[RecoveredAudit, TrustStore, Ed25519PrivateKey]:
    private, system_id = Ed25519PrivateKey.generate(), uuid4()
    events, previous = [], GENESIS
    for sequence in range(1, count + 1):
        body = AuditBody(
            event_id=uuid4(),
            system_id=system_id,
            sequence=sequence,
            occurred_at=datetime.now(UTC),
            kind="synthetic_fixture",
            actor="test",
            payload={"professional_fact": sequence},
            previous_hash=previous,
        )
        item = AuditEvent(body=body, event_hash=event_hash(body))
        events.append(item)
        previous = item.event_hash
    signed = sign_bundle(events, private).signed
    public = private.public_key().public_bytes_raw()
    trust = TrustStore(
        keys={
            key_id(public): TrustKey(
                public_hex=public.hex(), valid_from=datetime.now(UTC) - timedelta(days=1)
            )
        }
    )
    return (
        RecoveredAudit(
            events=events,
            frontier=signed,
            scope="archived_events_only_not_operational_database_restore",
        ),
        trust,
        private,
    )


def test_real_iceberg_append_is_idempotent_and_lineage_binds_snapshot(tmp_path: Path) -> None:
    source, trust, _ = evidence()
    system_id = source.frontier.checkpoint.system_id
    first, event = project(tmp_path, source, trust, source.frontier, system_id)
    second, _ = project(tmp_path, source, trust, source.frontier, system_id)
    assert first.rows == first.added_rows == 3
    assert second.rows == 3 and second.added_rows == 0 and second.unchanged
    assert first.snapshot_id == second.snapshot_id
    assert event["eventType"] == "COMPLETE"
    assert (
        event["inputs"][0]["facets"]["version"]["datasetVersion"] == first.source_checkpoint_digest
    )
    assert event["outputs"][0]["facets"]["version"]["datasetVersion"] == str(first.snapshot_id)


def test_incremental_projection_then_older_frontier_is_rejected(tmp_path: Path) -> None:
    source, trust, private = evidence()
    system_id = source.frontier.checkpoint.system_id
    first, _ = project(tmp_path, source, trust, source.frontier, system_id)
    body = AuditBody(
        event_id=uuid4(),
        system_id=system_id,
        sequence=4,
        occurred_at=datetime.now(UTC),
        kind="later_fixture",
        actor="test",
        payload={"new": True},
        previous_hash=source.events[-1].event_hash,
    )
    item = AuditEvent(body=body, event_hash=event_hash(body))
    frontier = sign_bundle([item], private).signed
    newer = source.model_copy(update={"events": source.events + [item], "frontier": frontier})
    result, _ = project(tmp_path, newer, trust, frontier, system_id)
    assert result.rows == 4 and result.added_rows == 1 and result.snapshot_id != first.snapshot_id
    with pytest.raises(AuditError, match="rolled_back"):
        project(tmp_path, source, trust, source.frontier, system_id)


@pytest.mark.parametrize("attack", ["payload", "drop", "frontier", "key"])
def test_unverified_input_is_rejected_before_creating_projection(
    tmp_path: Path, attack: str
) -> None:
    source, trust, _ = evidence()
    value = source.model_dump(mode="json")
    frontier = source.frontier
    if attack == "payload":
        value["events"][0]["body"]["payload"]["professional_fact"] = 999
    elif attack == "drop":
        value["events"].pop(0)
    elif attack == "frontier":
        value["frontier"] = sign_bundle(
            source.events[:2], Ed25519PrivateKey.generate()
        ).signed.model_dump(mode="json")
    else:
        _, trust, _ = evidence()
    destination = tmp_path / "warehouse"
    with pytest.raises(AuditError):
        project(
            destination,
            RecoveredAudit.model_validate(value),
            trust,
            frontier,
            frontier.checkpoint.system_id,
        )
    assert not destination.exists()


def test_projection_corruption_rebuild_and_snapshot_expiry_leave_source_unchanged(
    tmp_path: Path,
) -> None:
    source, trust, _ = evidence()
    retained = canonical(source.model_dump(mode="json"))
    original = tmp_path / "retained-source.json"
    original.write_bytes(retained)
    root = tmp_path / "derived"
    system_id = source.frontier.checkpoint.system_id
    report, _ = project(root, source, trust, source.frontier, system_id)
    catalog = SqlCatalog(
        "aac_projection", uri="sqlite:///" + str(root / "catalog.db"), warehouse=root.as_uri()
    )
    table = catalog.load_table(report.table)
    rows = event_rows(source.events)
    rows[0]["actor"] = "damaged_projection_fixture"
    table.overwrite(pa.Table.from_pylist(rows, schema=arrow_schema()))
    with pytest.raises(AuditError, match="rebuild_required"):
        project(root, source, trust, source.frontier, system_id)
    repaired, _ = project(
        root,
        source,
        trust,
        source.frontier,
        system_id,
        rebuild=True,
        expire_before=datetime.now(UTC) + timedelta(seconds=1),
    )
    assert repaired.rows == 3 and repaired.rebuilt
    table.refresh()
    assert len(table.metadata.snapshots) == 1
    assert table.scan().to_arrow().to_pylist() == event_rows(source.events)
    assert original.read_bytes() == retained


def test_concurrent_tool_invocations_do_not_duplicate_rows(tmp_path: Path) -> None:
    source, trust, _ = evidence()
    system_id = source.frontier.checkpoint.system_id
    with ThreadPoolExecutor(max_workers=2) as executor:
        reports = list(
            executor.map(
                lambda _: project(tmp_path, source, trust, source.frontier, system_id)[0], range(2)
            )
        )
    assert {report.rows for report in reports} == {3}
    assert len({report.snapshot_id for report in reports}) == 1
    assert sorted(report.added_rows for report in reports) == [0, 3]
