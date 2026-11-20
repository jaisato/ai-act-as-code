from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ai_act.contracts import (
    ControlResult,
    ControlStatus,
    EvidenceEnvelope,
    EvidenceKind,
    ReleaseManifest,
    SystemDescriptor,
)
from ai_act.evidence import EvidenceError, ReleaseEvidence, seal, verify_evidence
from ai_act.object_store import bytes_digest
from ai_act.signatures import TrustKey, TrustStore, key_id


def test_release_citations_are_bound_to_subject_signature_and_bytes(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    fingerprint = "sha256:" + "a" * 64
    subject = ReleaseManifest(
        system_id=uuid4(),
        git_commit="a" * 40,
        source_digest=fingerprint,
        image_digest=fingerprint,
        model_digest=fingerprint,
        dataset_digest=fingerprint,
        prompt_digest=fingerprint,
        policy_digest=fingerprint,
    )
    identifier = uuid4()
    name = str(identifier) + ".bin"
    artifact = tmp_path / name
    artifact.write_bytes(b"synthetic evidence")
    envelope = EvidenceEnvelope(
        evidence_id=identifier,
        producer="test",
        kind=EvidenceKind.TEST_REPORT,
        generated_at=now,
        expires_at=now + timedelta(days=1),
        subject=subject,
        artifact_digest=bytes_digest(artifact.read_bytes()),
        artifact_locator=name,
    )
    body = ReleaseEvidence(
        subject=subject,
        scope="local_synthetic",
        pending_reviews=1,
        descriptor=SystemDescriptor(
            name="Fixture",
            intended_purpose="Synthetic qualification only",
            version="1",
            owner="test",
            components=["worker"],
            control_ids=["EVAL-15"],
        ),
        controls=[
            ControlResult(
                control_id="EVAL-15",
                status=ControlStatus.PASS,
                evidence_refs=[identifier],
                reason="Synthetic fixture",
            )
        ],
        evidence=[envelope],
    )
    private = Ed25519PrivateKey.generate()
    raw = private.public_key().public_bytes_raw()
    trust = TrustStore(
        keys={
            key_id(raw): TrustKey(
                public_hex=raw.hex(),
                valid_from=now - timedelta(minutes=1),
            )
        }
    )
    signed = seal(body, private)
    assert verify_evidence(signed, subject, trust, tmp_path) == body
    with pytest.raises(EvidenceError, match="untrusted"):
        verify_evidence(signed, subject, TrustStore(keys={}), tmp_path)
    wrong = subject.model_copy(update={"system_id": uuid4()})
    with pytest.raises(EvidenceError, match="release_subject_mismatch"):
        verify_evidence(signed, wrong, trust, tmp_path)
    failed = signed.model_copy(update={"body": body.model_copy(update={"pending_reviews": 0})})
    with pytest.raises(EvidenceError, match="signature_invalid"):
        verify_evidence(failed, subject, trust, tmp_path)
    artifact.write_bytes(b"tampered")
    with pytest.raises(EvidenceError, match="citation_digest_mismatch"):
        verify_evidence(signed, subject, trust, tmp_path)
    artifact.unlink()
    with pytest.raises(EvidenceError, match="citation_not_found"):
        verify_evidence(signed, subject, trust, tmp_path)
