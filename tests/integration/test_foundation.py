from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from ai_act.api import create_app
from ai_act.contracts import SystemDescriptor
from ai_act.db import DomainEvent, Job, System
from ai_act.service import enqueue_snapshot, register_system
from ai_act.settings import Settings
from ai_act.worker import claim_job, complete_job, fail_job, process_once, renew_lease

pytestmark = pytest.mark.integration


def descriptor() -> SystemDescriptor:
    return SystemDescriptor(
        name="Synthetic CV " + uuid4().hex,
        owner="portfolio",
        version="1",
        intended_purpose="Synthetic professional skills demonstration",
        components=["registry"],
        control_ids=["DOC-11"],
    )


def system_and_job(engine: Engine) -> tuple[UUID, UUID]:
    with Session(engine) as session, session.begin():
        system, _ = register_system(session, descriptor(), "test-operator", uuid4().hex)
        job, _ = enqueue_snapshot(session, system.id, "test-operator", uuid4().hex)
        return system.id, job.id


def headers(
    tokens: dict[str, str], role: str = "operator", key: str = "request-1"
) -> dict[str, str]:
    return {"Authorization": "Bearer " + tokens[role], "Idempotency-Key": key}


def test_authentication_and_roles(client: TestClient, tokens: dict[str, str]) -> None:
    assert client.get("/").status_code == 200
    assert client.get("/health/ready").status_code == 200
    assert client.get("/v1/systems").status_code == 401
    assert client.get("/v1/systems", headers={"Authorization": "Bearer wrong"}).status_code == 401
    for role in ("auditor", "reviewer"):
        assert client.get("/v1/systems", headers=headers(tokens, role)).status_code == 200
        assert (
            client.post(
                "/v1/systems",
                json=descriptor().model_dump(mode="json"),
                headers=headers(tokens, role),
            ).status_code
            == 403
        )
    assert client.get("/v1/me", headers=headers(tokens)).json()["roles"] == ["operator"]


def test_database_failure_is_explicit_and_redacted(settings: Settings) -> None:
    with TestClient(create_app(settings.model_copy(update={"db_port": 1}))) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "database_unavailable"}


def test_api_idempotency_and_conflicts(
    client: TestClient, tokens: dict[str, str], engine: Engine
) -> None:
    body = descriptor().model_dump(mode="json")
    first = client.post("/v1/systems", json=body, headers=headers(tokens))
    assert first.status_code == 201
    replay = client.post("/v1/systems", json=body, headers=headers(tokens))
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert (
        client.post(
            "/v1/systems", json=body | {"version": "2"}, headers=headers(tokens)
        ).status_code
        == 409
    )
    assert (
        client.post("/v1/systems", json=body, headers=headers(tokens, key="other-key")).status_code
        == 409
    )
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(System)) == 1
        assert session.scalar(select(func.count()).select_from(DomainEvent)) == 1


def test_snapshot_api_and_worker(
    client: TestClient, tokens: dict[str, str], engine: Engine, settings: Settings
) -> None:
    system = client.post(
        "/v1/systems", json=descriptor().model_dump(mode="json"), headers=headers(tokens)
    ).json()
    path = f"/v1/systems/{system['system_id']}/snapshots"
    first = client.post(path, headers=headers(tokens, key="snapshot-1"))
    assert first.status_code == 202
    replay = client.post(path, headers=headers(tokens, key="snapshot-1"))
    assert replay.status_code == 200
    assert first.json()["job_id"] == replay.json()["job_id"]
    assert process_once(engine, settings)
    result = client.get("/v1/jobs/" + first.json()["job_id"], headers=headers(tokens, "auditor"))
    assert result.json()["status"] == "succeeded"
    assert result.json()["result"]["descriptor"] == system["descriptor"]
    assert result.json()["result"]["compliance_evaluated"] is False


def test_bad_inputs_and_unknown_resources(client: TestClient, tokens: dict[str, str]) -> None:
    assert (
        client.post(
            "/v1/systems",
            json=descriptor().model_dump(mode="json"),
            headers={"Authorization": "Bearer " + tokens["operator"]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/v1/systems",
            json=descriptor().model_dump(mode="json") | {"certified": True},
            headers=headers(tokens),
        ).status_code
        == 422
    )
    assert client.get("/v1/systems/" + str(uuid4()), headers=headers(tokens)).status_code == 404
    assert client.get("/v1/jobs/" + str(uuid4()), headers=headers(tokens)).status_code == 404


def test_atomic_registration_rolls_back_with_event(engine: Engine) -> None:
    with pytest.raises(RuntimeError), Session(engine) as session, session.begin():
        register_system(session, descriptor(), "test-operator", uuid4().hex)
        raise RuntimeError("simulated_failure_before_commit")
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(System)) == 0
        assert session.scalar(select(func.count()).select_from(DomainEvent)) == 0


def test_concurrent_idempotent_registration(engine: Engine) -> None:
    body = descriptor()

    def register(_: int) -> UUID:
        with Session(engine) as session, session.begin():
            item, _ = register_system(session, body, "test-operator", "same-key")
            return item.id

    with ThreadPoolExecutor(max_workers=8) as workers:
        ids = list(workers.map(register, range(16)))
    assert len(set(ids)) == 1
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(DomainEvent)) == 1


def test_claim_is_exclusive_under_concurrency(engine: Engine, settings: Settings) -> None:
    for _ in range(12):
        system_and_job(engine)
    with ThreadPoolExecutor(max_workers=12) as workers:
        leases = list(workers.map(lambda _: claim_job(engine, settings), range(12)))
    assert all(lease is not None for lease in leases)
    assert len({lease.job_id for lease in leases if lease}) == 12
    assert claim_job(engine, settings) is None


def test_expired_claim_recovered_and_old_worker_fenced(engine: Engine, settings: Settings) -> None:
    _, job_id = system_and_job(engine)
    old = claim_job(engine, settings)
    assert old is not None
    # Simulate a worker dying after commit of its claim; no open transaction remains.
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE app.jobs SET lease_until = clock_timestamp() - interval '1 second'")
        )
    assert not renew_lease(engine, old, 30)
    replacement = claim_job(engine, settings)
    assert replacement is not None and replacement.attempt == 2
    assert replacement.token != old.token
    assert not complete_job(engine, old, {"forged": True})
    assert complete_job(engine, replacement, {"recovered": True})
    assert not complete_job(engine, replacement, {"duplicate": True})
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None and job.result == {"recovered": True}
        assert (
            session.scalar(
                select(func.count())
                .select_from(DomainEvent)
                .where(DomainEvent.kind == "snapshot_completed")
            )
            == 1
        )


def test_retry_limit_after_process_death(engine: Engine, settings: Settings) -> None:
    _, job_id = system_and_job(engine)
    limited = settings.model_copy(update={"job_max_attempts": 1})
    assert claim_job(engine, limited) is not None
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE app.jobs SET lease_until = clock_timestamp() - interval '1s'")
        )
    assert claim_job(engine, limited) is None
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None and job.status == "failed"
        assert job.error_code == "lease_attempts_exhausted"


def test_explicit_failure_retries_then_fails(engine: Engine, settings: Settings) -> None:
    _, job_id = system_and_job(engine)
    limited = settings.model_copy(update={"job_max_attempts": 2})
    for _ in range(2):
        lease = claim_job(engine, limited)
        assert lease is not None and fail_job(engine, lease, limited)
        with engine.begin() as connection:
            connection.execute(text("UPDATE app.jobs SET available_at = clock_timestamp()"))
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None and job.status == "failed" and job.attempts == 2


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE app.forbidden (id integer)",
        "UPDATE app.domain_events SET actor = 'forged'",
        "DELETE FROM app.domain_events",
        "TRUNCATE app.domain_events",
        "UPDATE app.systems SET version = 'forged'",
        "UPDATE app.alembic_version SET version_num = 'forged'",
    ],
)
def test_runtime_cannot_migrate_or_rewrite_events(engine: Engine, statement: str) -> None:
    with pytest.raises(DBAPIError) as error, engine.begin() as connection:
        connection.execute(text(statement))
    assert error.value.orig.sqlstate == "42501"
