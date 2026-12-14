import zipfile
from datetime import date
from io import BytesIO

import pytest
import xlrd
import xlwt
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.order_form import ROWS_PER_FORM, form_rows
from tests.conftest import make_settings
from tests.test_orders import advance, create, env, make_study, run  # noqa: F401

TODAY = date.today()


def build_template(path, layout_ok=True):
    """Nachbildung der Struktur von GEFO0802 (Blatt 'Bestellanforderung' plus Zusatzblatt) ohne Firmeninhalt."""
    box = xlwt.easyxf("borders: left thin, right thin, top thin, bottom thin; font: name Arial, height 200")
    text_box = xlwt.easyxf("borders: bottom thin; font: name Arial, height 200", num_format_str="@")
    date_box = xlwt.easyxf("borders: bottom thin; font: name Arial, height 200", num_format_str="M/D/YY")
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Bestellanforderung")
    ws.write_merge(0, 0, 0, 8, "Bestellanforderung Rohmaterial, Zwischen- und Endprodukte")
    labels = {(4, 1): "Besteller / z.Hd.:", (4, 7): "Datum:", (5, 1): "Abt. / Kostenstelle:", (5, 7): "Telefon:", (6, 1): "Projekt-Nr.:"}
    if not layout_ok:
        labels[(6, 1)] = "Etwas ganz anderes"
    for (r, c), text in labels.items():
        ws.write(r, c, text)
    for cell in [(4, 2), (5, 2), (6, 2), (5, 8)]:
        ws.write(*cell, "", text_box)
    ws.write(4, 8, "", date_box)
    for c, text in {0: "Artikelnummer:", 2: "Bezeichnung:", 4: "Menge:", 6: "Einheit:", 8: "Charge:"}.items():
        ws.write(8, c, text, box)
    for r in range(9, 22):
        for c in (0, 2, 4, 6):
            ws.write(r, c, "", box)
        ws.write(r, 8, "", text_box)
    ws.write(30, 0, "Datum/Visum (KST-Verantwortlicher)")
    ws.col(2).width = 7862
    other = wb.add_sheet("Wells IUO_RUO")
    other.write(0, 0, "Bestellanforderung: Verpackung von IUO/RUO Wells")
    wb.save(str(path))


@pytest.fixture
def template(tmp_path):
    path = tmp_path / "GEFO0802 Materialanforderung.xls"
    build_template(path)
    return path


@pytest.fixture
def client(tmp_path, template):
    with TestClient(create_app(make_settings(tmp_path, order_form_template=template))) as c:
        yield c


def export(client, order_id, **params):
    return client.get(f"/api/orders/{order_id}/export", params=params)


def sheet_of(content, index=0):
    return xlrd.open_workbook(file_contents=content, formatting_info=True).sheet_by_index(index)


def table(sh):
    return [[sh.cell_value(r, c) for c in (0, 2, 4, 6, 8)] for r in range(9, 22) if sh.cell_value(r, 0)]


def out_book_format_index(content, row, col):
    book = xlrd.open_workbook(file_contents=content, formatting_info=True)
    return book.xf_list[book.sheet_by_index(0).cell_xf_index(row, col)].format_key


# --- Befüllung ------------------------------------------------------------------------


def test_form_is_filled_in_the_template_cells_and_keeps_its_formatting(client, env, template):  # noqa: F811
    a, b = make_study(client, env, "A"), make_study(client, env, "B", runs=[run(samples=100)])
    o = create(client, [a["id"], b["id"]]).json()
    r = export(client, o["id"], requester="Erika Muster", department="IDD 123", phone="0761-1")
    assert r.status_code == 200 and r.headers["content-type"] == "application/vnd.ms-excel"
    assert "GEFO0802" in r.headers["content-disposition"] and o["order_no"] in r.headers["content-disposition"]

    sh = sheet_of(r.content)
    assert sh.cell_value(4, 2) == "Erika Muster"
    assert sh.cell_value(5, 2) == "IDD 123" and sh.cell_value(5, 8) == "0761-1"
    assert sh.cell_value(6, 2) == f"A, B ({o['order_no']})"
    assert sh.cell_type(4, 8) == xlrd.XL_CELL_DATE
    # Eingebautes (landesabhängiges) Kurzdatum bleibt erhalten statt als festes M/T/J-Format neu angelegt zu werden
    assert out_book_format_index(r.content, 4, 8) == 14
    assert xlrd.xldate.xldate_as_datetime(sh.cell_value(4, 8), 0).date() == TODAY
    # Studien mit gleichem Reagenz und Lot werden summiert (6 + 2 Flaschen)
    assert table(sh) == [["86-1002-01", "IgG Conjugate", 8, "Flasche", "Lot 1"]]

    template_sheet = sheet_of(template.read_bytes())
    out_book = xlrd.open_workbook(file_contents=r.content, formatting_info=True)
    tpl_book = xlrd.open_workbook(template, formatting_info=True)
    for r_, c_ in [(4, 8), (9, 0), (9, 8), (21, 6)]:  # Zellformate bleiben erhalten
        o_xf, t_xf = out_book.xf_list[sh.cell_xf_index(r_, c_)], tpl_book.xf_list[template_sheet.cell_xf_index(r_, c_)]
        assert out_book.format_map[o_xf.format_key].format_str == tpl_book.format_map[t_xf.format_key].format_str
        assert (o_xf.border.bottom_line_style, o_xf.border.left_line_style) == (t_xf.border.bottom_line_style, t_xf.border.left_line_style)
    assert sh.merged_cells == template_sheet.merged_cells
    assert sh.colinfo_map[2].width == 7862
    assert sh.cell_value(8, 0) == "Artikelnummer:" and sh.cell_value(30, 0).startswith("Datum/Visum")
    other = sheet_of(r.content, 1)
    assert other.name == "Wells IUO_RUO" and other.cell_value(0, 0).startswith("Bestellanforderung: Verpackung")


def test_requester_defaults_to_the_signed_in_user(client, env):  # noqa: F811
    o = create(client, [make_study(client, env)["id"]]).json()
    sh = sheet_of(export(client, o["id"]).content)
    assert sh.cell_value(4, 2)  # Anzeigename oder Benutzername
    assert sh.cell_value(5, 2) == "" and sh.cell_value(5, 8) == ""  # Abteilung und Telefon trägt der Besteller selbst ein


def test_lots_are_separate_form_rows_and_zero_quantities_are_skipped(client, env):  # noqa: F811
    s = make_study(client, env, runs=[run("R1", "Lot 1", 360), run("R2", "Lot 2", 40), run("R3", "Lot 3", 40)])
    o = create(client, [s["id"]]).json()
    third = next(ln for ln in o["lines"] if ln["plan_lot"] == "Lot 3")
    client.patch(f"/api/orders/{o['id']}/lines/{third['id']}", json={"manual_quantity": 0})
    rows = table(sheet_of(export(client, o["id"]).content))
    assert rows == [["86-1002-01", "IgG Conjugate", 6, "Flasche", "Lot 1"], ["86-1002-01", "IgG Conjugate", 1, "Flasche", "Lot 2"]]


def test_manual_quantity_is_what_gets_ordered(client, env):  # noqa: F811
    o = create(client, [make_study(client, env)["id"]]).json()
    client.patch(f"/api/orders/{o['id']}/lines/{o['lines'][0]['id']}", json={"manual_quantity": 4.5})
    assert table(sheet_of(export(client, o["id"]).content))[0][2] == 4.5


def test_all_zero_order_cannot_be_exported_as_form(client, env):  # noqa: F811
    o = create(client, [make_study(client, env)["id"]]).json()
    client.patch(f"/api/orders/{o['id']}/lines/{o['lines'][0]['id']}", json={"manual_quantity": 0})
    assert export(client, o["id"]).status_code == 422


def test_more_than_thirteen_positions_are_split_into_several_forms(client, env):  # noqa: F811
    runs = [run(f"R{i}", f"Lot {i}", 100) for i in range(1, 16)]  # 15 Lots -> 15 Positionen
    o = create(client, [make_study(client, env, runs=runs)["id"]]).json()
    r = export(client, o["id"])
    assert r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(BytesIO(r.content)) as zf:
        names = sorted(zf.namelist())
        assert names == [f"GEFO0802 {o['order_no']} Teil 1 von 2.xls", f"GEFO0802 {o['order_no']} Teil 2 von 2.xls"]
        parts = [table(sheet_of(zf.read(n))) for n in names]
    assert [len(p) for p in parts] == [ROWS_PER_FORM, 2]
    assert {row[4] for p in parts for row in p} == {f"Lot {i}" for i in range(1, 16)}
    assert sum(len(p) for p in parts) == len(form_rows({"lines": o["lines"]}))


# --- Vorlage -------------------------------------------------------------------------------


def test_missing_template_is_rejected(tmp_path):
    from app.services.order_form import TemplateError, check_template

    with pytest.raises(TemplateError, match="missing"):
        check_template(tmp_path / "gibt-es-nicht.xls")


def test_changed_form_layout_is_rejected(tmp_path):
    from app.services.order_form import TemplateError, check_template

    bad = tmp_path / "andere.xls"
    build_template(bad, layout_ok=False)
    with pytest.raises(TemplateError, match="layout"):
        check_template(bad)
    broken = tmp_path / "kaputt.xls"
    broken.write_bytes(b"kein excel")
    with pytest.raises(TemplateError, match="unreadable"):
        check_template(broken)


def test_export_api_reports_missing_and_mismatching_templates(tmp_path):
    for name, layout_ok, expected in [("fehlt", None, "order_form_missing"), ("neu", False, "order_form_layout")]:
        data_dir = tmp_path / name
        data_dir.mkdir()
        path = data_dir / f"{name}.xls"
        if layout_ok is False:
            build_template(path, layout_ok=False)
        with TestClient(create_app(make_settings(data_dir, order_form_template=path))) as c:
            e = _setup(c)
            o = create(c, [make_study(c, e)["id"]]).json()
            r = export(c, o["id"])
            assert r.status_code == 409 and r.json()["detail"] == expected
            assert export(c, o["id"], format="list").status_code == 200  # Positionsliste braucht keine Vorlage


def _setup(client):
    from app.domain.templates import STANDARD_PARAMETERS

    template = client.post("/api/templates", json={"name": "T", "parameters": STANDARD_PARAMETERS}).json()
    assay = client.post("/api/assays", json={"code": "70"}).json()
    group = client.post("/api/groups", json={"code": "VER"}).json()
    conj = client.post(
        "/api/articles",
        json={"article_no": "86-1002-01", "name": "IgG Conjugate", "material_unit": "Flasche", "consumption_per_material_unit": 100},
    ).json()
    client.post(
        "/api/consumption-rules",
        json={"assay_id": assay["id"], "device_type": "Phadia 2.0", "article_id": conj["id"], "determination_type": "sample", "amount_per_determination": 1},
    )
    return dict(template=template, assay=assay, group=group, conj=conj)


def test_list_export_is_still_available_to_plain_users(client, env, user_headers):  # noqa: F811
    o = create(client, [make_study(client, env)["id"]]).json()
    r = client.get(f"/api/orders/{o['id']}/export", params={"format": "list"}, headers=user_headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert client.get(f"/api/orders/{o['id']}/export", headers=user_headers).status_code == 200
