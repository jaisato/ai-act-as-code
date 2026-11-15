"""Logistic regression inference from a bounded numeric JSON artifact (no pickle)."""

import hashlib
import math
from functools import lru_cache
from importlib.resources import files
from typing import Any, Literal

from pydantic import Field, FiniteFloat, model_validator

from ai_act.contracts import Contract, Digest
from ai_act.dataset import FEATURE_NAMES, feature_vector, manifest


class ModelArtifact(Contract):
    algorithm: Literal["logistic_regression"]
    dataset_digest: Digest
    training_base_ids_digest: Digest
    feature_names: tuple[str, ...]
    coefficients: tuple[FiniteFloat, ...]
    intercept: FiniteFloat
    threshold: float = Field(gt=0, lt=1)
    sklearn_version: str
    training_seed: int

    @model_validator(mode="after")
    def supported_features(self) -> "ModelArtifact":
        if self.feature_names != FEATURE_NAMES or len(self.coefficients) != len(FEATURE_NAMES):
            raise ValueError("unsupported feature schema")
        return self


@lru_cache(maxsize=1)
def load_model() -> tuple[ModelArtifact, str]:
    content = (files("ai_act") / "assets/model.json").read_bytes()
    model = ModelArtifact.model_validate_json(content)
    if model.dataset_digest != manifest()["dataset_digest"]:
        raise ValueError("model_dataset_mismatch")
    return model, "sha256:" + hashlib.sha256(content).hexdigest()


def predict(skills: tuple[str, ...], years: int, profile: str) -> dict[str, Any]:
    model, model_digest = load_model()
    vector = feature_vector(skills, years, profile)
    contributions = [
        weight * value for weight, value in zip(model.coefficients, vector, strict=True)
    ]
    logit = model.intercept + sum(contributions)
    probability = 1 / (1 + math.exp(-max(-40, min(40, logit))))
    return {
        "model_digest": model_digest,
        "probability": probability,
        "threshold": model.threshold,
        "recommendation": "prioritize_review"
        if probability >= model.threshold
        else "standard_review",
        "features": dict(zip(FEATURE_NAMES, vector, strict=True)),
        "explanation": {
            "space": "log_odds",
            "intercept": model.intercept,
            "contributions": dict(zip(FEATURE_NAMES, contributions, strict=True)),
            "logit": logit,
        },
        "review_required": True,
    }
