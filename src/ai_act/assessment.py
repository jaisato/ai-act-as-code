from typing import Any, Literal

from pydantic import Field

from ai_act.classifier import load_model, predict
from ai_act.contracts import Contract, Digest
from ai_act.dataset import get_case, manifest
from ai_act.extraction import (
    PROMPT_DIGEST,
    CVExtraction,
    ExtractionError,
    cited_features,
    grounded,
    identity,
    live_extract,
    reference_extract,
)
from ai_act.settings import Settings


class AssessmentRequest(Contract):
    case_id: str = Field(pattern=r"^cv-[0-9]{5}\.(es|ca|en)$")
    source: Literal["synthetic_reference", "inferagate_live"] = "synthetic_reference"


class AssessmentInput(AssessmentRequest):
    dataset_digest: Digest
    model_digest: Digest
    prompt_digest: Digest
    inference_identity: dict[str, Any]


def frozen_input(request: AssessmentRequest, settings: Settings) -> AssessmentInput:
    get_case(request.case_id)  # Reject arbitrary uploads and unknown generated identities.
    _, model_digest = load_model()
    return AssessmentInput(
        **request.model_dump(),
        dataset_digest=manifest()["dataset_digest"],
        model_digest=model_digest,
        prompt_digest=PROMPT_DIGEST,
        inference_identity=identity(settings) if request.source == "inferagate_live" else {},
    )


def assess(raw: dict[str, Any], settings: Settings) -> dict[str, Any]:
    frozen = AssessmentInput.model_validate(raw)
    expected = frozen_input(
        AssessmentRequest(case_id=frozen.case_id, source=frozen.source), settings
    )
    if frozen != expected:
        raise ExtractionError("assessment_version_mismatch")
    case = get_case(frozen.case_id)
    if frozen.source == "inferagate_live":
        extraction, receipt = live_extract(case, settings)
    else:
        extraction = reference_extract(case)
        receipt = {"source": "synthetic_reference", "llm_called": False}
    prediction = (
        None
        if extraction.years is None or not extraction.skills
        else predict(
            tuple(item.skill for item in extraction.skills), extraction.years.value, case.profile
        )
    )
    return {
        "case_id": case.case_id,
        "profile": case.profile,
        "language": case.language,
        "dataset_digest": frozen.dataset_digest,
        "model_digest": frozen.model_digest,
        "prompt_digest": frozen.prompt_digest,
        "provenance": receipt,
        **cited_features(extraction, case.text),
        "prediction": prediction,
        "review_status": "pending",
        "review_required": True,
        "compliance_evaluated": False,
        "unknown_experience": extraction.years is None,
        "unknown_skills": not extraction.skills,
    }


def replay_assessment(result: dict[str, Any]) -> dict[str, Any]:
    """Recompute from retained facts, without calling an LLM or authenticating history."""
    case = get_case(result["case_id"])
    _, model_digest = load_model()
    if (
        result["dataset_digest"] != manifest()["dataset_digest"]
        or result["model_digest"] != model_digest
        or result["profile"] != case.profile
        or result["language"] != case.language
    ):
        raise ExtractionError("replay_version_mismatch")
    extraction = grounded(CVExtraction.model_validate(result["extraction"]), case.text)
    cited = cited_features(extraction, case.text)
    if any(result[key] != value for key, value in cited.items()):
        raise ExtractionError("replay_citation_mismatch")
    prediction = (
        None
        if extraction.years is None or not extraction.skills
        else predict(
            tuple(item.skill for item in extraction.skills), extraction.years.value, case.profile
        )
    )
    if result["prediction"] != prediction:
        raise ExtractionError("replay_prediction_mismatch")
    return {
        "case_id": case.case_id,
        "model_digest": model_digest,
        "prediction_reproduced": True,
        "llm_called": False,
        "history_authenticated": False,
    }
