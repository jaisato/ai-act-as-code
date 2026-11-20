from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ai_act.assessment import AssessmentRequest, assess, frozen_input
from ai_act.audit import GENESIS, AuditBody, AuditEvent, event_hash
from ai_act.dataset import cases, digest
from ai_act.projection_contracts import RecoveredAudit
from ai_act.review_evaluation import evaluate_reviews
from ai_act.settings import Settings
from ai_act.signatures import TrustKey, TrustStore, key_id, sign_bundle


@pytest.mark.parametrize("invalid", [False, True])
def test_review_comparison_checks_pair_and_refuses_small_sample(invalid: bool) -> None:
    pytest.importorskip("fairlearn")
    case = next(row for row in cases() if row.split == "test")
    settings = Settings()
    proposal = assess(
        frozen_input(
            AssessmentRequest(case_id=case.case_id),
            settings,
        ).model_dump(mode="json"),
        settings,
    )
    original = proposal["prediction"]["recommendation"]
    modified = "standard_review" if original == "prioritize_review" else "prioritize_review"
    sid, jid, now = uuid4(), uuid4(), datetime.now(UTC)
    sequence = [
        ("assessment_completed", "worker", {"job_id": str(jid), "result": proposal}),
        (
            "assessment_reviewed",
            "reviewer",
            {
                "job_id": str(jid),
                "proposal_digest": "sha256:" + "0" * 64 if invalid else digest(proposal),
                "reviewer": "reviewer",
                "reviewed_at": now.isoformat(),
                "overridden": True,
                "proposal_recommendation": original,
                "decision": modified,
                "reason": "Synthetic review fixture used to check the report.",
            },
        ),
    ]
    events, previous = [], GENESIS
    for number, (kind, actor, payload) in enumerate(sequence, 1):
        body = AuditBody(
            event_id=uuid4(),
            system_id=sid,
            sequence=number,
            occurred_at=now,
            kind=kind,
            actor=actor,
            payload=payload,
            previous_hash=previous,
        )
        previous = event_hash(body)
        events.append(AuditEvent(body=body, event_hash=previous))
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
    frontier = sign_bundle(events, private).signed
    recovery = RecoveredAudit(
        events=events,
        frontier=frontier,
        scope="archived_events_only_not_operational_database_restore",
    )
    if invalid:
        with pytest.raises(ValueError, match="matching_retained_proposal"):
            evaluate_reviews(recovery, trust, frontier, sid, "synthetic_reference")
    else:
        report = evaluate_reviews(recovery, trust, frontier, sid, "synthetic_reference")
        assert report["paired_scored_identities"] == 1
        assert report["counts"]["overrides"] == 1
        assert report["sufficient"] is False and report["passed"] is False
        assert (
            report["pre_review"]["overall"]["metrics"]["selection_rate"]
            != (report["post_review"]["overall"]["metrics"]["selection_rate"])
        )


def test_high_pooled_f1_cannot_hide_low_f1_in_one_language() -> None:
    pytest.importorskip("fairlearn")

    from ai_act.dataset import LANGUAGES, get_case
    from ai_act.quality import MAX_ODDS_DIFFERENCE, MIN_F1, Scored
    from ai_act.review_evaluation import review_failures, summary

    base = [row for row in cases() if row.split == "test" and row.language == "en"]
    examples = []
    for index, identity in enumerate(base):
        language = LANGUAGES[index % len(LANGUAGES)]
        row = get_case(identity.base_id + "." + language)
        corrupt = language == "es" and index < 25 * len(LANGUAGES)
        examples.append(Scored(row, float(row.label), 1 - row.label if corrupt else row.label))
    result = summary(examples)
    assert all(group["sufficient"] for group in result["by_language"].values())
    assert result["overall"]["metrics"]["macro_f1"] >= MIN_F1
    assert all(
        group["equalized_odds_difference"] < MAX_ODDS_DIFFERENCE
        for group in result["groups"].values()
    )
    assert review_failures(result, True) == ["post_review_macro_f1_es"]
