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
        json={"name": "Linearity", "id_prefix": "LIN", "start_condition": "per_run", "parameters": STANDARD_PARAMETERS},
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
    def post(params, name="T"):
        return client.post("/api/templates", json={"name": name, "parameters": params})

    base = {"key": "k", "label": "K", "datatype": "int"}
    assert post([base, base]).status_code == 422  # doppelter Schlüssel
    assert post([{**base, "datatype": "choice"}]).status_code == 422  # Auswahl ohne Werte
    assert post([{**base, "default_value": "abc"}]).status_code == 422  # Standardwert passt nicht
    assert post([{**base, "effect": "general_buffer_pct"}]).status_code == 422  # Wirkung braucht decimal
    dec = {"key": "a", "label": "A", "datatype": "decimal", "effect": "general_buffer_pct"}
    assert post([dec, {**dec, "key": "b"}]).status_code == 422  # Wirkung doppelt
    assert post([{**base, "key": "Bad Key"}]).status_code == 422
    rl = {"key": "rl", "label": "RL", "datatype": "choice", "effect": "rounding_level"}
    assert post([{**rl, "choices": ["study", "studie"]}]).status_code == 422  # unbekannter Wert für die Wirkung
    assert post([{**rl, "choices": ["study", "study"]}]).status_code == 422  # doppelt
    assert post([{**base, "datatype": "choice", "choices": ["a", " "]}]).status_code == 422  # leer
    assert post([{**rl, "choices": ["study", "block"], "default_value": "block"}], name="T2").status_code == 201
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


def test_saving_a_run_plan_keeps_existing_template_parameters(client, template):
    url = f"/api/templates/{template['id']}"
    body = {**template, "run_plan": [RUN]}
    response = client.put(url, json=body)
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["parameters"] == template["parameters"]
    assert updated["run_plan"][0]["run_id"] == "R1"
    assert updated["version"] == template["version"] + 1


def test_deleted_template_is_hidden_but_kept(client, template):
    assert client.delete(f"/api/templates/{template['id']}").status_code == 204
    assert client.get("/api/templates").json() == []
    assert len(client.get("/api/templates", params={"include_inactive": True}).json()) == 1
    assert client.post("/api/studies", json={"code": "S", "template_id": template["id"]}).status_code == 422


# --- Studien ---------------------------------------------------------------------------


def test_new_study_is_a_draft_with_defaults_and_open_issues(client, template):
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    assert s["status"] == "draft" and s["version"] == 1 and s["owner"] == ADMIN.upper()
    assert s["runs"] == []
    assert s["parameters"]["general_buffer_pct"] == 0.0  # Standardwert 0 ist ein Wert
    assert s["parameters"]["sample_diluent_ul"] is None
    codes = {i["code"] for i in s["issues"]}
    assert {"general.assay_missing", "general.group_missing", "general.planned_start_missing", "runs.none"} <= codes
    assert {"ref": "sample_diluent_ul", "field": "", "code": "param.missing"} in s["issues"]
    assert client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).status_code == 409


def test_study_copies_template_run_plan_and_edits_it_independently(client, refs, user_headers):
    plan = [RUN, {"run_id": "R2", "block_id": "B1", "plan_lot": "Lot 2", "samples": 0}]
    template_body = {"name": "Linearity", "id_prefix": "LIN", "run_plan": plan}
    response = client.post("/api/templates", json=template_body)
    assert response.status_code == 201, response.text
    template = response.json()
    template_url = f"/api/templates/{template['id']}"
    saved_plan = template["run_plan"]
    assert [run["run_id"] for run in saved_plan] == ["R1", "R2"]

    body = {"template_id": template["id"], "assay_id": refs[0]["id"]}
    response = client.post("/api/studies", json=body, headers=user_headers)
    assert response.status_code == 201, response.text
    study = response.json()
    study_url = f"/api/studies/{study['id']}"
    assert [{k: v for k, v in run.items() if k != "id"} for run in study["runs"]] == saved_plan
    assert study["totals"]["samples"] == 20
    assert client.get(f"{study_url}/versions/1").json()["snapshot"]["runs"] == saved_plan

    edited = full_update(study, refs, runs=[{**study["runs"][0], "samples": 17}], parameters={})
    response = client.put(study_url, json=edited, headers=user_headers)
    assert response.status_code == 200, response.text
    assert [(r["run_id"], r["samples"]) for r in response.json()["runs"]] == [("R1", 17)]
    assert client.get(template_url).json()["run_plan"] == saved_plan

    legacy_update = {"name": "Linearität", "id_prefix": "LIN"}
    assert client.put(template_url, json=legacy_update).json()["run_plan"] == saved_plan
    bad_update = {**legacy_update, "run_plan": [{"run_id": "R1", "samples": -1}]}
    assert client.put(template_url, json=bad_update).status_code == 422
    assert client.put(template_url, json={**legacy_update, "run_plan": []}).json()["run_plan"] == []
    assert client.post("/api/studies", json=body, headers=user_headers).json()["runs"] == []
    assert client.get(study_url).json()["runs"][0]["samples"] == 17


def test_study_keeps_run_groups_across_creation_edit_and_copy(client, template, refs):
    plan = [
        {**RUN, "run_group_id": "G1"},
        {**RUN, "run_id": "R2", "run_group_id": "G1", "timepoint": "T1"},
    ]
    template_url = f"/api/templates/{template['id']}"
    assert client.put(template_url, json={**template, "run_plan": plan}).status_code == 200
    study = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    study_url = f"/api/studies/{study['id']}"
    assert [r["run_group_id"] for r in study["runs"]] == ["G1", "G1"]
    assert study["totals"]["samples"] == 40

    plan[1] = {**plan[1], "run_group_id": "G2", "samples": 12}
    response = client.put(study_url, json=full_update(study, refs, runs=plan))
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["totals"]["samples"] == 44
    copied = client.post(f"{study_url}/copy", json={"code": "S2"}).json()
    for data in (saved, client.get(study_url).json(), copied):
        assert [(r["run_id"], r["run_group_id"], r["timepoint"]) for r in data["runs"]] == [
            ("R1", "G1", "T0"), ("R2", "G2", "T1"),
        ]
    assert [r["run_group_id"] for r in client.get(template_url).json()["run_plan"]] == ["G1", "G1"]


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
    body = {"template_id": template["id"], "assay_id": refs[0]["id"]}
    s = client.post("/api/studies", json=body, headers=user_headers).json()
    assert s["owner"] == NORMAL.upper() and s["code"] == "LIN-70-001"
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

    copy = client.post(f"/api/studies/{s['id']}/copy", json={}, headers=user_headers).json()
    assert copy["code"] == "LIN-70-001"
    assert copy["status"] == "draft" and copy["owner"] == NORMAL.upper() and copy["version"] == 1
    assert copy["totals"]["total"] == 40 and copy["issues"] == []

    client.put(
        f"/api/studies/{copy['id']}",
        json=full_update(copy, refs, runs=[{**RUN, "samples": 1}]),
        headers=user_headers,
    )
    assert client.get(f"/api/studies/{s['id']}").json()["totals"]["samples"] == 20
    assert client.post(f"/api/studies/{s['id']}/copy", json={"code": copy["code"]}).status_code == 409


def test_study_code_is_generated_per_template_and_assay(client, template, refs, user_headers):
    assay, _ = refs
    other = client.post("/api/assays", json={"code": "Ab-2"}).json()
    preview = client.get("/api/studies/next-code", params={"template_id": template["id"], "assay_id": assay["id"]})
    assert preview.json() == {"code": "LIN-70-001"}

    def create(assay_id, **extra):
        return client.post("/api/studies", json={"template_id": template["id"], "assay_id": assay_id, **extra}, headers=user_headers)

    first = create(assay["id"]).json()
    assert [first["code"], create(assay["id"]).json()["code"], create(other["id"]).json()["code"]] == [
        "LIN-70-001", "LIN-70-002", "LIN-Ab2-001",
    ]
    # Gelöschte Studien behalten ihre Nummer
    client.delete(f"/api/studies/{first['id']}")
    assert create(assay["id"]).json()["code"] == "LIN-70-003"

    assert create(None).status_code == 422  # ohne Test keine ID
    assert create(assay["id"], code="EIGEN-1").status_code == 403  # nur Admin/Superuser
    assert client.post("/api/studies", json={"template_id": template["id"], "code": "EIGEN-1"}).json()["code"] == "EIGEN-1"

    bare = client.post("/api/templates", json={"name": "Ohne Kürzel"}).json()
    r = client.post("/api/studies", json={"template_id": bare["id"], "assay_id": assay["id"]}, headers=user_headers)
    assert r.status_code == 422 and "ID-Kürzel" in r.json()["detail"]


def test_template_prefix_is_unique_and_suggested(client, template):
    assert template["run_defaults"] == {"calib_points": 12, "calib_replicates": 2, "cc_replicates": 2}
    custom = {"name": "Eigene", "run_defaults": {"calib_points": 6}}
    assert client.post("/api/templates", json=custom).json()["run_defaults"] == {"calib_points": 6}
    assert client.post("/api/templates", json={"name": "Falsch", "run_defaults": {"run_id": 1}}).status_code == 422
    study = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    assert study["template"]["run_defaults"]["calib_points"] == 12
    clash = client.post("/api/templates", json={"name": "Andere", "id_prefix": "LIN"})
    assert clash.status_code == 409
    assert client.post("/api/templates", json={"name": "Klein", "id_prefix": "lin"}).status_code == 422
    assert client.get("/api/templates/suggest-prefix", params={"name": "Linearity LP2"}).json() == {"id_prefix": "LINELP2"}
    assert client.put(f"/api/templates/{template['id']}", json={"name": "Linearity", "id_prefix": "LIN"}).status_code == 200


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


def test_changed_assay_set_is_applied_only_to_selected_running_studies(client, template, refs, user_headers):
    assay, _ = refs
    def art(no):
        body = {"article_no": no, "name": no, "material_unit": "Flasche", "consumption_per_material_unit": 100}
        return client.post("/api/articles", json=body).json()
    well_a, well_b, stop, conj = art("W-A"), art("W-B"), art("STOP"), art("CONJ")
    aset = client.post("/api/assay-sets", json={
        "code": "70_L", "assay_id": assay["id"], "device_type": "Phadia 2.0",
        "items": [{"role": "well", "article_id": well_a["id"]}, {"role": "stop_solution", "article_id": stop["id"]}],
    }).json()
    mats = [
        {"article_id": well_a["id"], "role": "well", "device_type": "Phadia 2.0", "material_buffer_pct": 10},
        {"article_id": stop["id"], "role": "stop_solution", "device_type": "Phadia 2.0"},
    ]
    studies = {}
    for code in ("S1", "S2"):
        s = client.post("/api/studies", json={"code": code, "template_id": template["id"]}).json()
        assert client.put(f"/api/studies/{s['id']}", json=full_update(s, refs, materials=mats)).status_code == 200
        studies[code] = s["id"]
    client.post(f"/api/studies/{studies['S2']}/status", json={"to": "design_done", "confirm": True})
    delivery = {"delivered_on": "2026-12-01", "lines": [
        {"article_id": well_a["id"], "lot_fr": "L1", "expiry_date": "2030-01-01", "quantity": 3, "unit": "Flasche"},
    ]}
    assert client.post("/api/deliveries", json=delivery).status_code == 201
    batch = client.get("/api/stock/batches").json()[0]
    assign = {"batch_id": batch["id"], "study_id": studies["S2"], "plan_lot": "Lot 1", "device_type": "Phadia 2.0", "units": 2}
    assert client.post("/api/stock/assign", json=assign).status_code == 201
    other = client.post("/api/studies", json={"code": "S3", "template_id": template["id"]}).json()  # hat das neue Well schon
    client.put(f"/api/studies/{other['id']}", json=full_update(other, refs, materials=[{**mats[0], "article_id": well_b["id"]}]))

    items = [{"role": "well", "article_id": well_b["id"]}, {"role": "conjugate", "article_id": conj["id"]}]
    changes = client.patch(f"/api/assay-sets/{aset['id']}", json={"items": items, "reason": "Neues Well"}).json()["changes"]
    assert {c["role"] for c in changes} == {"well", "conjugate", "stop_solution"}

    impact = client.post(f"/api/assay-sets/{aset['id']}/impact", json={"changes": changes}).json()
    assert [(x["code"], sorted(x["roles"])) for x in impact] == [
        ("S1", ["conjugate", "stop_solution", "well"]), ("S2", ["conjugate", "stop_solution", "well"]), ("S3", ["conjugate"]),
    ]
    assert impact[0]["conflicts"] == {"open_order_lines": 0, "assigned_units": 0.0, "consumed_units": 0.0}
    assert impact[1]["conflicts"]["assigned_units"] == 2.0  # zugeordneter Bestand des alten Wells

    url = f"/api/assay-sets/{aset['id']}/propagate"
    body = {"changes": changes, "study_ids": [studies["S1"]], "reason": "Lieferant gewechselt"}
    assert client.post(url, json=body, headers=user_headers).status_code == 403
    r = client.post(url, json=body).json()
    assert r["updated"] == ["S1"]

    s1 = client.get(f"/api/studies/{studies['S1']}").json()
    got = sorted((m["role"], m["article_id"], m["material_buffer_pct"]) for m in s1["materials"])
    assert got == [("conjugate", conj["id"], 0), ("well", well_b["id"], 10)]  # Buffer des ersetzten Wells bleibt
    assert s1["version"] == 3
    versions = client.get(f"/api/studies/{studies['S1']}/versions").json()
    assert versions[0]["reason"] == "Reagenzienkombination 70_L v2: Lieferant gewechselt"
    s2 = client.get(f"/api/studies/{studies['S2']}").json()
    assert {m["article_id"] for m in s2["materials"]} == {well_a["id"], stop["id"]}  # nicht ausgewählt
    assert client.post(url, json=body).status_code == 422  # S1 ist nicht mehr betroffen

    stale = [{**changes[0], "new_article_id": well_a["id"]}]
    assert client.post(f"/api/assay-sets/{aset['id']}/impact", json={"changes": stale}).status_code == 422


def test_test_change_proposal_and_material_warning(client, template, refs):
    assay70, _ = refs
    assay71 = client.post("/api/assays", json={"code": "71"}).json()
    def art(no):
        return client.post("/api/articles", json={"article_no": no, "name": no, "material_unit": "Flasche"}).json()
    w70, w71, dev = art("W70"), art("W71"), art("DEV")
    for code, assay, well in (("70_L", assay70, w70), ("71_L", assay71, w71)):
        client.post("/api/assay-sets", json={
            "code": code, "assay_id": assay["id"], "device_type": "Phadia 2.0",
            "items": [{"role": "well", "article_id": well["id"]}, {"role": "development", "article_id": dev["id"]}],
        })
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    mats = [
        {"article_id": w70["id"], "role": "well", "device_type": "Phadia 2.0"},
        {"article_id": dev["id"], "role": "development", "device_type": "Phadia 2.0"},
    ]
    client.put(f"/api/studies/{s['id']}", json=full_update(s, refs, materials=mats))

    # Vorschlag folgt dem noch nicht gespeicherten Test
    url = f"/api/studies/{s['id']}/material-proposal"
    assert [x["code"] for x in client.get(url).json()[0]["sets"]] == ["70_L"]
    assert [x["code"] for x in client.get(url, params={"assay_id": assay71["id"], "device_types": "Phadia 2.0"}).json()[0]["sets"]] == ["71_L"]
    assert client.get(f"/api/studies/{s['id']}").json()["warnings"] == []

    # Test gewechselt, Reagenzien nicht: Hinweis nur für das Well des alten Tests, nicht für gemeinsame Reagenzien
    changed = client.put(f"/api/studies/{s['id']}", json=full_update(s, refs, assay_id=assay71["id"], materials=mats)).json()
    assert changed["warnings"] == [{"code": "material.other_assay", "ref": "W70 (Phadia 2.0)", "field": ""}]
    assert not any(i["code"] == "material.other_assay" for i in changed["issues"])  # blockiert nichts

    conflicts = client.post(f"/api/studies/{s['id']}/material-conflicts", json={"items": [{"device_type": "Phadia 2.0", "article_id": w70["id"]}]})
    assert conflicts.json() == [{"device_type": "Phadia 2.0", "article_id": w70["id"], "conflicts": {"open_order_lines": 0, "assigned_units": 0.0, "consumed_units": 0.0}}]


def test_stock_summary_can_be_filtered_by_study_group(client, template, refs):
    assay, group = refs
    other = client.post("/api/groups", json={"code": "STAB"}).json()
    well = client.post("/api/articles", json={"article_no": "W", "name": "W", "material_unit": "Flasche"}).json()
    mats = [{"article_id": well["id"], "role": "well", "device_type": "Phadia 2.0"}]
    s = client.post("/api/studies", json={"code": "S1", "template_id": template["id"]}).json()
    client.put(f"/api/studies/{s['id']}", json=full_update(s, refs, materials=mats))
    client.post(f"/api/studies/{s['id']}/status", json={"to": "design_done", "confirm": True})
    lines = [{"article_id": well["id"], "lot_fr": lot, "expiry_date": "2030-01-01", "quantity": 2, "unit": "Flasche"} for lot in ("L1", "L2")]
    client.post("/api/deliveries", json={"delivered_on": "2026-12-01", "lines": lines})
    batch = next(b for b in client.get("/api/stock/batches").json() if "L1" in b["label"])
    assign = {"batch_id": batch["id"], "study_id": s["id"], "plan_lot": "Lot 1", "device_type": "Phadia 2.0", "units": 1}
    assert client.post("/api/stock/assign", json=assign).status_code == 201

    summary = lambda **p: client.get("/api/stock/summary", params=p).json()["batches"]  # noqa: E731
    assert (summary(), summary(group_id=group["id"]), summary(group_id=other["id"])) == (2, 1, 0)
    assert client.get("/api/open-assignments", params={"group_id": other["id"]}).json()["kpis"]["open_rows"] == 0
