from tests.conftest import ADMIN
from tests.test_delivery_import import FIRST, fill, new_form
from tests.test_delivery_import import upload as upload_form
from tests.test_orders import create, env, make_study, run, send  # noqa: F401
from tests.test_result_import import SAMPLES, book, lab, resolve_test, result_file, stocked  # noqa: F401
from tests.test_result_import import upload as upload_result
from tests.test_stock import deliver, sent_order


# --- Bestellungen / Lieferungen ----------------------------------------------------------------------


def listing(client, **params):
    return client.get("/api/orders", params=params).json()


def test_order_filters_cover_group_owner_article_lot_and_delivery_dates(client, env):  # noqa: F811
    s = make_study(client, env)
    order = sent_order(client, env, s)
    ids = lambda **p: [o["id"] for o in listing(client, **p)]  # noqa: E731

    assert ids(group_id=env["group"]["id"]) == [order["id"]] and ids(group_id=env["group"]["id"] + 99) == []
    assert ids(owner=ADMIN) == [order["id"]] and ids(owner="EMEA\\SOMEONE") == []
    for needle in (order["order_no"], "86-1002", "IgG", "Lot 1"):  # Bestell-ID, Artikelnummer, Artikelname, Plan-Lot
        assert ids(q=needle) == [order["id"]], needle
    assert ids(q="FR-1") == [] and ids(q="zzz") == []
    deliver(client, env, order)
    assert ids(q="FR-1") == [order["id"]]  # gelieferte Charge

    assert ids(needed_from="2027-03-01", needed_to="2027-03-01") == [order["id"]]
    assert ids(needed_from="2027-03-02") == [] and ids(needed_to="2027-02-28") == []
    assert listing(client)[0]["next_needed_by"] is None  # vollständig geliefert: keine offene Position
    other = make_study(client, env, "S2", runs=[run(samples=100)])
    follow = sent_order(client, env, other)
    row = next(o for o in listing(client) if o["id"] == follow["id"])
    assert row["next_needed_by"] == "2027-03-01"
    assert client.get("/api/orders/summary", params={"group_id": env["group"]["id"] + 99}).json()["orders"] == 0  # Kennzahlen folgen den Filtern


# --- Studien --------------------------------------------------------------------------------------------


def test_study_search_matches_study_id_and_test(client, env):  # noqa: F811
    make_study(client, env, "ABC-1")
    names = lambda q: [x["code"] for x in client.get("/api/studies", params={"q": q}).json()]  # noqa: E731
    assert names("abc") == ["ABC-1"] and names("70") == ["ABC-1"] and names("nothing") == []


# --- Materialbestand ----------------------------------------------------------------------------------------


def test_stock_filters_by_category_unit_and_expiry_range_and_shows_consumption(client, lab):  # noqa: F811
    client.patch(f"/api/articles/{lab['conj']['id']}", json={"category": "Conjugate"})
    stocked(client, lab)
    names = lambda **p: sorted(b["article_no"] for b in client.get("/api/stock/batches", params=p).json())  # noqa: E731
    assert names() == ["86-1002-01", "86-2002-01"]
    assert names(category="Conjugate") == ["86-1002-01"] and names(category="Other") == []
    assert names(unit="Flasche") == ["86-1002-01", "86-2002-01"] and names(unit="Kit") == []
    assert names(expiry_from="2035-12-31", expiry_to="2035-12-31") == names() and names(expiry_to="2035-12-30") == []
    assert client.get("/api/stock/summary", params={"category": "Conjugate"}).json()["batches"] == 1

    imp = upload_result(client, result_file(SAMPLES), lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    assert book(client, imp["id"]).status_code == 200
    batch = next(b for b in client.get("/api/stock/batches").json() if b["article_no"] == "86-1002-01")
    assert (batch["consumed"], batch["physical"], batch["category"]) == (0.03, 5.97, "Conjugate")  # Verbrauch bleibt ausgewiesen


# --- Gemeinsame offene Zuordnungsliste -----------------------------------------------------------------------


def test_open_assignment_list_combines_delivery_and_result_imports(client, lab, user_headers):  # noqa: F811
    sent_order(client, lab, lab["study"])
    form = new_form(client).content
    upload_form(client, fill(form, {FIRST: {"Gelieferte Menge": 1}}))
    stocked(client, lab)
    res = upload_result(client, result_file(SAMPLES), lab["study"]["id"], "lauf.txt").json()

    r = client.get("/api/open-assignments", headers=user_headers)  # Ansicht steht allen Rollen offen
    assert r.status_code == 200
    data = r.json()
    assert data["kpis"] == {"open_rows": 4, "incomplete": 4, "ready": 0, "delivery_imports": 1, "result_imports": 1}
    by_kind = {k: [i for i in data["items"] if i["kind"] == k] for k in ("delivery", "result")}
    assert len(by_kind["delivery"]) == 1 and len(by_kind["result"]) == 3
    d = by_kind["delivery"][0]
    assert d["missing"] == ["data"] and d["ref"] == str(FIRST) and d["study_code"] == "S1" and d["filename"] == "lieferung.xlsx"
    assert {"lot_missing", "delivered_on_missing"} <= set(d["issues"]) and "1" in d["value"]
    x = by_kind["result"][0]
    assert x["missing"] == ["test"] and x["run_id"] == "R1" and x["import_id"] == res["id"] and x["value"].endswith("T1/SAM")
    assert "test" in data["missing_types"] and "data" in data["missing_types"]

    get = lambda **p: client.get("/api/open-assignments", params=p).json()  # noqa: E731
    assert get(kind="result")["kpis"]["open_rows"] == 3 and get(kind="delivery")["kpis"]["open_rows"] == 1
    assert get(missing="test")["kpis"]["open_rows"] == 3 and get(missing="data")["kpis"]["open_rows"] == 1
    assert get(study_id=lab["study"]["id"])["kpis"]["open_rows"] == 4 and get(study_id=999)["kpis"]["open_rows"] == 0
    assert get(q="lauf")["kpis"]["open_rows"] == 3 and get(q="lieferung")["kpis"]["open_rows"] == 1
    assert get(date_from="2999-01-01")["kpis"]["open_rows"] == 0 and get(date_to="2999-01-01")["kpis"]["open_rows"] == 4

    resolve_test(client, res["id"])
    after = get()
    assert after["kpis"]["ready"] == 3 and after["kpis"]["incomplete"] == 1 and get(missing="none")["kpis"]["open_rows"] == 3
    assert book(client, res["id"]).status_code == 200
    assert get()["kpis"] == {"open_rows": 1, "incomplete": 1, "ready": 0, "delivery_imports": 1, "result_imports": 0}  # gebuchte Zeilen verschwinden
