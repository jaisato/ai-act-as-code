"""Ed25519 signed batches with external trust and mandatory independent anchors."""

import base64
import binascii
import hashlib
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import Field, field_validator

from ai_act.audit import MAX_EVENTS, AuditError, AuditEvent, verify_chain
from ai_act.contracts import Contract, Digest
from ai_act.dataset import canonical, digest

SIGNATURE_DOMAIN = b"ai-act/checkpoint/v1\n"


def key_id(public: bytes) -> str:
    return "ed25519:" + hashlib.sha256(public).hexdigest()


class TrustKey(Contract):
    public_hex: str = Field(pattern=r"^[0-9a-f]{64}$")
    valid_from: datetime
    valid_until: datetime | None = None
    revoked: bool = False

    @field_validator("valid_from", "valid_until")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("key validity needs timezone")
        return value


class TrustStore(Contract):
    keys: dict[str, TrustKey]


class Checkpoint(Contract):
    system_id: UUID
    first_sequence: int = Field(ge=1)
    last_sequence: int = Field(ge=1)
    event_count: int = Field(ge=1, le=MAX_EVENTS)
    previous_hash: Digest
    last_hash: Digest
    events_digest: Digest
    signed_at: datetime
    key_id: str = Field(pattern=r"^ed25519:[0-9a-f]{64}$")
    purpose: Literal["audit-batch"] = "audit-batch"

    @field_validator("signed_at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("signature timestamp needs timezone")
        return value.astimezone(UTC)


class SignedCheckpoint(Contract):
    checkpoint: Checkpoint
    signature: str = Field(min_length=88, max_length=88)


class AuditBundle(Contract):
    events: list[AuditEvent] = Field(min_length=1, max_length=MAX_EVENTS)
    signed: SignedCheckpoint


def verify_checkpoint(signed: SignedCheckpoint, trust: TrustStore) -> Checkpoint:
    checkpoint = signed.checkpoint
    trusted = trust.keys.get(checkpoint.key_id)
    if trusted is None or trusted.revoked:
        raise AuditError("untrusted_or_revoked_signing_key")
    raw = bytes.fromhex(trusted.public_hex)
    if (
        key_id(raw) != checkpoint.key_id
        or checkpoint.signed_at < trusted.valid_from
        or (trusted.valid_until is not None and checkpoint.signed_at > trusted.valid_until)
        or checkpoint.signed_at > datetime.now(UTC) + timedelta(minutes=5)
    ):
        raise AuditError("signing_key_outside_trust_window")
    try:
        Ed25519PublicKey.from_public_bytes(raw).verify(
            base64.b64decode(signed.signature, validate=True),
            SIGNATURE_DOMAIN + canonical(checkpoint.model_dump(mode="json")),
        )
    except (InvalidSignature, binascii.Error, ValueError):
        raise AuditError("invalid_checkpoint_signature") from None
    if checkpoint.last_sequence - checkpoint.first_sequence + 1 != checkpoint.event_count:
        raise AuditError("invalid_checkpoint_range")
    return checkpoint


def sign_bundle(events: list[AuditEvent], private: Ed25519PrivateKey) -> AuditBundle:
    if not events:
        raise AuditError("empty_audit_chain")
    first, last = events[0].body, events[-1]
    verify_chain(events, first.system_id, first.sequence, first.previous_hash)
    checkpoint = Checkpoint(
        system_id=first.system_id,
        first_sequence=first.sequence,
        last_sequence=last.body.sequence,
        event_count=len(events),
        previous_hash=first.previous_hash,
        last_hash=last.event_hash,
        events_digest=digest([event.model_dump(mode="json") for event in events]),
        signed_at=datetime.now(UTC),
        key_id=key_id(private.public_key().public_bytes_raw()),
    )
    signature = private.sign(SIGNATURE_DOMAIN + canonical(checkpoint.model_dump(mode="json")))
    return AuditBundle(
        events=events,
        signed=SignedCheckpoint(
            checkpoint=checkpoint, signature=base64.b64encode(signature).decode()
        ),
    )


def verify_bundle(
    bundle: AuditBundle, trust: TrustStore, anchor: SignedCheckpoint, system_id: UUID
) -> Checkpoint:
    checkpoint = verify_checkpoint(bundle.signed, trust)
    expected = verify_checkpoint(anchor, trust)
    if expected != checkpoint or checkpoint.system_id != system_id:
        raise AuditError("unexpected_checkpoint_or_system")
    last = verify_chain(
        bundle.events, system_id, checkpoint.first_sequence, checkpoint.previous_hash
    )
    if (
        len(bundle.events) != checkpoint.event_count
        or bundle.events[-1].body.sequence != checkpoint.last_sequence
        or last != checkpoint.last_hash
        or digest([event.model_dump(mode="json") for event in bundle.events])
        != checkpoint.events_digest
    ):
        raise AuditError("checkpoint_content_mismatch")
    return checkpoint


def generate_key(private_file: Path, trust_file: Path) -> None:
    if private_file.exists() or trust_file.exists():
        raise AuditError("refusing_to_replace_key_or_trust")
    if private_file.parent.stat().st_mode & 0o077:
        raise AuditError("signing_key_directory_must_be_private")
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()
    trust = TrustStore(
        keys={key_id(public): TrustKey(public_hex=public.hex(), valid_from=datetime.now(UTC))}
    )
    # Bind-mount readable by the nonroot signer; host directory must remain private.
    descriptor = os.open(private_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(descriptor, "w") as file:
        file.write(private.private_bytes_raw().hex() + "\n")
    descriptor = os.open(trust_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(descriptor, "w") as file:
        file.write(trust.model_dump_json(indent=2) + "\n")


def load_private(path: Path) -> Ed25519PrivateKey:
    try:
        return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(path.read_text().strip()))
    except (OSError, ValueError):
        raise AuditError("signing_key_unavailable") from None
