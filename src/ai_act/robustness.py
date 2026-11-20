"""Compare paired real-model evaluations with the same sample and recipe."""

from typing import Any

MAX_LAYOUT_LOSS = 0.05


def compare_layout(original: dict[str, Any], perturbed: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "dataset_digest",
        "model_digest",
        "prompt_digest",
        "inference_identity",
        "split",
        "selection",
        "cases",
    )
    first = [row["case_id"] for row in original["rows"]]
    second = [row["case_id"] for row in perturbed["rows"]]
    if (
        any(original.get(key) != perturbed.get(key) for key in fields)
        or not first
        or first != second
        or len(first) != original["cases"]
        or len({case.split(".")[0] for case in first}) != len(first)
        or any(r["scope"] != "real_inferagate_synthetic_pilot" for r in (original, perturbed))
        or original["layout"] != "original"
        or perturbed["layout"] != "reordered_fields_and_blank_lines"
    ):
        raise ValueError("layout_report_pair_mismatch")
    loss = original["end_to_end_macro_f1"] - perturbed["end_to_end_macro_f1"]
    gates = {
        "original_meets_acceptance": original["passed"] is True,
        "perturbation_meets_acceptance": perturbed["passed"] is True,
        "layout_loss_within_limit": loss <= MAX_LAYOUT_LOSS,
    }
    return {
        "schema_version": 1,
        "scope": "paired_real_inferagate_layout_perturbation",
        **{key: original[key] for key in fields},
        "original_macro_f1_scored": original["end_to_end_macro_f1"],
        "perturbed_macro_f1_scored": perturbed["end_to_end_macro_f1"],
        "original_coverage": original["scoring_coverage"],
        "perturbed_coverage": perturbed["scoring_coverage"],
        "original_field_f1": original["field_metrics"]["f1"],
        "perturbed_field_f1": perturbed["field_metrics"]["f1"],
        "macro_f1_loss": loss,
        "maximum_loss": MAX_LAYOUT_LOSS,
        "gates": gates,
        "passed": all(gates.values()),
    }
