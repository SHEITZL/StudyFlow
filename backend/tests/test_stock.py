from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.db import utcnow
from app.domain.templates import STANDARD_PARAMETERS
from app.domain.units import ArticleUnits, factor, from_material_units, known_units, to_material_units
from app.models import Study
from tests.conftest import ADMIN, NORMAL
from tests.test_orders import PARAMS, advance, create, env, make_study, preview, run, send  # noqa: F401

FAR = "2035-12-31"


# --- Einheiten ---------------------------------------------------------------------------


ART = ArticleUnits(consumption_unit="Bestimmung", material_unit="Flasche", package_unit="Kit", capacity=D(64), units_per_package=D(4))


def test_unit_conversion_between_consumption_material_and_package_unit():
    assert factor("Kit", ART) == 4 and factor("kit", ART) == 4 and factor(" Flasche ", ART) == 1
    assert to_material_units(D(2), "Kit", ART) == 8
    assert to_material_units(D(128), "Bestimmung", ART) == 2
    assert from_material_units(D(8), "Kit", ART) == 2
    assert known_units(ART) == ["Kit", "Flasche", "Bestimmung"]
    with pytest.raises(ValueError):
        factor("Palette", ART)


# --- Hilfsfunktionen ----------------------------------------------------------------------


def deliver(client, env, order=None, *, quantity=None, lot="FR-1", expiry=FAR, unit="Flasche", headers=None, allocations=None, **line):
    """Bucht eine Lieferung des Conjugates; ohne `allocations` wird die Menge der Bestellung vollständig zugeordnet."""
    if allocations is None and order is not None:
        allocations = [{"order_line_id": ln["id"], "quantity": ln["open_quantity"]} for ln in order["lines"] if ln["open_quantity"]]
    total = quantity if quantity is not None else sum(a["quantity"] for a in allocations or [])
    body = {
        "delivered_on": date.today().isoformat(),
        "lines": [{
            "article_id": env["conj"]["id"], "lot_fr": lot, "expiry_date": expiry, "quantity": total, "unit": unit,
            "location": "K1", "allocations": allocations or [], **line,
        }],
    }
    return client.post("/api/deliveries", json=body, headers=headers or {})


def get_study(client, sid, headers=None):
    return client.get(f"/api/studies/{sid}", headers=headers or {}).json()


def sent_order(client, env, study):
    return send(client, create(client, [study["id"]]).json()["id"])


def batch_of(client, lot="FR-1"):
    return next(b for b in client.get("/api/stock/batches").json() if lot in b["label"])


def put_design(client, env, s, **over):
    body = dict(
        assay_id=env["assay"]["id"], group_id=env["group"]["id"], owner=s["owner"], planned_start="2027-03-01",
        parameters=PARAMS, runs=[run()],
        materials=[{"article_id": env["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0"}], reason="Test",
    )
    body.update(over)
    r = client.put(f"/api/studies/{s['id']}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


# --- Wareneingang ---------------------------------------------------------------------------


def test_delivery_creates_a_batch_in_stock_with_converted_quantities(client, env):  # noqa: F811
    art = client.post(
        "/api/articles",
        json={"article_no": "A4", "name": "Kit-4", "material_unit": "Flasche", "consumption_per_material_unit": 64, "material_units_per_package": 4},
    ).json()
    r = client.post(
        "/api/deliveries",
        json={
            "delivered_on": "2026-12-01", "reference": "LS-77",
            "lines": [{"article_id": art["id"], "lot_fr": "L1", "expiry_date": FAR, "bulk_manufacture_date": "2026-01-15", "quantity": 2, "unit": "Kit", "location": "Kühlraum 3"}],
        },
    )
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["delivery_no"].startswith("WE-") and d["received_by"] == ADMIN.upper()
    assert d["lines"][0]["material_units"] == 8 and d["lines"][0]["location"] == "Kühlraum 3"

    b = client.get("/api/stock/batches").json()[0]
    assert (b["physical"], b["free"], b["assigned"]) == (8, 8, 0)
    assert (b["physical_packages"], b["physical_consumption"]) == (2, 512)  # Kit-, Einheiten- und Verbrauchsebene
    assert b["bulk_manufacture_date"] == "2026-01-15" and b["dates_source"] == "manual"
    detail = client.get(f"/api/stock/batches/{b['id']}").json()
    assert detail["locations"] == ["Kühlraum 3"] and detail["movements"][0]["kind"] == "receipt"


def test_second_delivery_of_the_same_lot_adds_to_the_same_batch(client, env):  # noqa: F811
    assert deliver(client, env, quantity=3).status_code == 201
    assert deliver(client, env, quantity=2, expiry=None).status_code == 201  # Verfall ist von der Charge bekannt
    batches = client.get("/api/stock/batches").json()
    assert len(batches) == 1 and batches[0]["physical"] == 5
    assert deliver(client, env, quantity=1, expiry="2031-01-01").json()["detail"]["code"] == "expiry_conflict"


def test_delivery_validation(client, env):  # noqa: F811
    assert deliver(client, env, quantity=1, expiry=None).json()["detail"]["code"] == "expiry_missing"
    assert deliver(client, env, quantity=1, unit="Palette").json()["detail"] == {"code": "unit_mismatch", "unit": "Palette", "allowed": ["Kit", "Flasche", "Bestimmung"]}
    assert deliver(client, env, quantity=0).status_code == 422
    assert deliver(client, env, quantity=1, lot="  ").json()["detail"]["code"] == "lot_missing"
    assert deliver(client, env, quantity=1, lot_ua="UA-1").json()["detail"]["code"] == "dual_lot_not_applicable"
    unknown = client.post("/api/deliveries", json={"delivered_on": "2026-12-01", "lines": [{"article_id": 999, "lot_fr": "X", "expiry_date": FAR, "quantity": 1, "unit": "Kit"}]})
    assert unknown.json()["detail"]["code"] == "article_unknown"
    assert client.get("/api/stock/batches").json() == []  # nichts wurde gebucht


def test_fr_and_ua_lots_are_one_batch(client, env):  # noqa: F811
    client.patch(f"/api/articles/{env['conj']['id']}", json={"dual_lot": True})
    deliver(client, env, quantity=2, lot="FR-100")
    # Zweite Lieferung nennt beide Kennzeichnungen derselben Charge: Alias wird ergänzt, Bestand nicht doppelt gezählt
    deliver(client, env, quantity=3, lot="FR-100", expiry=None, lot_ua="UA-200")
    batches = client.get("/api/stock/batches").json()
    assert len(batches) == 1 and batches[0]["label"] == "FR-100 / UA-200" and batches[0]["physical"] == 5
    assert len(client.get("/api/stock/batches", params={"q": "ua-200"}).json()) == 1  # Suche über beide Kennzeichnungen
    assert client.get("/api/stock/summary").json()["batches"] == 1  # Kennzahlen zählen Chargen, nicht Aliasse

    only_ua = deliver(client, env, quantity=1, lot="", lot_ua="UA-200", expiry=None)  # Lieferung nur mit UA-Lot
    assert only_ua.status_code == 201 and client.get("/api/stock/batches").json()[0]["physical"] == 6


def test_conflicting_lot_identifiers_are_rejected(client, env):  # noqa: F811
    client.patch(f"/api/articles/{env['conj']['id']}", json={"dual_lot": True})
    deliver(client, env, quantity=1, lot="FR-1")
    deliver(client, env, quantity=1, lot="FR-2")
    amb = deliver(client, env, quantity=1, lot="FR-1", lot_ua="FR-2", expiry=None)
    assert amb.json()["detail"]["code"] == "lot_ambiguous"
    deliver(client, env, quantity=1, lot="FR-3", lot_ua="UA-3")
    conflict = deliver(client, env, quantity=1, lot="FR-3", lot_ua="UA-OTHER", expiry=None)
    assert conflict.json()["detail"]["code"] == "lot_conflict"


# --- Zuordnung zu Bestellungen --------------------------------------------------------------------


def test_delivery_assigns_to_order_lines_and_tracks_delivery_status(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    line = order["lines"][0]
    assert line["open_quantity"] == 6 and line["delivered_quantity"] == 0 and order["delivery_state"] == "open"

    part = deliver(client, env, allocations=[{"order_line_id": line["id"], "quantity": 2}])
    assert part.status_code == 201, part.text
    o = client.get(f"/api/orders/{order['id']}").json()
    assert (o["lines"][0]["delivered_quantity"], o["lines"][0]["open_quantity"], o["delivery_state"]) == (2, 4, "partial")
    study = get_study(client, s["id"])
    assert study["material_status"] == "partial" and study["status"] == "ordered"  # Lieferstand getrennt vom Studienstatus

    deliver(client, env, allocations=[{"order_line_id": line["id"], "quantity": 4}], expiry=None)
    o = client.get(f"/api/orders/{order['id']}").json()
    assert (o["lines"][0]["open_quantity"], o["delivery_state"]) == (0, "complete")
    study = get_study(client, s["id"])
    assert study["material_status"] == "complete" and study["status"] == "materials_available" and study["start_ready"] is True
    hist = client.get(f"/api/studies/{s['id']}/status-history").json()[0]
    assert (hist["to"], hist["trigger"]) == ("materials_available", "system")
    assert client.get("/api/orders/summary").json()["open_positions"] == 0


def test_delivery_can_be_split_across_orders_and_studies(client, env):  # noqa: F811
    a, b = make_study(client, env, "A"), make_study(client, env, "B", runs=[run(samples=100)])
    order = send(client, create(client, [a["id"], b["id"]]).json()["id"])
    ids = {ln["study_code"]: ln for ln in order["lines"]}  # A braucht 6, B braucht 2
    r = deliver(client, env, quantity=8, allocations=[
        {"order_line_id": ids["A"]["id"], "quantity": 6}, {"order_line_id": ids["B"]["id"], "quantity": 2},
    ])
    assert r.status_code == 201
    b0 = client.get("/api/stock/batches").json()[0]
    assert (b0["physical"], b0["assigned"], b0["free"]) == (8, 8, 0)  # physisch nur einmal gezählt
    assert {(x["study_code"], x["units"]) for x in b0["assignments"]} == {("A", 6), ("B", 2)}
    alloc = r.json()["lines"][0]["allocations"]
    assert {(x["study_code"], x["units"]) for x in alloc} == {("A", 6), ("B", 2)}


def test_unallocated_remainder_stays_free_stock(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    deliver(client, env, quantity=10, allocations=[{"order_line_id": order["lines"][0]["id"], "quantity": 6}])
    b = client.get("/api/stock/batches").json()[0]
    assert (b["physical"], b["assigned"], b["free"]) == (10, 6, 4)


@pytest.mark.parametrize(
    "alloc_qty,total,code",
    [(7, 10, "allocation_exceeds_open"), (5, 4, "allocation_exceeds_delivery")],
)
def test_allocation_limits(client, env, alloc_qty, total, code):  # noqa: F811
    order = sent_order(client, env, make_study(client, env))
    r = deliver(client, env, quantity=total, allocations=[{"order_line_id": order["lines"][0]["id"], "quantity": alloc_qty}])
    assert r.status_code == 422 and r.json()["detail"]["code"] == code
    assert client.get("/api/stock/batches").json() == [] and client.get("/api/deliveries").json() == []  # alles oder nichts


def test_allocation_rejects_wrong_article_unsent_order_and_closed_study(client, env):  # noqa: F811
    other = client.post("/api/articles", json={"article_no": "X-9", "name": "Other"}).json()
    s = make_study(client, env)
    draft = create(client, [s["id"]]).json()
    line = draft["lines"][0]
    unsent = deliver(client, env, quantity=1, allocations=[{"order_line_id": line["id"], "quantity": 1}])
    assert unsent.json()["detail"]["code"] == "order_not_open"

    advance(client, draft["id"], "form_filled")
    advance(client, draft["id"], "form_sent")
    wrong = client.post("/api/deliveries", json={"delivered_on": "2026-12-01", "lines": [{
        "article_id": other["id"], "lot_fr": "X", "expiry_date": FAR, "quantity": 1, "unit": "Kit",
        "allocations": [{"order_line_id": line["id"], "quantity": 1}]}]})
    assert wrong.json()["detail"]["code"] == "order_line_mismatch"

    deliver(client, env, allocations=[{"order_line_id": line["id"], "quantity": 6}])
    client.post(f"/api/studies/{s['id']}/status", json={"to": "running", "confirm": True})
    client.post(f"/api/studies/{s['id']}/status", json={"to": "done", "confirm": True})
    late = deliver(client, env, quantity=1, allocations=[{"order_line_id": line["id"], "quantity": 1}], expiry=None)
    assert late.status_code == 422 and late.json()["detail"]["code"] in ("study_closed", "order_not_open")


def test_suggestions_list_open_positions_by_need_date(client, env):  # noqa: F811
    early = make_study(client, env, "EARLY", start="2027-01-10")
    late = make_study(client, env, "LATE", start="2027-06-10")
    send(client, create(client, [late["id"]]).json()["id"])
    send(client, create(client, [early["id"]]).json()["id"])
    s = client.get("/api/deliveries/suggestions", params={"article_id": env["conj"]["id"]}).json()
    assert [x["study_code"] for x in s["lines"]] == ["EARLY", "LATE"] and s["units"][:2] == ["Kit", "Flasche"]
    assert s["lines"][0]["open_quantity"] == 6 and s["lines"][0]["plan_lot"] == "Lot 1"
    assert client.get("/api/deliveries/suggestions", params={"article_id": 999}).status_code == 404


# --- Deckung, Nachbestellung, Startbedingung ------------------------------------------------------


def test_follow_up_counts_assigned_stock_without_double_counting(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    deliver(client, env, order)  # vollständig geliefert und zugeordnet
    line = preview(client, [s["id"]]).json()["lines"][0]
    assert (line["demand_quantity"], line["covered_quantity"], line["calculated_quantity"]) == (6, 6, 0)

    put_design(client, env, s, runs=[run(samples=720)])  # Bedarf 11
    line = preview(client, [s["id"]]).json()["lines"][0]
    assert (line["covered_quantity"], line["calculated_quantity"]) == (6, 5)  # nur der Rest wird nachbestellt


def test_closing_an_order_remainder_removes_its_coverage(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    deliver(client, env, allocations=[{"order_line_id": order["lines"][0]["id"], "quantity": 4}])
    assert preview(client, [s["id"]]).json()["lines"][0]["calculated_quantity"] == 0  # 4 zugeordnet + 2 erwartet
    r = client.post(f"/api/orders/{order['id']}/lines/{order['lines'][0]['id']}/close", json={"reason": "Lieferant liefert nicht mehr"})
    assert r.status_code == 200 and r.json()["lines"][0]["closed"] is True and r.json()["lines"][0]["open_quantity"] == 0
    assert preview(client, [s["id"]]).json()["lines"][0]["calculated_quantity"] == 2  # Rest muss neu bestellt werden
    assert client.post(f"/api/orders/{order['id']}/lines/{order['lines'][0]['id']}/close", json={"reason": "x"}).status_code == 409
    assert client.post(f"/api/orders/{order['id']}/lines/{order['lines'][0]['id']}/close", json={"reason": ""}).status_code == 422


def test_start_requires_covered_demand_for_full_start_condition(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    url = f"/api/studies/{s['id']}/status"
    r = client.post(url, json={"to": "running", "confirm": True})
    detail = r.json()["detail"]
    assert r.status_code == 409 and detail["readiness"]["ready"] is False
    assert detail["readiness"]["lines"][0]["missing_units"] == 6

    deliver(client, env, allocations=[{"order_line_id": order["lines"][0]["id"], "quantity": 5}])
    assert client.post(url, json={"to": "running", "confirm": True}).status_code == 409  # offene Bestellung zählt nicht
    deliver(client, env, allocations=[{"order_line_id": order["lines"][0]["id"], "quantity": 1}], expiry=None)
    assert client.post(url, json={"to": "running", "confirm": True}).status_code == 200


def test_per_run_start_condition_only_needs_the_next_run(client, env):  # noqa: F811
    tpl = client.post("/api/templates", json={"name": "PerRun", "start_condition": "per_run", "parameters": STANDARD_PARAMETERS}).json()
    per_run_env = {**env, "template": tpl}
    s = make_study(client, per_run_env, "PR", runs=[run("R1", "Lot 1", 360), run("R2", "Lot 1", 360)])
    order = sent_order(client, env, s)  # Bedarf 11 Flaschen
    assert order["lines"][0]["ordered_quantity"] == 11

    r = get_study(client, s["id"])["readiness"]
    assert r["next_run"]["run_id"] == "R1" and r["next_run"]["covered"] is False
    deliver(client, env, allocations=[{"order_line_id": order["lines"][0]["id"], "quantity": 6}])  # reicht für Run 1 (5,4)
    study = get_study(client, s["id"])
    assert study["readiness"]["next_run"]["covered"] is True and study["readiness"]["fully_covered"] is False
    assert study["start_ready"] is True and study["status"] == "ordered"
    assert client.post(f"/api/studies/{s['id']}/status", json={"to": "running", "confirm": True}).status_code == 200


def test_studies_can_be_filtered_by_material_status_and_start_readiness(client, env):  # noqa: F811
    a, b = make_study(client, env, "A"), make_study(client, env, "B")
    oa = sent_order(client, env, a)
    sent_order(client, env, b)
    deliver(client, env, oa)
    codes = lambda **p: sorted(x["code"] for x in client.get("/api/studies", params=p).json())  # noqa: E731
    assert codes(material_status="complete") == ["A"] and codes(material_status="ordered") == ["B"]
    assert codes(ready=True) == ["A"]
    s = client.get("/api/studies/summary").json()
    assert s["ready_to_start"] == 1 and s["by_status"]["materials_available"] == 1


# --- Verwendbarkeit, Verfall, Lotbindung -----------------------------------------------------------


def test_study_reservation_suggests_usable_stock_and_updates_coverage(client, env):  # noqa: F811
    today = date.today()
    study = make_study(client, env, start=(today + timedelta(days=14)).isoformat())
    order = create(client, [study["id"]]).json()
    order_id, order_line_id = order["id"], order["lines"][0]["id"]
    assert client.patch(f"/api/orders/{order_id}/lines/{order_line_id}", json={"manual_quantity": 2}).status_code == 200
    send(client, order_id)
    for lot, qty, expires_in in [("FR-LATE", 3, 60), ("FR-EARLY", 4, 20), ("FR-SHORT", 10, 7)]:
        assert deliver(client, env, quantity=qty, lot=lot, expiry=(today + timedelta(days=expires_in)).isoformat()).status_code == 201
    path = f"/api/stock/studies/{study['id']}/reservations"
    initial = client.get(path).json()[0]
    assert (initial["missing_units"], initial["open_order_units"], initial["uncovered_after_orders"], initial["free_units"]) == (6, 2, 4, 7)
    assert [(b["label"], b["locations"]) for b in initial["batches"]] == [("FR-EARLY", ["K1"]), ("FR-LATE", ["K1"])]
    request = {
        "article_id": initial["article_id"], "plan_lot": initial["plan_lot"], "device_type": initial["device_type"],
        "batch_id": initial["batches"][0]["id"], "units": 4,
    }
    assert client.post(path, json={**request, "batch_id": batch_of(client, "FR-SHORT")["id"]}).json()["detail"]["code"] == "expired"
    accepted = client.post(path, json=request)
    assert accepted.status_code == 201, accepted.text
    remaining = get_study(client, study["id"])
    line = remaining["readiness"]["lines"][0]
    assert (line["assigned_units"], line["missing_units"], line["open_order_units"], remaining["start_ready"]) == (4, 2, 2, False)
    assert client.get(path).json()[0]["uncovered_after_orders"] == 0
    late = {**request, "batch_id": initial["batches"][1]["id"]}
    assert client.post(path, json={**late, "units": 3}).json()["detail"]["code"] == "reservation_exceeds_need"
    assert client.post(path, json={**late, "units": 2}).status_code == 201
    assert client.get(path).json() == []
    assert get_study(client, study["id"])["start_ready"]
    assert client.get(f"/api/orders/{order_id}").json()["lines"][0]["open_quantity"] == 2
    assert batch_of(client, "FR-EARLY")["physical"] == 4


def test_study_reservation_respects_lot_binding_and_serializes_competing_requests(client, env):  # noqa: F811
    a = make_study(client, env, "RES-A")
    b = make_study(client, env, "RES-B")
    material = {
        "article_id": env["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0",
        "lot_binding": {"Lot 1": "FR-BOUND"},
    }
    for s in (a, b):
        put_design(client, env, s, materials=[material])
    assert deliver(client, env, quantity=1, lot="FR-BOUND").status_code == 201
    assert deliver(client, env, quantity=6, lot="FR-OTHER").status_code == 201
    paths = [f"/api/stock/studies/{s['id']}/reservations" for s in (a, b)]
    options = client.get(paths[0]).json()[0]
    assert [batch["label"] for batch in options["batches"]] == ["FR-BOUND"]
    request = {
        "article_id": options["article_id"], "plan_lot": options["plan_lot"], "device_type": options["device_type"],
        "batch_id": options["batches"][0]["id"], "units": 1,
    }
    wrong = client.post(paths[0], json={**request, "batch_id": batch_of(client, "FR-OTHER")["id"]})
    assert wrong.json()["detail"]["code"] == "lot_binding"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda url: client.post(url, json=request), paths))
    assert sorted(result.status_code for result in results) == [201, 422]
    rejected = next(result for result in results if result.status_code == 422)
    assert rejected.json()["detail"]["code"] == "insufficient_free"
    assert batch_of(client, "FR-BOUND")["free"] == 0


def test_expired_stock_cannot_be_assigned_and_does_not_count(client, env):  # noqa: F811
    s = make_study(client, env, start="2027-03-01")
    order = sent_order(client, env, s)
    r = deliver(client, env, allocations=[{"order_line_id": order["lines"][0]["id"], "quantity": 6}], expiry="2027-02-28")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "expired"  # vor dem Einsatztermin abgelaufen

    ok = deliver(client, env, allocations=[{"order_line_id": order["lines"][0]["id"], "quantity": 6}], expiry="2027-03-01")
    assert ok.status_code == 201  # am Einsatztermin noch verwendbar
    assert get_study(client, s["id"])["status"] == "materials_available"

    b = batch_of(client)
    fix = client.patch(f"/api/stock/batches/{b['id']}", json={"expiry_date": "2027-02-01", "reason": "Verfall laut Etikett korrigiert"})
    assert fix.status_code == 200
    study = get_study(client, s["id"])
    assert study["status"] == "ordered" and study["start_ready"] is False  # Deckung fällt weg
    assert study["readiness"]["lines"][0]["unusable_units"] == 6


def test_expired_batches_are_distinct_in_stock_overview(client, env):  # noqa: F811
    deliver(client, env, quantity=3, lot="OLD", expiry=(date.today() - timedelta(days=1)).isoformat())
    deliver(client, env, quantity=3, lot="SOON", expiry=(date.today() + timedelta(days=20)).isoformat())
    deliver(client, env, quantity=3, lot="LATER", expiry=(date.today() + timedelta(days=80)).isoformat())
    by = {b["label"]: b for b in client.get("/api/stock/batches").json()}
    assert by["OLD"]["expired"] is True and by["OLD"]["free_usable"] == 0 and by["OLD"]["free"] == 3
    assert by["SOON"]["expired"] is False and by["SOON"]["free_usable"] == 3
    s = client.get("/api/stock/summary").json()
    assert (s["batches"], s["expired"], s["expiring_30"], s["expiring_90"], s["with_free_usable_stock"]) == (3, 1, 1, 2, 2)
    labels = lambda **p: sorted(b["label"] for b in client.get("/api/stock/batches", params=p).json())  # noqa: E731
    assert labels(status="expired") == ["OLD"] and labels(status="usable") == ["LATER", "SOON"]
    assert labels(expiry_within=30) == ["SOON"] and labels(q="later") == ["LATER"]
    assert labels(location="k1") == ["LATER", "OLD", "SOON"] and labels(location="zz") == []


def test_lot_binding_is_enforced_and_satisfied_through_aliases(client, env):  # noqa: F811
    client.patch(f"/api/articles/{env['conj']['id']}", json={"dual_lot": True})
    s = make_study(client, env)
    put_design(client, env, s, materials=[{
        "article_id": env["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0", "lot_binding": {"Lot 1": "UA-777"},
    }])
    order = sent_order(client, env, s)
    alloc = [{"order_line_id": order["lines"][0]["id"], "quantity": 6}]

    wrong = deliver(client, env, allocations=alloc, lot="FR-OTHER")
    assert wrong.status_code == 422 and wrong.json()["detail"] == {"code": "lot_binding", "expected": "UA-777", "lot": "FR-OTHER"}
    assert deliver(client, env, allocations=alloc, lot="FR-555", lot_ua="UA-777").status_code == 201
    assert get_study(client, s["id"])["status"] == "materials_available"
    assert client.get("/api/deliveries/suggestions", params={"article_id": env["conj"]["id"]}).json()["lines"] == []  # nichts offen


def test_lot_binding_is_part_of_the_versioned_design(client, env):  # noqa: F811
    s = make_study(client, env)
    out = put_design(client, env, s, materials=[{
        "article_id": env["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0", "lot_binding": {"Lot 1": "FR-1"},
    }])
    assert out["materials"][0]["lot_binding"] == {"Lot 1": "FR-1"}
    snap = client.get(f"/api/studies/{s['id']}/versions/{out['version']}").json()["snapshot"]
    assert snap["materials"][0]["lot_binding"] == {"Lot 1": "FR-1"}


# --- Reservierung, Freigabe, Korrektur ----------------------------------------------------------------


def test_free_stock_counts_only_after_binding_reservation(client, env):  # noqa: F811
    deliver(client, env, quantity=10, lot="FREE")
    s = make_study(client, env)
    assert preview(client, [s["id"]]).json()["lines"][0]["covered_quantity"] == 0  # freier Bestand deckt noch nichts
    b = batch_of(client, "FREE")
    body = {"batch_id": b["id"], "study_id": s["id"], "plan_lot": "Lot 1", "device_type": "Phadia 2.0", "units": 6}
    r = client.post("/api/stock/assign", json=body)
    assert r.status_code == 201, r.text
    assert preview(client, [s["id"]]).json()["lines"][0]["calculated_quantity"] == 0
    assert get_study(client, s["id"])["status"] == "materials_available"  # vorhandener Bestand ersetzt die Bestellung

    over = client.post("/api/stock/assign", json={**body, "units": 5})
    assert over.status_code == 422 and over.json()["detail"]["code"] == "insufficient_free"
    b = batch_of(client, "FREE")
    assert (b["assigned"], b["free"]) == (6, 4)

    rel = client.post("/api/stock/release", json={**body, "units": 6, "reason": "Studie verschoben"})
    assert rel.status_code == 201
    assert get_study(client, s["id"])["status"] == "design_done"  # fällt zurück, keine Bestellung versendet
    assert client.post("/api/stock/release", json={**body, "units": 1}).json()["detail"]["code"] == "insufficient_assigned"


def test_assignment_validation(client, env):  # noqa: F811
    deliver(client, env, quantity=10, lot="V")
    b = batch_of(client, "V")
    draft = make_study(client, env, "D", status="draft")
    s = make_study(client, env)
    base = {"batch_id": b["id"], "plan_lot": "Lot 1", "device_type": "Phadia 2.0", "units": 1}
    assert client.post("/api/stock/assign", json={**base, "study_id": draft["id"]}).json()["detail"]["code"] == "study_status"
    assert client.post("/api/stock/assign", json={**base, "study_id": s["id"], "plan_lot": "Lot 9"}).json()["detail"]["code"] == "unknown_lot"
    assert client.post("/api/stock/assign", json={**base, "study_id": s["id"], "device_type": "Phadia 1.0"}).json()["detail"]["code"] == "not_in_design"
    assert client.post("/api/stock/assign", json={**base, "study_id": s["id"], "units": 0}).status_code == 422
    assert client.post("/api/stock/assign", json={**base, "study_id": 999}).status_code == 404


def test_corrections_are_reversals_that_keep_the_history(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    d = deliver(client, env, order).json()
    receipt_id = d["lines"][0]["receipt_movement_id"]
    assign_id = d["lines"][0]["allocations"][0]["movement_id"]

    # Wareneingang lässt sich nicht stornieren, solange der Bestand zugeordnet ist
    assert client.post(f"/api/stock/movements/{receipt_id}/reverse", json={"reason": "Falsch erfasst"}).json()["detail"]["code"] == "insufficient_free"
    rev = client.post(f"/api/stock/movements/{assign_id}/reverse", json={"reason": "Falsche Studie"})
    assert rev.status_code == 201
    assert client.post(f"/api/stock/movements/{assign_id}/reverse", json={"reason": "nochmal"}).json()["detail"]["code"] == "already_reversed"
    assert client.get(f"/api/orders/{order['id']}").json()["lines"][0]["delivered_quantity"] == 0  # Lieferung wieder offen
    assert get_study(client, s["id"])["status"] == "ordered"

    assert client.post(f"/api/stock/movements/{receipt_id}/reverse", json={"reason": "Falsch erfasst"}).status_code == 201
    b = client.get("/api/stock/batches").json()[0]
    assert b["physical"] == 0
    detail = client.get(f"/api/stock/batches/{b['id']}").json()
    kinds = [m["kind"] for m in detail["movements"]]
    assert kinds.count("reversal") == 2 and kinds.count("receipt") == 1 and kinds.count("assign") == 1  # nichts gelöscht
    assert [m["reversed"] for m in detail["movements"] if m["kind"] in ("receipt", "assign")] == [True, True]
    assert client.post("/api/stock/movements/999/reverse", json={"reason": "x"}).status_code == 404
    log = client.get("/api/audit", params={"entity_type": "stock_movement"}).json()
    assert [e["action"] for e in log] == ["reverse", "reverse"]
    reversal_id = rev.json()["movement_id"]
    assert client.post(f"/api/stock/movements/{reversal_id}/reverse", json={"reason": "x"}).json()["detail"]["code"] == "not_reversible"


def test_corrections_need_a_reason(client, env):  # noqa: F811
    deliver(client, env, quantity=1)
    b = batch_of(client)
    assert client.patch(f"/api/stock/batches/{b['id']}", json={"expiry_date": "2036-01-01"}).status_code == 422
    ok = client.patch(f"/api/stock/batches/{b['id']}", json={"bulk_manufacture_date": "2026-05-05", "reason": "SAP-Auszug"})
    assert ok.json()["bulk_manufacture_date"] == "2026-05-05"
    entry = client.get("/api/audit", params={"entity_type": "batch", "entity_id": b["id"]}).json()[0]
    assert entry["reason"] == "SAP-Auszug" and entry["old_value"]["bulk_manufacture_date"] is None


# --- Abschluss -------------------------------------------------------------------------------------------


def test_closing_a_study_releases_unused_stock_for_other_studies(client, env):  # noqa: F811
    a, b = make_study(client, env, "A"), make_study(client, env, "B")
    order = sent_order(client, env, a)
    deliver(client, env, order)
    client.post(f"/api/studies/{a['id']}/status", json={"to": "running", "confirm": True})
    assert client.post(f"/api/studies/{a['id']}/status", json={"to": "done", "confirm": True}).status_code == 200

    batch = batch_of(client)
    assert (batch["assigned"], batch["free"]) == (0, 6)  # freigegeben, Verbrauch wäre bereits abgebucht
    detail = client.get(f"/api/stock/batches/{batch['id']}").json()
    assert detail["movements"][0]["kind"] == "release" and detail["movements"][0]["reason"] == "Studienabschluss"
    assert client.post("/api/stock/assign", json={"batch_id": batch["id"], "study_id": b["id"], "plan_lot": "Lot 1", "device_type": "Phadia 2.0", "units": 6}).status_code == 201
    assert get_study(client, b["id"])["status"] == "materials_available"

    # Wiederöffnung reserviert nicht automatisch zurück
    reopened = client.post(f"/api/studies/{a['id']}/reopen", json={"confirm": True, "reason": "Nachmessung"}).json()
    assert reopened["status"] == "running" and batch_of(client)["assigned"] == 6
    assert [x["study_code"] for x in batch_of(client)["assignments"]] == ["B"]


def test_open_order_remainders_must_be_clarified_before_closing(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    deliver(client, env, allocations=[{"order_line_id": order["lines"][0]["id"], "quantity": 6}])
    assert client.post(f"/api/studies/{s['id']}/status", json={"to": "running", "confirm": True}).status_code == 200
    # Mehrbedarf während der Durchführung führt zu einer Nachbestellung, die nicht geliefert wird
    put_design(client, env, s, runs=[run(samples=720)])
    follow = send(client, create(client, [s["id"]], follow_up=True).json()["id"])
    r = client.post(f"/api/studies/{s['id']}/status", json={"to": "done", "confirm": True})
    assert r.status_code == 409 and r.json()["detail"]["blockers"][0]["open_units"] == 5
    client.post(f"/api/orders/{follow['id']}/lines/{follow['lines'][0]['id']}/close", json={"reason": "wird nicht mehr benötigt"})
    assert client.post(f"/api/studies/{s['id']}/status", json={"to": "done", "confirm": True}).status_code == 200


# --- Rechte -------------------------------------------------------------------------------------------------


def test_plain_users_can_book_deliveries_and_reserve_stock(client, env, user_headers):  # noqa: F811
    r = deliver(client, env, quantity=10, lot="U", headers=user_headers)
    assert r.status_code == 201 and r.json()["received_by"] == NORMAL.upper()
    s = make_study(client, env)  # Owner ist der Admin
    b = batch_of(client, "U")
    body = {"batch_id": b["id"], "study_id": s["id"], "plan_lot": "Lot 1", "device_type": "Phadia 2.0", "units": 2}
    assert client.post("/api/stock/assign", json=body, headers=user_headers).status_code == 201
    assert client.post("/api/stock/release", json=body, headers=user_headers).status_code == 201
    assert len(client.get("/api/stock/batches", headers=user_headers).json()) == 1
    assert client.get("/api/deliveries", headers=user_headers).status_code == 200


def test_correcting_a_batch_informs_owners_of_assigned_studies(client, env, user_headers):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    deliver(client, env, order)
    b = batch_of(client)
    r = client.patch(f"/api/stock/batches/{b['id']}", json={"expiry_date": "2036-01-01", "reason": "Etikett"}, headers=user_headers)
    assert r.status_code == 200 and r.json()["notify_owners"] == [ADMIN.upper()]
    assert client.patch(f"/api/stock/batches/{b['id']}", json={"expiry_date": "2037-01-01", "reason": "x"}).json()["notify_owners"] == []


def test_stock_readiness_endpoint_describes_missing_units(client, env):  # noqa: F811
    s = make_study(client, env)
    sent_order(client, env, s)
    r = client.get(f"/api/studies/{s['id']}/readiness").json()
    line = r["lines"][0]
    assert (r["ready"], r["fully_covered"], line["required_units"], line["assigned_units"], line["open_order_units"], line["missing_units"]) == (False, False, 6, 0, 6, 6)


def test_stock_overview_is_independent_of_study_archive_visibility(client, env):  # noqa: F811
    # Der Archivzugriff beschränkt Studienansichten, nicht den physischen Chargenbestand
    s = make_study(client, env)
    order = sent_order(client, env, s)
    deliver(client, env, order)
    client.post(f"/api/studies/{s['id']}/status", json={"to": "running", "confirm": True})
    client.post(f"/api/studies/{s['id']}/status", json={"to": "done", "confirm": True})
    with client.app.state.session_factory() as db:
        db.scalar(select(Study).where(Study.id == s["id"])).archived_at = utcnow() - timedelta(days=400)
        db.commit()
    assert len(client.get("/api/stock/batches").json()) == 1
