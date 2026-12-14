"""Befüllt das verbindliche Bestellformular GEFO0802 (Blatt "Bestellanforderung") aus einer Bestellung (URS-025).

Die Vorlage ist ein Firmendokument und liegt nicht im Repo (`ORDER_FORM_TEMPLATE`). Alle Formatierungen der Vorlage
bleiben erhalten; es werden nur die Eingabezellen beschrieben. Das Blatt fasst 13 Positionen; weitere Positionen
kommen auf zusätzliche Formulare.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import xlrd
from xlutils.copy import copy as copy_workbook
from xlwt.Style import StyleCollection

SHEET = 0
FIRST_ROW = 9  # nullbasiert: Zeile 10 des Blatts
ROWS_PER_FORM = 13
COL_ARTICLE, COL_NAME, COL_QTY, COL_UNIT, COL_BATCH = 0, 2, 4, 6, 8
CELL_REQUESTER, CELL_DATE, CELL_DEPARTMENT, CELL_PHONE, CELL_PROJECT = (4, 2), (4, 8), (5, 2), (5, 8), (6, 2)

# Prüfstellen, damit eine geänderte Formularversion nicht stillschweigend falsch befüllt wird
_EXPECTED = {(8, 0): "Artikelnummer", (8, 2): "Bezeichnung", (8, 4): "Menge", (8, 6): "Einheit", (8, 8): "Charge",
             (4, 1): "Besteller", (4, 7): "Datum", (5, 1): "Abt.", (5, 7): "Telefon", (6, 1): "Projekt"}


class TemplateError(Exception):
    pass


def form_rows(order: dict) -> list[dict]:
    """Positionen für das Formular: je Reagenz, Plan-Lot und Einheit über alle Studien der Bestellung summiert."""
    groups: dict[tuple, dict] = defaultdict(lambda: {"quantity": Decimal(0)})
    for ln in order["lines"]:
        qty = Decimal(str(ln["ordered_quantity"]))
        if qty <= 0:
            continue
        key = (ln["article_no"], ln["plan_lot"], ln["quantity_unit"])
        g = groups[key]
        g.update(article_no=ln["article_no"], name=ln["article_name"], batch=ln["plan_lot"], unit=ln["quantity_unit"])
        g["quantity"] += qty
    return [groups[k] for k in sorted(groups)]


def _number(q: Decimal) -> int | float:
    return int(q) if q == q.to_integral_value() else float(q)


def _set(sheet, row: int, col: int, value) -> None:
    """Schreibt einen Wert und behält das Zellformat der Vorlage (xlwt würde sonst das Standardformat setzen)."""
    previous = sheet._Worksheet__rows.get(row)
    old = previous._Row__cells.get(col) if previous is not None else None
    sheet.write(row, col, value)
    if old is not None:
        sheet._Worksheet__rows[row]._Row__cells[col].xf_idx = old.xf_idx


def _open_template(path: Path) -> xlrd.Book:
    book = xlrd.open_workbook(path, formatting_info=True)
    # xlwt kennt Excels eingebaute Zahlenformate nur in Großschreibung; sonst wird z. B. das landesabhängige
    # Kurzdatum (Index 14) zu einem festen M/T/J-Format
    builtin = {s.lower(): s for s in StyleCollection._std_num_fmt_list}
    for fmt in book.format_map.values():
        if fmt.format_str:
            fmt.format_str = builtin.get(fmt.format_str.lower(), fmt.format_str)
    return book


def check_template(path: Path) -> None:
    if not path.is_file():
        raise TemplateError("missing")
    try:
        sheet = _open_template(path).sheet_by_index(SHEET)
    except Exception as exc:  # beschädigte oder keine .xls-Datei
        raise TemplateError("unreadable") from exc
    for (row, col), prefix in _EXPECTED.items():
        if row >= sheet.nrows or col >= sheet.ncols or not str(sheet.cell_value(row, col)).strip().startswith(prefix):
            raise TemplateError("layout")


def build_forms(
    template: Path, order: dict, *, requester: str, department: str, phone: str, today: date | None = None
) -> list[bytes]:
    """Je 13 Positionen ein ausgefülltes Formular (.xls)."""
    check_template(template)
    rows = form_rows(order)
    pages = [rows[i : i + ROWS_PER_FORM] for i in range(0, len(rows), ROWS_PER_FORM)] or [[]]
    projects = ", ".join(order["studies"])
    forms = []
    for page in pages:
        wb = copy_workbook(_open_template(template))
        sheet = wb.get_sheet(SHEET)
        _set(sheet, *CELL_REQUESTER, requester)
        _set(sheet, *CELL_DATE, today or date.today())
        _set(sheet, *CELL_DEPARTMENT, department)
        _set(sheet, *CELL_PHONE, phone)
        _set(sheet, *CELL_PROJECT, f"{projects} ({order['order_no']})")
        for i, row in enumerate(page):
            r = FIRST_ROW + i
            _set(sheet, r, COL_ARTICLE, row["article_no"])
            _set(sheet, r, COL_NAME, row["name"])
            _set(sheet, r, COL_QTY, _number(row["quantity"]))
            _set(sheet, r, COL_UNIT, row["unit"])
            _set(sheet, r, COL_BATCH, row["batch"])
        out = BytesIO()
        wb.save(out)
        forms.append(out.getvalue())
    return forms
