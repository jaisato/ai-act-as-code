"""Paired pre/post-review metrics from a verified audit recovery."""

from collections import Counter
from typing import Any
from uuid import UUID

from ai_act.classifier import load_model
from ai_act.dataset import LANGUAGES, digest, get_case, manifest
from ai_act.extraction import PROMPT_DIGEST
from ai_act.projection import verify_recovery
from ai_act.projection_contracts import RecoveredAudit
from ai_act.quality import GROUPS, MAX_ODDS_DIFFERENCE, MIN_F1, Scored, cohort, group_report
from ai_act.review import ReviewView
from ai_act.signatures import SignedCheckpoint, TrustStore


def summary(rows: list[Scored]) -> dict[str, Any]:
    return {
        "overall": cohort(rows),
        "groups": {dimension: group_report(rows, dimension) for dimension in GROUPS},
        "by_language": {
            lang: cohort([row for row in rows if row.case.language == lang]) for lang in LANGUAGES
        },
    }


def review_failures(post: dict[str, Any], sufficient: bool) -> list[str]:
    if not sufficient:
        return ["insufficient_paired_cohorts"]
    failures = []
    if post["overall"]["metrics"]["macro_f1"] < MIN_F1:
        failures.append("post_review_macro_f1")
    for language, metrics in post["by_language"].items():
        if metrics["metrics"]["macro_f1"] < MIN_F1:
            failures.append("post_review_macro_f1_" + language)
    for dimension, metrics in post["groups"].items():
        if metrics["equalized_odds_difference"] > MAX_ODDS_DIFFERENCE:
            failures.append("post_review_equalized_odds_" + dimension)
    return failures


def evaluate_reviews(
    recovery: RecoveredAudit,
    trust: TrustStore,
    anchor: SignedCheckpoint,
    system_id: UUID,
    source: str,
) -> dict[str, Any]:
    events = verify_recovery(recovery, trust, anchor, system_id)
    dataset_digest = manifest()["dataset_digest"]
    model_digest = load_model()[1]
    proposals: dict[UUID, dict[str, Any]] = {}
    seen: set[str] = set()
    counts: Counter[str] = Counter()
    before: list[Scored] = []
    after: list[Scored] = []

    for record in events:
        event = record.body
        if event.kind == "assessment_completed" and "result" in event.payload:
            proposals[UUID(event.payload["job_id"])] = event.payload["result"]
        elif event.kind == "assessment_reviewed":
            review = ReviewView.model_validate(event.payload)
            original = proposals.get(review.job_id)
            if (
                original is None
                or digest(original) != review.proposal_digest
                or review.reviewer != event.actor
            ):
                raise ValueError("review_without_matching_retained_proposal")
            if original["provenance"]["source"] != source:
                counts["other_inference_source"] += 1
                continue
            if (
                original["model_digest"] != model_digest
                or original["dataset_digest"] != dataset_digest
                or original["prompt_digest"] != PROMPT_DIGEST
            ):
                raise ValueError("review_evaluation_subject_mismatch")
            case = get_case(original["case_id"])
            if case.split != "test":
                counts["outside_holdout"] += 1
                continue
            if case.base_id in seen:
                counts["repeated_identity"] += 1
                continue
            seen.add(case.base_id)
            if original["prediction"] is None or review.decision == "insufficient_evidence":
                counts["abstention"] += 1
                continue
            predicted = original["prediction"]["recommendation"]
            if predicted != review.proposal_recommendation:
                raise ValueError("review_recommendation_mismatch")
            probability = float(original["prediction"]["probability"])
            before.append(Scored(case, probability, int(predicted == "prioritize_review")))
            after.append(Scored(case, probability, int(review.decision == "prioritize_review")))
            counts["overrides"] += int(review.overridden)

    pre, post = summary(before), summary(after)
    sufficient = all(
        result["sufficient"]
        for measure in (pre, post)
        for result in (
            measure["overall"],
            *measure["groups"].values(),
            *measure["by_language"].values(),
        )
    )
    failures = review_failures(post, sufficient)
    return {
        "schema_version": 1,
        "scope": "anchored_synthetic_holdout_human_reviews",
        "system_id": str(system_id),
        "source": source,
        "dataset_digest": dataset_digest,
        "model_digest": model_digest,
        "prompt_digest": PROMPT_DIGEST,
        "checkpoint_digest": digest(anchor.model_dump(mode="json")),
        "first_review_per_test_identity": len(seen),
        "paired_scored_identities": len(before),
        "counts": dict(counts),
        "pre_review": pre,
        "post_review": post,
        "sufficient": sufficient,
        "passed": not failures,
        "failures": failures,
    }
