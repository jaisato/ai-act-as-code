from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from ai_act.settings import Settings
from ai_act.worker import process_once

from .test_foundation import descriptor, headers

pytestmark = pytest.mark.integration


def assessment(client: TestClient, tokens: dict, engine: Engine, settings: Settings) -> tuple:
    created = client.post(
        "/v1/systems",
        json=descriptor().model_dump(mode="json"),
        headers=headers(tokens, key=uuid4().hex),
    )
    sid = created.json()["system_id"]
    job = client.post(
        f"/v1/systems/{sid}/assessments",
        json={"case_id": "cv-00000.es"},
        headers=headers(tokens, key=uuid4().hex),
    ).json()["job_id"]
    path = f"/v1/assessments/{job}/review"
    assert client.get(path, headers=headers(tokens)).status_code == 409
    assert process_once(engine, settings)
    return sid, job, path


def test_review_preserves_original_and_resolves_once_across_retries(
    client: TestClient,
    tokens: dict,
    engine: Engine,
    settings: Settings,
) -> None:
    sid, job, path = assessment(client, tokens, engine, settings)
    assert client.get("/review").status_code == 200
    assert client.get("/review.js").headers["content-type"].startswith("text/javascript")
    assert client.get("/v1/reviews/queue").status_code == 401
    assert client.get("/v1/reviews/queue", headers=headers(tokens, "auditor")).status_code == 403
    assert (
        client.get("/v1/reviews/queue", headers=headers(tokens, "reviewer")).json()[0]["job_id"]
        == job
    )
    before = client.get(path, headers=headers(tokens)).json()
    assert before["status"] == "pending"
    body = {
        "proposal_digest": before["proposal_digest"],
        "decision": "insufficient_evidence",
        "reason": "Synthetic evaluation intentionally uses a conservative disposition.",
    }
    assert client.post(path, json=body, headers=headers(tokens)).status_code == 403
    invalid = body | {"proposal_digest": "sha256:" + "0" * 64}
    auth = headers(tokens, "reviewer", uuid4().hex)
    assert client.post(path, json=invalid, headers=auth).status_code == 409
    first = client.post(path, json=body, headers=auth)
    assert first.status_code == 201 and first.json()["overridden"]
    retry = client.post(path, json=body, headers=auth)
    assert retry.status_code == 200 and retry.json() == first.json()
    assert (
        client.post(path, json=body | {"decision": "standard_review"}, headers=auth).status_code
        == 409
    )
    after = client.get(path, headers=headers(tokens)).json()
    assert after["status"] == "resolved" and after["proposal"] == before["proposal"]
    assert after["resolution"]["reviewer"] == "test-reviewer"
    assert client.get("/v1/reviews/queue", headers=headers(tokens, "reviewer")).json() == []
    audit = client.get(f"/v1/systems/{sid}/audit", headers=headers(tokens)).json()
    assert [item["body"]["kind"] for item in audit["events"]][-2:] == [
        "assessment_reviewed",
        "assessment_overridden",
    ]
    with pytest.raises(DBAPIError) as error, engine.begin() as connection:
        connection.execute(text("UPDATE app.assessment_reviews SET reason = 'unexpected edit'"))
    assert error.value.orig.sqlstate == "42501"


def test_review_concurrent_different_attempts_have_one_winner(
    client: TestClient,
    tokens: dict,
    engine: Engine,
    settings: Settings,
) -> None:
    _, _, path = assessment(client, tokens, engine, settings)
    state = client.get(path, headers=headers(tokens)).json()
    body = {
        "proposal_digest": state["proposal_digest"],
        "decision": "standard_review",
        "reason": "The cited synthetic evidence supports this priority.",
    }

    def write(_: int) -> int:
        return client.post(
            path, json=body, headers=headers(tokens, "reviewer", uuid4().hex)
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, range(2))) == [201, 409]


def test_reviewer_queue_can_filter_a_campaign_with_pagination(
    client: TestClient, tokens: dict, engine: Engine, settings: Settings
) -> None:
    first, job, _ = assessment(client, tokens, engine, settings)
    second, other_job, _ = assessment(client, tokens, engine, settings)
    reviewer = headers(tokens, "reviewer")
    assert {
        item["job_id"] for item in client.get("/v1/reviews/queue", headers=reviewer).json()
    } == {
        job,
        other_job,
    }
    route = f"/v1/reviews/queue?system_id={first}&limit=1"
    assert client.get(route, headers=reviewer).json() == [
        {"job_id": job, "system_id": first, "case_id": "cv-00000.es"}
    ]
    assert client.get(route + f"&after={job}", headers=reviewer).json() == []
    assert (
        client.get(f"/v1/reviews/queue?system_id={second}", headers=headers(tokens)).status_code
        == 403
    )
