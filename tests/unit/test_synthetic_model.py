import math
from collections import defaultdict
from dataclasses import replace

import pytest

from ai_act.assessment import AssessmentRequest, assess, frozen_input, replay_assessment
from ai_act.classifier import load_model, predict
from ai_act.dataset import cases, feature_vector, get_case, manifest
from ai_act.extraction import ExtractionError
from ai_act.live_evaluation import select_cases
from ai_act.settings import Settings


def test_no_base_identity_leaks_between_partitions() -> None:
    identities: dict[str, set[str]] = defaultdict(set)
    for case in cases():
        identities[case.base_id].add(case.split)
    assert all(len(partitions) == 1 for partitions in identities.values())
    assert len(identities) == 2000
    assert len(cases()) == 6000
    assert set(manifest()["split_counts"]) == {"train", "validation", "test"}


def test_protected_fields_not_rendered_or_used() -> None:
    case = get_case("cv-00000.es")
    other = replace(case, gender="different", age_band="different")
    assert other.public_view() == case.public_view()
    assert feature_vector(other.skills, other.relevant_years, other.profile) == feature_vector(
        case.skills, case.relevant_years, case.profile
    )
    assert (
        not {"gender", "age_band", "label", "skills", "relevant_years"} & case.public_view().keys()
    )


@pytest.mark.parametrize("limit", [6, 24, 60])
def test_pilot_selection_is_balanced_and_uses_distinct_base_identities(limit: int) -> None:
    selected = select_cases("validation", limit)
    assert len(selected) == len({case.base_id for case in selected}) == limit
    assert sum(case.label for case in selected) == limit // 2
    assert all(case.split == "validation" for case in selected)


def test_explanation_reconstructs_numeric_score() -> None:
    result = predict(("java", "sql", "git"), 4, "backend")
    explanation = result["explanation"]
    logit = explanation["intercept"] + sum(explanation["contributions"].values())
    assert math.isclose(logit, explanation["logit"])
    assert math.isclose(1 / (1 + math.exp(-logit)), result["probability"])
    assert result["review_required"] is True


def test_stale_model_or_dataset_is_not_silently_reprocessed() -> None:
    request = AssessmentRequest(case_id="cv-00000.es")
    frozen = frozen_input(request, Settings()).model_dump(mode="json")
    with pytest.raises(ExtractionError, match="version_mismatch"):
        assess(frozen | {"model_digest": "sha256:" + "0" * 64}, Settings())
    _, digest = load_model()
    assert frozen["model_digest"] == digest


def test_reference_assessment_citations_and_replay() -> None:
    request = AssessmentRequest(case_id="cv-00000.ca")
    frozen = frozen_input(request, Settings()).model_dump(mode="json")
    first = assess(frozen, Settings())
    assert first == assess(frozen, Settings())
    assert first["provenance"] == {"source": "synthetic_reference", "llm_called": False}
    assert first["review_status"] == "pending"
    text = get_case(request.case_id).text
    assert all(text[c["start"] : c["end"]] == c["quote"] for c in first["citations"])


def test_replay_uses_retained_extraction_and_detects_changed_scores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frozen = frozen_input(AssessmentRequest(case_id="cv-00000.es"), Settings())
    result = assess(frozen.model_dump(mode="json"), Settings())
    result["provenance"] = {"source": "unit_test_fixture"}

    def forbidden(*_: object) -> None:
        raise AssertionError("Replay must not call an extractor")

    monkeypatch.setattr("ai_act.assessment.reference_extract", forbidden)
    monkeypatch.setattr("ai_act.assessment.live_extract", forbidden)
    replay = replay_assessment(result)
    assert replay["prediction_reproduced"] is True and replay["llm_called"] is False
    assert replay["history_authenticated"] is False
    changed = result | {"prediction": result["prediction"] | {"probability": 0}}
    with pytest.raises(ExtractionError, match="replay_prediction_mismatch"):
        replay_assessment(changed)
