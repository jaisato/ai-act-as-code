"""Separated native Docker archiver; app runtime has neither keys nor store access."""

import json
import logging
import signal
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from ai_act.archival import archive_system
from ai_act.audit import AuditError
from ai_act.db import ArchiveBatch, DomainEvent, engine_for
from ai_act.object_store import Credentials, S3Reader, S3Store
from ai_act.retention import sufficient
from ai_act.settings import Settings
from ai_act.signatures import TrustStore, load_private
from ai_act.telemetry import telemetry_for
from ai_act.worker import heartbeat

logger = logging.getLogger(__name__)


class RecoverySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AAC_ARCHIVE_", extra="ignore")
    endpoint: str = Field(default="", min_length=1)
    bucket: str = Field(default="", min_length=1)
    prefix: str = "originals/"
    credentials_file: Path = Path("/run/secrets/archive_credentials")
    trust_file: Path = Path("/run/secrets/audit_trust")

    def reader(self, environment: str) -> S3Reader:
        return S3Reader(
            self.endpoint,
            self.bucket,
            self.prefix,
            self.credentials_file,
            allow_http=environment in {"local", "test"},
        )


class ArchiveSettings(RecoverySettings):
    checkpoint_endpoint: str = Field(default="", min_length=1)
    checkpoint_bucket: str = Field(default="", min_length=1)
    checkpoint_prefix: str = "anchors/"
    checkpoint_credentials_file: Path = Path("/run/secrets/checkpoint_credentials")
    private_key_file: Path = Path("/run/secrets/audit_signing_key")
    poll_seconds: float = Field(default=5, ge=1, le=30)
    minimum_retention_days: int = Field(default=365, ge=1, le=36500)
    retention_report_file: Path = Path("/run/secrets/archive_retention")
    checkpoint_retention_report_file: Path = Path("/run/secrets/checkpoint_retention")

    def verify_retention(self) -> None:
        from urllib.parse import urlsplit

        for endpoint, bucket, prefix, path in (
            (self.endpoint, self.bucket, self.prefix, self.retention_report_file),
            (
                self.checkpoint_endpoint,
                self.checkpoint_bucket,
                self.checkpoint_prefix,
                self.checkpoint_retention_report_file,
            ),
        ):
            try:
                report = json.loads(path.read_bytes())
                observed = datetime.fromisoformat(report["observed_at"])
                hostname = urlsplit(endpoint).hostname or ""
                if (
                    not hostname.endswith(".r2.cloudflarestorage.com")
                    or report["account_id"] != hostname.split(".")[0]
                    or report["bucket"] != bucket
                    or not prefix.startswith(report["prefix"])
                    or observed.tzinfo is None
                    or not -timedelta(minutes=5)
                    <= datetime.now(UTC) - observed
                    <= timedelta(hours=24)
                    or not sufficient(report["rules"], prefix, self.minimum_retention_days)
                ):
                    raise AuditError("production_retention_not_current_or_sufficient")
            except (OSError, KeyError, ValueError, TypeError):
                raise AuditError("production_retention_report_unavailable") from None

    def stores(self, environment: str) -> tuple[S3Store, S3Store]:
        if environment == "production":
            self.verify_retention()
            try:
                writer = Credentials.model_validate_json(self.credentials_file.read_bytes())
                anchor_writer = Credentials.model_validate_json(
                    self.checkpoint_credentials_file.read_bytes()
                )
            except (OSError, ValueError):
                raise AuditError("production_store_credentials_unavailable") from None
            if writer.access_key_id == anchor_writer.access_key_id:
                raise AuditError("production_checkpoints_require_separate_bucket_and_credentials")
        if environment == "production" and (
            self.bucket == self.checkpoint_bucket
            or self.credentials_file == self.checkpoint_credentials_file
        ):
            raise AuditError("production_checkpoints_require_separate_bucket_and_credentials")
        return (
            S3Store(
                self.endpoint,
                self.bucket,
                self.prefix,
                self.credentials_file,
                allow_http=environment in {"local", "test"},
            ),
            S3Store(
                self.checkpoint_endpoint,
                self.checkpoint_bucket,
                self.checkpoint_prefix,
                self.checkpoint_credentials_file,
                allow_http=environment in {"local", "test"},
            ),
        )


def run_once(engine: Engine, settings: Settings, archive: ArchiveSettings) -> dict[str, int]:
    originals, checkpoints = archive.stores(settings.environment)
    private = load_private(archive.private_key_file)
    trust = TrustStore.model_validate_json(archive.trust_file.read_bytes())
    # No remote polling when a system is fully archived. Explicit verification
    # checks custody; the fast loop reads only the PostgreSQL backlog.
    tails = (
        select(DomainEvent.system_id, func.max(DomainEvent.system_seq).label("tail"))
        .group_by(DomainEvent.system_id)
        .subquery()
    )
    verified = (
        select(ArchiveBatch.system_id, func.max(ArchiveBatch.last_sequence).label("last"))
        .where(ArchiveBatch.status == "verified")
        .group_by(ArchiveBatch.system_id)
        .subquery()
    )
    with Session(engine) as session:
        systems = list(
            session.scalars(
                select(tails.c.system_id)
                .outerjoin(verified, verified.c.system_id == tails.c.system_id)
                .where(tails.c.tail > func.coalesce(verified.c.last, 0))
                .order_by(tails.c.system_id)
            )
        )
    count, failures = 0, 0
    for system_id in systems:
        try:
            if archive_system(engine, system_id, private, trust, originals, checkpoints):
                count += 1
        except (AuditError, ValueError) as error:
            failures += 1
            logger.error(
                "archive_system_failed system_id=%s type=%s", system_id, type(error).__name__
            )
    return {"exported": count, "failed": failures}


def main() -> None:
    settings, archive = Settings(), ArchiveSettings()
    engine = engine_for(settings)
    metrics = telemetry_for(settings, "archiver")
    stopped, worker_id = Event(), uuid4()
    settings.worker_state_file.write_text(str(worker_id))
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopped.set())
    logging.basicConfig(level=logging.INFO)
    while not stopped.is_set():
        try:
            result = run_once(engine, settings, archive)
            if metrics:
                for outcome, count in result.items():
                    if count:
                        metrics.archive_batches.add(count, {"outcome": outcome})
            if result["exported"] or result["failed"]:
                logger.info(
                    "archive_cycle exported=%s failed=%s", result["exported"], result["failed"]
                )
            heartbeat(engine, worker_id)
        except Exception as error:
            logger.error("archive_cycle_failed type=%s", type(error).__name__)
        stopped.wait(archive.poll_seconds)
    if metrics:
        metrics.close()
    engine.dispose()


def archive_single(system_id: UUID) -> dict[str, object]:
    settings, archive = Settings(), ArchiveSettings()
    originals, checkpoints = archive.stores(settings.environment)
    engine = engine_for(settings)
    try:
        signed = archive_system(
            engine,
            system_id,
            load_private(archive.private_key_file),
            TrustStore.model_validate_json(archive.trust_file.read_bytes()),
            originals,
            checkpoints,
        )
        return {
            "exported": signed is not None,
            "checkpoint": signed.model_dump(mode="json") if signed else None,
        }
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
