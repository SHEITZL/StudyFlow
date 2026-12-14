import pytest

from app.domain.templates import STANDARD_PARAMETERS

RUN = dict(
    run_id="R1", plan_lot="Lot 1", timepoint="T0", instrument="I1", device_type="Phadia 2.0",
    samples=360, sample_replicates=1, pos_controls=0, pos_replicates=0, neg_controls=0, neg_replicates=0,
    calib_curves=0, calib_points=0, calib_replicates=0, curve_controls=0, cc_replicates=0,
)
PARAMS = {"general_buffer_pct": 50, "sample_diluent_ul": 1000, "rounding_level": "study", "round_to": "material_unit"}


@pytest.fixture
def setup(client):
    template = client.post("/api/templates", json={"name": "Linearity", "parameters": STANDARD_PARAMETERS}).json()
    assay = client.post("/api/assays", json={"code": "70"}).json()
    group = client.post("/api/groups", json={"code": "VER"}).json()
    conj = client.post(
        "/api/articles",
        json={
            "article_no": "86-1002-01", "name": "IgG Conjugate", "material_unit": "Flasche",
            "consumption_per_material_unit": 100, "material_units_per_package": 1,
        },
    ).json()
    dil = client.post(
        "/api/articles",
        json={
            "article_no": "86-1013-01", "name": "Sample Diluent", "consumption_unit": "µl", "material_unit": "Kartusche",
            "consumption_per_material_unit": 72000, "material_units_per_package": 1,
        },
    ).json()
    client.post(
        "/api/consumption-rules",
        json={
            "assay_id": assay["id"], "device_type": "Phadia 2.0", "article_id": conj["id"],
            "determination_type": "sample", "amount_per_determination": 1,
        },
    )
    study = client.post(
        "/api/studies",
        json={"code": "S1", "template_id": template["id"], "assay_id": assay["id"], "group_id": group["id"]},
    ).json()
    return dict(template=template, assay=assay, group=group, conj=conj, dil=dil, study=study)


def put(client, s, headers=None, **over):
    body = dict(
        assay_id=s["assay"]["id"], group_id=s["group"]["id"], owner=s["study"]["owner"], planned_start="2027-03-01",
        parameters=PARAMS, runs=[RUN],
        materials=[{"article_id": s["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0"}],
    )
    body.update(over)
    return client.put(f"/api/studies/{s['study']['id']}", json=body, headers=headers or {})


def demand(client, s, headers=None):
    return client.get(f"/api/studies/{s['study']['id']}/demand", headers=headers or {}).json()


def test_demand_applies_buffer_rounding_and_lot_split(client, setup):
    assert put(client, setup).status_code == 200
    d = demand(client, setup)
    assert d["complete"] is True and d["issues"] == []
    line = d["lines"][0]
    assert line["article_no"] == "86-1002-01" and line["quantity_unit"] == "Flasche"
    lot = line["lots"][0]
    assert lot["base_consumption"] == 360 and lot["buffered_consumption"] == 540  # 360 + 50 %
    assert line["quantity"] == 6  # ceil(540 / 100)


def test_explicit_zero_consumption_is_a_value_but_missing_is_not(client, setup):
    with_calibration = {**RUN, "calib_curves": 1, "calib_points": 6, "calib_replicates": 2}
    put(client, setup, runs=[with_calibration])
    assert any(i["code"] == "consumption.missing" and i["field"] == "calibrator" for i in demand(client, setup)["issues"])

    r = client.post(
        "/api/consumption-rules",
        json={
            "assay_id": setup["assay"]["id"], "device_type": "Phadia 2.0", "article_id": setup["conj"]["id"],
            "determination_type": "calibrator", "amount_per_determination": 0,
        },
    )
    assert r.status_code == 201
    d = demand(client, setup)
    assert d["complete"] is True and d["lines"][0]["lots"][0]["base_consumption"] == 360


def test_two_lots_are_reported_separately(client, setup):
    runs = [RUN, {**RUN, "run_id": "R2", "plan_lot": "Lot 2", "samples": 40}]
    put(client, setup, runs=runs)
    lots = {x["plan_lot"]: x["quantity"] for x in demand(client, setup)["lines"][0]["lots"]}
    assert lots == {"Lot 1": 6, "Lot 2": 1}


def test_missing_consumption_value_is_reported_instead_of_zero(client, setup):
    other = client.post("/api/articles", json={"article_no": "X-1", "name": "No rule"}).json()
    mats = [{"article_id": other["id"], "role": "stop_solution", "device_type": "Phadia 2.0"}]
    put(client, setup, materials=mats)
    d = demand(client, setup)
    assert d["complete"] is False
    assert {"code": "consumption.missing", "ref": "X-1", "field": "sample", "blocking": True} in d["issues"]
    assert d["lines"][0]["lots"] == [] and d["lines"][0]["complete"] is False


def test_sample_diluent_uses_the_manual_total_from_the_design(client, setup):
    mats = [{"article_id": setup["dil"]["id"], "role": "sample_diluent", "device_type": "Phadia 2.0"}]
    put(client, setup, materials=mats)
    line = demand(client, setup)["lines"][0]
    assert line["lots"][0]["buffered_consumption"] == 1000  # kein Buffer, nicht multipliziert
    assert line["quantity"] == 1 and line["quantity_unit"] == "Kartusche"


def test_missing_template_value_blocks_the_demand(client, setup):
    put(client, setup, parameters={**PARAMS, "general_buffer_pct": None})
    d = demand(client, setup)
    assert d["complete"] is False
    assert any(i["code"] == "param.general_buffer_missing" for i in d["issues"])


def test_material_rules_roundtrip_and_affect_the_result(client, setup):
    mat = {
        "article_id": setup["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0", "material_buffer_pct": 20,
        "dead_volume_amount": 50, "dead_volume_unit": "Bestimmung", "dead_volume_scope": "study",
        "whole_unit_mode": "additional", "whole_unit_scope": "study", "whole_unit_type": "Flasche", "whole_unit_count": 1,
    }
    s = put(client, setup, materials=[mat], parameters={**PARAMS, "general_buffer_pct": 10}).json()
    saved = s["materials"][0]
    assert saved["material_buffer_pct"] == 20 and saved["dead_volume_amount"] == 50 and saved["article_no"] == "86-1002-01"
    lot = demand(client, setup)["lines"][0]["lots"][0]
    assert lot["buffered_consumption"] == 475.2  # 360 x 1,10 x 1,20
    assert lot["dead_volume_added"] == 50
    assert demand(client, setup)["lines"][0]["quantity"] == 7  # ceil((475,2 + 50) / 100 + 1) = ceil(6,252)


def test_material_validation(client, setup):
    base = {"article_id": setup["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0"}
    assert put(client, setup, materials=[base, base]).status_code == 422  # Artikel je Gerätetyp doppelt
    assert put(client, setup, materials=[{**base, "article_id": 9999}]).status_code == 422
    assert put(client, setup, materials=[{**base, "role": "nonsense"}]).status_code == 422
    assert put(client, setup, materials=[{**base, "material_buffer_pct": -1}]).status_code == 422
    assert put(client, setup, materials=[{**base, "whole_unit_mode": "sometimes"}]).status_code == 422
    assert put(client, setup, materials=[{**base, "dead_volume_scope": "galaxy"}]).status_code == 422


def test_materials_are_versioned_and_copied(client, setup):
    put(client, setup)
    versions = client.get(f"/api/studies/{setup['study']['id']}/versions").json()
    assert [v["version"] for v in versions] == [2, 1]
    snap = client.get(f"/api/studies/{setup['study']['id']}/versions/2").json()["snapshot"]
    assert snap["materials"][0]["role"] == "conjugate" and snap["runs"][0]["plan_lot"] == "Lot 1"

    copy = client.post(f"/api/studies/{setup['study']['id']}/copy", json={"code": "S2"}).json()
    assert [m["article_no"] for m in copy["materials"]] == ["86-1002-01"]


def test_unchanged_materials_do_not_create_a_version(client, setup):
    put(client, setup)
    assert put(client, setup).json()["version"] == 2


def test_demand_is_visible_for_plain_users(client, setup, user_headers):
    put(client, setup)
    assert demand(client, setup, user_headers)["complete"] is True


def test_material_proposal_lists_sets_per_device_type(client, setup):
    s = setup
    client.post(
        "/api/assay-sets",
        json={
            "code": "70_L", "assay_id": s["assay"]["id"], "device_type": "Phadia 2.0",
            "items": [{"role": "conjugate", "article_id": s["conj"]["id"]}],
        },
    )
    client.post("/api/assay-sets", json={"code": "70", "assay_id": s["assay"]["id"], "device_type": "Phadia 1.0", "items": []})
    put(client, s, materials=[])
    prop = client.get(f"/api/studies/{s['study']['id']}/material-proposal").json()
    assert [p["device_type"] for p in prop] == ["Phadia 2.0"]  # nur Gerätetypen der geplanten Runs
    assert prop[0]["sets"][0]["code"] == "70_L" and prop[0]["sets"][0]["items"][0]["article_no"] == "86-1002-01"

    put(client, s, runs=[])
    assert [p["device_type"] for p in client.get(f"/api/studies/{s['study']['id']}/material-proposal").json()] == [
        "Phadia 1.0", "Phadia 2.0",
    ]
