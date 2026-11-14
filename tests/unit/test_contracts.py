from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ai_act.contracts import ControlResult, EvidenceEnvelope, ReleaseManifest, SystemDescriptor

DIGEST = "sha256:" + "a" * 64


def test_no_pass_without_evidence() -> None:
    with pytest.raises(ValidationError, match="requires evidence"):
        ControlResult(control_id="LOG-12", status="pass", reason="missing report")


def test_unknown_contract_version_and_fields_rejected() -> None:
    descriptor = {
        "name": "Synthetic CV",
        "intended_purpose": "Synthetic professional skill assessment",
        "owner": "portfolio",
        "version": "1",
        "components": ["extractor", "classifier"],
        "control_ids": ["LOG-12"],
    }
    with pytest.raises(ValidationError):
        SystemDescriptor(**(descriptor | {"schema_version": 2}))
    with pytest.raises(ValidationError):
        SystemDescriptor(**(descriptor | {"certified": True}))
    with pytest.raises(ValidationError):
        SystemDescriptor(**(descriptor | {"synthetic_only": False}))


def test_evidence_times_and_release_hashes() -> None:
    release = ReleaseManifest(
        system_id=uuid4(),
        git_commit="b" * 40,
        source_digest=DIGEST,
        image_digest=DIGEST,
        model_digest=DIGEST,
        dataset_digest=DIGEST,
        prompt_digest=DIGEST,
        policy_digest=DIGEST,
    )
    data = dict(
        evidence_id=uuid4(),
        producer="ci",
        kind="test_report",
        subject=release,
        artifact_digest=DIGEST,
        artifact_locator="reports/eval.json",
        generated_at=datetime(2026, 11, 14, tzinfo=UTC),
        expires_at=datetime(2026, 11, 15, tzinfo=UTC),
    )
    envelope = EvidenceEnvelope(**data)
    assert EvidenceEnvelope.model_validate_json(envelope.model_dump_json()) == envelope
    with pytest.raises(ValidationError, match="timezone"):
        EvidenceEnvelope(**(data | {"generated_at": datetime(2026, 11, 14)}))
    with pytest.raises(ValidationError, match="expiry"):
        EvidenceEnvelope(**(data | {"expires_at": data["generated_at"] - timedelta(seconds=1)}))
    with pytest.raises(ValidationError):
        ReleaseManifest.model_validate(release.model_dump() | {"image_digest": "latest"})
