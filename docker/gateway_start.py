"""Isolated local InferaGate only; SQLite and schema creation are dev fixtures."""

import hashlib
from pathlib import Path

import uvicorn
from inferagate.db import ApiKey, ensure_schema, make_engine, make_session_factory
from inferagate.settings import Settings
from sqlalchemy import select

settings = Settings(_env_file=None)
engine = make_engine(settings.database_url)
ensure_schema(engine, auto_create=True)
key_hash = hashlib.sha256(
    Path("/run/secrets/inferagate_api_key").read_text().strip().encode()
).hexdigest()
with make_session_factory(engine)() as session:
    if session.scalar(select(ApiKey).where(ApiKey.key_hash == key_hash)) is None:
        session.add(
            ApiKey(
                key_hash=key_hash,
                name="ai-act-local",
                monthly_budget_eur=10,
                pii_mode="off",
                injection_mode="block",
            )
        )
        session.commit()
engine.dispose()
uvicorn.run("inferagate.app:create_app", factory=True, host="0.0.0.0", port=8000, access_log=False)  # noqa: S104 - internal Docker network
