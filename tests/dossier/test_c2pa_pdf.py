from pathlib import Path
from uuid import uuid4

import c2pa
import pytest

from ai_act.contracts import ReleaseManifest, SystemDescriptor
from ai_act.dossier import build_dossier, inspect_dossier
from ai_act.evidence import EvidenceError, ReleaseEvidence
from ai_act.object_store import bytes_digest


def test_embedded_pdf_provenance_detects_pdf_json_html_and_trust_changes(tmp_path: Path) -> None:
    from ai_act.dossier_keys import demo_identity

    anchors, certs, key = demo_identity()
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
    body = ReleaseEvidence(
        subject=subject,
        scope="local_synthetic",
        pending_reviews=1,
        descriptor=SystemDescriptor(
            name="Fixture",
            intended_purpose="Synthetic demonstration",
            owner="test",
            version="1",
            components=["worker"],
            control_ids=["EVAL-15"],
        ),
        controls=[],
        evidence=[],
    )
    folder = tmp_path / "packet"
    result = build_dossier(body, fingerprint, folder, certs, key, anchors)
    expected = subject.model_dump(mode="json")
    assert result["c2pa_state"] == "Trusted"
    assert inspect_dossier(folder, expected, anchors)["verified"]
    with pytest.raises(EvidenceError, match="subject_mismatch"):
        inspect_dossier(folder, expected | {"image_digest": "sha256:" + "b" * 64}, anchors)
    other, _, _ = demo_identity()
    with pytest.raises((EvidenceError, c2pa.C2paError)):
        inspect_dossier(folder, expected, other)
    for path in [folder / "dossier.html", folder / "dossier.json"]:
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        with pytest.raises(EvidenceError, match="document_digest_mismatch"):
            inspect_dossier(folder, expected, anchors)
        path.write_bytes(original)
    pdf = folder / "dossier.pdf"
    original = pdf.read_bytes()
    assert bytes_digest(original) == result["pdf_digest"]
    position = original.find(b"/Producer")
    assert position >= 0
    pdf.write_bytes(original[:position] + b"/ProduceX" + original[position + 9 :])
    with pytest.raises((EvidenceError, c2pa.C2paError)):
        inspect_dossier(folder, expected, anchors)
