"""Version-1 audit encoding. Keep these bytes stable across future migrations."""

import hashlib
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import Field, field_serializer, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ai_act.contracts import Contract, Digest
from ai_act.dataset import canonical
from ai_act.db import DomainEvent

GENESIS = "sha256:" + "0" * 64
EVENT_DOMAIN = b"ai-act/audit/v1\n"
MAX_EVENTS = 256


class AuditError(Exception):
    pass


def stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class AuditBody(Contract):
    event_id: UUID
    system_id: UUID
    sequence: int = Field(ge=1)
    occurred_at: datetime
    kind: str = Field(min_length=1, max_length=80)
    actor: str = Field(min_length=1, max_length=100)
    payload: dict[str, Any]
    previous_hash: Digest
    origin: Literal["native", "legacy_backfill"] = "native"

    @field_validator("occurred_at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("audit timestamps need a timezone")
        return value.astimezone(UTC)

    @field_serializer("occurred_at")
    def serialize_time(self, value: datetime) -> str:
        return stamp(value)


class AuditEvent(Contract):
    body: AuditBody
    event_hash: Digest


def encoded(body: AuditBody) -> bytes:
    return canonical(body.model_dump(mode="json"))


def event_hash(body: AuditBody) -> str:
    return "sha256:" + hashlib.sha256(EVENT_DOMAIN + encoded(body)).hexdigest()


def lock_system(session: Session, system_id: UUID) -> None:
    # Same transaction advisory lock is enforced by the database insert trigger.
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:system_id, 0))"),
        {"system_id": str(system_id)},
    )


def append_event(
    session: Session, system_id: UUID, kind: str, actor: str, payload: dict[str, Any]
) -> None:
    lock_system(session, system_id)
    tail = session.scalar(
        select(DomainEvent)
        .where(DomainEvent.system_id == system_id)
        .order_by(DomainEvent.system_seq.desc())
        .limit(1)
    )
    now = session.scalar(text("SELECT clock_timestamp()"))
    body = AuditBody(
        event_id=uuid4(),
        system_id=system_id,
        sequence=tail.system_seq + 1 if tail else 1,
        occurred_at=now,
        kind=kind,
        actor=actor,
        payload=payload,
        previous_hash=tail.event_hash if tail else GENESIS,
    )
    session.add(
        DomainEvent(
            event_id=body.event_id,
            system_id=system_id,
            system_seq=body.sequence,
            occurred_at=body.occurred_at,
            kind=kind,
            actor=actor,
            payload=payload,
            previous_hash=body.previous_hash,
            origin=body.origin,
            canonical_record=encoded(body).decode(),
            event_hash=event_hash(body),
        )
    )
    session.flush()


def read_events(
    session: Session, system_id: UUID, after: int = 0, limit: int = MAX_EVENTS
) -> list[AuditEvent]:
    rows = session.scalars(
        select(DomainEvent)
        .where(DomainEvent.system_id == system_id, DomainEvent.system_seq > after)
        .order_by(DomainEvent.system_seq)
        .limit(limit)
    )
    result = []
    for row in rows:
        body = AuditBody.model_validate_json(row.canonical_record)
        if encoded(body).decode() != row.canonical_record or body.system_id != system_id:
            raise AuditError("noncanonical_or_wrong_system_record")
        if (
            body.event_id != row.event_id
            or body.sequence != row.system_seq
            or body.previous_hash != row.previous_hash
            or body.kind != row.kind
            or body.actor != row.actor
            or body.payload != row.payload
            or body.occurred_at != row.occurred_at
            or body.origin != row.origin
        ):
            raise AuditError("audit_column_mismatch")
        result.append(AuditEvent(body=body, event_hash=row.event_hash))
    if result:
        verify_chain(result, system_id, after + 1, result[0].body.previous_hash)
    return result


def verify_chain(
    events: list[AuditEvent], system_id: UUID, first_sequence: int, previous_hash: str
) -> str:
    if not events:
        raise AuditError("empty_audit_chain")
    seen: set[UUID] = set()
    for sequence, item in enumerate(events, first_sequence):
        body = item.body
        if (
            body.system_id != system_id
            or body.sequence != sequence
            or body.previous_hash != previous_hash
            or body.event_id in seen
            or item.event_hash != event_hash(body)
            or (sequence == 1 and previous_hash != GENESIS)
        ):
            raise AuditError("broken_audit_chain")
        seen.add(body.event_id)
        previous_hash = item.event_hash
    return previous_hash
