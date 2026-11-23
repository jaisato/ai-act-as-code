"""Reproducible synthetic holdout checks for the frozen classifier."""

from collections.abc import Sequence
from dataclasses import dataclass
from random import Random
from typing import Any

from ai_act.classifier import load_model, predict
from ai_act.dataset import LANGUAGES, SEED, CVCase, cases, digest, get_case, manifest
from ai_act.extraction import reference_extract
from ai_act.live_evaluation import macro_f1

MIN_GROUP, MIN_PER_CLASS, BOOTSTRAPS = 100, 30, 500
GROUPS = {"gender": ("woman", "man", "unspecified"), "age_band": ("18-34", "35-49", "50+")}
MIN_F1, MAX_ODDS_DIFFERENCE = 0.85, 0.10


@dataclass(frozen=True)
class Scored:
    case: CVCase
    probability: float
    decision: int


def planned_review_cases() -> tuple[CVCase, ...]:
    """Assign one translation per held-out identity while balancing its class by language."""
    identities = sorted(
        (case for case in cases() if case.split == "test" and case.language == LANGUAGES[0]),
        key=lambda case: (case.label, digest(case.base_id)),
    )
    assigned = (
        get_case(f"{case.base_id}.{LANGUAGES[index % len(LANGUAGES)]}")
        for index, case in enumerate(identities)
    )
    return tuple(sorted(assigned, key=lambda case: digest(case.base_id)))


def rates(rows: Sequence[Scored]) -> dict[str, float | None]:
    positives = sum(row.case.label for row in rows)
    negatives = len(rows) - positives
    tp = sum(row.decision and row.case.label for row in rows)
    fp = sum(row.decision and not row.case.label for row in rows)
    return {
        "selection_rate": (tp + fp) / len(rows) if rows else None,
        "false_positive_rate": fp / negatives if negatives else None,
        "false_negative_rate": 1 - tp / positives if positives else None,
    }


def intervals(samples: list[dict[str, float | None]]) -> dict[str, list[float] | None]:
    result = {}
    for metric in samples[0]:
        values = sorted(value for sample in samples if (value := sample[metric]) is not None)
        result[metric] = (
            [values[int((len(values) - 1) * q)] for q in (0.025, 0.975)]
            if len(values) == len(samples)
            else None
        )
    return result


def score(rows: Sequence[Scored]) -> dict[str, float | None]:
    return rates(rows) | {
        "macro_f1": macro_f1([(row.case.label, row.decision) for row in rows]) if rows else None
    }


def cohort(rows: list[Scored]) -> dict[str, Any]:
    positive = sum(row.case.label for row in rows)
    eligible = len(rows) >= MIN_GROUP and min(positive, len(rows) - positive) >= MIN_PER_CLASS
    rng = Random(SEED)  # noqa: S311 - statistical resampling
    replicates = (
        [score(rng.choices(rows, k=len(rows))) for _ in range(BOOTSTRAPS)] if eligible else []
    )
    return {
        "identities": len(rows),
        "negatives": len(rows) - positive,
        "positives": positive,
        "sufficient": eligible,
        "metrics": score(rows),
        "ci95": intervals(replicates) if replicates else None,
    }


def group_report(rows: list[Scored], dimension: str) -> dict[str, Any]:
    from fairlearn.metrics import demographic_parity_difference, equalized_odds_difference

    groups = {
        group: [r for r in rows if getattr(r.case, dimension) == group]
        for group in GROUPS[dimension]
    }
    summaries = {group: cohort(members) for group, members in groups.items()}
    sufficient = all(r["sufficient"] for r in summaries.values())
    odds, parity, confidence = None, None, None
    if sufficient:
        truth = [row.case.label for row in rows]
        decisions = [row.decision for row in rows]
        membership = [getattr(row.case, dimension) for row in rows]
        odds = float(equalized_odds_difference(truth, decisions, sensitive_features=membership))
        parity = float(
            demographic_parity_difference(truth, decisions, sensitive_features=membership)
        )
        rng = Random(SEED + 1)  # noqa: S311 - statistical resampling
        replicates = []
        for _ in range(BOOTSTRAPS):
            samples = [rates(rng.choices(members, k=len(members))) for members in groups.values()]
            differences = {}
            for metric in samples[0]:
                values = [s[metric] for s in samples]
                present = [v for v in values if v is not None]
                differences[metric] = (
                    max(present) - min(present) if len(present) == len(values) else None
                )
            errors = [differences[k] for k in ("false_positive_rate", "false_negative_rate")]
            replicates.append(
                {
                    "demographic_parity_difference": differences["selection_rate"],
                    "equalized_odds_difference": max(v for v in errors if v is not None)
                    if all(v is not None for v in errors)
                    else None,
                }
            )
        confidence = intervals(replicates)
    return {
        "cohorts": summaries,
        "sufficient": sufficient,
        "equalized_odds_difference": odds,
        "demographic_parity_difference": parity,
        "ci95": confidence,
    }


def evaluate_quality(fixture: bool = False) -> dict[str, Any]:
    model, model_digest = load_model()
    by_language: dict[str, list[Scored]] = {language: [] for language in LANGUAGES}
    for case in cases():
        if case.split != "test":
            continue
        extraction = reference_extract(case)
        if extraction.years is None:
            raise ValueError("reference_experience_missing")
        result = predict(
            tuple(skill.skill for skill in extraction.skills), extraction.years.value, case.profile
        )
        probability = float(result["probability"])
        decision = int(probability >= model.threshold)
        if fixture and case.gender == "woman":
            # Deliberately discriminatory evaluation-only decisions. Never load as a model.
            decision = 1 - decision
        by_language[case.language].append(Scored(case, probability, decision))
    rows = by_language["en"]
    overall = cohort(rows)
    groups = {dimension: group_report(rows, dimension) for dimension in GROUPS}
    languages = {language: cohort(group) for language, group in by_language.items()}
    bands = (0.01, 0.05, 0.10, 0.20)
    calibration = []
    for index in range(10):
        selected = [row for row in rows if min(int(row.probability * 10), 9) == index]
        if selected:
            calibration.append(
                {
                    "lower": index / 10,
                    "count": len(selected),
                    "mean_score": sum(row.probability for row in selected) / len(selected),
                    "observed_rate": sum(row.case.label for row in selected) / len(selected),
                }
            )
    failures = []
    if overall["metrics"]["macro_f1"] < MIN_F1:
        failures.append("macro_f1_below_minimum")
    for dimension, metrics in groups.items():
        if not metrics["sufficient"]:
            failures.append("insufficient_" + dimension)
        elif metrics["equalized_odds_difference"] > MAX_ODDS_DIFFERENCE:
            failures.append("equalized_odds_" + dimension)
    for language, metrics in languages.items():
        if not metrics["sufficient"] or metrics["metrics"]["macro_f1"] < MIN_F1:
            failures.append("language_" + language)
    return {
        "schema_version": 1,
        "scope": "faulty_decisions_fixture"
        if fixture
        else "synthetic_reference_holdout_pre_review",
        "dataset_digest": manifest()["dataset_digest"],
        "model_digest": model_digest,
        "independent_base_cases": len(rows),
        "variants": sum(map(len, by_language.values())),
        "reviews_measured": False,
        "overall": overall,
        "groups": groups,
        "by_language": languages,
        "bootstrap": {
            "samples": BOOTSTRAPS,
            "seed": SEED,
            "unit": "base_identity",
            "method": "percentile_resampling_within_cohort",
        },
        "score_uncertainty": {
            "brier_score": sum((row.probability - row.case.label) ** 2 for row in rows) / len(rows),
            "calibration_bins": calibration,
            "threshold": model.threshold,
            "near_threshold_counts": {
                str(b): sum(abs(r.probability - model.threshold) <= b for r in rows) for b in bands
            },
        },
        "requirements": {
            "macro_f1": MIN_F1,
            "max_equalized_odds_difference": MAX_ODDS_DIFFERENCE,
            "min_group": MIN_GROUP,
            "min_per_class": MIN_PER_CLASS,
        },
        "failures": failures,
        "passed": not failures,
    }
