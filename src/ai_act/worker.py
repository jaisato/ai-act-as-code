import logging
import signal
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Event
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from ai_act.db import Job, System, WorkerHeartbeat, engine_for
from ai_act.service import event
from ai_act.settings import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Lease:
    job_id: UUID
    system_id: UUID
    token: UUID
    attempt: int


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
            event(session, job.system_id, "snapshot_failed", "worker", {"job_id": str(job.id)})
            return None
        job.status, job.lease_token = "running", uuid4()
        job.lease_until = now + timedelta(seconds=settings.job_lease_seconds)
        job.attempts += 1
        return Lease(job.id, job.system_id, job.lease_token, job.attempts)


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
            session, lease.system_id, "snapshot_completed", "worker", {"job_id": str(lease.job_id)}
        )
        return True


def fail_job(engine: Engine, lease: Lease, settings: Settings) -> bool:
    with Session(engine) as session, session.begin():
        final = lease.attempt >= settings.job_max_attempts
        changed = session.scalar(
            update(Job)
            .where(owned(lease))
            .values(
                status="failed" if final else "queued",
                error_code="job_execution_failed",
                lease_token=None,
                lease_until=None,
                available_at=func.clock_timestamp() + timedelta(seconds=min(2**lease.attempt, 60)),
            )
            .returning(Job.id)
        )
        if changed is not None and final:
            event(
                session, lease.system_id, "snapshot_failed", "worker", {"job_id": str(lease.job_id)}
            )
        return changed is not None


def process_once(engine: Engine, settings: Settings) -> bool:
    lease = claim_job(engine, settings)
    if lease is None:
        return False
    try:
        with Session(engine) as session:
            system = session.get(System, lease.system_id)
            if system is None:
                raise ValueError("system_not_found")
            result = {
                "system_id": str(system.id),
                "descriptor": system.descriptor,
                "purpose": "registry_snapshot",
                "compliance_evaluated": False,
            }
        complete_job(engine, lease, result)
    except Exception as exc:
        logger.error("job_failed type=%s", type(exc).__name__)
        fail_job(engine, lease, settings)
    return True


def main() -> None:
    settings = Settings()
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
                worked = process_once(engine, settings)
            except Exception as exc:
                logger.error("worker_unavailable type=%s", type(exc).__name__)
                worked = False
            stopped.wait(0.01 if worked else settings.worker_poll_seconds)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
