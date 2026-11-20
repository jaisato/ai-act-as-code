from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AAC_", extra="ignore")

    environment: Literal["local", "test", "production"] = "local"
    db_host: str = "db"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "ai_act"
    db_user: str = "aac_runtime"
    db_password_file: Path = Path("/run/secrets/db_runtime_password")
    principals_file: Path = Path("/run/secrets/principals")
    worker_state_file: Path = Path("/tmp/aac-worker-id")  # noqa: S108 - container tmpfs
    worker_poll_seconds: float = Field(default=1, ge=0.1, le=30)
    job_lease_seconds: int = Field(default=30, ge=1, le=300)
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    llm_base_url: str | None = None
    llm_api_key_file: Path | None = None
    llm_alias: str = "p5-extract"
    llm_expected_backend: str | None = None
    llm_expected_model: str | None = None
    llm_weights_digest: str | None = None
    llm_metadata_url: str | None = None
    otel_base_url: str | None = None
    llm_timeout_seconds: int = Field(default=90, ge=1, le=180)

    @field_validator("llm_base_url", "llm_metadata_url", "otel_base_url", mode="before")
    @classmethod
    def http_origin(cls, value: str | None) -> str | None:
        from urllib.parse import urlsplit

        if value == "":
            return None
        if value is not None:
            parsed = urlsplit(value)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("an HTTP(S) endpoint without URL credentials is required")
        return value

    def database_url(self) -> URL:
        password = self.db_password_file.read_text().strip()
        if not password:
            raise ValueError("empty database credential")
        return URL.create(
            "postgresql+psycopg",
            username=self.db_user,
            password=password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )
