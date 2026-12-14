import pytest
from fastapi.testclient import TestClient

from app.auth.permissions import Actor, Decision, decide, is_allowed, matrix_for
from app.main import create_app
from tests.conftest import ADMIN, make_settings

ADMIN_A = Actor("A", "admin")
SUPER_A = Actor("S", "superuser")
USER_A = Actor("U", "user")


def test_template_creation_is_privileged_only():
    assert is_allowed("RM-02", ADMIN_A)
    assert is_allowed("RM-02", SUPER_A)
    assert not is_allowed("RM-02", USER_A)
    assert not is_allowed("RM-02", Actor("O", "user"), owner="O")


def test_status_change_needs_owner_or_privileged():
    assert is_allowed("RM-14", USER_A, owner="U")
    assert not is_allowed("RM-14", USER_A, owner="SOMEONE ELSE")
    assert not is_allowed("RM-14", USER_A)
    assert is_allowed("RM-14", ADMIN_A, owner="X")


def test_conditional_for_plain_users_on_orders():
    assert decide("RM-30", USER_A) is Decision.CONDITIONAL
    assert decide("RM-30", USER_A, owner="U") is Decision.YES
    assert decide("RM-30", ADMIN_A) is Decision.YES


def test_archive_after_one_year_only_privileged():
    assert is_allowed("RM-47", ADMIN_A)
    assert not is_allowed("RM-47", USER_A, owner="U")


def test_matrix_is_complete_and_well_formed():
    from app.auth.permissions import MATRIX

    assert len(MATRIX) == 52
    assert all(len(codes) == 3 and set(codes) <= set("JNB") for _, codes in MATRIX.values())
    assert set(matrix_for(USER_A)) == set(MATRIX)


def test_dev_default_user_is_admin(client):
    me = client.get("/api/me").json()
    assert me["user"]["username"] == ADMIN.upper()
    assert me["permissions"]["RM-52"] == "yes"


def test_unregistered_user_is_rejected(client):
    r = client.get("/api/me", headers={"X-Dev-User": "EMEA\\STRANGER"})
    assert r.status_code == 403
    assert r.json()["detail"] == "not_registered"


def test_inactive_user_is_rejected(client, user_headers):
    uid = next(u["id"] for u in client.get("/api/users").json() if u["username"] != ADMIN.upper())
    assert client.patch(f"/api/users/{uid}", json={"active": False}).status_code == 200
    assert client.get("/api/me", headers=user_headers).status_code == 403


def test_username_is_case_insensitive(client, user_headers):
    assert client.get("/api/me", headers={"X-Dev-User": "emea\\testuser"}).status_code == 200


@pytest.fixture
def prod_client(tmp_path):
    settings = make_settings(tmp_path, auth_mode="prod", auth_shared_secret="s3cret")
    with TestClient(create_app(settings)) as c:
        yield c


def test_prod_requires_gateway_secret(prod_client):
    assert prod_client.get("/api/me", headers={"X-Remote-User": ADMIN}).status_code == 401
    bad = {"X-Remote-User": ADMIN, "X-Gateway-Secret": "wrong"}
    assert prod_client.get("/api/me", headers=bad).status_code == 401


def test_prod_ignores_dev_user_header(prod_client):
    assert prod_client.get("/api/me", headers={"X-Dev-User": ADMIN}).status_code == 401


def test_prod_accepts_valid_gateway_identity(prod_client):
    ok = {"X-Remote-User": ADMIN, "X-Gateway-Secret": "s3cret", "X-Remote-Display-Name": "Test Admin"}
    r = prod_client.get("/api/me", headers=ok)
    assert r.status_code == 200
    assert r.json()["user"]["display_name"] == "Test Admin"


def test_prod_without_secret_refuses_to_start(tmp_path):
    with pytest.raises(RuntimeError):
        create_app(make_settings(tmp_path, auth_mode="prod", auth_shared_secret=""))
