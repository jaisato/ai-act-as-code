import json
from pathlib import Path

from ai_act.contracts import ControlDefinition


def test_catalogue_has_unique_ids_and_explicit_responsibilities() -> None:
    raw = json.loads((Path(__file__).parents[2] / "docs/controls.json").read_text())
    controls = [ControlDefinition.model_validate(item) for item in raw]
    ids = [control.control_id for control in controls]
    assert len(ids) == len(set(ids))
    assert {control.actor for control in controls} == {"provider", "deployer", "both"}
    assert all(control.phase > 0 for control in controls)
    assert all(control.expected_evidence for control in controls)
