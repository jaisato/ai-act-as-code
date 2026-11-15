import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from ai_act.db import Job
from ai_act.settings import Settings
from ai_act.worker import claim_job, process_once

from .test_foundation import descriptor, headers

pytestmark = pytest.mark.integration


def register(client: TestClient, tokens: dict[str, str]) -> str:
    return client.post(
        "/v1/systems", json=descriptor().model_dump(mode="json"), headers=headers(tokens)
    ).json()["system_id"]


def test_assessment_api_persists_explanations(
    client: TestClient, tokens: dict[str, str], engine: Engine, settings: Settings
) -> None:
    system_id = register(client, tokens)
    path = f"/v1/systems/{system_id}/assessments"
    body = {"case_id": "cv-00000.es", "source": "synthetic_reference"}
    first = client.post(path, json=body, headers=headers(tokens, key="assessment-1"))
    assert first.status_code == 202
    replay = client.post(path, json=body, headers=headers(tokens, key="assessment-1"))
    assert replay.status_code == 200 and replay.json()["job_id"] == first.json()["job_id"]
    assert (
        client.post(
            path,
            json=body | {"case_id": "cv-00000.ca"},
            headers=headers(tokens, key="assessment-1"),
        ).status_code
        == 409
    )
    assert process_once(engine, settings)
    result = client.get("/v1/jobs/" + first.json()["job_id"], headers=headers(tokens)).json()
    assert result["status"] == "succeeded"
    assert result["result"]["provenance"]["source"] == "synthetic_reference"
    assert result["result"]["prediction"]["review_required"] is True
    assert result["result"]["citations"]
    assert "gender" not in str(result)


def test_uploads_and_unconfigured_inference_rejected(
    client: TestClient, tokens: dict[str, str]
) -> None:
    system_id = register(client, tokens)
    path = f"/v1/systems/{system_id}/assessments"
    body = {"case_id": "cv-00000.es"}
    assert (
        client.post(
            path, json=body | {"text": "real candidate"}, headers=headers(tokens)
        ).status_code
        == 422
    )
    assert (
        client.post(
            path, json=body | {"source": "inferagate_live"}, headers=headers(tokens)
        ).status_code
        == 503
    )
    assert client.post(path, json=body, headers=headers(tokens, "auditor")).status_code == 403
    assert (
        client.post(path, json={"case_id": "cv-99999.es"}, headers=headers(tokens)).status_code
        == 404
    )
    case = client.get("/v1/cases/cv-00000.es", headers=headers(tokens)).json()
    assert not {"gender", "age_band", "label"} & case.keys()


def test_stale_assessment_is_terminal_failure(
    client: TestClient, tokens: dict[str, str], engine: Engine, settings: Settings
) -> None:
    system_id = register(client, tokens)
    response = client.post(
        f"/v1/systems/{system_id}/assessments",
        json={"case_id": "cv-00000.en"},
        headers=headers(tokens),
    ).json()
    with Session(engine) as session, session.begin():
        job = session.get(Job, UUID(response["job_id"]))
        assert job is not None
        job.input_payload = job.input_payload | {"model_digest": "sha256:" + "0" * 64}
    process_once(engine, settings)
    with Session(engine) as session:
        job = session.get(Job, UUID(response["job_id"]))
        assert job is not None and job.status == "failed" and job.result is None
        assert job.error_code == "assessment_version_mismatch" and job.attempts == 1


def test_long_job_renews_lease(
    client: TestClient,
    tokens: dict[str, str],
    engine: Engine,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    system_id = register(client, tokens)
    response = client.post(
        f"/v1/systems/{system_id}/assessments",
        json={"case_id": "cv-00000.en"},
        headers=headers(tokens),
    ).json()

    def long_task(*args: object) -> dict[str, bool]:
        time.sleep(2)
        return {"unit_test_fixture": True}

    monkeypatch.setattr("ai_act.worker.assess", long_task)
    short = settings.model_copy(update={"job_lease_seconds": 1})
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(process_once, engine, short, uuid4())
        time.sleep(1.4)
        assert claim_job(engine, short) is None
        assert future.result(timeout=4)
    with Session(engine) as session:
        job = session.get(Job, UUID(response["job_id"]))
        assert job is not None and job.status == "succeeded" and job.attempts == 1
