from decimal import Decimal as D

import pytest

from app.services.result_import import ImportFileError, parse_file
from tests.conftest import NORMAL
from tests.test_orders import env, make_study, run  # noqa: F401
from tests.test_stock import FAR, batch_of, get_study, put_design

HEAD = (
    "(Seq)=(Identity);(MeasTime);(Status);(Method);(Sample);(Request);(Test);(Type);(Lot-CAP);(Exp-CAP);(Lot-Sample);"
    "(Exp-Sample);(Lot-Conj);(Exp-Conj);(Lot-Subs);(Exp-Subs);(Errors);(ErrorCode)"
)


def result_file(rows, *, version="1.0", serial="SN-1", minute0=0) -> bytes:
    """Synthetische Ergebnisdatei im UniCAP-Format; jede Zeile ist (Typ, Probe, Lot-Conj, Lot-Subs, Fehler)."""
    lines = [
        "[FILE]", "Type=UniCAP DATA MANAGER ASSAY RESULT FILE", f"FormatVersion={version}",
        "[INFORMATION]",
        "(Identity)=(Start Time);(End Time);(RunSetup);(InstrName);(InstrID);(UDM Version);(InstrType);(Mode);(SavedBy);(InstrSerialNo)",
        f"1=2026-12-14, 10:00:00;2026-12-14,11:00:00;SETUP;I1;66;1.0;2;1;Tester;{serial}",
        "[RESULTS]", HEAD,
    ]
    for i, (typ, sample, conj, subs, errors) in enumerate(rows, start=1):
        minute = minute0 + i
        lines.append(f"{i}=1000;2026-12-14,10:{minute % 60:02d}:{minute // 60:02d};1;M;{sample};;T1;{typ};CAP1;0;;0;{conj};0;{subs};0;{errors};")
    lines += ["[MEAN]", "(Seq)=(Type);(Group);(Sample);(Test);(Resp)", "1=CAL;1;CAL-1;T1;5"]
    return "\r\n".join(lines).encode("cp1252")


SAMPLES = [("SAM", f"S{i}", "CONJ1", "SUBS1", "0") for i in range(3)]
CALS = [("CAL", "CAL-1", "CONJ1", "SUBS1", "0") for _ in range(2)]
CALS_OTHER = [("CAL", "CAL-1", "CONJ3", "SUBS1", "0") for _ in range(2)]


@pytest.fixture
def lab(client, env):  # noqa: F811
    """Studie mit Conjugate (Verbrauch Probe 1, Kalibrator 2) und Substrat (Probe 1, Kalibrator 1) und zugeordnetem Bestand."""
    subs = client.post(
        "/api/articles",
        json={"article_no": "86-2002-01", "name": "Substrate", "material_unit": "Flasche", "consumption_per_material_unit": 50, "material_units_per_package": 1},
    ).json()
    for art, det, amount in ((env["conj"], "calibrator", 2), (subs, "sample", 1), (subs, "calibrator", 1)):
        r = client.post(
            "/api/consumption-rules",
            json={"assay_id": env["assay"]["id"], "device_type": "Phadia 2.0", "article_id": art["id"], "determination_type": det, "amount_per_determination": amount},
        )
        assert r.status_code in (200, 201), r.text
    s = make_study(client, env, "S1")
    put_design(
        client, env, s,
        materials=[
            {"article_id": env["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0"},
            {"article_id": subs["id"], "role": "development", "device_type": "Phadia 2.0"},
        ],
    )
    return dict(env, study=s, subs=subs)


def stock_in(client, lab, article, lot, quantity, assign=None, study=None):
    r = client.post(
        "/api/deliveries",
        json={"delivered_on": "2026-12-01", "lines": [{"article_id": article["id"], "lot_fr": lot, "expiry_date": FAR, "quantity": quantity, "unit": "Flasche"}]},
    )
    assert r.status_code == 201, r.text
    batch = batch_of(client, lot)
    if assign:
        a = client.post(
            "/api/stock/assign",
            json={"batch_id": batch["id"], "study_id": (study or lab["study"])["id"], "plan_lot": "Lot 1", "device_type": "Phadia 2.0", "units": assign},
        )
        assert a.status_code == 201, a.text
    return batch


def stocked(client, lab, **kw):
    stock_in(client, lab, lab["conj"], "CONJ1", kw.get("conj", 6), assign=kw.get("conj_assign", 6))
    stock_in(client, lab, lab["subs"], "SUBS1", kw.get("subs", 11), assign=kw.get("subs_assign", 11))


def upload(client, content, study_id, name="lauf.txt", headers=None):
    return client.post("/api/result-imports", params={"study_id": study_id, "filename": name}, content=content, headers=headers or {})


def resolve_test(client, imp_id, headers=None, **extra):
    return client.put(f"/api/result-imports/{imp_id}/overrides", json={"kind": "test", "code": "T1", "value": "70", **extra}, headers=headers or {})


def book(client, imp_id, row_ids=None, headers=None):
    return client.post(f"/api/result-imports/{imp_id}/book", json={"row_ids": row_ids}, headers=headers or {})


def codes(row):
    return {i["code"] for i in row["issues"]}


def balance(client, lot):
    b = batch_of(client, lot)
    return b["physical"], b["assigned"], b["free"]


# --- Datei lesen ------------------------------------------------------------------------------------


def test_parser_reads_information_and_only_single_determinations():
    parsed = parse_file(result_file(CALS + SAMPLES))
    assert parsed.meta["InstrSerialNo"] == "SN-1" and parsed.meta["InstrName"] == "I1" and parsed.meta["Identity"] == "1"
    assert [(seq, f["Type"]) for seq, f in parsed.rows] == [(1, "CAL"), (2, "CAL")] + [(i, "SAM") for i in (3, 4, 5)]  # Mittelwertzeile zählt nicht
    assert parsed.rows[2][1]["Sample"] == "S0" and parsed.rows[2][1]["Lot-Conj"] == "CONJ1" and parsed.rows[0][1]["ErrorCode"] == ""


def test_parser_rejects_other_formats_and_malformed_rows():
    with pytest.raises(ImportFileError) as e:
        parse_file(b"nur Text")
    assert e.value.code == "format_unknown"
    with pytest.raises(ImportFileError) as e:
        parse_file(result_file(SAMPLES, version="2.0"))
    assert (e.value.code, e.value.detail) == ("format_unsupported", {"version": "2.0"})
    with pytest.raises(ImportFileError) as e:
        parse_file(result_file(SAMPLES).replace(b"[RESULTS]", b"[RESULTS]\r\n(Seq)=(Identity)\r\n1=1;2;3"))
    assert e.value.code == "row_malformed"
    with pytest.raises(ImportFileError) as e:
        parse_file(result_file([]))
    assert e.value.code == "no_rows"
    with pytest.raises(ImportFileError):
        parse_file(b"")


def test_empty_fields_and_decimal_commas_do_not_shift_columns():
    content = result_file(SAMPLES).replace(b"S0;;T1", b"S0;a,b;T1")
    assert parse_file(content).rows[0][1]["Request"] == "a,b" and parse_file(content).rows[0][1]["Test"] == "T1"


# --- Import, Prüfung, Buchung ---------------------------------------------------------------------------


def test_upload_checks_test_code_and_books_consumption_from_the_individual_determinations(client, lab):
    stocked(client, lab)
    r = upload(client, result_file(CALS + SAMPLES), lab["study"]["id"])
    assert r.status_code == 201, r.text
    imp = r.json()
    assert imp["counts"]["rows"] == 5 and imp["counts"]["by_type"] == {"CAL": 2, "SAM": 3} and imp["meta"]["InstrName"] == "I1"
    assert all(row["run_id"] == "R1" and "test_unmapped" in codes(row) for row in imp["rows"])  # einziger Run vorbelegt, Testcode unbekannt
    assert imp["unresolved"]["test"] == [{"code": "T1", "count": 5}] and imp["counts"]["ready"] == 0
    assert book(client, imp["id"]).json()["detail"]["code"] == "nothing_to_book"

    imp = resolve_test(client, imp["id"]).json()
    assert imp["counts"]["ready"] == 5 and imp["unresolved"]["test"] == []
    cal = next(x for x in imp["rows"] if x["source"]["Type"] == "CAL")
    assert {(c["article_no"], c["amount"], c["units"]) for c in cal["consumption"]} == {("86-1002-01", 2, 0.02), ("86-2002-01", 1, 0.02)}
    assert imp["stock"][0]["auto_assign"] == 0 and all(s["ok"] for s in imp["stock"])

    booked = book(client, imp["id"])
    assert booked.status_code == 200, booked.text
    assert booked.json()["counts"]["booked"] == 5 and booked.json()["movements"] == 10
    # Conjugate: 3 Proben x 1 + 2 Kalibratoren x 2 = 7 Bestimmungen = 0,07 Flasche; Substrat: 5 x 1 = 5 / 50 = 0,1 Flasche
    assert balance(client, "CONJ1") == (5.93, 5.93, 0) and balance(client, "SUBS1") == (10.9, 10.9, 0)
    kinds = {m["kind"] for m in client.get(f"/api/stock/batches/{batch_of(client, 'CONJ1')['id']}").json()["movements"]}
    assert "consume" in kinds


def test_consumed_quantity_still_counts_as_covered(client, lab):
    stocked(client, lab)
    before = {ln["article_no"]: ln for ln in get_study(client, lab["study"]["id"])["readiness"]["lines"]}
    assert before["86-1002-01"]["missing_units"] == 0
    imp = upload(client, result_file(SAMPLES), lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    assert book(client, imp["id"]).status_code == 200
    study = get_study(client, lab["study"]["id"])
    after = {ln["article_no"]: ln for ln in study["readiness"]["lines"]}
    conj = after["86-1002-01"]
    assert (conj["assigned_units"], conj["consumed_units"], conj["missing_units"]) == (5.97, 0.03, 0)
    assert study["material_status"] == "complete"


def test_booked_determinations_are_not_booked_again_but_true_replicates_are(client, lab):
    stocked(client, lab)
    first = upload(client, result_file(SAMPLES), lab["study"]["id"], "a.txt").json()
    resolve_test(client, first["id"])
    book(client, first["id"])
    # Überlappender Import: dieselben Messungen plus eine neue (andere Messzeit, gleiche Probenkennung)
    overlap = upload(client, result_file(SAMPLES + [("SAM", "S0", "CONJ1", "SUBS1", "0")]), lab["study"]["id"], "b.txt").json()
    resolve_test(client, overlap["id"])
    overlap = client.get(f"/api/result-imports/{overlap['id']}").json()
    assert [codes(r) for r in overlap["rows"]] == [{"already_booked"}] * 3 + [set()]
    assert overlap["counts"]["ready"] == 1
    again = book(client, overlap["id"], [r["id"] for r in overlap["rows"][:3]])
    assert again.status_code == 422 and again.json()["detail"]["code"] == "rows_not_ready"
    assert book(client, overlap["id"]).status_code == 200  # nur die neue Messung
    assert balance(client, "CONJ1")[0] == pytest.approx(6 - 0.04)


def test_same_file_cannot_be_uploaded_twice(client, lab):
    stocked(client, lab)
    content = result_file(SAMPLES)
    first = upload(client, content, lab["study"]["id"]).json()
    again = upload(client, content, lab["study"]["id"])
    assert again.status_code == 409 and again.json()["detail"] == {"code": "duplicate_file", "import_id": first["id"]}


def test_unknown_lot_needs_a_batch_decision_and_the_binding_is_enforced(client, lab):
    stocked(client, lab)
    content = result_file(SAMPLES).replace(b"CONJ1", b"XXX9")
    imp = upload(client, content, lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    imp = client.get(f"/api/result-imports/{imp['id']}").json()
    assert all("lot_unknown" in codes(r) for r in imp["rows"])
    unresolved = imp["unresolved"]["lot"][0]
    assert (unresolved["article_no"], unresolved["lot"], unresolved["count"]) == ("86-1002-01", "XXX9", 3)
    option = next(o for o in unresolved["options"] if o["label"] == "CONJ1")
    key = f"{unresolved['article_id']}|XXX9"
    bad = client.put(f"/api/result-imports/{imp['id']}/overrides", json={"kind": "lot", "code": key, "value": "9999"})
    assert bad.json()["detail"]["code"] == "lot_invalid"
    ok = client.put(f"/api/result-imports/{imp['id']}/overrides", json={"kind": "lot", "code": key, "value": str(option["batch_id"])}).json()
    assert ok["counts"]["ready"] == 3 and ok["unresolved"]["lot"] == []

    # Verbindlich vorgegebene Charge: eine andere Charge darf nicht verbraucht werden
    other = stock_in(client, lab, lab["conj"], "CONJ2", 3, assign=3)
    design = client.get(f"/api/studies/{lab['study']['id']}").json()
    mats = [
        {**m, "lot_binding": {"Lot 1": "CONJ2"} if m["article_id"] == lab["conj"]["id"] else {}} for m in design["materials"]
    ]
    client.put(f"/api/studies/{lab['study']['id']}", json={**design, "materials": mats, "reason": "Bindung"})
    imp = client.get(f"/api/result-imports/{imp['id']}").json()
    assert all("lot_binding" in codes(r) for r in imp["rows"]) and other["id"]


def test_missing_lot_falls_back_to_the_single_assigned_batch(client, lab):
    stocked(client, lab)
    imp = upload(client, result_file(SAMPLES).replace(b"CONJ1", b""), lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    imp = client.get(f"/api/result-imports/{imp['id']}").json()
    assert imp["counts"]["ready"] == 3 and {c["lot"] for r in imp["rows"] for c in r["consumption"]} == {"CONJ1", "SUBS1"}
    stock_in(client, lab, lab["conj"], "CONJ2", 3, assign=3)  # zwei zugeordnete Chargen: Zuordnung nicht mehr eindeutig
    imp = client.get(f"/api/result-imports/{imp['id']}").json()
    assert all("lot_unresolved" in codes(r) for r in imp["rows"])


def test_shortfall_is_assigned_from_free_stock_and_missing_stock_blocks_everything(client, lab):
    stocked(client, lab, conj_assign=0, subs_assign=0)  # Bestand vorhanden, aber nicht zugeordnet
    imp = upload(client, result_file(SAMPLES), lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    imp = client.get(f"/api/result-imports/{imp['id']}").json()
    assert {s["article_no"]: s["auto_assign"] for s in imp["stock"]} == {"86-1002-01": 0.03, "86-2002-01": 0.06}
    assert book(client, imp["id"]).status_code == 200
    assert balance(client, "CONJ1") == (5.97, 0, 5.97)  # Zuordnung ergänzt und sofort verbraucht

    small = stock_in(client, lab, lab["conj"], "TINY", 1)
    del small
    content = result_file(SAMPLES * 40, minute0=10).replace(b"CONJ1", b"TINY")  # 120 Proben = 1,2 Flaschen
    big = upload(client, content, lab["study"]["id"], "viel.txt").json()
    resolve_test(client, big["id"])
    refused = book(client, big["id"])
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "insufficient_stock"
    assert refused.json()["detail"]["lot"] == "TINY" and balance(client, "TINY") == (1, 0, 1)  # nichts gebucht
    assert client.get(f"/api/result-imports/{big['id']}").json()["counts"]["booked"] == 0


def test_unmapped_determination_type_and_missing_rule_are_blocking(client, lab):
    stocked(client, lab)
    content = result_file([("CC", "CC-1", "CONJ1", "SUBS1", "0")] + SAMPLES)
    imp = upload(client, content, lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    imp = client.get(f"/api/result-imports/{imp['id']}").json()
    assert imp["unresolved"]["type"] == [{"code": "CC", "count": 1}] and "type_unmapped" in codes(imp["rows"][0])
    assert imp["counts"]["ready"] == 3
    assert client.put(f"/api/result-imports/{imp['id']}/overrides", json={"kind": "type", "code": "CC", "value": "nonsense"}).status_code == 422
    imp = client.put(f"/api/result-imports/{imp['id']}/overrides", json={"kind": "type", "code": "CC", "value": "curve_control"}).json()
    assert "rule_missing" in codes(imp["rows"][0])  # kein Verbrauchswert für Kurvenkontrollen: nicht als verbrauchsfrei behandeln
    assert imp["rows"][0]["consumption"] == [] and not imp["rows"][0]["ready"]


def test_failed_measurements_stay_visible_and_are_still_consumed(client, lab):
    stocked(client, lab)
    imp = upload(client, result_file([("SAM", "S1", "CONJ1", "SUBS1", "7")]), lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    row = client.get(f"/api/result-imports/{imp['id']}").json()["rows"][0]
    assert row["flags"] == ["errors"] and row["ready"] and row["consumption"]


def test_rows_can_be_split_across_studies_and_ignored(client, lab, env):  # noqa: F811
    stocked(client, lab, subs=15, subs_assign=11)
    other = make_study(client, env, "S2")
    put_design(client, env, other, materials=[{"article_id": env["conj"]["id"], "role": "conjugate", "device_type": "Phadia 2.0"},
                                                {"article_id": lab["subs"]["id"], "role": "development", "device_type": "Phadia 2.0"}])
    stock_in(client, lab, lab["conj"], "CONJ3", 2, assign=2, study=other)
    imp = upload(client, result_file(CALS_OTHER + SAMPLES), lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    ids = [r["id"] for r in imp["rows"]]
    assigned = client.patch(f"/api/result-imports/{imp['id']}/rows", json={"row_ids": ids[:2], "study_id": other["id"]})
    assert assigned.status_code == 200, assigned.text
    rows = {r["id"]: r for r in assigned.json()["rows"]}
    assert [rows[i]["study_id"] for i in ids] == [other["id"]] * 2 + [lab["study"]["id"]] * 3
    assert rows[ids[0]]["run_id"] == "R1"  # einziger Run der anderen Studie
    ignored = client.patch(f"/api/result-imports/{imp['id']}/rows", json={"row_ids": [ids[4]], "ignore": True}).json()
    assert ignored["counts"]["ignored"] == 1
    bad = client.patch(f"/api/result-imports/{imp['id']}/rows", json={"row_ids": [ids[0]], "run_id": "R9"})
    assert bad.json()["detail"]["code"] == "run_unknown"

    done = book(client, imp["id"])
    assert done.status_code == 200, done.text
    s1, s2 = get_study(client, lab["study"]["id"]), get_study(client, other["id"])
    consumed = lambda s: {ln["article_no"]: ln["consumed_units"] for ln in s["readiness"]["lines"]}  # noqa: E731
    assert consumed(s2)["86-1002-01"] == 0.04 and consumed(s1)["86-1002-01"] == 0.02  # 2 Kalibratoren x 2 / 100 bzw. 2 Proben x 1 / 100


def test_correction_reverses_the_consumption_of_a_row_and_reopens_it(client, lab):
    stocked(client, lab)
    imp = upload(client, result_file(SAMPLES), lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    book(client, imp["id"])
    row = client.get(f"/api/result-imports/{imp['id']}").json()["rows"][0]
    assert balance(client, "CONJ1") == (5.97, 5.97, 0)

    assert client.post(f"/api/result-imports/{imp['id']}/rows/{row['id']}/reverse", json={"reason": ""}).status_code == 422
    r = client.post(f"/api/result-imports/{imp['id']}/rows/{row['id']}/reverse", json={"reason": "Falsche Studie"})
    assert r.status_code == 200, r.text
    assert balance(client, "CONJ1") == (5.98, 5.98, 0) and balance(client, "SUBS1") == (10.96, 10.96, 0)
    fresh = next(x for x in r.json()["rows"] if x["id"] == row["id"])
    assert fresh["status"] == "open" and fresh["ready"]
    again = client.post(f"/api/result-imports/{imp['id']}/rows/{row['id']}/reverse", json={"reason": "x"})
    assert again.json()["detail"]["code"] == "row_not_booked"
    assert book(client, imp["id"], [row["id"]]).status_code == 200  # nach Korrektur erneut buchbar
    assert balance(client, "CONJ1") == (5.97, 5.97, 0)
    moves = client.get(f"/api/stock/batches/{batch_of(client, 'CONJ1')['id']}").json()["movements"]
    assert sum(1 for m in moves if m["kind"] == "reversal") == 1


def test_study_with_unbooked_result_rows_cannot_be_closed(client, lab):
    stocked(client, lab)
    imp = upload(client, result_file(SAMPLES), lab["study"]["id"]).json()
    sid = lab["study"]["id"]
    assert client.post(f"/api/studies/{sid}/status", json={"to": "running", "confirm": True}).status_code == 200
    assert {"result_rows": 3} in client.get(f"/api/studies/{sid}").json()["closing_blockers"]
    r = client.post(f"/api/studies/{sid}/status", json={"to": "done", "confirm": True})
    assert r.status_code == 409 and {"result_rows": 3} in r.json()["detail"]["blockers"]
    resolve_test(client, imp["id"])
    book(client, imp["id"])
    assert client.post(f"/api/studies/{sid}/status", json={"to": "done", "confirm": True}).status_code == 200
    row = client.get(f"/api/result-imports/{imp['id']}").json()["rows"][0]
    closed = client.post(f"/api/result-imports/{imp['id']}/rows/{row['id']}/reverse", json={"reason": "Korrektur"})
    assert closed.status_code == 422 and closed.json()["detail"]["code"] == "study_closed"


def test_files_for_draft_studies_are_rejected_and_listing_filters_open_imports(client, lab, env):  # noqa: F811
    draft = make_study(client, env, "D1", status="draft")
    assert upload(client, result_file(SAMPLES), draft["id"]).json()["detail"]["code"] == "study_not_eligible"
    assert upload(client, b"kaputt", lab["study"]["id"]).json()["detail"]["code"] == "format_unknown"
    stocked(client, lab)
    imp = upload(client, result_file(SAMPLES), lab["study"]["id"]).json()
    assert [i["open_rows"] for i in client.get("/api/result-imports", params={"open_only": True}).json()] == [3]
    resolve_test(client, imp["id"])
    book(client, imp["id"])
    assert client.get("/api/result-imports", params={"open_only": True}).json() == []
    assert client.get("/api/result-imports").json()[0]["booked_rows"] == 3
    assert [s["code"] for s in client.get("/api/result-imports/study-options").json()] == ["S1"]


def test_profile_is_remembered_only_by_admins_and_applies_to_later_imports(client, lab, user_headers):
    stocked(client, lab)
    imp = upload(client, result_file(SAMPLES), lab["study"]["id"]).json()
    assert resolve_test(client, imp["id"], headers=user_headers, remember=True).status_code == 403  # RM-18
    assert resolve_test(client, imp["id"], headers=user_headers).status_code == 200  # nur für diesen Import
    assert client.get("/api/result-mappings").json() == []
    assert resolve_test(client, imp["id"], remember=True).status_code == 200
    mapping = client.get("/api/result-mappings").json()
    assert [(m["kind"], m["code"], m["value"]) for m in mapping] == [("test", "T1", "70")]
    later = upload(client, result_file(SAMPLES, minute0=30), lab["study"]["id"], "spaeter.txt").json()
    assert later["counts"]["ready"] == 3  # Profil wirkt ohne erneute Zuordnung
    assert client.delete(f"/api/result-mappings/{mapping[0]['id']}", headers=user_headers).status_code == 403
    assert client.delete(f"/api/result-mappings/{mapping[0]['id']}").status_code == 204
    assert client.get(f"/api/result-imports/{later['id']}").json()["counts"]["ready"] == 0


def test_plain_users_may_upload_and_book(client, lab, user_headers):
    stocked(client, lab)
    imp = upload(client, result_file(SAMPLES), lab["study"]["id"], headers=user_headers)
    assert imp.status_code == 201
    resolve_test(client, imp.json()["id"], headers=user_headers)
    assert book(client, imp.json()["id"], headers=user_headers).status_code == 200
    assert NORMAL


def test_explicit_zero_consumption_is_not_booked(client, lab):
    stocked(client, lab)
    wash = client.post("/api/articles", json={"article_no": "86-3003-01", "name": "Wash", "material_unit": "Flasche", "consumption_per_material_unit": 10}).json()
    for det in ("sample", "calibrator"):
        client.post("/api/consumption-rules", json={"assay_id": lab["assay"]["id"], "device_type": "Phadia 2.0", "article_id": wash["id"], "determination_type": det, "amount_per_determination": 0})
    design = client.get(f"/api/studies/{lab['study']['id']}").json()
    mats = design["materials"] + [{"article_id": wash["id"], "role": "washing_concentrate", "device_type": "Phadia 2.0"}]
    assert client.put(f"/api/studies/{lab['study']['id']}", json={**design, "materials": mats, "reason": "Waschpuffer"}).status_code == 200
    imp = upload(client, result_file(SAMPLES), lab["study"]["id"]).json()
    resolve_test(client, imp["id"])
    imp = client.get(f"/api/result-imports/{imp['id']}").json()
    assert imp["counts"]["ready"] == 3 and {c["article_no"] for c in imp["rows"][0]["consumption"]} == {"86-1002-01", "86-2002-01"}
    assert book(client, imp["id"]).status_code == 200


def test_test_code_of_another_assay_is_not_consumed(client, lab, env):  # noqa: F811
    stocked(client, lab)
    other = client.post("/api/assays", json={"code": "99"}).json()
    imp = upload(client, result_file(SAMPLES), lab["study"]["id"]).json()
    r = client.put(f"/api/result-imports/{imp['id']}/overrides", json={"kind": "test", "code": "T1", "value": other["code"]}).json()
    assert all("test_other_assay" in codes(x) for x in r["rows"]) and r["counts"]["ready"] == 0
    assert client.put(f"/api/result-imports/{imp['id']}/overrides", json={"kind": "test", "code": "T1", "value": "nope"}).json()["detail"]["code"] == "assay_unknown"
    assert env["assay"]["code"] == "70"
