from alembic import context
from sqlalchemy import create_engine

from app import models  # noqa: F401  (registriert alle Tabellen)
from app.db import Base

config = context.config
target_metadata = Base.metadata


def run_migrations_online() -> None:
    engine = config.attributes.get("connection") or create_engine(config.get_main_option("sqlalchemy.url"))
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            user_module_prefix="app.db.",
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
