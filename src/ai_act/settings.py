from pathlib import Path
from typing import Literal

from pydantic import Field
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
