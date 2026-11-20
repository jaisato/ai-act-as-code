from copy import deepcopy

import pytest

from ai_act.robustness import compare_layout


def pilot(layout: str) -> dict:
    return {
        "dataset_digest": "dataset",
        "model_digest": "model",
        "prompt_digest": "prompt",
        "inference_identity": {"backend": "local"},
        "split": "test",
        "selection": "fresh",
        "scope": "real_inferagate_synthetic_pilot",
        "cases": 1,
        "rows": [{"case_id": "cv-00400.es"}],
        "layout": layout,
        "end_to_end_macro_f1": 1.0,
        "scoring_coverage": 1.0,
        "field_metrics": {"f1": 1.0},
        "passed": True,
    }


def test_layout_acceptance_needs_pair_and_coverage() -> None:
    first = pilot("original")
    second = pilot("reordered_fields_and_blank_lines")
    assert compare_layout(first, second)["passed"]
    second["end_to_end_macro_f1"] = 0.93
    assert not compare_layout(first, second)["passed"]
    incomplete = deepcopy(second) | {"passed": False, "end_to_end_macro_f1": 1.0}
    assert not compare_layout(first, incomplete)["passed"]
    with pytest.raises(ValueError, match="pair_mismatch"):
        compare_layout(first, second | {"rows": [{"case_id": "cv-00401.es"}]})
