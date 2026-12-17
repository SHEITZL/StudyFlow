from datetime import date, timedelta
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.db import utcnow
from app.domain.templates import STANDARD_PARAMETERS
from app.models import Study
from tests.conftest import ADMIN, NORMAL

PARAMS = {"general_buffer_pct": 50, "sample_diluent_ul": 0, "rounding_level": "study", "round_to": "material_unit"}


def run(run_id="R1", lot="Lot 1", samples=360):
    return dict(
        run_id=run_id, plan_lot=lot, timepoint="T0", instrument="I1", device_type="Phadia 2.0", samples=samples,
        sample_replicates=1, pos_controls=0, pos_replicates=0, neg_controls=0, neg_replicates=0, calib_curves=0,
        calib_points=0, calib_replicates=0, curve_controls=0, cc_replicates=0,
    )


@pytest.fixture
def env(client):
    template = client.post("/api/templates", json={"name": "T", "parameters": STANDARD_PARAMETERS}).json()
    assay = client.post("/api/assays", json={"code": "70"}).json()
    group = client.post("/api/groups", json={"code": "VER"}).json()
    conj = client.post(
        "/api/articles",
        json={
            "article_no": "86-1002-01", "name": "IgG Conjugate", "material_unit": "Flasche",
            "consumption_per_material_unit": 100, "material_units_per_package": 1, "lead_time_days": 21,
        },
    ).json()
    client.post(
        "/api/consumption-rules",
        json={
            "assay_id": assay["id"], "device_type": "Phadia 2.0", "article_id": conj["id"],
            "determination_type": "sample", "amount_per_determination": 1,
        },
    )
    return dict(template=template, assay=assay, group=group, conj=conj)


def make_study(client, env, code="S1", runs=None, status="design_done", headers=None, start="2027-03-01", materials=True):
    h = headers or {}
    # Eigene IDs vergibt nur der Admin; er setzt den auftretenden Benutzer als Study Owner
    owner = {"owner": h["X-Dev-User"]} if "X-Dev-User" in h else {}
    s = client.post(
        "/api/studies",
        json={"code": code, "template_id": env["template"]["id"], "assay_id": env["assay"]["id"], "group_id": env["group"]["id"], **owner},
    ).json()
    mats = [{"article_id": env["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0"}] if materials else []
    body = dict(
        assay_id=env["assay"]["id"], group_id=env["group"]["id"], owner=s["owner"], planned_start=start,
        parameters=PARAMS, runs=runs or [run()], materials=mats,
    )
    assert client.put(f"/api/studies/{s['id']}", json=body, headers=h).status_code == 200
    if status != "draft":
        r = client.post(f"/api/studies/{s['id']}/status", json={"to": "design_done", "confirm": True}, headers=h)
        assert r.status_code == 200, r.text
    return s


def preview(client, ids, headers=None):
    return client.post("/api/orders/preview", json={"study_ids": ids}, headers=headers or {})


def create(client, ids, headers=None, **body):
    return client.post("/api/orders", json={"study_ids": ids, **body}, headers=headers or {})


def advance(client, oid, to, headers=None, **body):
    return client.post(f"/api/orders/{oid}/status", json={"to": to, "confirm": True, **body}, headers=headers or {})


def send(client, oid, headers=None):
    assert advance(client, oid, "form_filled", headers).status_code == 200
    r = advance(client, oid, "form_sent", headers)
    assert r.status_code == 200, r.text
    return r.json()


# --- Bedarfs- und Bestellübersicht --------------------------------------------------


def test_preview_nets_demand_converts_dates_and_aggregates(client, env):
    s = make_study(client, env)
    p = preview(client, [s["id"]]).json()
    assert p["studies"][0]["orderable"] is True
    line = p["lines"][0]
    assert (line["article_no"], line["plan_lot"], line["quantity_unit"]) == ("86-1002-01", "Lot 1", "Flasche")
    assert line["demand_quantity"] == 6 and line["covered_quantity"] == 0 and line["calculated_quantity"] == 6
    assert line["needed_by"] == "2027-03-01" and line["order_by"] == "2027-02-08"  # 21 Tage Lieferzeit
    assert p["articles"][0]["quantity"] == 6 and p["articles"][0]["studies"] == ["S1"]


def test_preview_reports_studies_that_cannot_be_ordered(client, env):
    draft = make_study(client, env, "D", status="draft")
    nomat = make_study(client, env, "N", materials=False)
    p = preview(client, [draft["id"], nomat["id"]]).json()
    assert {s["code"]: s["reason"] for s in p["studies"]} == {"D": "status", "N": "no_materials"}
    assert p["lines"] == []


def test_incomplete_demand_blocks_the_order(client, env):
    other = client.post("/api/articles", json={"article_no": "X-1", "name": "No rule"}).json()
    s = make_study(client, env)
    body = dict(
        assay_id=env["assay"]["id"], group_id=env["group"]["id"], owner=s["owner"], planned_start="2027-03-01",
        parameters=PARAMS, runs=[run()],
        materials=[{"article_id": other["id"], "role": "stop_solution", "device_type": "Phadia 2.0"}],
        reason="Test",
    )
    assert client.put(f"/api/studies/{s['id']}", json=body).status_code == 200
    assert preview(client, [s["id"]]).json()["studies"][0]["reason"] == "demand_incomplete"
    r = create(client, [s["id"]])
    assert r.status_code == 422 and r.json()["detail"]["studies"] == [{"code": "S1", "reason": "demand_incomplete"}]


def test_preview_is_open_to_all_users_and_unknown_studies_are_404(client, env, user_headers):
    s = make_study(client, env)
    assert preview(client, [s["id"]], user_headers).status_code == 200
    assert preview(client, [9999]).status_code == 404


# --- Anlage, Lots, Sammelbestellung --------------------------------------------------


def test_create_order_keeps_lots_separate_and_is_audited(client, env):
    s = make_study(client, env, runs=[run("R1", "Lot 1", 360), run("R2", "Lot 2", 40)])
    o = create(client, [s["id"]], comment="Erstbestellung").json()
    assert o["status"] == "draft" and o["kind"] == "initial" and o["order_no"].startswith("B-")
    assert {(ln["plan_lot"], ln["calculated_quantity"]) for ln in o["lines"]} == {("Lot 1", 6), ("Lot 2", 1)}
    assert o["study_totals"][0]["calculated"] == 7  # Reagenz-Gesamtmenge = Summe der Lot-Mengen
    log = client.get("/api/audit", params={"entity_type": "order", "entity_id": o["id"]}).json()
    assert [e["action"] for e in log] == ["create"]


def test_collective_order_sums_over_studies_but_keeps_assignments(client, env):
    a, b = make_study(client, env, "A"), make_study(client, env, "B", runs=[run(samples=100)])
    o = create(client, [a["id"], b["id"], a["id"]]).json()  # doppelte ID wird ignoriert
    assert o["studies"] == ["A", "B"] and len(o["lines"]) == 2
    assert o["articles"][0]["quantity"] == 6 + 2 and sorted(o["articles"][0]["studies"]) == ["A", "B"]
    assert {ln["study_code"]: ln["ordered_quantity"] for ln in o["lines"]} == {"A": 6, "B": 2}


# --- Mengen: Vorschlag, manuell, Unterdeckung ------------------------------------------


def test_manual_quantity_is_stored_separately_and_shortfall_is_visible(client, env):
    s = make_study(client, env)
    o = create(client, [s["id"]]).json()
    lid = o["lines"][0]["id"]
    r = client.patch(f"/api/orders/{o['id']}/lines/{lid}", json={"manual_quantity": 4}).json()
    line = r["lines"][0]
    assert (line["calculated_quantity"], line["manual_quantity"], line["ordered_quantity"], line["shortfall"]) == (6, 4, 4, 2)
    assert r["articles"][0]["quantity"] == 4

    over = client.patch(f"/api/orders/{o['id']}/lines/{lid}", json={"manual_quantity": 9}).json()["lines"][0]
    assert (over["ordered_quantity"], over["shortfall"]) == (9, 0)

    cleared = client.patch(f"/api/orders/{o['id']}/lines/{lid}", json={"manual_quantity": None}).json()["lines"][0]
    assert cleared["manual_quantity"] is None and cleared["ordered_quantity"] == 6
    assert client.patch(f"/api/orders/{o['id']}/lines/{lid}", json={"manual_quantity": -1}).status_code == 422
    assert client.patch(f"/api/orders/{o['id']}/lines/{lid}", json={"manual_quantity": 0}).json()["lines"][0]["shortfall"] == 6


def test_needed_by_and_notes_can_be_changed_and_order_date_follows(client, env):
    s = make_study(client, env)
    o = create(client, [s["id"]]).json()
    line = client.patch(
        f"/api/orders/{o['id']}/lines/{o['lines'][0]['id']}", json={"needed_by": "2027-06-01", "notes": "eilig"}
    ).json()["lines"][0]
    assert (line["needed_by"], line["order_by"], line["notes"]) == ("2027-06-01", "2027-05-11", "eilig")
    assert client.get(f"/api/studies/{s['id']}").json()["planned_start"] == "2027-03-01"  # Studienstart bleibt getrennt


def test_unknown_line_is_404(client, env):
    o = create(client, [make_study(client, env)["id"]]).json()
    assert client.patch(f"/api/orders/{o['id']}/lines/9999", json={"notes": "x"}).status_code == 404


# --- Status und Studienstatus -----------------------------------------------------------


def test_order_status_flow_sets_bestellt_on_first_sent_order_only(client, env):
    s = make_study(client, env)
    o = create(client, [s["id"]]).json()
    assert advance(client, o["id"], "form_sent").status_code == 409  # erst Formular ausgefüllt
    assert client.post(f"/api/orders/{o['id']}/status", json={"to": "form_filled"}).status_code == 422  # Bestätigung
    assert advance(client, o["id"], "form_filled").json()["status"] == "form_filled"
    assert client.get(f"/api/studies/{s['id']}").json()["status"] == "design_done"  # nur vorbereitet genügt nicht
    assert advance(client, o["id"], "draft").json()["status"] == "draft"
    assert advance(client, o["id"], "form_filled").status_code == 200

    sent = advance(client, o["id"], "form_sent", external_ref="PO-4711").json()
    assert sent["status"] == "form_sent" and sent["external_ref"] == "PO-4711" and sent["sent_by"] == ADMIN.upper()
    assert advance(client, o["id"], "draft").status_code == 409  # versendet bleibt versendet

    study = client.get(f"/api/studies/{s['id']}").json()
    assert study["status"] == "ordered"
    history = client.get(f"/api/studies/{s['id']}/status-history").json()[0]
    assert (history["to"], history["trigger"]) == ("ordered", "system") and sent["order_no"] in history["reason"]


def test_running_study_stays_running_when_a_follow_up_order_is_sent(client, env):
    s = make_study(client, env)
    first = send(client, create(client, [s["id"]]).json()["id"])
    # Start setzt die vollständige Deckung durch Bestand voraus
    client.post("/api/deliveries", json={"delivered_on": "2026-12-01", "lines": [{
        "article_id": env["conj"]["id"], "lot_fr": "FR-1", "expiry_date": "2035-12-31", "quantity": 6, "unit": "Flasche",
        "allocations": [{"order_line_id": first["lines"][0]["id"], "quantity": 6}]}]})
    assert client.post(f"/api/studies/{s['id']}/status", json={"to": "running", "confirm": True}).status_code == 200
    client.put(
        f"/api/studies/{s['id']}",
        json=dict(
            assay_id=env["assay"]["id"], group_id=env["group"]["id"], owner=s["owner"], planned_start="2027-03-01",
            parameters=PARAMS, runs=[run(samples=720)],
            materials=[{"article_id": env["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0"}], reason="mehr Proben",
        ),
    )
    follow = create(client, [s["id"]], follow_up=True).json()
    send(client, follow["id"])
    assert client.get(f"/api/studies/{s['id']}").json()["status"] == "running"


# --- Nachbestellung ----------------------------------------------------------------------


def more_samples(client, env, s, samples):
    r = client.put(
        f"/api/studies/{s['id']}",
        json=dict(
            assay_id=env["assay"]["id"], group_id=env["group"]["id"], owner=s["owner"], planned_start="2027-03-01",
            parameters=PARAMS, runs=[run(samples=samples)],
            materials=[{"article_id": env["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0"}], reason="Änderung",
        ),
    )
    assert r.status_code == 200, r.text


def test_follow_up_orders_only_the_remaining_demand(client, env):
    s = make_study(client, env)
    first = create(client, [s["id"]]).json()
    # Ein Entwurf deckt keinen Bedarf
    assert preview(client, [s["id"]]).json()["lines"][0]["covered_quantity"] == 0
    send(client, first["id"])

    more_samples(client, env, s, 720)  # Bedarf 11 statt 6
    p = preview(client, [s["id"]]).json()["lines"][0]
    assert (p["demand_quantity"], p["covered_quantity"], p["calculated_quantity"]) == (11, 6, 5)

    follow = create(client, [s["id"]], follow_up=True).json()
    assert follow["kind"] == "follow_up" and follow["order_no"] != first["order_no"]
    assert follow["lines"][0]["calculated_quantity"] == 5 and follow["lines"][0]["covered_quantity"] == 6
    assert client.get(f"/api/orders/{first['id']}").json()["lines"][0]["calculated_quantity"] == 6  # bleibt erhalten

    send(client, follow["id"])
    r = create(client, [s["id"]], follow_up=True)
    assert r.status_code == 422 and "gedeckt" in r.json()["detail"]


def test_manual_quantities_of_pending_orders_count_as_covered(client, env):
    s = make_study(client, env)
    first = create(client, [s["id"]]).json()
    client.patch(f"/api/orders/{first['id']}/lines/{first['lines'][0]['id']}", json={"manual_quantity": 4})
    advance(client, first["id"], "form_filled")
    p = preview(client, [s["id"]]).json()["lines"][0]
    assert (p["covered_quantity"], p["calculated_quantity"]) == (4, 2)  # Unterdeckung wird nachbestellbar


# --- Rechte und Hinweise an den Study Owner ----------------------------------------------


def test_plain_users_may_order_and_owners_are_informed_for_conditional_actions(client, env, user_headers):
    foreign = make_study(client, env, "FOREIGN")  # Owner ist der Admin
    own = make_study(client, env, "OWN", headers=user_headers)

    o = create(client, [foreign["id"]], user_headers).json()  # Bestellen darf jeder (RM-28)
    assert o["notify_owners"] == []
    r = create(client, [foreign["id"]], user_headers, follow_up=True)  # Nachbestellung: Bedingt (RM-32)
    assert r.status_code == 201 and r.json()["notify_owners"] == [ADMIN.upper()]
    mine = create(client, [own["id"]], user_headers, follow_up=True).json()
    assert mine["notify_owners"] == []  # eigene Studie

    st = advance(client, o["id"], "form_filled", user_headers)  # Bestellstatus: Bedingt (RM-30)
    assert st.status_code == 200 and st.json()["notify_owners"] == [ADMIN.upper()]
    # Mengen vor dem Versand darf jeder anpassen (RM-26); nach dem Versand ist es Bedingt (RM-31)
    url = f"/api/orders/{o['id']}/lines/{o['lines'][0]['id']}"
    before = client.patch(url, json={"manual_quantity": 5}, headers=user_headers)
    assert before.status_code == 200 and before.json()["notify_owners"] == []
    assert advance(client, o["id"], "form_sent", user_headers).status_code == 200
    after = client.patch(url, json={"manual_quantity": 6, "reason": "Nachtrag"}, headers=user_headers)
    assert after.status_code == 200 and after.json()["notify_owners"] == [ADMIN.upper()]


def test_collective_order_informs_every_foreign_owner(client, env, user_headers):
    a, b = make_study(client, env, "A"), make_study(client, env, "B", headers=user_headers)
    o = create(client, [a["id"], b["id"]], user_headers, follow_up=True).json()
    assert o["notify_owners"] == [ADMIN.upper()]  # der eigene Owner (NORMAL) braucht keine Mitteilung


# --- Liste, Kennzahlen, Export -----------------------------------------------------------


def test_list_filters_and_summary(client, env):
    a, b = make_study(client, env, "A"), make_study(client, env, "B")
    first = create(client, [a["id"]]).json()
    second = create(client, [b["id"]]).json()
    send(client, second["id"])

    ids = lambda **p: sorted(o["id"] for o in client.get("/api/orders", params=p).json())  # noqa: E731
    assert ids() == sorted([first["id"], second["id"]])
    assert ids(status="draft") == [first["id"]] and ids(status="form_sent") == [second["id"]]
    assert ids(study_id=a["id"]) == [first["id"]] and ids(q=second["order_no"]) == [second["id"]]
    assert ids(kind="follow_up") == []
    assert ids(created_from=date.today().isoformat()) == sorted([first["id"], second["id"]])
    assert ids(created_to=(date.today() - timedelta(days=2)).isoformat()) == []

    s = client.get("/api/orders/summary").json()
    assert (s["orders"], s["drafts"], s["open_orders"], s["open_positions"], s["overdue_positions"]) == (2, 1, 1, 1, 0)


def test_overdue_positions_only_count_for_open_orders(client, env):
    s = make_study(client, env, start="2020-01-01")
    o = create(client, [s["id"]]).json()
    assert client.get("/api/orders", params={"overdue": True}).json() == []  # Entwurf ist nicht offen
    send(client, o["id"])
    assert [x["id"] for x in client.get("/api/orders", params={"overdue": True}).json()] == [o["id"]]
    assert client.get("/api/orders/summary").json()["overdue_positions"] == 1
    assert client.get(f"/api/orders/{o['id']}").json()["lines"][0]["overdue"] is True


def test_export_contains_lines_and_article_totals(client, env, user_headers):
    s = make_study(client, env)
    o = create(client, [s["id"]], comment="Kommentar").json()
    r = client.get(f"/api/orders/{o['id']}/export", params={"format": "list"}, headers=user_headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    wb = load_workbook(BytesIO(r.content))
    assert wb.sheetnames == ["Bestellung", "Summe je Artikel"]
    ws = wb["Bestellung"]
    assert ws["B1"].value == o["order_no"] and ws["B6"].value == "Kommentar"
    header_row = next(r for r in range(1, 20) if ws.cell(r, 1).value == "Studie")
    assert [ws.cell(header_row + 1, c).value for c in (1, 2, 11)] == ["S1", "86-1002-01", 6]
    assert wb["Summe je Artikel"]["D2"].value == 6


def test_orders_of_expired_archives_are_hidden_from_plain_users(client, env, user_headers):
    s = make_study(client, env)
    o = create(client, [s["id"]]).json()
    send(client, o["id"])
    client.post(f"/api/studies/{s['id']}/status", json={"to": "running", "confirm": True})
    client.post(f"/api/studies/{s['id']}/status", json={"to": "done", "confirm": True})
    with client.app.state.session_factory() as db:
        db.scalar(select(Study).where(Study.id == s["id"])).archived_at = utcnow() - timedelta(days=400)
        db.commit()

    assert client.get(f"/api/orders/{o['id']}", headers=user_headers).status_code == 404
    assert client.get("/api/orders", headers=user_headers).json() == []
    assert client.get(f"/api/orders/{o['id']}/export", headers=user_headers).status_code == 404
    assert client.get(f"/api/orders/{o['id']}").status_code == 200
    assert preview(client, [s["id"]], user_headers).status_code == 404
