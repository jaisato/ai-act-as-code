"""One-shot administrative bootstrap; admin credentials never reach app services."""

from pathlib import Path

import psycopg
from psycopg import sql

from ai_act.settings import Settings


def main() -> None:
    settings = Settings()
    try:
        with psycopg.connect(
            host=settings.db_host,
            port=settings.db_port,
            dbname=settings.db_name,
            user="postgres",
            password=Path("/run/secrets/db_admin_password").read_text().strip(),
            connect_timeout=5,
        ) as connection:
            if not connection.execute(
                "SELECT 1 FROM pg_roles WHERE rolname='aac_archiver'"
            ).fetchone():
                connection.execute(
                    sql.SQL(
                        "CREATE ROLE aac_archiver LOGIN NOSUPERUSER NOCREATEDB "
                        "NOCREATEROLE PASSWORD {}"
                    ).format(
                        sql.Literal(Path("/run/secrets/db_archiver_password").read_text().strip())
                    )
                )
            connection.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO aac_archiver").format(
                    sql.Identifier(settings.db_name)
                )
            )
            connection.execute("GRANT USAGE ON SCHEMA app TO aac_archiver")
    except Exception:
        raise SystemExit("archive_role_bootstrap_failed") from None
    print("Archive role available; no credentials displayed.")


if __name__ == "__main__":
    main()
