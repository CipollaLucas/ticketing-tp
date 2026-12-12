"""Independent Recommendations schema migration runner."""

from sqlalchemy import create_engine, pool

from alembic import context
from recommendations_service.settings import settings

config = context.config
# Tests inject a disposable database through ``config.attributes``; otherwise use the settings.
database_url = config.attributes.get("url") or settings.database_url
if context.is_offline_mode():
    context.configure(url=database_url, target_metadata=None, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url, poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=None)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
