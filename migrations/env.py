from alembic import context

from ai_act.db import Base, engine_for
from ai_act.settings import Settings

engine = engine_for(Settings())
try:
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            version_table_schema="app",
            include_schemas=True,
        )
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()
