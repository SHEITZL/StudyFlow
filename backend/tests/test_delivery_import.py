from base64 import b64encode
from datetime import date
from io import BytesIO

from openpyxl import Workbook, load_workbook

from tests.test_orders import create, env, make_study, run, send  # noqa: F401
from tests.test_stock import FAR, get_study, sent_order

HEADER_ROW = 6
FIRST = HEADER_ROW + 1


def new_form(client, order_ids=None, headers=None):
    return client.post("/api/delivery-forms", json={"order_ids": order_ids or []}, headers=headers or {})


def columns(ws):
    return {c.value: c.column for c in ws[HEADER_ROW] if c.value}


def fill(content, rows):
    """Trägt Werte je Excel-Zeile und Spaltenüberschrift in das Formular ein."""
    wb = load_workbook(BytesIO(content))
    ws = wb["Lieferung"]
    cols = columns(ws)
    for row, values in rows.items():
        for header, value in values.items():
            ws.cell(row, cols[header], value)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def upload(client, content, name="lieferung.xlsx", headers=None):
    return client.post("/api/delivery-imports", params={"filename": name}, content=content, headers=headers or {})


def delivery(lot="FR-1", qty=6, **extra):
    return {"Lot (FR)": lot, "Gelieferte Menge": qty, "Lieferdatum": date(2026, 12, 14), "Verfall (Flasche)": date(2035, 12, 31), "Lagerort": "K1", **extra}


def book(client, imp, row_ids=None, headers=None):
    return client.post(f"/api/delivery-imports/{imp['id']}/book", json={"row_ids": row_ids}, headers=headers or {})


def codes(item):
    return {i["code"] for i in item["issues"]}


def two_studies(client, env):  # noqa: F811
    a, b = make_study(client, env, "A"), make_study(client, env, "B", runs=[run(samples=100)])  # A braucht 6, B braucht 2
    send(client, create(client, [a["id"], b["id"]]).json()["id"])
    return a, b


def rows_by_study(content):
    ws = load_workbook(BytesIO(content))["Lieferung"]
    cols = columns(ws)
    return {ws.cell(r, cols["Studie"]).value: r for r in range(FIRST, FIRST + 2)}


# --- Formular erzeugen ------------------------------------------------------------------------------


def test_form_lists_open_positions_with_unique_form_and_position_numbers(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    r = new_form(client)
    assert r.status_code == 200 and r.headers["content-disposition"].endswith('.xlsx"')
    ws = load_workbook(BytesIO(r.content))["Lieferung"]
    cols = columns(ws)
    assert ws["B2"].value.startswith("LF-")
    row = {h: ws.cell(FIRST, c).value for h, c in cols.items()}
    assert (row["Pos."], row["Bestellung"], row["Studie"], row["Artikel-Nr."], row["Plan-Lot"]) == (1, order["order_no"], "S1", "86-1002-01", "Lot 1")
    assert row["Offen"] == 6 and row["Einheit"] == order["lines"][0]["quantity_unit"]
    assert new_form(client).json is not None and new_form(client).headers["content-disposition"] != r.headers["content-disposition"]


def test_form_needs_a_sent_order_with_open_quantity(client, env):  # noqa: F811
    s = make_study(client, env)
    assert new_form(client).json()["detail"]["code"] == "no_open_lines"  # nichts bestellt
    order = sent_order(client, env, s)
    assert new_form(client, [order["id"] + 99]).json()["detail"]["code"] == "no_open_lines"
    imp = upload(client, fill(new_form(client).content, {FIRST: delivery()})).json()
    assert book(client, imp).status_code == 200
    assert new_form(client).json()["detail"]["code"] == "no_open_lines"  # vollständig geliefert


# --- Import und Buchung ---------------------------------------------------------------------------


def test_preview_edits_can_be_discarded_and_the_same_file_can_be_confirmed(client, env):  # noqa: F811
    study = make_study(client, env)
    order = sent_order(client, env, study)
    content = fill(new_form(client).content, {FIRST: delivery()})
    payload = {"filename": "lieferung.xlsx", "content": b64encode(content).decode("ascii")}
    preview_url = "/api/delivery-imports/preview"
    confirm_url = "/api/delivery-imports/confirm"

    def assert_no_import():
        assert client.get("/api/delivery-imports").json() == []
        assert client.get("/api/open-assignments").json()["kpis"]["delivery_imports"] == 0
        assert client.get("/api/audit", params={"entity_type": "delivery_import"}).json() == []
        assert client.get("/api/deliveries").json() == []
        assert client.get("/api/stock/batches").json() == []

    original = client.post(preview_url, json=payload)
    assert original.status_code == 200, original.text
    assert original.json()["items"][0]["data"]["lot_fr"] == "FR-1"
    edited = {
        **payload,
        "changes": {FIRST: {"data": {"lot_fr": "FR-EDIT", "quantity": "4"},
                            "allocations": [{"order_line_id": order["lines"][0]["id"], "quantity": 3}]}},
    }
    checked = client.post(preview_url, params={"row_no": FIRST}, json=edited)
    assert checked.status_code == 200, checked.text
    assert checked.json()["items"][0]["data"]["lot_fr"] == "FR-EDIT"
    assert checked.json()["items"][0]["surplus"] == 1
    assert_no_import()

    reopened = client.post(preview_url, json=payload)
    assert reopened.json() == original.json()
    invalid = client.post(confirm_url, json={**payload, "changes": {FIRST + 1: {"ignore": True}}})
    assert invalid.status_code == 422 and invalid.json()["detail"]["code"] == "row_not_found"
    assert_no_import()

    accepted = client.post(confirm_url, json=edited)
    assert accepted.status_code == 201, accepted.text
    row = accepted.json()["items"][0]
    assert row["source"]["lot_fr"] == "FR-1"
    assert row["data"]["lot_fr"] == "FR-EDIT" and row["surplus"] == 1 and row["confirmed"]
    assert client.get("/api/stock/batches").json() == []
    duplicate = client.post(confirm_url, json=edited)
    assert duplicate.status_code == 409 and duplicate.json()["detail"]["import_id"] == accepted.json()["id"]
    assert book(client, accepted.json()).status_code == 200
    assert client.get("/api/stock/batches").json()[0]["physical"] == 4


def test_filled_form_is_imported_checked_and_booked(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    content = fill(new_form(client).content, {FIRST: delivery()})
    r = upload(client, content)
    assert r.status_code == 201, r.text
    imp = r.json()
    assert (imp["rows"], imp["open_rows"]) == (1, 1) and imp["form_no"].startswith("LF-")
    item = imp["items"][0]
    assert item["ready"] and item["issues"] == [] and item["position"]["study_code"] == "S1" and item["needs_confirmation"] is False
    assert item["data"]["delivered_on"] == "2026-12-14" and item["data"]["expiry_date"] == FAR
    assert [c["allocated"] for c in item["candidates"]] == [6] and item["surplus"] == 0

    booked = book(client, imp)
    assert booked.status_code == 200, booked.text
    body = booked.json()
    assert body["deliveries"][0]["delivery_no"].startswith("WE-") and body["open_rows"] == 0
    assert body["items"][0]["status"] == "booked" and body["items"][0]["delivery_no"] == body["deliveries"][0]["delivery_no"]
    o = client.get(f"/api/orders/{order['id']}").json()
    assert o["delivery_state"] == "complete"
    assert get_study(client, s["id"])["material_status"] == "complete"
    batch = client.get("/api/stock/batches").json()[0]
    assert (batch["label"], batch["physical"], batch["assigned"]) == ("FR-1", 6, 6)
    assert client.get(f"/api/deliveries/{body['deliveries'][0]['id']}").json()["received_by"]


def test_same_file_cannot_be_imported_twice(client, env):  # noqa: F811
    s = make_study(client, env)
    sent_order(client, env, s)
    content = fill(new_form(client).content, {FIRST: delivery()})
    first = upload(client, content).json()
    again = upload(client, content)
    assert again.status_code == 409 and again.json()["detail"] == {"code": "duplicate_file", "import_id": first["id"]}


def test_reimport_of_a_booked_position_is_blocked(client, env):  # noqa: F811
    s = make_study(client, env)
    sent_order(client, env, s)
    form = new_form(client).content
    first = upload(client, fill(form, {FIRST: delivery()})).json()
    assert book(client, first).status_code == 200
    again = upload(client, fill(form, {FIRST: delivery(qty=6, Lagerort="K2")})).json()  # geänderte Datei, gleiche Position
    item = again["items"][0]
    assert "duplicate_position" in codes(item) and not item["ready"]
    assert book(client, again).json()["detail"]["code"] == "nothing_to_book"
    assert client.get("/api/stock/batches").json()[0]["physical"] == 6  # keine Doppelbuchung


def test_incomplete_rows_are_listed_and_booked_only_after_completion(client, env):  # noqa: F811
    s = make_study(client, env)
    sent_order(client, env, s)
    imp = upload(client, fill(new_form(client).content, {FIRST: {"Gelieferte Menge": 6}})).json()
    item = imp["items"][0]
    assert codes(item) == {"lot_missing", "delivered_on_missing", "expiry_missing"} and not item["ready"]
    assert item["source"]["quantity"] == "6" and item["row_no"] == FIRST

    refused = book(client, imp, [item["id"]])
    assert refused.status_code == 422 and refused.json()["detail"] == {"code": "rows_not_ready", "row_ids": [item["id"]]}
    assert book(client, imp).json()["detail"]["code"] == "nothing_to_book"
    assert client.get("/api/stock/batches").json() == []

    fixed = client.patch(
        f"/api/delivery-imports/{imp['id']}/rows/{item['id']}",
        json={"data": {"lot_fr": "FR-9", "delivered_on": "14.12.2026", "expiry_date": "31.12.2035"}},
    )
    assert fixed.status_code == 200 and fixed.json()["ready"] and fixed.json()["data"]["delivered_on"] == "2026-12-14"
    assert book(client, imp, [item["id"]]).status_code == 200
    assert client.get("/api/stock/batches").json()[0]["label"] == "FR-9"


def test_invalid_values_unit_and_article_are_reported(client, env):  # noqa: F811
    s = make_study(client, env)
    sent_order(client, env, s)
    content = fill(new_form(client).content, {
        FIRST: delivery(qty="abc", Einheit="Palette", Lieferdatum="gestern"),
        FIRST + 1: {"Artikel-Nr.": "NOPE", "Gelieferte Menge": 1, "Lot (FR)": "X"},
    })
    items = upload(client, content).json()["items"]
    assert {"quantity_invalid", "unit_mismatch", "date_invalid"} <= codes(items[0])
    assert items[0]["article"]["units"] and items[0]["position"]["pos_no"] == 1
    assert "article_unknown" in codes(items[1]) and items[1]["position"] is None
    assert upload(client, fill(new_form(client).content, {FIRST: delivery(qty=-1)})).json()["items"][0]["issues"][0]["code"] == "quantity_invalid"


def test_unmodified_and_foreign_files_are_rejected(client, env):  # noqa: F811
    s = make_study(client, env)
    sent_order(client, env, s)
    assert upload(client, new_form(client).content).json()["detail"]["code"] == "no_rows"  # nichts eingetragen
    assert upload(client, b"kein Excel").json()["detail"]["code"] == "file_invalid"
    assert upload(client, b"PK\x03\x04 kaputt").json()["detail"]["code"] == "file_invalid"
    plain = BytesIO()
    Workbook().save(plain)
    assert upload(client, plain.getvalue()).json()["detail"]["code"] == "form_layout"


def test_ignored_rows_are_not_booked_and_close_the_import(client, env):  # noqa: F811
    s = make_study(client, env)
    sent_order(client, env, s)
    imp = upload(client, fill(new_form(client).content, {FIRST: delivery()})).json()
    row = imp["items"][0]
    r = client.patch(f"/api/delivery-imports/{imp['id']}/rows/{row['id']}", json={"ignore": True})
    assert r.json()["status"] == "ignored"
    assert client.get("/api/delivery-imports", params={"open_only": True}).json() == []
    assert client.get("/api/delivery-imports").json()[0]["ignored_rows"] == 1
    assert book(client, imp).json()["detail"]["code"] == "nothing_to_book"
    client.patch(f"/api/delivery-imports/{imp['id']}/rows/{row['id']}", json={"ignore": False})
    assert client.get("/api/delivery-imports", params={"open_only": True}).json()[0]["open_rows"] == 1


# --- Zuordnung bei mehreren Studien -------------------------------------------------------------------


def test_delivery_over_several_studies_needs_a_confirmed_allocation(client, env, user_headers):  # noqa: F811
    two_studies(client, env)
    form = new_form(client).content
    row = rows_by_study(form)
    imp = upload(client, fill(form, {row["A"]: delivery(qty=8)})).json()
    item = imp["items"][0]
    assert item["needs_confirmation"] and "allocation_unconfirmed" in codes(item) and not item["ready"]
    assert {(c["study_code"], c["proposed"]) for c in item["candidates"]} == {("A", 6), ("B", 2)}  # eigene Position zuerst, Rest folgt
    assert book(client, imp, [item["id"]]).status_code == 422

    url = f"/api/delivery-imports/{imp['id']}/rows/{item['id']}"
    assert client.patch(url, json={"confirm_allocations": True}, headers=user_headers).status_code == 403  # RM-35: nicht für User
    assert client.patch(url, json={"data": {"location": "K9"}}, headers=user_headers).status_code == 200  # Erfassung bleibt erlaubt
    confirmed = client.patch(url, json={"confirm_allocations": True}).json()
    assert confirmed["ready"] and confirmed["confirmed"] and confirmed["confirmed_by"]

    assert book(client, imp, headers=user_headers).status_code == 200
    batch = client.get("/api/stock/batches").json()[0]
    assert (batch["physical"], batch["assigned"], batch["free"]) == (8, 8, 0)  # physisch nur einmal
    assert {(a["study_code"], a["units"]) for a in batch["assignments"]} == {("A", 6), ("B", 2)}
    assert client.get("/api/orders/summary").json()["open_positions"] == 0


def test_manual_allocation_keeps_the_rest_as_free_stock_and_resets_on_quantity_change(client, env):  # noqa: F811
    a, b = two_studies(client, env)
    form = new_form(client).content
    row = rows_by_study(form)
    imp = upload(client, fill(form, {row["A"]: delivery(qty=8)})).json()
    item = imp["items"][0]
    lines = {c["study_code"]: c["order_line_id"] for c in item["candidates"]}
    url = f"/api/delivery-imports/{imp['id']}/rows/{item['id']}"

    r = client.patch(url, json={"allocations": [
        {"order_line_id": lines["A"], "quantity": 6}, {"order_line_id": lines["B"], "quantity": 1},
    ]}).json()
    assert r["ready"] and r["surplus"] == 1
    too_much = client.patch(url, json={"allocations": [{"order_line_id": lines["B"], "quantity": 5}]}).json()
    assert {"allocation_exceeds_open"} <= codes(too_much) and not too_much["ready"]
    over = client.patch(url, json={"allocations": [
        {"order_line_id": lines["A"], "quantity": 6}, {"order_line_id": lines["B"], "quantity": 2},
    ], "data": {"quantity": "7"}}).json()
    assert "allocation_exceeds_delivery" in codes(over)
    reset = client.patch(url, json={"data": {"quantity": "8"}}).json()  # Mengenänderung verwirft die Bestätigung
    assert not reset["confirmed"] and "allocation_unconfirmed" in codes(reset)

    client.patch(url, json={"allocations": [{"order_line_id": lines["A"], "quantity": 6}, {"order_line_id": lines["B"], "quantity": 1}]})
    assert book(client, imp).status_code == 200
    batch = client.get("/api/stock/batches").json()[0]
    assert (batch["physical"], batch["assigned"], batch["free"]) == (8, 7, 1)
    assert get_study(client, b["id"])["material_status"] == "partial"
    assert get_study(client, a["id"])["material_status"] == "complete"


def test_extra_row_without_position_is_assigned_by_the_user(client, env):  # noqa: F811
    s = make_study(client, env)
    sent_order(client, env, s)
    content = fill(new_form(client).content, {FIRST + 1: {"Artikel-Nr.": "86-1002-01", **delivery(qty=6)}})
    imp = upload(client, content).json()
    item = imp["items"][0]
    assert item["position"] is None and item["article"]["article_no"] == "86-1002-01"
    assert codes(item) == {"unit_missing"}  # ohne Position keine Vorbelegung der Einheit

    url = f"/api/delivery-imports/{imp['id']}/rows/{item['id']}"
    filled = client.patch(url, json={"data": {"unit": item["article"]["units"][0]}}).json()
    assert codes(filled) == {"allocation_unconfirmed"}
    ready = client.patch(url, json={"confirm_allocations": True}).json()
    assert ready["ready"] and sum(c["allocated"] or 0 for c in ready["candidates"]) > 0
    assert book(client, imp).status_code == 200
    assert get_study(client, s["id"])["material_status"] == "complete"


def test_delivery_without_open_demand_is_booked_as_free_stock(client, env):  # noqa: F811
    s = make_study(client, env)
    sent_order(client, env, s)
    first = upload(client, fill(new_form(client).content, {FIRST: delivery()})).json()
    assert book(client, first).status_code == 200
    # Zusätzliche Lieferung ohne offene Bestellposition: keine Bestätigung nötig, Menge bleibt frei
    wb = Workbook()
    ws = wb.active
    ws.title = "Lieferung"
    for c, h in enumerate(["Pos.", "Artikel-Nr.", "Gelieferte Menge", "Einheit", "Lot (FR)", "Lieferdatum", "Verfall (Flasche)"], 1):
        ws.cell(HEADER_ROW, c, h)
    for c, v in enumerate([None, "86-1002-01", 3, "Flasche", "FR-1", date(2026, 12, 15), None], 1):
        ws.cell(FIRST, c, v)
    out = BytesIO()
    wb.save(out)
    imp = upload(client, out.getvalue()).json()
    item = imp["items"][0]
    assert item["ready"] and item["candidates"] == [] and item["surplus"] == 3  # Charge FR-1 ist bekannt, Verfall nicht nötig
    assert book(client, imp).status_code == 200
    assert client.get("/api/stock/batches").json()[0]["free"] == 3


def test_deliveries_with_different_dates_become_separate_deliveries(client, env):  # noqa: F811
    two_studies(client, env)
    form = new_form(client).content
    row = rows_by_study(form)
    content = fill(form, {
        row["A"]: delivery(lot="FR-1", qty=6),
        row["B"]: {**delivery(lot="FR-2", qty=2), "Lieferdatum": date(2026, 12, 15)},
    })
    imp = upload(client, content).json()
    assert all(i["ready"] for i in imp["items"])
    body = book(client, imp).json()
    assert len(body["deliveries"]) == 2
    assert {b["label"] for b in client.get("/api/stock/batches").json()} == {"FR-1", "FR-2"}


def test_booking_error_rolls_everything_back_and_names_the_row(client, env):  # noqa: F811
    two_studies(client, env)
    form = new_form(client).content
    row = rows_by_study(form)
    first = upload(client, fill(form, {row["A"]: delivery(lot="FR-1", qty=6, **{"Verfall (Flasche)": date(2035, 12, 31)})})).json()
    assert book(client, first).status_code == 200
    # Zweite Datei nennt dieselbe Charge mit abweichendem Verfall
    other = fill(form, {row["B"]: delivery(lot="FR-1", qty=2, **{"Verfall (Flasche)": date(2036, 1, 1)})})
    imp = upload(client, other).json()
    r = book(client, imp)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "expiry_conflict" and r.json()["detail"]["row_id"] == imp["items"][0]["id"]
    assert client.get("/api/stock/batches").json()[0]["physical"] == 6
    assert client.get(f"/api/delivery-imports/{imp['id']}").json()["open_rows"] == 1
