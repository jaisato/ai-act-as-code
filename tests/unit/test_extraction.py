import json
from pathlib import Path
from typing import Any

import httpx2
import pytest

from ai_act import extraction
from ai_act.assessment import AssessmentRequest, assess, frozen_input
from ai_act.dataset import get_case
from ai_act.extraction import (
    CVExtraction,
    ExtractionError,
    grounded,
    live_extract,
    reference_extract,
)
from ai_act.live_evaluation import evaluate_live
from ai_act.settings import Settings


def configure(tmp_path: Path) -> Settings:
    token = tmp_path / "key"
    token.write_text("unit-fixture-token")
    return Settings(
        llm_base_url="http://gateway/v1",
        llm_api_key_file=token,
        llm_expected_backend="p5-ollama",
        llm_expected_model="qwen3:4b",
    )


def test_unsupported_quotes_and_invented_experience_are_rejected() -> None:
    case = get_case("cv-00000.en")
    reference = reference_extract(case).model_dump(mode="json")
    with pytest.raises(ExtractionError, match="ungrounded_skill"):
        grounded(
            CVExtraction.model_validate(
                reference | {"skills": [{"skill": "sql", "quote": "invented SQL qualification"}]}
            ),
            case.text,
        )
    with pytest.raises(ExtractionError, match="ungrounded_experience"):
        grounded(
            CVExtraction.model_validate(
                reference | {"years": {"value": 39, "quote": reference["years"]["quote"]}}
            ),
            case.text,
        )


@pytest.mark.parametrize(
    "failure", [None, "cache", "backend", "model", "truncated", "json", "usage"]
)
def test_inferagate_contract_validation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str | None
) -> None:
    case = get_case("cv-00000.en")
    content = reference_extract(case).model_dump_json()
    response: dict[str, Any] = {
        "model": "other" if failure == "model" else "qwen3:4b",
        "choices": [
            {
                "finish_reason": "length" if failure == "truncated" else "stop",
                "message": {"content": "not json" if failure == "json" else content},
            }
        ],
        "usage": {} if failure == "usage" else {"prompt_tokens": 100, "completion_tokens": 50},
    }
    client_type = httpx2.Client
    calls = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        payload = json.loads(request.content)
        assert isinstance(payload["messages"][1]["content"], list)
        assert payload["max_tokens"] == 768
        assert payload["response_format"]["type"] == "json_schema"
        calls.append(request.url.path)
        return httpx2.Response(
            200,
            json=response,
            headers={
                "X-InferaGate-Backend": "other" if failure == "backend" else "p5-ollama",
                "X-InferaGate-Cache": "hit-semantic" if failure == "cache" else "bypass",
            },
        )

    monkeypatch.setattr(
        extraction.httpx2,
        "Client",
        lambda **kw: client_type(transport=httpx2.MockTransport(handler), **kw),
    )
    if failure:
        with pytest.raises(ExtractionError):
            live_extract(case, configure(tmp_path))
    else:
        result, receipt = live_extract(case, configure(tmp_path))
        assert result == reference_extract(case)
        assert receipt["source"] == "inferagate_live"
        assert receipt["usage"]["completion_tokens"] == 50
    assert len(calls) == 1


def test_changed_weights_block_before_model_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client_type = httpx2.Client

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.method == "GET"
        return httpx2.Response(200, json={"models": [{"name": "qwen3:4b", "digest": "a" * 64}]})

    monkeypatch.setattr(
        extraction.httpx2,
        "Client",
        lambda **kw: client_type(transport=httpx2.MockTransport(handler), **kw),
    )
    settings = configure(tmp_path).model_copy(
        update={
            "llm_weights_digest": "sha256:" + "b" * 64,
            "llm_metadata_url": "http://ollama/api/tags",
        }
    )
    with pytest.raises(ExtractionError, match="weights_mismatch"):
        live_extract(get_case("cv-00000.en"), settings)


def test_unknown_experience_never_becomes_zero_years(monkeypatch: pytest.MonkeyPatch) -> None:
    case = get_case("cv-00000.es")
    partial = CVExtraction.model_validate(reference_extract(case).model_dump() | {"years": None})
    monkeypatch.setattr(
        "ai_act.assessment.live_extract", lambda *_: (partial, {"source": "unit_test_fixture"})
    )
    frozen = frozen_input(
        AssessmentRequest(case_id=case.case_id, source="inferagate_live"), Settings()
    )
    result = assess(frozen.model_dump(mode="json"), Settings())
    assert result["prediction"] is None
    assert result["unknown_experience"] is True
    assert result["review_required"] is True


def test_explicit_zero_experience_is_known() -> None:
    case = get_case("cv-00038.en")
    result = reference_extract(case)
    assert result.years is not None and result.years.value == 0


def test_missing_all_skills_does_not_become_zero_skills(monkeypatch: pytest.MonkeyPatch) -> None:
    case = get_case("cv-00000.es")
    partial = CVExtraction.model_validate(reference_extract(case).model_dump() | {"skills": []})
    monkeypatch.setattr(
        "ai_act.assessment.live_extract", lambda *_: (partial, {"source": "unit_test_fixture"})
    )
    frozen = frozen_input(
        AssessmentRequest(case_id=case.case_id, source="inferagate_live"), Settings()
    )
    result = assess(frozen.model_dump(mode="json"), Settings())
    assert result["prediction"] is None and result["unknown_skills"] is True


def test_evaluation_counts_known_years_without_scoring_missing_skills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def partial(case: Any, *_: Any) -> tuple[CVExtraction, dict[str, str]]:
        data = reference_extract(case).model_dump() | {"skills": []}
        return CVExtraction.model_validate(data), {"source": "unit_test_fixture"}

    monkeypatch.setattr("ai_act.live_evaluation.live_extract", partial)
    result = evaluate_live(Settings(), "validation", 6)
    assert result["completed"] == 6 and result["scored"] == 0
    assert result["scoring_coverage"] == 0 and result["passed"] is False
    assert result["field_metrics"]["precision"] == 1
    assert all(row["field_counts"][0] == 1 for row in result["rows"])
