import sys
from uuid import UUID

from sqlalchemy import func, select

from ai_act.db import WorkerHeartbeat, engine_for
from ai_act.settings import Settings


def main() -> None:
    settings = Settings()
    engine = engine_for(settings)
    try:
        worker_id = UUID(settings.worker_state_file.read_text().strip())
        with engine.connect() as connection:
            age = connection.scalar(
                select(
                    func.extract("epoch", func.clock_timestamp() - WorkerHeartbeat.observed_at)
                ).where(WorkerHeartbeat.worker_id == worker_id)
            )
        if age is None or not 0 <= float(age) < 20:
            sys.exit(1)
    except Exception:
        sys.exit(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
