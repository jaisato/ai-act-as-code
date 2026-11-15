import hashlib
import json
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ai_act.audit import append_event
from ai_act.contracts import SystemDescriptor
from ai_act.db import Job, System


class ConflictError(Exception):
    pass


def fingerprint(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def event(
    session: Session, system_id: UUID, kind: str, actor: str, payload: dict[str, Any]
) -> None:
    append_event(session, system_id, kind, actor, payload)


def register_system(
    session: Session, descriptor: SystemDescriptor, actor: str, key: str
) -> tuple[System, bool]:
    payload = descriptor.model_dump(mode="json")
    digest = fingerprint(payload)
    system_id = session.scalar(
        insert(System)
        .values(
            id=uuid4(),
            name=descriptor.name,
            version=descriptor.version,
            descriptor=payload,
            created_by=actor,
            request_key=key,
            request_digest=digest,
        )
        .on_conflict_do_nothing()
        .returning(System.id)
    )
    if system_id is not None:
        event(
            session,
            system_id,
            "system_registered",
            actor,
            {"descriptor_digest": digest, "descriptor": payload},
        )
        system = session.get(System, system_id)
        assert system is not None  # noqa: S101 - inserted in this transaction
        return system, False
    existing = session.scalar(
        select(System).where(System.created_by == actor, System.request_key == key)
    )
    if existing is None or existing.request_digest != digest:
        raise ConflictError("system_version_or_idempotency_conflict")
    return existing, True


def enqueue_snapshot(session: Session, system_id: UUID, actor: str, key: str) -> tuple[Job, bool]:
    return enqueue_job(session, system_id, actor, key, "system_snapshot", {})


def enqueue_job(
    session: Session, system_id: UUID, actor: str, key: str, kind: str, payload: dict[str, Any]
) -> tuple[Job, bool]:
    request = {"system_id": str(system_id), "kind": kind}
    if kind != "system_snapshot":
        request["input_payload"] = payload  # type: ignore[assignment]
    digest = fingerprint(request)
    job_id = session.scalar(
        insert(Job)
        .values(
            id=uuid4(),
            system_id=system_id,
            kind=kind,
            status="queued",
            attempts=0,
            created_by=actor,
            request_key=key,
            request_digest=digest,
            input_payload=payload,
        )
        .on_conflict_do_nothing()
        .returning(Job.id)
    )
    if job_id is not None:
        event(
            session,
            system_id,
            "snapshot_requested" if kind == "system_snapshot" else "assessment_requested",
            actor,
            {"job_id": str(job_id), "input_digest": digest, "kind": kind, "input": payload},
        )
        job = session.get(Job, job_id)
        assert job is not None  # noqa: S101 - inserted in this transaction
        return job, False
    existing = session.scalar(select(Job).where(Job.created_by == actor, Job.request_key == key))
    if existing is None or existing.request_digest != digest:
        raise ConflictError("idempotency_conflict")
    return existing, True
