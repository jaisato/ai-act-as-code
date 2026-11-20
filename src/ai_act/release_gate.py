"""Verify release inputs, then evaluate the pinned Rego policy."""

import json
import math
import subprocess
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from ai_act.contracts import ControlDefinition, ReleaseManifest
from ai_act.dataset import canonical, digest
from ai_act.dossier import inspect_dossier
from ai_act.evidence import EvidenceError, EvidenceSeal, ReleaseEvidence, verify_evidence
from ai_act.object_store import bytes_digest
from ai_act.signatures import TrustStore

POLICY_DIR = Path("/app/release-policy")
OPA = "/usr/local/bin/opa"


def policy_digest(rego: bytes, catalogue: bytes) -> str:
    return digest({"rego": bytes_digest(rego), "catalogue": bytes_digest(catalogue)})


def candidate_passed(report: dict[str, Any], expected: ReleaseManifest) -> bool:
    f1 = report.get("macro_f1")
    count = report.get("cases")
    return bool(
        report.get("scope") == "candidate_runtime_synthetic_reference"
        and report.get("subject") == expected.model_dump(mode="json")
        and report.get("passed") is True
        and type(count) is int
        and count >= 100
        and isinstance(f1, (int, float))
        and not isinstance(f1, bool)
        and math.isfinite(f1)
        and 0.85 <= f1 <= 1
    )


def policy_input(
    body: ReleaseEvidence,
    catalogue: list[ControlDefinition],
    evaluation_passed: bool,
) -> dict[str, Any]:
    kinds = {row.evidence_id: row.kind.value for row in body.evidence}
    return {
        "cryptographically_verified": True,
        "scope": body.scope,
        "pending_reviews": body.pending_reviews,
        "candidate_evaluation_passed": evaluation_passed,
        "required": {
            row.control_id: [kind.value for kind in row.expected_evidence]
            for row in catalogue
            if row.blocking
        },
        "controls": {
            row.control_id: {
                "status": row.status.value,
                "kinds": sorted({kinds[ref] for ref in row.evidence_refs}),
            }
            for row in body.controls
        },
    }


def opa_decision(data: dict[str, Any]) -> dict[str, Any]:
    try:
        result = subprocess.run(  # noqa: S603 - pinned OPA, immutable policy, no shell
            [
                OPA,
                "eval",
                "--fail",
                "--strict-builtin-errors",
                "--format",
                "json",
                "--data",
                str(POLICY_DIR / "release.rego"),
                "--stdin-input",
                "data.aac.release.decision",
            ],
            input=canonical(data),
            capture_output=True,
            check=True,
            timeout=10,
        )
        outputs = json.loads(result.stdout)["result"]
        if len(outputs) != 1 or len(outputs[0]["expressions"]) != 1:
            raise EvidenceError("opa_ambiguous_decision")
        value: dict[str, Any] = outputs[0]["expressions"][0]["value"]
        if type(value["allow"]) is not bool or not isinstance(value["reasons"], list):
            raise EvidenceError("opa_invalid_decision")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        raise EvidenceError("opa_evaluation_failed") from None
    return value


def evaluate_release(
    signed: EvidenceSeal,
    subject: ReleaseManifest,
    trust: TrustStore,
    artifact_dir: Path,
    dossier: Path,
    anchors: str,
    candidate: dict[str, Any],
) -> dict[str, Any]:
    rego = (POLICY_DIR / "release.rego").read_bytes()
    catalogue_bytes = (POLICY_DIR / "controls.json").read_bytes()
    if subject.policy_digest != policy_digest(rego, catalogue_bytes):
        raise EvidenceError("policy_subject_mismatch")
    catalogue = TypeAdapter(list[ControlDefinition]).validate_json(catalogue_bytes)
    if not catalogue or len({row.control_id for row in catalogue}) != len(catalogue):
        raise EvidenceError("policy_catalogue_invalid")
    body = verify_evidence(signed, subject, trust, artifact_dir)
    provenance = inspect_dossier(dossier, subject.model_dump(mode="json"), anchors)
    if json.loads((dossier / "dossier.json").read_bytes())["evidence_seal_digest"] != digest(
        signed.model_dump(mode="json")
    ):
        raise EvidenceError("dossier_evidence_seal_mismatch")
    decision = opa_decision(policy_input(body, catalogue, candidate_passed(candidate, subject)))
    return decision | {
        "subject": subject.model_dump(mode="json"),
        "seal_digest": digest(signed.model_dump(mode="json")),
        "dossier_pdf_digest": provenance["pdf_digest"],
    }
