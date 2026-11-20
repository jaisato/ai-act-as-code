FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS base
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable
COPY alembic.ini ./
COPY migrations ./migrations
ENV PATH="/app/.venv/bin:$PATH"

FROM base AS test
RUN uv sync --frozen --no-editable
COPY tests ./tests
COPY docs/controls.json ./docs/controls.json
COPY contracts ./contracts
USER 10001:10001
CMD ["pytest", "tests/integration", "-q", "-p", "no:cacheprovider"]

FROM base AS trainer
RUN uv sync --frozen --no-dev --group ml --no-editable
ENV OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
USER 10001:10001
CMD ["aac", "eval"]

FROM base AS runtime
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "ai_act.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers"]

FROM base AS analytics
RUN uv sync --frozen --no-dev --group analytics --no-editable
RUN mkdir /warehouse && chown 10001:10001 /warehouse
USER 10001:10001
CMD ["aac", "project-audit", "--help"]

FROM analytics AS analytics-test
USER root
RUN uv sync --frozen --group analytics --no-editable
COPY tests/analytics ./tests/analytics
USER 10001:10001
CMD ["pytest", "tests/analytics", "-q", "-p", "no:cacheprovider"]

FROM base AS dossier
RUN uv sync --frozen --no-dev --group dossier --no-editable
USER 10001:10001
CMD ["aac", "dossier-build", "--help"]

FROM dossier AS dossier-test
USER root
RUN uv sync --frozen --group dossier --no-editable
COPY tests/dossier ./tests/dossier
USER 10001:10001
CMD ["pytest", "tests/dossier", "-q", "-p", "no:cacheprovider"]

FROM openpolicyagent/opa:1.10.1-static@sha256:e1f196b5316301785d5251543c9d0f3f6c83ce6ac23263b494730427fa80e248 AS opa

FROM dossier AS release-tools
COPY --from=opa /opa /usr/local/bin/opa
COPY policy/release.rego docs/controls.json /app/release-policy/
USER 10001:10001
CMD ["aac", "gate-release", "--help"]

FROM release-tools AS release-test
USER root
RUN uv sync --frozen --group dossier --no-editable
COPY tests/release ./tests/release
USER 10001:10001
CMD ["pytest", "tests/release", "-q", "-p", "no:cacheprovider"]
