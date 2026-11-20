from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from ai_act.settings import Settings

SCHEMA_REVISION = "0005_human_review"


class Base(DeclarativeBase):
    metadata = MetaData(schema="app")


class System(Base):
    __tablename__ = "systems"
    __table_args__ = (
        UniqueConstraint("created_by", "request_key", name="uq_system_request"),
        UniqueConstraint("name", "version", name="uq_system_name_version"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[str] = mapped_column(String(100))
    descriptor: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_by: Mapped[str] = mapped_column(String(100))
    request_key: Mapped[str] = mapped_column(String(128))
    request_digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("created_by", "request_key", name="uq_job_request"),
        CheckConstraint("kind IN ('system_snapshot','cv_assessment')", name="ck_job_kind"),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed')", name="ck_job_status"
        ),
        CheckConstraint("attempts >= 0", name="ck_job_attempts"),
        CheckConstraint(
            "(status = 'running' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR "
            "(status <> 'running' AND lease_token IS NULL AND lease_until IS NULL)",
            name="ck_job_lease",
        ),
        Index("ix_job_claim", "status", "available_at", "lease_until"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    system_id: Mapped[UUID] = mapped_column(ForeignKey("app.systems.id"))
    kind: Mapped[str] = mapped_column(String(40), default="system_snapshot")
    status: Mapped[str] = mapped_column(String(20), default="queued")
    created_by: Mapped[str] = mapped_column(String(100))
    request_key: Mapped[str] = mapped_column(String(128))
    request_digest: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    input_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DomainEvent(Base):
    """Append-only per-system canonical hash chain, enforced by an insert trigger."""

    __tablename__ = "domain_events"
    __table_args__ = (
        UniqueConstraint("system_id", "system_seq", name="uq_audit_system_sequence"),
        CheckConstraint("system_seq > 0", name="ck_audit_sequence"),
        CheckConstraint("octet_length(canonical_record) <= 262144", name="ck_audit_size"),
    )
    event_no: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[UUID] = mapped_column(unique=True, default=uuid4)
    system_id: Mapped[UUID] = mapped_column(ForeignKey("app.systems.id"))
    system_seq: Mapped[int] = mapped_column(BigInteger)
    previous_hash: Mapped[str] = mapped_column(String(71))
    event_hash: Mapped[str] = mapped_column(String(71))
    origin: Mapped[str] = mapped_column(String(20))
    canonical_record: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(80))
    actor: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"
    worker_id: Mapped[UUID] = mapped_column(primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ArchiveBatch(Base):
    __tablename__ = "archive_batches"
    __table_args__ = (
        UniqueConstraint("system_id", "first_sequence", name="uq_archive_start"),
        CheckConstraint("status IN ('pending','verified')", name="ck_archive_status"),
        CheckConstraint(
            "first_sequence > 0 AND last_sequence >= first_sequence", name="ck_archive_range"
        ),
    )
    batch_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    system_id: Mapped[UUID] = mapped_column(ForeignKey("app.systems.id"))
    first_sequence: Mapped[int] = mapped_column(BigInteger)
    last_sequence: Mapped[int] = mapped_column(BigInteger)
    body: Mapped[str] = mapped_column(Text)
    body_digest: Mapped[str] = mapped_column(String(71))
    status: Mapped[str] = mapped_column(String(20))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(80))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssessmentReview(Base):
    __tablename__ = "assessment_reviews"
    __table_args__ = (
        UniqueConstraint("reviewer", "request_key", name="uq_review_request"),
        CheckConstraint(
            "decision IN ('prioritize_review','standard_review','insufficient_evidence')",
            name="ck_review_decision",
        ),
        CheckConstraint("char_length(reason) BETWEEN 10 AND 2000", name="ck_review_reason"),
    )
    job_id: Mapped[UUID] = mapped_column(ForeignKey("app.jobs.id"), primary_key=True)
    reviewer: Mapped[str] = mapped_column(String(100))
    request_key: Mapped[str] = mapped_column(String(128))
    request_digest: Mapped[str] = mapped_column(String(71))
    proposal_digest: Mapped[str] = mapped_column(String(71))
    decision: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(Text)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


def engine_for(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url(),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={
            "connect_timeout": 5,
            "options": "-c timezone=UTC -c statement_timeout=10000",
        },
    )
