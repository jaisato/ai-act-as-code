from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from ai_act.audit import GENESIS, append_event, read_events, verify_chain
from ai_act.db import DomainEvent, Job
from ai_act.settings import Settings
from ai_act.worker import claim_job, complete_job

from .test_foundation import headers, system_and_job

pytestmark = pytest.mark.integration


def test_per_system_concurrent_sequences_have_no_gaps(engine: Engine) -> None:
    system_id, _ = system_and_job(engine)

    def write(number: int) -> None:
        with Session(engine) as session, session.begin():
            append_event(session, system_id, "concurrent_fixture", "test", {"number": number})

    with ThreadPoolExecutor(max_workers=8) as workers:
        list(workers.map(write, range(20)))
    with Session(engine) as session:
        events = read_events(session, system_id)
    assert len(events) == 22
    assert verify_chain(events, system_id, 1, GENESIS) == events[-1].event_hash
    assert {event.body.payload["number"] for event in events[2:]} == set(range(20))


def test_trigger_rejects_insert_bypassing_application_order(engine: Engine) -> None:
    system_id, _ = system_and_job(engine)
    with Session(engine) as session:
        existing = session.scalar(select(DomainEvent).where(DomainEvent.system_id == system_id))
        assert existing is not None
        values = {
            column.name: getattr(existing, column.name)
            for column in DomainEvent.__table__.columns
            if column.name != "event_no"
        }
    values["event_id"] = uuid4()
    with (
        pytest.raises(DBAPIError, match="audit_sequence_or_origin_invalid"),
        engine.begin() as connection,
    ):
        connection.execute(DomainEvent.__table__.insert().values(**values))


def test_audit_failure_rolls_back_job_completion(
    engine: Engine,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, job_id = system_and_job(engine)
    lease = claim_job(engine, settings)
    assert lease

    def fail(*_: object) -> None:
        raise RuntimeError("audit_unavailable_fixture")

    monkeypatch.setattr("ai_act.worker.event", fail)
    with pytest.raises(RuntimeError):
        complete_job(engine, lease, {"fixture": "must not commit"})
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job and job.status == "running" and job.result is None


def test_authenticated_audit_read_and_bound_result(
    client: TestClient,
    tokens: dict[str, str],
    engine: Engine,
    settings: Settings,
) -> None:
    system_id, _ = system_and_job(engine)
    path = f"/v1/systems/{system_id}/audit"
    assert client.get(path).status_code == 401
    lease = claim_job(engine, settings)
    assert lease and complete_job(engine, lease, {"retained": "assessment fixture"})
    result = client.get(path, headers=headers(tokens, "auditor")).json()
    assert result["independently_anchored"] is False
    assert result["events"][-1]["body"]["payload"]["result"] == {"retained": "assessment fixture"}
    assert (
        client.get(path + "?after=1&limit=1", headers=headers(tokens)).json()["events"][0]["body"][
            "sequence"
        ]
        == 2
    )
    assert (
        client.get(f"/v1/systems/{UUID(int=0)}/audit", headers=headers(tokens)).status_code == 404
    )


def test_runtime_cannot_disable_the_audit_trigger(engine: Engine) -> None:
    with pytest.raises(DBAPIError), engine.begin() as connection:
        connection.execute(
            text("ALTER TABLE app.domain_events DISABLE TRIGGER audit_chain_before_insert")
        )
