FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /gateway
COPY requirements.txt ./requirements.txt
RUN uv venv /opt/venv && uv pip install --python /opt/venv/bin/python --require-hashes -r requirements.txt
COPY gateway-src ./source
RUN uv pip install --python /opt/venv/bin/python --no-deps ./source \
    && mkdir /state && chown 10001:10001 /state
COPY config ./config
COPY gateway_start.py ./gateway_start.py
ENV PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["python", "gateway_start.py"]
