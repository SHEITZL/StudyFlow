"""Positionsliste einer Bestellung als Excel-Datei (Übersicht je Studie und Lot); das verbindliche Formular ist GEFO0802."""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font

LINE_HEADERS = [
    ("Studie", "study_code"), ("Artikelnummer", "article_no"), ("Bezeichnung", "article_name"),
    ("Gerätetyp", "device_type"), ("Plan-Lot", "plan_lot"), ("Einheit", "quantity_unit"),
    ("Bedarf", "demand_quantity"), ("Bereits gedeckt", "covered_quantity"), ("Rechnerischer Vorschlag", "calculated_quantity"),
    ("Manuelle Menge", "manual_quantity"), ("Bestellmenge", "ordered_quantity"), ("Unterdeckung", "shortfall"),
    ("Material benötigt bis", "needed_by"), ("Spätester Bestelltermin", "order_by"), ("Notiz", "notes"),
]
ARTICLE_HEADERS = [
    ("Artikelnummer", "article_no"), ("Bezeichnung", "article_name"), ("Einheit", "quantity_unit"),
    ("Bestellmenge gesamt", "quantity"), ("Studien", "studies"),
]


def _cell(value):
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return value


def build_workbook(order: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Bestellung"
    head = [
        ("Bestell-ID", order["order_no"]), ("Externe Bestell-ID", order["external_ref"]),
        ("Art", "Nachbestellung" if order["kind"] == "follow_up" else "Erstbestellung"), ("Status", order["status"]),
        ("Studien", ", ".join(order["studies"])), ("Kommentar", order["comment"]),
    ]
    for r, (k, v) in enumerate(head, start=1):
        ws.cell(r, 1, k).font = Font(bold=True)
        ws.cell(r, 2, v)
    start = len(head) + 2
    for c, (title, _) in enumerate(LINE_HEADERS, start=1):
        ws.cell(start, c, title).font = Font(bold=True)
    for r, line in enumerate(order["lines"], start=start + 1):
        for c, (_, key) in enumerate(LINE_HEADERS, start=1):
            ws.cell(r, c, _cell(line.get(key)))

    sums = wb.create_sheet("Summe je Artikel")
    for c, (title, _) in enumerate(ARTICLE_HEADERS, start=1):
        sums.cell(1, c, title).font = Font(bold=True)
    for r, art in enumerate(order["articles"], start=2):
        for c, (_, key) in enumerate(ARTICLE_HEADERS, start=1):
            sums.cell(r, c, _cell(art.get(key)))

    out = BytesIO()
    wb.save(out)
    return out.getvalue()
