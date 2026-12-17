import pytest

ARTICLE = {
    "article_no": "34-2337-11",
    "name": "Stop Solution",
    "category": "System",
    "platform": "Phadia 2.0",
    "material_unit": "Bottle",
    "consumption_per_material_unit": 13000,
    "material_units_per_package": 1,
}


def _article(client, **over):
    r = client.post("/api/articles", json={**ARTICLE, **over})
    assert r.status_code == 201, r.text
    return r.json()


def test_article_roundtrip_keeps_decimals_as_numbers(client):
    a = _article(client, consumption_per_material_unit="0.5", material_units_per_package=4)
    assert a["consumption_per_material_unit"] == 0.5
    assert a["material_units_per_package"] == 4
    got = client.get("/api/articles", params={"q": "stop"}).json()
    assert [x["article_no"] for x in got] == ["34-2337-11"]


def test_article_rejects_duplicates_and_nonpositive_factors(client):
    _article(client)
    assert client.post("/api/articles", json=ARTICLE).status_code == 409
    bad = client.post("/api/articles", json={**ARTICLE, "article_no": "X", "consumption_per_material_unit": 0})
    assert bad.status_code == 422


def test_article_update_and_inactive_hidden_by_default(client):
    a = _article(client)
    r = client.patch(f"/api/articles/{a['id']}", json={"lead_time_days": 21, "active": False})
    assert r.status_code == 200 and r.json()["lead_time_days"] == 21
    assert client.get("/api/articles").json() == []
    assert len(client.get("/api/articles", params={"include_inactive": True}).json()) == 1


def test_master_data_is_readable_but_not_writable_for_users(client, user_headers):
    _article(client)
    assert len(client.get("/api/articles", headers=user_headers).json()) == 1
    assert client.post("/api/articles", json={**ARTICLE, "article_no": "Z"}, headers=user_headers).status_code == 403
    assert client.post("/api/groups", json={"code": "VER"}, headers=user_headers).status_code == 403
    assert client.post("/api/assays", json={"code": "70"}, headers=user_headers).status_code == 403
    assert client.post("/api/consumption-rules", json={}, headers=user_headers).status_code == 403


def test_assay_set_with_items_and_replacement(client):
    assay = client.post("/api/assays", json={"code": "70", "name": "RNP70"}).json()
    well = _article(client, article_no="16-6611-01", name="RNP70 Well")
    stop = _article(client)
    body = {
        "code": "70_L",
        "assay_id": assay["id"],
        "device_type": "Phadia 2.0",
        "items": [{"role": "well", "article_id": well["id"]}, {"role": "stop_solution", "article_id": stop["id"]}],
    }
    s = client.post("/api/assay-sets", json=body).json()
    assert s["assay_code"] == "70"
    assert {(i["role"], i["article_no"]) for i in s["items"]} == {("well", "16-6611-01"), ("stop_solution", "34-2337-11")}

    r = client.patch(f"/api/assay-sets/{s['id']}", json={"items": [{"role": "well", "article_id": well["id"]}], "reason": "Stop entfällt"})
    assert [i["role"] for i in r.json()["items"]] == ["well"]
    assert r.json()["version"] == 2
    assert r.json()["changes"] == [{"role": "stop_solution", "old_article_id": stop["id"], "new_article_id": None}]
    assert client.patch(f"/api/assay-sets/{s['id']}", json={"active": False}).status_code == 422  # Begründung fehlt
    assert client.post("/api/assay-sets", json=body).status_code == 409


def test_replacing_an_article_copies_its_consumption_rules(client, user_headers):
    assay = client.post("/api/assays", json={"code": "70"}).json()
    old, new = _article(client, article_no="A-1"), _article(client, article_no="A-2")
    rule = {"assay_id": assay["id"], "device_type": "Phadia 2.0", "article_id": old["id"], "amount_per_determination": 2}
    for det in ("sample", "calibrator"):
        assert client.post("/api/consumption-rules", json={**rule, "determination_type": det}).status_code == 201
    s = client.post("/api/assay-sets", json={
        "code": "70_L", "assay_id": assay["id"], "device_type": "Phadia 2.0", "items": [{"role": "conjugate", "article_id": old["id"]}],
    }).json()
    patch = {"items": [{"role": "conjugate", "article_id": new["id"]}], "reason": "Neuer Artikel"}
    assert client.patch(f"/api/assay-sets/{s['id']}", json=patch, headers=user_headers).status_code == 403
    assert client.patch(f"/api/assay-sets/{s['id']}", json=patch).status_code == 200
    copied = client.get("/api/consumption-rules", params={"article_id": new["id"]}).json()
    assert sorted((r["determination_type"], r["amount_per_determination"]) for r in copied) == [("calibrator", 2), ("sample", 2)]


def test_assay_set_rejects_duplicate_roles_and_unknown_articles(client):
    assay = client.post("/api/assays", json={"code": "70"}).json()
    art = _article(client)
    dup = {"code": "S1", "assay_id": assay["id"], "items": [{"role": "well", "article_id": art["id"]}] * 2}
    assert client.post("/api/assay-sets", json=dup).status_code == 422
    unknown = {"code": "S2", "assay_id": assay["id"], "items": [{"role": "well", "article_id": 9999}]}
    assert client.post("/api/assay-sets", json=unknown).status_code == 422
    bad_role = {"code": "S3", "assay_id": assay["id"], "items": [{"role": "nonsense", "article_id": art["id"]}]}
    assert client.post("/api/assay-sets", json=bad_role).status_code == 422


@pytest.mark.parametrize("det", ["sample", "calibrator"])
def test_consumption_rule_lifecycle_is_audited(client, det):
    assay = client.post("/api/assays", json={"code": "70"}).json()
    art = _article(client)
    body = {
        "assay_id": assay["id"],
        "device_type": "Phadia 2.0",
        "article_id": art["id"],
        "determination_type": det,
        "amount_per_determination": "1.5",
    }
    rule = client.post("/api/consumption-rules", json=body).json()
    assert rule["amount_per_determination"] == 1.5
    assert client.post("/api/consumption-rules", json=body).status_code == 409

    client.patch(f"/api/consumption-rules/{rule['id']}", json={"amount_per_determination": 2})
    assert client.delete(f"/api/consumption-rules/{rule['id']}").status_code == 204
    actions = [e["action"] for e in client.get("/api/audit", params={"entity_type": "consumption_rule"}).json()]
    assert actions == ["delete", "update", "create"]


def test_rule_requires_known_assay_and_article(client):
    r = client.post(
        "/api/consumption-rules",
        json={"assay_id": 1, "device_type": "x", "article_id": 1, "determination_type": "sample", "amount_per_determination": 1},
    )
    assert r.status_code == 404


def test_device_types_come_from_active_assay_sets(client, user_headers):
    a70, a71 = (client.post("/api/assays", json={"code": c}).json() for c in ("70", "71"))
    for code, assay, device, active in [
        ("70_L", a70, "Phadia 2.0", True), ("71_L", a71, "Phadia 2.0", True),
        ("70", a70, "Phadia 1.0", True), ("71_X", a71, "Phadia 3.0", False),
    ]:
        client.post("/api/assay-sets", json={"code": code, "assay_id": assay["id"], "device_type": device, "active": active})
    assert client.get("/api/device-types", headers=user_headers).json() == [
        {"device_type": "Phadia 1.0", "assay_ids": [a70["id"]]},
        {"device_type": "Phadia 2.0", "assay_ids": sorted([a70["id"], a71["id"]])},
    ]
