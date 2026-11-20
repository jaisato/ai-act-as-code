"""Seed and verify one synthetic review in a disposable recovery environment."""

import argparse
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_act.assessment import AssessmentRequest, frozen_input
from ai_act.audit import GENESIS, read_events, verify_chain
from ai_act.contracts import SystemDescriptor
from ai_act.dataset import digest
from ai_act.db import AssessmentReview, Job, System, engine_for
from ai_act.review import ReviewRequest, resolve
from ai_act.service import enqueue_job, register_system
from ai_act.settings import Settings
from ai_act.worker import process_once


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["seed", "verify"])
    args = parser.parse_args()
    settings = Settings()
    required = "aac_restore_source_" if args.mode == "seed" else "aac_restore_target_"
    if not settings.db_name.startswith(required):
        raise SystemExit("Recovery fixture requires its disposable database name")
    engine = engine_for(settings)
    if args.mode == "seed":
        with Session(engine) as session, session.begin():
            system, _ = register_system(
                session,
                SystemDescriptor(
                    name="Restore fixture",
                    intended_purpose="Synthetic review recovery exercise",
                    owner="drill",
                    version="1",
                    components=["worker"],
                    control_ids=["LOG-12"],
                ),
                "drill-operator",
                "system-fixture",
            )
            model_input = frozen_input(AssessmentRequest(case_id="cv-00000.es"), settings)
            job, _ = enqueue_job(
                session,
                system.id,
                "drill-operator",
                "job-fixture",
                "cv_assessment",
                model_input.model_dump(mode="json"),
            )
            job_id: UUID = job.id
        if not process_once(engine, settings):
            raise SystemExit("Synthetic assessment not processed")
        with Session(engine) as session, session.begin():
            assessed = session.get(Job, job_id)
            if assessed is None or assessed.result is None:
                raise SystemExit("Synthetic assessment result unavailable")
            resolve(
                session,
                job_id,
                ReviewRequest(
                    proposal_digest=digest(assessed.result),
                    decision="insufficient_evidence",
                    reason="The recovery fixture retains an explicit human override.",
                ),
                "drill-reviewer",
                "review-fixture",
            )
    else:
        with Session(engine) as session:
            sid = session.scalars(select(System.id)).one()
            job = session.scalars(select(Job)).one()
            review = session.scalars(select(AssessmentReview)).one()
            events = read_events(session, sid)
            verify_chain(events, sid, 1, GENESIS)
            if review.proposal_digest != digest(job.result):
                raise SystemExit("Restored review does not match the restored proposal")
            if [event.body.kind for event in events][-2:] != [
                "assessment_reviewed",
                "assessment_overridden",
            ]:
                raise SystemExit("Restored audit chain lacks review and override")
    engine.dispose()


if __name__ == "__main__":
    main()
