from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ai_act.audit import GENESIS, AuditBody, AuditError, AuditEvent, event_hash
from ai_act.signatures import (
    AuditBundle,
    TrustKey,
    TrustStore,
    key_id,
    sign_bundle,
    verify_bundle,
)


def fixture_events(count: int = 3) -> list[AuditEvent]:
    system_id = uuid4()
    result = []
    previous = GENESIS
    for sequence in range(1, count + 1):
        body = AuditBody(
            event_id=uuid4(),
            system_id=system_id,
            sequence=sequence,
            occurred_at=datetime.now(UTC),
            kind="fixture",
            actor="test",
            payload={"sequence": sequence, "unicode": "competències"},
            previous_hash=previous,
        )
        item = AuditEvent(body=body, event_hash=event_hash(body))
        result.append(item)
        previous = item.event_hash
    return result


def trust_for(key: Ed25519PrivateKey) -> TrustStore:
    public = key.public_key().public_bytes_raw()
    return TrustStore(
        keys={
            key_id(public): TrustKey(
                public_hex=public.hex(),
                valid_from=datetime.now(UTC) - timedelta(days=1),
            )
        }
    )


@pytest.mark.parametrize("attack", ["mutate", "drop", "reorder", "truncate", "rehash"])
def test_bundle_tampering_is_detected_against_external_anchor(attack: str) -> None:
    key = Ed25519PrivateKey.generate()
    original = sign_bundle(fixture_events(), key)
    value = original.model_dump(mode="json")
    if attack in {"mutate", "rehash"}:
        value["events"][1]["body"]["payload"]["sequence"] = 999
        if attack == "rehash":
            for index, event in enumerate(value["events"]):
                if index:
                    event["body"]["previous_hash"] = value["events"][index - 1]["event_hash"]
                event["event_hash"] = event_hash(AuditBody.model_validate(event["body"]))
    elif attack == "drop":
        value["events"].pop(1)
    elif attack == "reorder":
        value["events"] = list(reversed(value["events"]))
    else:
        value["events"].pop()
    with pytest.raises(AuditError):
        verify_bundle(
            AuditBundle.model_validate(value),
            trust_for(key),
            original.signed,
            original.events[0].body.system_id,
        )


def test_old_signed_history_and_wrong_system_are_rejected() -> None:
    key = Ed25519PrivateKey.generate()
    events = fixture_events()
    older, current = sign_bundle(events[:2], key), sign_bundle(events, key)
    with pytest.raises(AuditError, match="unexpected_checkpoint"):
        verify_bundle(older, trust_for(key), current.signed, events[0].body.system_id)
    with pytest.raises(AuditError, match="unexpected_checkpoint"):
        verify_bundle(current, trust_for(key), current.signed, uuid4())


def test_rotation_preserves_history_but_revocation_and_substitution_fail() -> None:
    old, new = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    original = sign_bundle(fixture_events(), old)
    old_id = original.signed.checkpoint.key_id
    trusted = trust_for(old)
    retired = trusted.keys[old_id].model_copy(update={"valid_until": datetime.now(UTC)})
    rotated = TrustStore(keys={old_id: retired} | trust_for(new).keys)
    assert verify_bundle(original, rotated, original.signed, original.events[0].body.system_id)
    revoked = TrustStore(keys={old_id: retired.model_copy(update={"revoked": True})})
    with pytest.raises(AuditError, match="revoked"):
        verify_bundle(original, revoked, original.signed, original.events[0].body.system_id)
    with pytest.raises(AuditError, match="untrusted"):
        verify_bundle(original, trust_for(new), original.signed, original.events[0].body.system_id)
    swapped = original.model_dump(mode="json")
    swapped["signed"]["signature"] = sign_bundle(original.events, new).signed.signature
    with pytest.raises(AuditError, match="invalid_checkpoint_signature"):
        verify_bundle(
            AuditBundle.model_validate(swapped),
            trusted,
            original.signed,
            original.events[0].body.system_id,
        )
