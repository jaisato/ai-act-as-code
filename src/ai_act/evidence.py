"""Signed release evidence, with offline citation and subject verification."""

import base64
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import AwareDatetime, Field

from ai_act.contracts import (
    Contract,
    ControlResult,
    ControlStatus,
    EvidenceEnvelope,
    ReleaseManifest,
    SystemDescriptor,
)
from ai_act.dataset import canonical
from ai_act.object_store import bytes_digest
from ai_act.signatures import TrustStore, key_id

DOMAIN = b"ai-act-as-code/release-evidence/v1\0"
MAX_ARTIFACT = 16 * 1024 * 1024


class EvidenceError(ValueError):
    pass


class ReleaseEvidence(Contract):
    subject: ReleaseManifest
    descriptor: SystemDescriptor
    scope: Literal["local_synthetic", "production"]
    pending_reviews: int = Field(ge=0)
    controls: list[ControlResult] = Field(max_length=100)
    evidence: list[EvidenceEnvelope] = Field(max_length=256)


class EvidenceSeal(Contract):
    body: ReleaseEvidence
    issued_at: AwareDatetime
    key_id: str = Field(pattern=r"^ed25519:[0-9a-f]{64}$")
    signature: str = Field(pattern=r"^[A-Za-z0-9+/]{86}==$")


def signed_bytes(body: ReleaseEvidence, key: str, issued_at: datetime) -> bytes:
    return DOMAIN + canonical(
        {
            "body": body.model_dump(mode="json"),
            "key_id": key,
            "issued_at": issued_at.astimezone(UTC).isoformat(timespec="microseconds"),
        }
    )


def seal(body: ReleaseEvidence, private: Ed25519PrivateKey) -> EvidenceSeal:
    key = key_id(private.public_key().public_bytes_raw())
    issued = datetime.now(UTC)
    signature = private.sign(signed_bytes(body, key, issued))
    return EvidenceSeal(
        body=body,
        issued_at=issued,
        key_id=key,
        signature=base64.b64encode(signature).decode("ascii"),
    )


def verify_evidence(
    signed: EvidenceSeal,
    expected: ReleaseManifest,
    trust: TrustStore,
    folder: Path,
) -> ReleaseEvidence:
    """Trust is supplied externally and scoped to the release evidence authority."""
    now = datetime.now(UTC)
    trusted = trust.keys.get(signed.key_id)
    if trusted is None or trusted.revoked:
        raise EvidenceError("evidence_signer_untrusted")
    raw = bytes.fromhex(trusted.public_hex)
    if (
        key_id(raw) != signed.key_id
        or signed.issued_at < trusted.valid_from
        or (trusted.valid_until is not None and signed.issued_at > trusted.valid_until)
        or signed.issued_at > now + timedelta(minutes=5)
    ):
        raise EvidenceError("evidence_signature_time_invalid")
    try:
        Ed25519PublicKey.from_public_bytes(raw).verify(
            base64.b64decode(signed.signature, validate=True),
            signed_bytes(signed.body, signed.key_id, signed.issued_at),
        )
    except (InvalidSignature, ValueError):
        raise EvidenceError("evidence_signature_invalid") from None
    body = signed.body
    if body.subject != expected:
        raise EvidenceError("release_subject_mismatch")
    controls = {row.control_id: row for row in body.controls}
    evidence = {row.evidence_id: row for row in body.evidence}
    if len(controls) != len(body.controls) or len(evidence) != len(body.evidence):
        raise EvidenceError("duplicate_control_or_evidence")
    if set(controls) - set(body.descriptor.control_ids):
        raise EvidenceError("control_not_in_system_scope")
    for item in body.evidence:
        if item.subject != expected:
            raise EvidenceError("citation_subject_mismatch")
        if item.generated_at > signed.issued_at or item.expires_at <= now:
            raise EvidenceError("citation_stale_or_future")
        path = folder / (str(item.evidence_id) + ".bin")
        if item.artifact_locator != path.name or path.is_symlink() or not path.is_file():
            raise EvidenceError("citation_not_found_or_invalid_locator")
        with path.open("rb") as stream:
            data = stream.read(MAX_ARTIFACT + 1)
        if len(data) > MAX_ARTIFACT or bytes_digest(data) != item.artifact_digest:
            raise EvidenceError("citation_digest_mismatch")
    for row in body.controls:
        if set(row.evidence_refs) - set(evidence):
            raise EvidenceError("citation_missing")
        if row.status == ControlStatus.PASS and not row.evidence_refs:
            raise EvidenceError("control_evidence_missing")
    return body
