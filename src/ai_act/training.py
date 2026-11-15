"""Explicit training/holdout evaluation. sklearn is confined to the ml tool image."""

import importlib.metadata
from collections import defaultdict
from typing import Any

from ai_act.classifier import ModelArtifact, load_model, predict
from ai_act.dataset import FEATURE_NAMES, SEED, cases, digest, feature_vector, manifest


def train() -> dict[str, Any]:
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score

    training = [case for case in cases() if case.split == "train" and case.language == "en"]
    validation = [case for case in cases() if case.split == "validation" and case.language == "en"]
    learner = LogisticRegression(C=10, max_iter=1000, random_state=SEED, tol=1e-8)
    learner.fit(
        [feature_vector(c.skills, c.relevant_years, c.profile) for c in training],
        [c.label for c in training],
    )
    probabilities = learner.predict_proba(
        [feature_vector(c.skills, c.relevant_years, c.profile) for c in validation]
    )[:, 1]
    # Select only on validation. Holdout is not touched by train().
    threshold = max(
        (0.4, 0.45, 0.5, 0.55, 0.6),
        key=lambda t: float(
            f1_score([c.label for c in validation], probabilities >= t, average="macro")
        ),
    )
    return ModelArtifact(
        algorithm="logistic_regression",
        dataset_digest=manifest()["dataset_digest"],
        training_base_ids_digest=digest(sorted(c.base_id for c in training)),
        feature_names=FEATURE_NAMES,
        coefficients=tuple(float(x) for x in learner.coef_[0]),
        intercept=float(learner.intercept_[0]),
        threshold=threshold,
        sklearn_version=importlib.metadata.version("scikit-learn"),
        training_seed=SEED,
    ).model_dump(mode="json")


def evaluate() -> dict[str, Any]:
    from sklearn.metrics import accuracy_score, f1_score

    model, model_digest = load_model()
    selected = [case for case in cases() if case.split == "test"]
    true, predicted = [], []
    by_language: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for case in selected:
        result = predict(case.skills, case.relevant_years, case.profile)
        label = int(result["probability"] >= model.threshold)
        true.append(case.label)
        predicted.append(label)
        by_language[case.language].append((case.label, label))
    macro_f1 = float(f1_score(true, predicted, average="macro"))
    return {
        "schema_version": 1,
        "scope": "classifier_on_synthetic_reference_features",
        "llm_evaluated": False,
        "fairness_evaluated": False,
        "dataset_digest": model.dataset_digest,
        "model_digest": model_digest,
        "holdout_records": len(selected),
        "holdout_base_cases": len({c.base_id for c in selected}),
        "macro_f1": macro_f1,
        "accuracy": float(accuracy_score(true, predicted)),
        "by_language": {
            language: {
                "records": len(rows),
                "macro_f1": float(
                    f1_score([row[0] for row in rows], [row[1] for row in rows], average="macro")
                ),
            }
            for language, rows in by_language.items()
        },
        "target_macro_f1": 0.85,
        "passed": macro_f1 >= 0.85,
        "limitations": [
            "Synthetic rubric, not real-world hiring validity",
            "Language variants share base identities; not independent samples",
            "Oracle professional inputs; extraction accuracy measured separately",
        ],
    }
