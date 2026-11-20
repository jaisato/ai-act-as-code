import logging
import signal
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Event, Thread
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from ai_act.assessment import assess
from ai_act.db import Job, System, WorkerHeartbeat, engine_for
from ai_act.extraction import ExtractionError
from ai_act.service import event
from ai_act.settings import Settings
from ai_act.telemetry import Telemetry, telemetry_for

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Lease:
    job_id: UUID
    system_id: UUID
    token: UUID
    attempt: int
    kind: str = "system_snapshot"


def job_event(lease: Lease, suffix: str) -> str:
    return ("snapshot" if lease.kind == "system_snapshot" else "assessment") + "_" + suffix


def now_in(session: Session) -> datetime:
    return session.execute(select(func.clock_timestamp())).scalar_one()  # type: ignore[no-any-return]


def heartbeat(engine: Engine, worker_id: UUID) -> None:
    with engine.begin() as connection:
        connection.execute(
            insert(WorkerHeartbeat)
            .values(
                worker_id=worker_id,
                observed_at=func.clock_timestamp(),
            )
            .on_conflict_do_update(
                index_elements=[WorkerHeartbeat.worker_id],
                set_={"observed_at": func.clock_timestamp()},
            )
        )


def claim_job(engine: Engine, settings: Settings) -> Lease | None:
    with Session(engine) as session, session.begin():
        now = now_in(session)
        job = session.scalar(
            select(Job)
            .where(
                or_(
                    and_(Job.status == "queued", Job.available_at <= now),
                    and_(Job.status == "running", Job.lease_until <= now),
                )
            )
            .order_by(Job.created_at, Job.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if job is None:
            return None
        if job.attempts >= settings.job_max_attempts:
            job.status, job.error_code = "failed", "lease_attempts_exhausted"
            job.lease_token, job.lease_until = None, None
            prefix = "snapshot" if job.kind == "system_snapshot" else "assessment"
            event(session, job.system_id, prefix + "_failed", "worker", {"job_id": str(job.id)})
            return None
        job.status, job.lease_token = "running", uuid4()
        job.lease_until = now + timedelta(seconds=settings.job_lease_seconds)
        job.attempts += 1
        return Lease(job.id, job.system_id, job.lease_token, job.attempts, job.kind)


def owned(lease: Lease) -> Any:
    return and_(
        Job.id == lease.job_id,
        Job.status == "running",
        Job.lease_token == lease.token,
        Job.lease_until > func.clock_timestamp(),
    )


def renew_lease(engine: Engine, lease: Lease, seconds: int) -> bool:
    with engine.begin() as connection:
        result = connection.execute(
            update(Job)
            .where(owned(lease))
            .values(lease_until=func.clock_timestamp() + timedelta(seconds=seconds))
            .returning(Job.id)
        )
        return result.scalar_one_or_none() is not None


def complete_job(engine: Engine, lease: Lease, result: dict[str, Any]) -> bool:
    with Session(engine) as session, session.begin():
        done = session.scalar(
            update(Job)
            .where(owned(lease))
            .values(
                status="succeeded",
                result=result,
                error_code=None,
                lease_token=None,
                lease_until=None,
            )
            .returning(Job.id)
        )
        if done is None:
            return False
        event(
            session,
            lease.system_id,
            job_event(lease, "completed"),
            "worker",
            {"job_id": str(lease.job_id), "result": result},
        )
        return True


def fail_job(
    engine: Engine,
    lease: Lease,
    settings: Settings,
    code: str = "job_execution_failed",
    retryable: bool = True,
) -> bool:
    with Session(engine) as session, session.begin():
        final = not retryable or lease.attempt >= settings.job_max_attempts
        changed = session.scalar(
            update(Job)
            .where(owned(lease))
            .values(
                status="failed" if final else "queued",
                error_code=code,
                lease_token=None,
                lease_until=None,
                available_at=func.clock_timestamp() + timedelta(seconds=min(2**lease.attempt, 60)),
            )
            .returning(Job.id)
        )
        if changed is not None and final:
            event(
                session,
                lease.system_id,
                job_event(lease, "failed"),
                "worker",
                {"job_id": str(lease.job_id), "error_code": code, "attempt": lease.attempt},
            )
        return changed is not None


@contextmanager
def keep_lease(
    engine: Engine, lease: Lease, settings: Settings, worker_id: UUID | None
) -> Iterator[None]:
    stopped = Event()

    def renew() -> None:
        while not stopped.wait(min(5, settings.job_lease_seconds / 3)):
            try:
                if not renew_lease(engine, lease, settings.job_lease_seconds):
                    return
                if worker_id is not None:
                    heartbeat(engine, worker_id)
            except Exception as exc:
                logger.error("lease_renewal_failed type=%s", type(exc).__name__)
                return

    thread = Thread(target=renew, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stopped.set()
        thread.join(timeout=6)


def process_once(
    engine: Engine,
    settings: Settings,
    worker_id: UUID | None = None,
    metrics: Telemetry | None = None,
) -> bool:
    lease = claim_job(engine, settings)
    if lease is None:
        return False
    outcome = "fenced"
    try:
        with keep_lease(engine, lease, settings, worker_id):
            with Session(engine) as session:
                job = session.get(Job, lease.job_id)
                system = session.get(System, lease.system_id)
                if system is None or job is None:
                    raise ValueError("system_not_found")
                payload = job.input_payload
                snapshot = {
                    "system_id": str(system.id),
                    "descriptor": system.descriptor,
                    "purpose": "registry_snapshot",
                    "compliance_evaluated": False,
                }
            result: dict[str, Any] = (
                assess(payload, settings) if lease.kind == "cv_assessment" else snapshot
            )
            if complete_job(engine, lease, result):
                outcome = "succeeded"
            if metrics and lease.kind == "cv_assessment":
                provenance = result.get("provenance", {})
                if provenance.get("source") == "inferagate_live":
                    usage = provenance.get("usage", {})
                    for key, direction in (
                        ("prompt_tokens", "input"),
                        ("completion_tokens", "output"),
                    ):
                        if type(usage.get(key)) is int:
                            metrics.inference_tokens.add(usage[key], {"direction": direction})
    except ExtractionError as exc:
        if fail_job(engine, lease, settings, code=exc.code, retryable=exc.retryable):
            outcome = (
                "retry" if exc.retryable and lease.attempt < settings.job_max_attempts else "failed"
            )
    except Exception as exc:
        logger.error("job_failed type=%s", type(exc).__name__)
        if fail_job(engine, lease, settings):
            outcome = "retry" if lease.attempt < settings.job_max_attempts else "failed"
    if metrics:
        metrics.job_attempts.add(1, {"outcome": outcome, "job.kind": lease.kind})
    return True


def main() -> None:
    settings = Settings()
    metrics = telemetry_for(settings, "worker")
    engine = engine_for(settings)
    stopped = Event()
    worker_id = uuid4()
    settings.worker_state_file.write_text(str(worker_id))
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    try:
        while not stopped.is_set():
            try:
                heartbeat(engine, worker_id)
                worked = process_once(engine, settings, worker_id, metrics)
            except Exception as exc:
                logger.error("worker_unavailable type=%s", type(exc).__name__)
                worked = False
            stopped.wait(0.01 if worked else settings.worker_poll_seconds)
    finally:
        if metrics:
            metrics.close()
        engine.dispose()


if __name__ == "__main__":
    main()
