"""Version 1 wire contracts shared by producers, the API and offline verifiers."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Identifier = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_.:-]+$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1


class Role(StrEnum):
    OPERATOR = "operator"
    REVIEWER = "reviewer"
    AUDITOR = "auditor"


class SystemDescriptor(Contract):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    intended_purpose: Annotated[str, Field(min_length=10, max_length=4000)]
    owner: Identifier
    version: Identifier
    components: Annotated[list[Identifier], Field(min_length=1, max_length=30)]
    control_ids: Annotated[list[Identifier], Field(min_length=1, max_length=100)]
    synthetic_only: Literal[True] = True

    @field_validator("components", "control_ids")
    @classmethod
    def unique_entries(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("entries must be unique")
        return value


class ReleaseManifest(Contract):
    system_id: UUID
    git_commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    source_digest: Digest
    image_digest: Digest
    model_digest: Digest
    dataset_digest: Digest
    prompt_digest: Digest
    policy_digest: Digest


class EvidenceKind(StrEnum):
    TEST_REPORT = "test_report"
    DATASET = "dataset"
    MODEL_CARD = "model_card"
    LINEAGE = "lineage"
    AUDIT_CHECKPOINT = "audit_checkpoint"
    MANUAL_REVIEW = "manual_review"
    SOURCE_SNAPSHOT = "source_snapshot"
    DOCUMENT = "document"


class EvidenceEnvelope(Contract):
    evidence_id: UUID
    producer: Identifier
    kind: EvidenceKind
    generated_at: datetime
    expires_at: datetime
    subject: ReleaseManifest
    artifact_digest: Digest
    # Opaque locator only. Verifiers must resolve through registered providers, never fetch URLs.
    artifact_locator: Annotated[str, Field(min_length=1, max_length=512)]

    @field_validator("generated_at", "expires_at")
    @classmethod
    def aware_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must include a timezone")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def valid_expiry(self) -> "EvidenceEnvelope":
        if self.expires_at <= self.generated_at:
            raise ValueError("expiry must follow generation")
        return self


class ControlStatus(StrEnum):
    PASS = "pass"  # noqa: S105 - public protocol value, not a credential
    FAIL = "fail"
    NEEDS_REVIEW = "needs_review"
    NOT_APPLICABLE = "not_applicable"
    UNAVAILABLE = "unavailable"


class ControlDefinition(Contract):
    control_id: Identifier
    title: str
    source_url: HttpUrl
    source_reference: str
    actor: Literal["provider", "deployer", "both"]
    check_type: Literal["automatic", "manual"]
    expected_evidence: tuple[EvidenceKind, ...] = Field(min_length=1)
    phase: Annotated[int, Field(ge=0, le=7)]
    blocking: bool = True


class ControlResult(Contract):
    control_id: Identifier
    status: ControlStatus
    evidence_refs: list[UUID] = Field(default_factory=list)
    reason: Annotated[str, Field(min_length=1, max_length=4000)]

    @model_validator(mode="after")
    def evidence_required_for_pass(self) -> "ControlResult":
        if self.status == ControlStatus.PASS and not self.evidence_refs:
            raise ValueError("a passing result requires evidence references")
        if len(self.evidence_refs) != len(set(self.evidence_refs)):
            raise ValueError("evidence references must be unique")
        return self


class EvidenceProvider(Protocol):
    """Trusted adapters resolve evidence locally; registration is an operator action."""

    def load(self, evidence_id: UUID) -> tuple[EvidenceEnvelope, bytes]: ...
