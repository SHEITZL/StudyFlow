from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from app.db import Base, make_engine
from app.migrate import upgrade


def test_migrations_create_exactly_the_model_schema(tmp_path):
    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    upgrade(url)
    upgrade(url)  # wiederholbar
    engine = make_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []
    assert {"studies", "study_materials", "study_runs", "alembic_version"} <= set(inspect(engine).get_table_names())
