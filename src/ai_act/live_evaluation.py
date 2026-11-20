"""Explicit bounded real-LLM pilot. Never run by the default test workflow."""

import hashlib
import time
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from ai_act.classifier import load_model, predict
from ai_act.dataset import CVCase, cases, manifest
from ai_act.extraction import PROMPT_DIGEST, ExtractionError, identity, live_extract
from ai_act.settings import Settings


def select_cases(split: str, limit: int, *, fresh: bool = False) -> list[CVCase]:
    if limit < 6 or limit > 60 or limit % 6:
        raise ValueError("pilot limit must be a multiple of six between 6 and 60")
    selected: list[CVCase] = []
    used: set[str] = set()
    for profile in ("backend", "data"):
        for language in ("es", "ca", "en"):
            candidates = [
                c
                for c in cases()
                if c.split == split
                and c.profile == profile
                and c.language == language
                and c.base_id not in used
                and (not fresh or c.base_id >= "cv-00300")
            ]
            if fresh:
                candidates.sort(key=lambda c: hashlib.sha256(c.case_id.encode()).digest())
            # Alternate labels without looking at the LLM's response or model predictions.
            for index in range(limit // 6):
                stratum = len(selected) // (limit // 6)
                case = next(
                    c
                    for c in candidates
                    if c.label == (index + stratum) % 2 and c.base_id not in used
                )
                selected.append(case)
                used.add(case.base_id)
    return selected


def field_metrics(tp: int, fp: int, fn: int) -> dict[str, float]:
    return {
        "precision": tp / (tp + fp) if tp + fp else 0,
        "recall": tp / (tp + fn) if tp + fn else 0,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0,
    }


def macro_f1(labels: list[tuple[int, int]]) -> float:
    values = []
    for category in (0, 1):
        tp = sum(a == b == category for a, b in labels)
        fp = sum(a != category and b == category for a, b in labels)
        fn = sum(a == category and b != category for a, b in labels)
        values.append(field_metrics(tp, fp, fn)["f1"])
    return sum(values) / 2


def evaluate_live(
    settings: Settings, split: str, limit: int, *, fresh: bool = False, layout: bool = False
) -> dict[str, Any]:
    selected = select_cases(split, limit, fresh=fresh)
    return measure_live(settings, selected, split, fresh=fresh, layout=layout)


def measure_live(
    settings: Settings, selected: list[CVCase], split: str, *, fresh: bool, layout: bool
) -> dict[str, Any]:
    limit = len(selected)
    _, model_digest = load_model()
    rows: list[dict[str, Any]] = []
    labels: list[tuple[int, int]] = []
    counts = [0, 0, 0]
    language_counts: dict[str, list[int]] = {language: [0, 0, 0] for language in ("es", "ca", "en")}
    for case in selected:
        if layout:
            original = case.text.splitlines()
            # Keep professional fields and labels identical, changing only layout.
            case = replace(case, text="\n\n".join(original[:2] + original[:1:-1]) + "\n")
        start = time.monotonic()
        gold = {("skill", skill) for skill in case.skills} | {("years", str(case.relevant_years))}
        try:
            extracted, receipt = live_extract(case, settings)
            actual: set[tuple[str, str]] = {("skill", item.skill) for item in extracted.skills}
            if extracted.years is not None:
                actual.add(("years", str(extracted.years.value)))
            if extracted.years is not None and extracted.skills:
                score = predict(
                    tuple(item.skill for item in extracted.skills),
                    extracted.years.value,
                    case.profile,
                )
                labels.append((case.label, int(score["probability"] >= score["threshold"])))
            measures = [len(gold & actual), len(actual - gold), len(gold - actual)]
            counts = [a + b for a, b in zip(counts, measures, strict=True)]
            language_counts[case.language] = [
                a + b for a, b in zip(language_counts[case.language], measures, strict=True)
            ]
            rows.append(
                {
                    "case_id": case.case_id,
                    "language": case.language,
                    "profile": case.profile,
                    "status": "extracted",
                    "grounded": True,
                    "field_counts": measures,
                    "receipt": receipt,
                    "latency_seconds": time.monotonic() - start,
                }
            )
        except ExtractionError as error:
            counts[2] += len(gold)
            language_counts[case.language][2] += len(gold)
            rows.append(
                {
                    "case_id": case.case_id,
                    "language": case.language,
                    "profile": case.profile,
                    "status": "failed",
                    "error_code": error.code,
                    "latency_seconds": time.monotonic() - start,
                }
            )
    metrics = field_metrics(*counts)
    completed = sum(row["status"] == "extracted" for row in rows)
    overall_score = macro_f1(labels)
    return {
        "schema_version": 1,
        "scope": "real_inferagate_synthetic_pilot",
        "split": split,
        "selection": "phase4_disjoint_ids_ge_300" if fresh else "phase2_selection",
        "layout": "reordered_fields_and_blank_lines" if layout else "original",
        "generated_at": datetime.now(UTC).isoformat(),
        "cases": len(selected),
        "independent_base_cases": len({case.base_id for case in selected}),
        "expected_label_counts": dict(Counter(str(case.label) for case in selected)),
        "completed": completed,
        "scored": len(labels),
        "scoring_coverage": len(labels) / len(selected),
        "classification_scope": "scored_cases_only",
        "scored_label_counts": dict(Counter(str(label) for label, _ in labels)),
        "field_metrics": metrics,
        "by_language": {
            language: field_metrics(*values) for language, values in language_counts.items()
        },
        "end_to_end_macro_f1": overall_score,
        "model_digest": model_digest,
        "dataset_digest": manifest()["dataset_digest"],
        "prompt_digest": PROMPT_DIGEST,
        "inference_identity": identity(settings),
        "fairness_evaluated": False,
        "passed": completed == limit
        and len(labels) == limit
        and metrics["f1"] >= 0.95
        and overall_score >= 0.85,
        "limitations": [
            "Small synthetic pilot; no claim of enterprise acceptance or real CV validity",
            "Fairness, uncertainty and adversarial robustness are phase 4",
        ],
        "rows": rows,
    }
