"""Append-only human resolutions, bound to the exact proposal reviewed."""

from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from pydantic import StringConstraints
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ai_act.contracts import Contract, Digest, Identifier
from ai_act.dataset import digest
from ai_act.db import AssessmentReview, Job
from ai_act.service import ConflictError, event

Decision = Literal["prioritize_review", "standard_review", "insufficient_evidence"]


class ReviewRequest(Contract):
    proposal_digest: Digest
    decision: Decision
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]


class ReviewView(ReviewRequest):
    job_id: UUID
    reviewer: Identifier
    reviewed_at: datetime
    overridden: bool
    proposal_recommendation: Decision


def recommendation(job: Job) -> Decision:
    result = job.result or {}
    prediction = result.get("prediction")
    if prediction is None and "prediction" in result:
        return "insufficient_evidence"
    if isinstance(prediction, dict):
        value = prediction.get("recommendation")
        if value == "prioritize_review" or value == "standard_review":
            return value
    raise ConflictError("assessment_proposal_unavailable")


def succeeded_assessment(session: Session, job_id: UUID, *, lock: bool = False) -> Job:
    query = select(Job).where(Job.id == job_id, Job.kind == "cv_assessment")
    job = session.scalar(query.with_for_update() if lock else query)
    if job is None:
        raise KeyError("assessment_not_found")
    if job.status != "succeeded" or job.result is None:
        raise ConflictError("assessment_not_ready")
    return job


def review_view(row: AssessmentReview, job: Job) -> ReviewView:
    proposed = recommendation(job)
    return ReviewView(
        job_id=job.id,
        reviewer=row.reviewer,
        decision=cast(Decision, row.decision),
        reason=row.reason,
        proposal_digest=row.proposal_digest,
        reviewed_at=row.reviewed_at,
        overridden=proposed != row.decision,
        proposal_recommendation=proposed,
    )


def resolve(
    session: Session, job_id: UUID, body: ReviewRequest, actor: str, key: str
) -> tuple[ReviewView, bool]:
    job = succeeded_assessment(session, job_id, lock=True)
    request_digest = digest({"job_id": str(job_id), **body.model_dump(mode="json")})
    if body.proposal_digest != digest(job.result):
        raise ConflictError("stale_assessment_proposal")
    existing = session.scalar(
        select(AssessmentReview).where(
            AssessmentReview.reviewer == actor, AssessmentReview.request_key == key
        )
    )
    if existing is not None:
        if existing.request_digest != request_digest:
            raise ConflictError("review_idempotency_conflict")
        return review_view(existing, job), True
    if actor == job.created_by:
        raise ConflictError("self_review_disallowed")
    proposed = recommendation(job)
    row = session.scalar(
        insert(AssessmentReview)
        .values(
            job_id=job.id,
            reviewer=actor,
            request_key=key,
            request_digest=request_digest,
            proposal_digest=body.proposal_digest,
            decision=body.decision,
            reason=body.reason,
        )
        .on_conflict_do_nothing()
        .returning(AssessmentReview)
    )
    if row is None:
        raise ConflictError("review_already_resolved_or_key_used")
    view = review_view(row, job)
    event(session, job.system_id, "assessment_reviewed", actor, view.model_dump(mode="json"))
    if view.overridden:
        event(
            session,
            job.system_id,
            "assessment_overridden",
            actor,
            {
                "job_id": str(job.id),
                "proposal_digest": body.proposal_digest,
                "proposal": proposed,
                "human_decision": body.decision,
            },
        )
    return view, False
