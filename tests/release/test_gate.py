from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import TypeAdapter

from ai_act.candidate import evaluate_candidate
from ai_act.classifier import load_model
from ai_act.contracts import (
    ControlDefinition,
    ControlResult,
    ControlStatus,
    EvidenceEnvelope,
    ReleaseManifest,
    SystemDescriptor,
)
from ai_act.dataset import digest, manifest
from ai_act.dossier import build_dossier
from ai_act.dossier_keys import demo_identity
from ai_act.evidence import EvidenceError, ReleaseEvidence, seal
from ai_act.extraction import PROMPT_DIGEST
from ai_act.object_store import bytes_digest
from ai_act.release_gate import POLICY_DIR, evaluate_release, opa_decision, policy_digest
from ai_act.signatures import TrustKey, TrustStore, key_id


def test_complete_signed_fixture_and_blocking_outcomes(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    catalogue_bytes = (POLICY_DIR / "controls.json").read_bytes()
    catalogue = TypeAdapter(list[ControlDefinition]).validate_json(catalogue_bytes)
    hash_value = "sha256:" + "a" * 64
    subject = ReleaseManifest(
        system_id=uuid4(),
        git_commit="1" * 40,
        source_digest=hash_value,
        image_digest=hash_value,
        model_digest=load_model()[1],
        dataset_digest=manifest()["dataset_digest"],
        prompt_digest=PROMPT_DIGEST,
        policy_digest=policy_digest((POLICY_DIR / "release.rego").read_bytes(), catalogue_bytes),
    )
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    evidence, results = [], []
    for definition in catalogue:
        references = []
        for kind in definition.expected_evidence:
            e_id = uuid4()
            name = str(e_id) + ".bin"
            data = f"TEST FIXTURE ONLY {definition.control_id} {kind}".encode()
            (artifacts / name).write_bytes(data)
            evidence.append(
                EvidenceEnvelope(
                    evidence_id=e_id,
                    producer="fixture",
                    kind=kind,
                    generated_at=now,
                    expires_at=now + timedelta(hours=1),
                    subject=subject,
                    artifact_digest=bytes_digest(data),
                    artifact_locator=name,
                )
            )
            references.append(e_id)
        results.append(
            ControlResult(
                control_id=definition.control_id,
                status=ControlStatus.PASS,
                evidence_refs=references,
                reason="Fixture for policy branches.",
            )
        )
    body = ReleaseEvidence(
        subject=subject,
        scope="production",
        pending_reviews=0,
        descriptor=SystemDescriptor(
            name="Runtime fixture",
            intended_purpose="Exercise policy outcomes with test data.",
            owner="fixture",
            version="1",
            components=["api", "worker"],
            control_ids=[definition.control_id for definition in catalogue],
        ),
        controls=results,
        evidence=evidence,
    )
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()
    trust = TrustStore(
        keys={
            key_id(public): TrustKey(
                public_hex=public.hex(),
                valid_from=now - timedelta(minutes=1),
            )
        }
    )
    anchors, certs, key = demo_identity()
    candidate = evaluate_candidate(subject)

    def gate(value: ReleaseEvidence, name: str, report: dict) -> dict:
        signed = seal(value, private)
        dossier = tmp_path / name
        build_dossier(value, digest(signed.model_dump(mode="json")), dossier, certs, key, anchors)
        return evaluate_release(signed, subject, trust, artifacts, dossier, anchors, report)

    assert gate(body, "complete", candidate)["allow"]
    pending = body.model_copy(update={"pending_reviews": 1})
    assert "required_reviews_pending" in gate(pending, "pending", candidate)["reasons"]
    absent = body.model_copy(update={"controls": results[:-1]})
    assert any(
        reason.startswith("missing_control:")
        for reason in gate(absent, "absent", candidate)["reasons"]
    )
    assert not gate(body, "bad-candidate", candidate | {"macro_f1": 0.3, "passed": False})["allow"]
    local = body.model_copy(update={"scope": "local_synthetic"})
    assert "scope_not_production" in gate(local, "local", candidate)["reasons"]
    expired = evidence[0].model_copy(
        update={"generated_at": now - timedelta(days=2), "expires_at": now - timedelta(days=1)}
    )
    with pytest.raises(EvidenceError, match="citation_stale_or_future"):
        gate(body.model_copy(update={"evidence": [expired] + evidence[1:]}), "expired", candidate)
    bad = subject.model_copy(update={"model_digest": "sha256:" + "2" * 64})
    with pytest.raises(ValueError, match="candidate_runtime_subject_mismatch"):
        evaluate_candidate(bad)


def test_evaluator_error_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai_act.release_gate.OPA", "/unavailable/opa")
    with pytest.raises(EvidenceError, match="opa_evaluation_failed"):
        opa_decision({})
