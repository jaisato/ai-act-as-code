import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from importlib.resources import files
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.responses import Response as StarletteResponse

from ai_act.archival import archive_status
from ai_act.assessment import AssessmentRequest, frozen_input
from ai_act.audit import read_events
from ai_act.auth import (
    Principal,
    current_principal,
    load_credentials,
    require_operator,
    require_reviewer,
)
from ai_act.classifier import load_model
from ai_act.contracts import Contract, SystemDescriptor
from ai_act.dataset import cases, digest, get_case, manifest
from ai_act.db import SCHEMA_REVISION, AssessmentReview, Job, System, engine_for
from ai_act.review import ReviewRequest, ReviewView, resolve, review_view, succeeded_assessment
from ai_act.service import ConflictError, enqueue_job, enqueue_snapshot, register_system
from ai_act.settings import Settings
from ai_act.telemetry import telemetry_for

logger = logging.getLogger(__name__)
Key = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$"),
]
Reader = Annotated[Principal, Depends(current_principal)]
Operator = Annotated[Principal, Depends(require_operator)]
Reviewer = Annotated[Principal, Depends(require_reviewer)]


class SystemView(Contract):
    system_id: UUID
    descriptor: SystemDescriptor
    created_at: datetime


class JobView(Contract):
    job_id: UUID
    system_id: UUID
    kind: Literal["system_snapshot", "cv_assessment"]
    status: Literal["queued", "running", "succeeded", "failed"]
    attempts: int
    result: dict[str, Any] | None
    error_code: str | None


def system_view(item: System) -> SystemView:
    return SystemView(
        system_id=item.id,
        descriptor=SystemDescriptor.model_validate(item.descriptor),
        created_at=item.created_at,
    )


def job_view(item: Job) -> JobView:
    return JobView.model_validate(
        {
            "job_id": item.id,
            "system_id": item.system_id,
            "kind": item.kind,
            "status": item.status,
            "attempts": item.attempts,
            "result": item.result,
            "error_code": item.error_code,
        }
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = engine_for(settings)
    credentials = load_credentials(settings.principals_file)
    metrics = telemetry_for(settings, "api")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        if metrics:
            metrics.close()
        engine.dispose()

    app = FastAPI(
        title="AI Act as Code",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.environment != "production" else None,
    )
    app.state.credentials = credentials

    @app.middleware("http")
    async def safe_errors(request: Request, call_next: Any) -> StarletteResponse:
        started = time.perf_counter()
        try:
            response: StarletteResponse = await call_next(request)
        except SQLAlchemyError as exc:
            logger.error("database_unavailable type=%s", type(exc).__name__)
            response = JSONResponse({"detail": "database_unavailable"}, status_code=503)
        except Exception as exc:
            logger.error("request_failed type=%s", type(exc).__name__)
            response = JSONResponse({"detail": "request_failed"}, status_code=500)
        if metrics:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            metrics.http_duration.record(
                time.perf_counter() - started,
                {
                    "http.route": route,
                    "http.response.status_code": response.status_code,
                },
            )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        if request.url.path == "/review":
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; "
                "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
            )
        elif request.url.path != "/docs":
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'unsafe-inline'"
            )
        return response

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def landing() -> str:
        env = Environment(
            loader=FileSystemLoader(str(files("ai_act") / "templates")),
            autoescape=select_autoescape(),
        )
        model, model_digest = load_model()
        report = json.loads((files("ai_act") / "assets/reference-evaluation.json").read_text())
        if (
            report["model_digest"] != model_digest
            or report["dataset_digest"] != model.dataset_digest
        ):
            raise ValueError("published_report_version_mismatch")
        return env.get_template("index.html").render(dataset=manifest(), report=report)

    @app.get("/v1/evaluations/reference")
    def reference_report(principal: Reader) -> dict[str, Any]:
        report: dict[str, Any] = json.loads(
            (files("ai_act") / "assets/reference-evaluation.json").read_text()
        )
        _, model_digest = load_model()
        if report["model_digest"] != model_digest:
            raise HTTPException(503, "published_report_version_mismatch")
        return report

    @app.get("/health/live", include_in_schema=False)
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    def ready() -> dict[str, str]:
        with engine.connect() as connection:
            revision = connection.scalar(text("SELECT version_num FROM app.alembic_version"))
        if revision != SCHEMA_REVISION:
            raise HTTPException(503, "schema_not_ready")
        return {"status": "ready"}

    @app.get("/v1/me")
    def me(principal: Reader) -> Principal:
        return principal

    @app.get("/v1/dataset")
    def dataset_metadata(principal: Reader) -> dict[str, Any]:
        return manifest()

    @app.get("/v1/systems/{system_id}/audit")
    def audit_events(
        system_id: UUID,
        principal: Reader,
        after: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=256)] = 100,
    ) -> dict[str, Any]:
        with Session(engine) as session:
            if session.get(System, system_id) is None:
                raise HTTPException(404, "system_not_found")
            records = read_events(session, system_id, after, limit)
        return {
            "events": [item.model_dump(mode="json") for item in records],
            "independently_anchored": False,
        }

    @app.get("/v1/systems/{system_id}/archive")
    def get_archive_status(system_id: UUID, principal: Reader) -> dict[str, Any]:
        with Session(engine) as session:
            if session.get(System, system_id) is None:
                raise HTTPException(404, "system_not_found")
            status = archive_status(session, system_id)
            if metrics:
                metrics.archive_lag.record(float(status["archive_lag_seconds"]))
            return status

    @app.get("/v1/model")
    def model_metadata(principal: Reader) -> dict[str, Any]:
        model, model_digest = load_model()
        return model.model_dump(mode="json") | {"model_digest": model_digest}

    @app.get("/v1/cases")
    def list_cases(
        principal: Reader,
        split: Literal["train", "validation", "test"] = "test",
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ) -> list[dict[str, Any]]:
        selected = [case for case in cases() if case.split == split]
        return [case.public_view() for case in selected[offset : offset + limit]]

    @app.get("/v1/cases/{case_id}")
    def get_public_case(case_id: str, principal: Reader) -> dict[str, Any]:
        try:
            return get_case(case_id).public_view()
        except KeyError:
            raise HTTPException(404, "synthetic_case_not_found") from None

    @app.post("/v1/systems/{system_id}/assessments", response_model=JobView, status_code=202)
    def create_assessment(
        system_id: UUID, body: AssessmentRequest, response: Response, principal: Operator, key: Key
    ) -> JobView:
        if body.source == "inferagate_live" and (
            settings.llm_base_url is None or settings.llm_api_key_file is None
        ):
            raise HTTPException(503, "inference_not_configured")
        try:
            frozen = frozen_input(body, settings)
        except KeyError:
            raise HTTPException(404, "synthetic_case_not_found") from None
        try:
            with Session(engine, expire_on_commit=False) as session, session.begin():
                if session.get(System, system_id) is None:
                    raise HTTPException(404, "system_not_found")
                item, replay = enqueue_job(
                    session,
                    system_id,
                    principal.subject,
                    key,
                    "cv_assessment",
                    frozen.model_dump(mode="json"),
                )
                view = job_view(item)
        except ConflictError as exc:
            raise HTTPException(409, str(exc)) from None
        if replay:
            response.status_code = 200
        return view

    @app.post("/v1/systems", response_model=SystemView, status_code=201)
    def create_system(
        descriptor: SystemDescriptor,
        response: Response,
        principal: Operator,
        key: Key,
    ) -> SystemView:
        try:
            with Session(engine, expire_on_commit=False) as session, session.begin():
                item, replay = register_system(session, descriptor, principal.subject, key)
                view = system_view(item)
        except ConflictError as exc:
            raise HTTPException(409, str(exc)) from None
        if replay:
            response.status_code = 200
            response.headers["Idempotent-Replayed"] = "true"
        return view

    @app.get("/v1/systems", response_model=list[SystemView])
    def list_systems(
        principal: Reader,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ) -> list[SystemView]:
        with Session(engine) as session:
            items = session.scalars(
                select(System).order_by(System.created_at, System.id).limit(limit).offset(offset)
            )
            return [system_view(item) for item in items]

    @app.get("/v1/systems/{system_id}", response_model=SystemView)
    def get_system(system_id: UUID, principal: Reader) -> SystemView:
        with Session(engine) as session:
            item = session.get(System, system_id)
            if item is None:
                raise HTTPException(404, "system_not_found")
            return system_view(item)

    @app.post("/v1/systems/{system_id}/snapshots", response_model=JobView, status_code=202)
    def snapshot(system_id: UUID, response: Response, principal: Operator, key: Key) -> JobView:
        try:
            with Session(engine, expire_on_commit=False) as session, session.begin():
                if session.get(System, system_id) is None:
                    raise HTTPException(404, "system_not_found")
                item, replay = enqueue_snapshot(session, system_id, principal.subject, key)
                view = job_view(item)
        except ConflictError as exc:
            raise HTTPException(409, str(exc)) from None
        if replay:
            response.status_code = 200
            response.headers["Idempotent-Replayed"] = "true"
        return view

    @app.get("/v1/jobs/{job_id}", response_model=JobView)
    def get_job(job_id: UUID, principal: Reader) -> JobView:
        with Session(engine) as session:
            item = session.get(Job, job_id)
            if item is None:
                raise HTTPException(404, "job_not_found")
            return job_view(item)

    @app.get("/review", response_class=HTMLResponse, include_in_schema=False)
    def review_page() -> str:
        return (files("ai_act") / "templates/review.html").read_text()

    @app.get("/review.js", include_in_schema=False)
    def review_script() -> Response:
        return Response(
            (files("ai_act") / "templates/review.js").read_text(), media_type="text/javascript"
        )

    @app.get("/v1/reviews/queue")
    def review_queue(
        principal: Reviewer,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        after: UUID | None = None,
        system_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        query = select(Job).where(
            Job.kind == "cv_assessment",
            Job.status == "succeeded",
            Job.created_by != principal.subject,
            ~select(AssessmentReview.job_id).where(AssessmentReview.job_id == Job.id).exists(),
        )
        if system_id is not None:
            query = query.where(Job.system_id == system_id)
        if after is not None:
            query = query.where(Job.id > after)
        with Session(engine) as session:
            return [
                {
                    "job_id": item.id,
                    "system_id": item.system_id,
                    "case_id": (item.result or {}).get("case_id"),
                }
                for item in session.scalars(query.order_by(Job.id).limit(limit))
            ]

    @app.get("/v1/assessments/{job_id}/review")
    def get_review(job_id: UUID, principal: Reader) -> dict[str, Any]:
        try:
            with Session(engine) as session:
                job = succeeded_assessment(session, job_id)
                review = session.get(AssessmentReview, job_id)
                if review and review.proposal_digest != digest(job.result):
                    raise ConflictError("review_proposal_integrity_mismatch")
                return {
                    "proposal": job.result,
                    "proposal_digest": digest(job.result),
                    "status": "resolved" if review else "pending",
                    "resolution": review_view(review, job) if review else None,
                }
        except KeyError:
            raise HTTPException(404, "assessment_not_found") from None
        except ConflictError as exc:
            raise HTTPException(409, str(exc)) from None

    @app.post("/v1/assessments/{job_id}/review", response_model=ReviewView, status_code=201)
    def post_review(
        job_id: UUID,
        body: ReviewRequest,
        response: Response,
        principal: Reviewer,
        key: Key,
    ) -> ReviewView:
        try:
            with Session(engine) as session, session.begin():
                result, replay = resolve(session, job_id, body, principal.subject, key)
        except KeyError:
            raise HTTPException(404, "assessment_not_found") from None
        except ConflictError as exc:
            raise HTTPException(409, str(exc)) from None
        if replay:
            response.status_code = 200
            response.headers["Idempotent-Replayed"] = "true"
        return result

    return app
