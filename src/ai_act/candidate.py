"""Evaluate the packaged synthetic classifier inside a release candidate image."""

from typing import Any

from ai_act.classifier import load_model, predict
from ai_act.contracts import ReleaseManifest
from ai_act.dataset import cases, manifest
from ai_act.extraction import PROMPT_DIGEST
from ai_act.live_evaluation import macro_f1


def evaluate_candidate(subject: ReleaseManifest) -> dict[str, Any]:
    model, model_digest = load_model()
    if (
        subject.model_digest != model_digest
        or subject.dataset_digest != manifest()["dataset_digest"]
        or subject.prompt_digest != PROMPT_DIGEST
    ):
        raise ValueError("candidate_runtime_subject_mismatch")
    rows = [case for case in cases() if case.split == "test" and case.language == "en"]
    labels = [
        (
            case.label,
            int(
                predict(case.skills, case.relevant_years, case.profile)["probability"]
                >= model.threshold
            ),
        )
        for case in rows
    ]
    f1 = macro_f1(labels)
    return {
        "scope": "candidate_runtime_synthetic_reference",
        "subject": subject.model_dump(mode="json"),
        "cases": len(rows),
        "macro_f1": f1,
        "passed": len(rows) >= 100 and f1 >= 0.85,
    }
