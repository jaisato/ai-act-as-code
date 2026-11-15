"""Durable signed export outbox, read-back verification and anchored recovery."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from ai_act.audit import GENESIS, AuditError, AuditEvent, lock_system, read_events, verify_chain
from ai_act.dataset import canonical, digest
from ai_act.db import ArchiveBatch, DomainEvent
from ai_act.object_store import ObjectReader, ObjectStore, bytes_digest
from ai_act.signatures import (
    AuditBundle,
    SignedCheckpoint,
    TrustStore,
    sign_bundle,
    verify_bundle,
    verify_checkpoint,
)


def object_keys(signed: SignedCheckpoint) -> tuple[str, str]:
    checkpoint = signed.checkpoint
    fingerprint = digest(signed.model_dump(mode="json")).removeprefix("sha256:")
    base = f"systems/{checkpoint.system_id}/"
    stem = f"{checkpoint.first_sequence:020}-{checkpoint.last_sequence:020}-{fingerprint}.json"
    return base + "batches/" + stem, base + "checkpoints/" + stem


def prepare_batch(
    engine: Engine,
    system_id: UUID,
    private: Ed25519PrivateKey,
    trust: TrustStore,
) -> UUID | None:
    with Session(engine) as session, session.begin():
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:id, 0))"),
            {"id": "archive:" + str(system_id)},
        )
        batches = list(
            session.scalars(
                select(ArchiveBatch)
                .where(ArchiveBatch.system_id == system_id)
                .order_by(ArchiveBatch.first_sequence)
            )
        )
        sequence, previous = 1, GENESIS
        for batch in batches:
            bundle = load_batch(batch, trust, system_id)
            if (
                batch.first_sequence != sequence
                or bundle.signed.checkpoint.previous_hash != previous
            ):
                raise AuditError("archive_ledger_gap_or_fork")
            if batch.status == "pending":
                return batch.batch_id
            sequence = batch.last_sequence + 1
            previous = bundle.signed.checkpoint.last_hash
        lock_system(session, system_id)
        events = read_events(session, system_id, sequence - 1)
        if not events:
            return None
        if events[0].body.previous_hash != previous:
            raise AuditError("database_fork_after_archived_checkpoint")
        bundle = sign_bundle(events, private)
        verify_bundle(bundle, trust, bundle.signed, system_id)
        body = canonical(bundle.model_dump(mode="json"))
        batch_id = uuid4()
        session.add(
            ArchiveBatch(
                batch_id=batch_id,
                system_id=system_id,
                first_sequence=sequence,
                last_sequence=events[-1].body.sequence,
                body=body.decode(),
                body_digest=bytes_digest(body),
                status="pending",
                attempts=0,
            )
        )
        return batch_id


def load_batch(batch: ArchiveBatch, trust: TrustStore, system_id: UUID) -> AuditBundle:
    if bytes_digest(batch.body.encode()) != batch.body_digest:
        raise AuditError("archive_outbox_digest_mismatch")
    bundle = AuditBundle.model_validate_json(batch.body)
    checkpoint = verify_bundle(bundle, trust, bundle.signed, system_id)
    if (
        checkpoint.first_sequence != batch.first_sequence
        or checkpoint.last_sequence != batch.last_sequence
    ):
        raise AuditError("archive_outbox_range_mismatch")
    return bundle


def deliver_batch(
    engine: Engine,
    batch_id: UUID,
    originals: ObjectStore,
    checkpoints: ObjectStore,
    trust: TrustStore,
) -> SignedCheckpoint:
    with Session(engine) as session, session.begin():
        batch = session.get(ArchiveBatch, batch_id)
        if batch is None:
            raise AuditError("archive_batch_not_found")
        bundle = load_batch(batch, trust, batch.system_id)
        body, expected = batch.body.encode(), batch.body_digest
        batch.attempts += 1
    object_key, checkpoint_key = object_keys(bundle.signed)
    try:
        originals.put_once(object_key, body)
        if originals.get(object_key) != body:
            raise AuditError("archive_original_readback_mismatch")
        # Publish the external checkpoint only after the original has been read back.
        anchor = canonical(bundle.signed.model_dump(mode="json"))
        checkpoints.put_once(checkpoint_key, anchor)
        actual = SignedCheckpoint.model_validate_json(checkpoints.get(checkpoint_key))
        verify_bundle(
            AuditBundle.model_validate_json(originals.get(object_key)),
            trust,
            actual,
            bundle.signed.checkpoint.system_id,
        )
    except (AuditError, ValueError):
        with Session(engine) as session, session.begin():
            batch = session.get(ArchiveBatch, batch_id)
            if batch:
                batch.last_error = "archive_delivery_or_verification_failed"
        raise
    with Session(engine) as session, session.begin():
        batch = session.get(ArchiveBatch, batch_id)
        if batch is None or batch.body_digest != expected or batch.body.encode() != body:
            raise AuditError("archive_outbox_changed_during_delivery")
        batch.status, batch.verified_at, batch.last_error = "verified", datetime.now(UTC), None
    return bundle.signed


def archive_system(
    engine: Engine,
    system_id: UUID,
    private: Ed25519PrivateKey,
    trust: TrustStore,
    originals: ObjectStore,
    checkpoints: ObjectStore,
) -> SignedCheckpoint | None:
    # Recheck the current remote frontier before extending it. A ledger flag alone
    # must not authorize new exports if externally retained evidence disappeared.
    with Session(engine) as session:
        ledger = list(
            session.scalars(select(ArchiveBatch).where(ArchiveBatch.system_id == system_id))
        )
        known_originals, known_checkpoints = set(), set()
        retained_originals, retained_checkpoints = set(), set()
        for row in ledger:
            signed = load_batch(row, trust, system_id).signed
            original_key, anchor_key = object_keys(signed)
            known_originals.add(original_key)
            known_checkpoints.add(anchor_key)
            if row.status == "verified":
                retained_originals.add(original_key)
                retained_checkpoints.add(anchor_key)
        remote_originals = set(originals.list_keys(f"systems/{system_id}/batches/"))
        remote_checkpoints = set(checkpoints.list_keys(f"systems/{system_id}/checkpoints/"))
        if remote_originals - known_originals or remote_checkpoints - known_checkpoints:
            raise AuditError("external_history_ahead_or_divergent_reconciliation_required")
        if retained_originals - remote_originals or retained_checkpoints - remote_checkpoints:
            raise AuditError("retained_archive_objects_missing")
        latest = session.scalar(
            select(ArchiveBatch)
            .where(ArchiveBatch.system_id == system_id, ArchiveBatch.status == "verified")
            .order_by(ArchiveBatch.last_sequence.desc())
            .limit(1)
        )
        if latest is not None:
            known = load_batch(latest, trust, system_id)
            object_key, checkpoint_key = object_keys(known.signed)
            anchor = SignedCheckpoint.model_validate_json(checkpoints.get(checkpoint_key))
            verify_bundle(
                AuditBundle.model_validate_json(originals.get(object_key)), trust, anchor, system_id
            )
            if anchor != known.signed:
                raise AuditError("remote_frontier_changed")
    batch_id = prepare_batch(engine, system_id, private, trust)
    return (
        None if batch_id is None else deliver_batch(engine, batch_id, originals, checkpoints, trust)
    )


def recover_exports(
    originals: ObjectReader,
    trust: TrustStore,
    frontier: SignedCheckpoint,
    system_id: UUID,
) -> list[AuditEvent]:
    expected = verify_checkpoint(frontier, trust)
    if expected.system_id != system_id:
        raise AuditError("recovery_system_mismatch")
    candidates: list[AuditBundle] = []
    for key in originals.list_keys(f"systems/{system_id}/batches/"):
        bundle = AuditBundle.model_validate_json(originals.get(key))
        checkpoint = verify_checkpoint(bundle.signed, trust)
        if checkpoint.system_id != system_id:
            raise AuditError("recovery_foreign_system")
        if checkpoint.last_sequence <= expected.last_sequence:
            verify_bundle(bundle, trust, bundle.signed, system_id)
            if object_keys(bundle.signed)[0] != key:
                raise AuditError("recovery_key_mismatch")
            candidates.append(bundle)
    candidates.sort(key=lambda item: item.signed.checkpoint.first_sequence)
    sequence, previous = 1, GENESIS
    recovered: list[AuditEvent] = []
    for bundle in candidates:
        if bundle.events[0].body.sequence != sequence:
            raise AuditError("recovery_gap_overlap_or_reordered_range")
        previous = verify_chain(bundle.events, system_id, sequence, previous)
        recovered.extend(bundle.events)
        sequence += len(bundle.events)
    if (
        sequence - 1 != expected.last_sequence
        or previous != expected.last_hash
        or not candidates
        or candidates[-1].signed != frontier
    ):
        raise AuditError("recovery_missing_or_wrong_frontier")
    return recovered


def archive_status(session: Session, system_id: UUID) -> dict[str, Any]:
    latest = session.scalar(
        select(ArchiveBatch)
        .where(ArchiveBatch.system_id == system_id, ArchiveBatch.status == "verified")
        .order_by(ArchiveBatch.last_sequence.desc())
        .limit(1)
    )
    tail = (
        session.scalar(
            select(DomainEvent.system_seq)
            .where(DomainEvent.system_id == system_id)
            .order_by(DomainEvent.system_seq.desc())
            .limit(1)
        )
        or 0
    )
    last_sequence = latest.last_sequence if latest else 0
    oldest = session.scalar(
        select(func.min(DomainEvent.occurred_at)).where(
            DomainEvent.system_id == system_id, DomainEvent.system_seq > last_sequence
        )
    )
    return {
        "last_event_sequence": tail,
        "last_verified_sequence": latest.last_sequence if latest else 0,
        "unarchived_events": tail - (latest.last_sequence if latest else 0),
        "oldest_unarchived_at": oldest,
        "archive_lag_seconds": max(0, (datetime.now(UTC) - oldest).total_seconds())
        if oldest
        else 0,
        "verified_at": latest.verified_at if latest else None,
        "external_reverification_required": True,
    }


def save_recovery(path: Path, events: list[AuditEvent], frontier: SignedCheckpoint) -> None:
    path.write_bytes(
        canonical(
            {
                "events": [item.model_dump(mode="json") for item in events],
                "frontier": frontier.model_dump(mode="json"),
                "scope": "archived_events_only_not_operational_database_restore",
            }
        )
    )
