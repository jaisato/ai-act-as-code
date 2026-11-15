"""Rebuildable Iceberg projection from verified recovery input; no store credentials."""

import fcntl
import importlib.metadata
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from ai_act.audit import GENESIS, AuditError, AuditEvent, verify_chain
from ai_act.dataset import canonical, digest
from ai_act.projection_contracts import ProjectionReport, RecoveredAudit
from ai_act.signatures import AuditBundle, SignedCheckpoint, TrustStore, verify_bundle


def verify_recovery(
    recovery: RecoveredAudit,
    trust: TrustStore,
    frontier: SignedCheckpoint,
    system_id: UUID,
) -> list[AuditEvent]:
    if recovery.frontier != frontier:
        raise AuditError("projection_unexpected_frontier")
    checkpoint = frontier.checkpoint
    events = recovery.events
    verify_bundle(
        AuditBundle(events=events[-checkpoint.event_count :], signed=frontier),
        trust,
        frontier,
        system_id,
    )
    last_hash = verify_chain(events, system_id, 1, GENESIS)
    if events[-1].body.sequence != checkpoint.last_sequence or last_hash != checkpoint.last_hash:
        raise AuditError("projection_incomplete_recovery")
    return events


def arrow_schema() -> Any:
    import pyarrow as pa

    return pa.schema(
        [
            pa.field("system_id", pa.string(), nullable=False),
            pa.field("event_id", pa.string(), nullable=False),
            pa.field("sequence", pa.int64(), nullable=False),
            pa.field("occurred_at", pa.timestamp("us", tz="UTC"), nullable=False),
            pa.field("kind", pa.string(), nullable=False),
            pa.field("actor", pa.string(), nullable=False),
            pa.field("origin", pa.string(), nullable=False),
            pa.field("event_hash", pa.string(), nullable=False),
            pa.field("previous_hash", pa.string(), nullable=False),
            pa.field("payload_json", pa.string(), nullable=False),
        ]
    )


def event_rows(events: list[AuditEvent]) -> list[dict[str, Any]]:
    return [
        {
            "system_id": str(item.body.system_id),
            "event_id": str(item.body.event_id),
            "sequence": item.body.sequence,
            "occurred_at": item.body.occurred_at,
            "kind": item.body.kind,
            "actor": item.body.actor,
            "origin": item.body.origin,
            "event_hash": item.event_hash,
            "previous_hash": item.body.previous_hash,
            "payload_json": canonical(item.body.payload).decode(),
        }
        for item in events
    ]


def lineage(report: ProjectionReport) -> dict[str, Any]:
    from openlineage.client.facet_v2 import dataset_version_dataset
    from openlineage.client.run import Dataset, Job, Run, RunEvent, RunState
    from openlineage.client.serde import Serde

    producer = "https://github.com/jaisato/ai-act-as-code"
    event = RunEvent(
        eventType=RunState.COMPLETE,
        eventTime=report.generated_at.isoformat(),
        run=Run(runId=str(uuid4())),
        job=Job(namespace="ai-act-as-code", name="verified-audit-projection"),
        producer=producer,
        inputs=[
            Dataset(
                namespace="ai-act:verified-archive",
                name=str(report.system_id),
                facets={
                    "version": dataset_version_dataset.DatasetVersionDatasetFacet(
                        datasetVersion=report.source_checkpoint_digest, producer=producer
                    )
                },
            )
        ],
        outputs=[
            Dataset(
                namespace="iceberg:ai-act-as-code",
                name=report.table,
                facets={
                    "version": dataset_version_dataset.DatasetVersionDatasetFacet(
                        datasetVersion=str(report.snapshot_id), producer=producer
                    )
                },
            )
        ],
    )
    value: dict[str, Any] = json.loads(Serde.to_json(event))
    return value


def project(
    root: Path,
    recovery: RecoveredAudit,
    trust: TrustStore,
    frontier: SignedCheckpoint,
    system_id: UUID,
    *,
    rebuild: bool = False,
    expire_before: datetime | None = None,
) -> tuple[ProjectionReport, dict[str, Any]]:
    import pyarrow as pa
    from pyiceberg.catalog.sql import SqlCatalog

    events = verify_recovery(recovery, trust, frontier, system_id)
    if expire_before is not None and (
        expire_before.tzinfo is None or expire_before.utcoffset() is None
    ):
        raise AuditError("snapshot_expiry_requires_timezone")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    identifier = ("audit", "system_" + system_id.hex)
    # Serialize independent tool invocations. No application/operational DB involved.
    with (root / ".projection.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        catalog = SqlCatalog(
            "aac_projection",
            uri="sqlite:///" + str(root / "catalog.db"),
            warehouse=root.as_uri(),
            **{"py-io-impl": "pyiceberg.io.pyarrow.PyArrowFileIO"},
        )
        catalog.create_namespace_if_not_exists("audit")
        table = catalog.create_table_if_not_exists(
            identifier,
            schema=arrow_schema(),
            properties={"format-version": "2"},
        )
        expected = event_rows(events)
        current = sorted(table.scan().to_arrow().to_pylist(), key=lambda row: row["sequence"])
        unchanged = current == expected
        added = 0
        properties = {
            "aac.source.checkpoint": digest(frontier.model_dump(mode="json")),
            "aac.source.last_sequence": str(frontier.checkpoint.last_sequence),
        }
        if rebuild:
            table.overwrite(
                pa.Table.from_pylist(expected, schema=arrow_schema()),
                snapshot_properties=properties,
            )
            added = len(expected)
        elif not unchanged:
            if current != expected[: len(current)]:
                raise AuditError("projection_changed_or_rolled_back_rebuild_required")
            extra = expected[len(current) :]
            table.append(
                pa.Table.from_pylist(extra, schema=arrow_schema()), snapshot_properties=properties
            )
            added = len(extra)
        if expire_before is not None:
            table.maintenance.expire_snapshots().older_than(expire_before).commit()
            table.refresh()
        actual = sorted(table.scan().to_arrow().to_pylist(), key=lambda row: row["sequence"])
        if actual != expected:
            raise AuditError("projection_readback_mismatch")
        snapshot = table.current_snapshot()
        if snapshot is None:
            raise AuditError("projection_snapshot_missing")
        report = ProjectionReport(
            system_id=system_id,
            source_checkpoint_digest=digest(frontier.model_dump(mode="json")),
            source_last_sequence=frontier.checkpoint.last_sequence,
            table=".".join(identifier),
            snapshot_id=snapshot.snapshot_id,
            rows=len(expected),
            added_rows=added,
            rebuilt=rebuild,
            unchanged=unchanged and not rebuild,
            generated_at=datetime.now(UTC),
            tool_versions={
                "pyiceberg": importlib.metadata.version("pyiceberg"),
                "pyarrow": importlib.metadata.version("pyarrow"),
                "openlineage-python": importlib.metadata.version("openlineage-python"),
            },
        )
    return report, lineage(report)
