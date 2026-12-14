import pytest

from app.domain.templates import STANDARD_PARAMETERS
from tests.conftest import ADMIN, NORMAL

OTHER = "EMEA\\OTHERUSER"

RUN = dict(
    run_id="R1", timepoint="T0", instrument="I1", device_type="Phadia 2.0",
    samples=10, sample_replicates=2, pos_controls=1, pos_replicates=2, neg_controls=1, neg_replicates=2,
    calib_curves=1, calib_points=6, calib_replicates=2, curve_controls=2, cc_replicates=2,
)


@pytest.fixture
def template(client):
    r = client.post(
        "/api/templates",
        json={"name": "Linearity", "start_condition": "per_run", "parameters": STANDARD_PARAMETERS},
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def refs(client):
    assay = client.post("/api/assays", json={"code": "70"}).json()
    group = client.post("/api/groups", json={"code": "VER"}).json()
    return assay, group


def full_update(study, refs, **over):
    assay, group = refs
    params = {"general_buffer_pct": 50, "sample_diluent_ul": 1000, "rounding_level": "study", "round_to": "package"}
    body = dict(
        assay_id=assay["id"], group_id=group["id"], owner=study["owner"], planned_start="2027-03-01",
        comment="", parameters=params, runs=[RUN],
    )
    body.update(over)
    return body


# --- Vorlagen ---------------------------------------------------------------------


def test_template_permissions(client, user_headers):
    body = {"name": "X", "parameters": []}
    assert client.get("/api/templates", headers=user_headers).status_code == 200
    assert client.post("/api/templates", json=body, headers=user_headers).status_code == 403


def test_template_parameter_validation(client):
    def post(params):
        return client.post("/api/templates", json={"name": "T", "parameters": params})

    base = {"key": "k", "label": "K", "datatype": "int"}
    assert post([base, base]).status_code == 422  # doppelter Schlüssel
    assert post([{**base, "datatype": "choice"}]).status_code == 422  # Auswahl ohne Werte
    assert post([{**base, "default_value": "abc"}]).status_code == 422  # Standardwert passt nicht
    assert post([{**base, "effect": "general_buffer_pct"}]).status_code == 422  # Wirkung braucht decimal
    dec = {"key": "a", "label": "A", "datatype": "decimal", "effect": "general_buffer_pct"}
    assert post([dec, {**dec, "key": "b"}]).status_code == 422  # Wirkung doppelt
    assert post([{**base, "key": "Bad Key"}]).status_code == 422
    assert post([dec]).status_code == 201


def test_template_update_bumps_version_and_does_not_touch_existing_studies(client, template, refs):
    study = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    assert study["template"]["version"] == 1 and len(study["template"]["parameters"]) == 4

    updated = client.put(
        f"/api/templates/{template['id']}",
        json={"name": "Linearity", "parameters": [{"key": "only", "label": "Only", "datatype": "text"}]},
    ).json()
    assert updated["version"] == 2

    again = client.get(f"/api/studies/{study['id']}").json()
    assert again["template"]["version"] == 1 and len(again["template"]["parameters"]) == 4


def test_deleted_template_is_hidden_but_kept(client, template):
    assert client.delete(f"/api/templates/{template['id']}").status_code == 204
    assert client.get("/api/templates").json() == []
    assert len(client.get("/api/templates", params={"include_inactive": True}).json()) == 1
    assert client.post("/api/studies", json={"code": "S", "template_id": template["id"]}).status_code == 422


# --- Studien ---------------------------------------------------------------------------


def test_new_study_is_a_draft_with_defaults_and_open_issues(client, template):
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    assert s["status"] == "draft" and s["version"] == 1 and s["owner"] == ADMIN.upper()
    assert s["parameters"]["general_buffer_pct"] == 0.0  # Standardwert 0 ist ein Wert
    assert s["parameters"]["sample_diluent_ul"] is None
    codes = {i["code"] for i in s["issues"]}
    assert {"general.assay_missing", "general.group_missing", "general.planned_start_missing", "runs.none"} <= codes
    assert {"ref": "sample_diluent_ul", "field": "", "code": "param.missing"} in s["issues"]
    assert client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).status_code == 409


def test_design_update_totals_and_versioning(client, template, refs):
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    updated = client.put(f"/api/studies/{s['id']}", json=full_update(s, refs)).json()
    assert updated["issues"] == []
    assert updated["totals"] == {
        "samples": 20, "positive_controls": 2, "negative_controls": 2, "calibrator": 12, "curve_controls": 4, "total": 40,
    }
    assert updated["version"] == 2

    # Unveränderte Daten erzeugen keine neue Version
    same = client.put(f"/api/studies/{s['id']}", json=full_update(s, refs)).json()
    assert same["version"] == 2

    changed = client.put(f"/api/studies/{s['id']}", json=full_update(s, refs, comment="x", reason="Korrektur")).json()
    assert changed["version"] == 3
    versions = client.get(f"/api/studies/{s['id']}/versions").json()
    assert [v["version"] for v in versions] == [3, 2, 1]
    assert versions[0]["reason"] == "Korrektur"
    old = client.get(f"/api/studies/{s['id']}/versions/2").json()["snapshot"]
    assert old["comment"] == "" and len(old["runs"]) == 1


def test_draft_accepts_incomplete_design_but_rejects_malformed_values(client, template, refs):
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    partial = full_update(s, refs, runs=[{"run_id": "R1", "samples": 5}], parameters={})
    r = client.put(f"/api/studies/{s['id']}", json=partial)
    assert r.status_code == 200
    assert any(i["code"] == "run.field_missing" and i["field"] == "sample_replicates" for i in r.json()["issues"])
    bad = full_update(s, refs, parameters={"general_buffer_pct": "viel"})
    assert client.put(f"/api/studies/{s['id']}", json=bad).status_code == 422
    unknown = full_update(s, refs, parameters={"nope": 1})
    assert client.put(f"/api/studies/{s['id']}", json=unknown).status_code == 422
    negative = full_update(s, refs, runs=[{**RUN, "samples": -1}])
    assert client.put(f"/api/studies/{s['id']}", json=negative).status_code == 422
    unknown_owner = full_update(s, refs, owner="EMEA\\NOBODY")
    assert client.put(f"/api/studies/{s['id']}", json=unknown_owner).status_code == 422


def test_status_flow_needs_confirmation_and_complete_design(client, template, refs):
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    url = f"/api/studies/{s['id']}/status"
    r = client.post(url, json={"to": "design_done", "confirm": True})
    assert r.status_code == 422 and r.json()["detail"]["issues"]

    client.put(f"/api/studies/{s['id']}", json=full_update(s, refs))
    assert client.post(url, json={"to": "design_done"}).status_code == 422  # ohne Bestätigung
    done = client.post(url, json={"to": "design_done", "confirm": True}).json()
    assert done["status"] == "design_done" and done["version"] == 2
    assert client.post(url, json={"to": "materials_available", "confirm": True}).status_code == 409  # Systemübergang

    history = client.get(f"/api/studies/{s['id']}/status-history").json()
    assert [(h["from"], h["to"], h["study_version"]) for h in history] == [("draft", "design_done", 2), (None, "draft", 1)]
    back = client.post(url, json={"to": "draft", "confirm": True}).json()
    assert back["status"] == "draft"


def test_closed_design_stays_complete_and_only_privileged_may_change_it(client, template, refs):
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    client.put(f"/api/studies/{s['id']}", json=full_update(s, refs))
    client.post(f"/api/studies/{s['id']}/status", json={"to": "design_done", "confirm": True})

    incomplete = full_update(s, refs, runs=[{"run_id": "R1"}])
    r = client.put(f"/api/studies/{s['id']}", json=incomplete)
    assert r.status_code == 422 and r.json()["detail"]["issues"]
    assert client.get(f"/api/studies/{s['id']}").json()["version"] == 2

    ok = client.put(f"/api/studies/{s['id']}", json=full_update(s, refs, comment="nachträglich"))
    assert ok.status_code == 200 and ok.json()["version"] == 3


def test_status_and_closed_edit_rights_follow_study_owner(client, template, refs, user_headers):
    client.post("/api/users", json={"username": OTHER})
    # Der normale Benutzer legt die Studie an und ist damit Study Owner
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}, headers=user_headers).json()
    assert s["owner"] == NORMAL.upper()
    client.put(f"/api/studies/{s['id']}", json=full_update(s, refs), headers=user_headers)

    stranger = {"X-Dev-User": OTHER}
    url = f"/api/studies/{s['id']}/status"
    assert client.post(url, json={"to": "design_done", "confirm": True}, headers=stranger).status_code == 403
    assert client.get(f"/api/studies/{s['id']}", headers=stranger).json()["actions"]["status_transitions"] == []
    owner_view = client.get(f"/api/studies/{s['id']}", headers=user_headers).json()["actions"]
    assert [t["to"] for t in owner_view["status_transitions"]] == ["design_done"]
    assert client.post(url, json={"to": "design_done", "confirm": True}, headers=user_headers).status_code == 200

    # Abgeschlossenes Design: nur Admin/Superuser (RM-12), auch nicht der Owner
    r = client.put(f"/api/studies/{s['id']}", json=full_update(s, refs, comment="x"), headers=user_headers)
    assert r.status_code == 403
    assert client.get(f"/api/studies/{s['id']}", headers=user_headers).json()["actions"]["can_edit"] is False
    assert client.put(f"/api/studies/{s['id']}", json=full_update(s, refs, comment="x")).status_code == 200


def test_owner_change_and_assignment_by_others(client, template, user_headers):
    s = client.post(
        "/api/studies", json={"code": "S1", "template_id": template["id"], "owner": NORMAL}
    ).json()
    assert s["owner"] == NORMAL.upper()
    assert client.post(
        "/api/studies", json={"code": "S2", "template_id": template["id"], "owner": "EMEA\\NOBODY"}
    ).status_code == 422


def test_copy_creates_independent_draft_owned_by_copier(client, template, refs, user_headers):
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    client.put(f"/api/studies/{s['id']}", json=full_update(s, refs))
    client.post(f"/api/studies/{s['id']}/status", json={"to": "design_done", "confirm": True})

    copy = client.post(f"/api/studies/{s['id']}/copy", json={"code": "S2"}, headers=user_headers).json()
    assert copy["status"] == "draft" and copy["owner"] == NORMAL.upper() and copy["version"] == 1
    assert copy["totals"]["total"] == 40 and copy["issues"] == []

    client.put(
        f"/api/studies/{copy['id']}",
        json=full_update(copy, refs, runs=[{**RUN, "samples": 1}]),
        headers=user_headers,
    )
    assert client.get(f"/api/studies/{s['id']}").json()["totals"]["samples"] == 20
    assert client.post(f"/api/studies/{s['id']}/copy", json={"code": "S2"}).status_code == 409


def test_delete_hides_study_and_is_audited(client, template, user_headers):
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    assert client.delete(f"/api/studies/{s['id']}", headers=user_headers).status_code == 204
    assert client.get(f"/api/studies/{s['id']}").status_code == 404
    assert client.get("/api/studies").json() == []
    actions = [e["action"] for e in client.get("/api/audit", params={"entity_type": "study"}).json()]
    assert actions[0] == "delete"


def test_version_history_is_privileged_only_but_status_history_is_open(client, template, user_headers):
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    assert client.get(f"/api/studies/{s['id']}/versions", headers=user_headers).status_code == 403
    assert client.get(f"/api/studies/{s['id']}/status-history", headers=user_headers).status_code == 200


def test_study_list_filters(client, template, refs):
    assay, group = refs
    client.post("/api/studies", json={"code": "ALPHA", "template_id": template["id"], "group_id": group["id"]})
    client.post("/api/studies", json={"code": "BETA", "template_id": template["id"]})
    assert [s["code"] for s in client.get("/api/studies", params={"q": "alp"}).json()] == ["ALPHA"]
    assert [s["code"] for s in client.get("/api/studies", params={"group_id": group["id"]}).json()] == ["ALPHA"]
    assert len(client.get("/api/studies", params={"status": "draft"}).json()) == 2
    assert client.get("/api/studies", params={"status": "done"}).json() == []
