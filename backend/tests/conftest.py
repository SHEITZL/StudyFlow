import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ADMIN = "EMEA\\TESTADMIN"
NORMAL = "EMEA\\TESTUSER"


def make_settings(tmp_path, **overrides) -> Settings:
    base = dict(
        app_data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        auth_mode="dev",
        dev_user=ADMIN,
        initial_admins=ADMIN,
    )
    base.update(overrides)
    return Settings(_env_file=None, **base)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(make_settings(tmp_path))) as c:
        yield c


@pytest.fixture
def user_headers(client):
    """Legt einen normalen Benutzer an und liefert die Header, mit denen er auftritt."""
    r = client.post("/api/users", json={"username": NORMAL, "role": "user"})
    assert r.status_code == 201
    return {"X-Dev-User": NORMAL}
