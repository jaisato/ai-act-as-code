import hashlib
import json
import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

from ai_act.api import create_app
from ai_act.db import engine_for
from ai_act.settings import Settings

pytestmark = pytest.mark.integration


@pytest.fixture
def settings() -> Settings:
    settings = Settings()
    if settings.environment != "test" or not settings.db_name.startswith("aac_test_"):
        pytest.fail(
            "Integration tests require a disposable aac_test_* database and test environment"
        )
    return settings


@pytest.fixture
def engine(settings: Settings) -> Iterator[Engine]:
    owner = engine_for(
        settings.model_copy(
            update={
                "db_user": "aac_migrator",
                "db_password_file": Path("/run/secrets/db_migrator_password"),
            }
        )
    )
    # Called only in the disposable test stack, with the background worker stopped.
    with owner.begin() as connection:
        connection.execute(
            text("TRUNCATE app.domain_events, app.jobs, app.systems, app.worker_heartbeats CASCADE")
        )
    owner.dispose()
    runtime = engine_for(settings)
    yield runtime
    runtime.dispose()
    with owner.begin() as connection:
        connection.execute(
            text("TRUNCATE app.domain_events, app.jobs, app.systems, app.worker_heartbeats CASCADE")
        )
    owner.dispose()


@pytest.fixture
def tokens() -> dict[str, str]:
    return {role: secrets.token_urlsafe(32) for role in ("operator", "reviewer", "auditor")}


@pytest.fixture
def client(
    settings: Settings, engine: Engine, tmp_path: Path, tokens: dict[str, str]
) -> Iterator[TestClient]:
    file = tmp_path / "principals.json"
    file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "principals": [
                    {
                        "subject": "test-" + role,
                        "roles": [role],
                        "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                    }
                    for role, token in tokens.items()
                ],
            }
        )
    )
    with TestClient(
        create_app(settings.model_copy(update={"principals_file": file}))
    ) as app_client:
        yield app_client
