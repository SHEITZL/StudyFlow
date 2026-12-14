from tests.conftest import ADMIN, NORMAL


def test_user_management_requires_privileged_role(client, user_headers):
    assert client.get("/api/users", headers=user_headers).status_code == 403
    r = client.post("/api/users", json={"username": "EMEA\\X"}, headers=user_headers)
    assert r.status_code == 403


def test_create_user_and_reject_duplicate(client):
    r = client.post("/api/users", json={"username": "emea\\new", "display_name": "N", "role": "superuser"})
    assert r.status_code == 201
    assert r.json()["username"] == "EMEA\\NEW"
    assert client.post("/api/users", json={"username": "EMEA\\NEW"}).status_code == 409


def test_last_privileged_user_cannot_be_locked_out(client):
    me = client.get("/api/me").json()["user"]
    assert client.patch(f"/api/users/{me['id']}", json={"role": "user"}).status_code == 409
    assert client.patch(f"/api/users/{me['id']}", json={"active": False}).status_code == 409
    client.post("/api/users", json={"username": "EMEA\\SECOND", "role": "superuser"})
    assert client.patch(f"/api/users/{me['id']}", json={"role": "user"}).status_code == 200


def test_changes_are_audited_and_audit_is_admin_only(client, user_headers):
    created = client.post("/api/users", json={"username": "EMEA\\AUD"}).json()
    client.patch(f"/api/users/{created['id']}", json={"role": "superuser"})
    log = client.get("/api/audit", params={"entity_type": "user", "entity_id": created["id"]}).json()
    assert [e["action"] for e in log] == ["update", "create"]
    assert log[0]["old_value"]["role"] == "user" and log[0]["new_value"]["role"] == "superuser"
    assert log[0]["actor"] == ADMIN.upper()
    assert client.get("/api/audit", headers=user_headers).status_code == 403
