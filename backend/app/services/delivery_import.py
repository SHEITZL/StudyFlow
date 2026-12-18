"""Excel-Lieferformular: Export, Import und Zuordnung der Lieferzeilen (URS-027, 028, 031, 051, 053, 054)."""

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.domain import units
from app.models.delivery_import import DeliveryForm, DeliveryFormPosition, DeliveryImport, DeliveryImportRow, RowStatus
from app.models.masterdata import Article
from app.models.order import Order, OrderLine, OrderStatus
from app.models.stock import Batch, Delivery
from app.models.study import Study, StudyStatus
from app.services import ordering, stock
from app.services.stock import EPS, StockError

MAX_FILE_BYTES = 5_000_000
MAX_ROWS = 2000
MAX_QUANTITY = Decimal(10_000_000)
HEADER_SCAN_ROWS = 30
EXTRA_ROWS = 3

INFO_COLUMNS = [
    ("Pos.", "pos"), ("Bestellung", "order_no"), ("Studie", "study"), ("Artikel-Nr.", "article_no"),
    ("Bezeichnung", "article_name"), ("Gerätetyp", "device_type"), ("Plan-Lot", "plan_lot"),
    ("Bestellmenge", "ordered"), ("Offen", "open"), ("Bestelleinheit", "order_unit"),
]
INPUT_COLUMNS = [
    ("Lot (FR)", "lot_fr"), ("Lot (UA)", "lot_ua"), ("Gelieferte Menge", "quantity"), ("Einheit", "unit"),
    ("Lieferdatum", "delivered_on"), ("Verfall (Flasche)", "expiry_date"), ("Herstellungsdatum Bulk", "bulk_manufacture_date"),
    ("Lagerort", "location"), ("Lieferschein", "reference"),
]
DATE_KEYS = ("delivered_on", "expiry_date", "bulk_manufacture_date")
# Werte, die der Operator eintragen kann; die vorbefüllte Einheit zählt nicht als Eingabe
ENTRY_KEYS = [k for _, k in INPUT_COLUMNS if k != "unit"]
EDITABLE_KEYS = {"article_no", *(k for _, k in INPUT_COLUMNS)}
MAX_LEN = {"article_no": 50, "lot_fr": 50, "lot_ua": 50, "unit": 30, "location": 100, "reference": 100}
HEADERS = {title.casefold(): key for title, key in INFO_COLUMNS + INPUT_COLUMNS}
INPUT_FILL = PatternFill("solid", start_color="FFF2CC")


class FormError(Exception):
    def __init__(self, code: str, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail


# --- Werte lesen -------------------------------------------------------------------------


def parse_date(s: str) -> date | None:
    s = (s or "").strip()
    if len(s) > 10 and s[10] in " T":
        s = s[:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_quantity(s: str) -> Decimal | None:
    s = (s or "").strip().replace(" ", "")
    if not s:
        return None
    s = s.replace(".", "").replace(",", ".") if "," in s and "." in s else s.replace(",", ".")
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    return str(value).strip()


def _normalize(key: str, value: str) -> str:
    """Parsbare Datums- und Mengenwerte werden vereinheitlicht, alles andere bleibt für die Korrektur erhalten."""
    value = (value or "").strip()
    if key in DATE_KEYS:
        d = parse_date(value)
        return d.isoformat() if d else value
    if key == "quantity":
        q = parse_quantity(value)
        return format(q, "f") if q is not None else value
    return value[: MAX_LEN.get(key, 100)]


# --- Export ----------------------------------------------------------------------------------


def build_form(db: Session, actor: str, order_ids: list[int] | None) -> tuple[DeliveryForm, bytes]:
    stmt = select(Order).where(Order.status == OrderStatus.FORM_SENT.value).order_by(Order.id)
    if order_ids:
        stmt = stmt.where(Order.id.in_(order_ids))
    lines = [ln for o in db.scalars(stmt) for ln in o.lines]
    progress = ordering.line_progress(db, lines)
    arts = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({ln.article_id for ln in lines})))} if lines else {}
    entries = [ln for ln in lines if progress[ln.id]["open"] > 0]
    studies = {s.id: s for s in db.scalars(select(Study).where(Study.id.in_({ln.study_id for ln in entries})))} if entries else {}
    entries = [ln for ln in entries if studies[ln.study_id].deleted_at is None and studies[ln.study_id].status != StudyStatus.DONE.value]
    if not entries:
        raise FormError("no_open_lines")

    form = DeliveryForm(created_by=actor)
    db.add(form)
    db.flush()
    form.form_no = f"LF-{utcnow().year}-{form.id:05d}"

    wb = Workbook()
    ws = wb.active
    ws.title = "Lieferung"
    ws["A1"] = "StudyFlow Lieferformular"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"], ws["B2"] = "Formular-Nr.", form.form_no
    ws["A3"], ws["B3"] = "Erzeugt", f"{utcnow():%d.%m.%Y %H:%M} UTC, {actor}"
    ws["A4"], ws["B4"] = "Hinweis", (
        "Gelbe Spalten ausfüllen. Pos. und Artikel-Nr. nicht ändern. Zeilen ohne Pos. sind zusätzliche Lieferungen "
        "(Artikel-Nr. erforderlich); unveränderte Zeilen werden nicht importiert."
    )
    header_row = 6
    columns = INFO_COLUMNS + INPUT_COLUMNS
    for c, (title, key) in enumerate(columns, start=1):
        cell = ws.cell(header_row, c, title)
        cell.font = Font(bold=True)
        if key in ENTRY_KEYS or key == "unit":
            cell.fill = INPUT_FILL
    row = header_row + 1
    for pos_no, ln in enumerate(entries, start=1):
        db.add(DeliveryFormPosition(form_id=form.id, pos_no=pos_no, order_line_id=ln.id))
        order = db.get(Order, ln.order_id)
        art = arts[ln.article_id]
        values = {
            "pos": pos_no, "order_no": order.order_no, "study": studies[ln.study_id].code, "article_no": art.article_no,
            "article_name": art.name, "device_type": ln.device_type, "plan_lot": ln.plan_lot,
            "ordered": float(ln.ordered_quantity), "open": float(progress[ln.id]["open"]), "order_unit": ln.quantity_unit,
            "unit": ln.quantity_unit,
        }
        for c, (_, key) in enumerate(columns, start=1):
            cell = ws.cell(row, c, values.get(key))
            if key in ENTRY_KEYS or key == "unit":
                cell.fill = INPUT_FILL
            if key in DATE_KEYS:
                cell.number_format = "DD.MM.YYYY"
        row += 1
    for _ in range(EXTRA_ROWS):
        for c, (_, key) in enumerate(columns, start=1):
            cell = ws.cell(row, c)
            if key in ENTRY_KEYS or key in ("unit", "article_no"):
                cell.fill = INPUT_FILL
            if key in DATE_KEYS:
                cell.number_format = "DD.MM.YYYY"
        row += 1
    for c, (title, _) in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(c)].width = max(12, len(title) + 4)
    ws.column_dimensions["E"].width = 40
    ws.freeze_panes = ws.cell(header_row + 1, 1)

    out = BytesIO()
    wb.save(out)
    return form, out.getvalue()


# --- Import ----------------------------------------------------------------------------------


def _find_header(rows: list[tuple]) -> tuple[int, dict[int, str]] | None:
    for i, values in enumerate(rows[:HEADER_SCAN_ROWS]):
        mapping = {c: HEADERS[_text(v).casefold()] for c, v in enumerate(values) if _text(v).casefold() in HEADERS}
        if "pos" in mapping.values() and "quantity" in mapping.values():
            return i, mapping
    return None


def check_file_duplicate(db: Session, digest: str) -> None:
    existing = db.scalar(select(DeliveryImport.id).where(DeliveryImport.file_hash == digest))
    if existing is not None:
        raise FormError("duplicate_file", import_id=existing)


def parse_form(db: Session, actor: str, filename: str, content: bytes) -> DeliveryImport:
    """Liest das Formular in temporäre Objekte für Vorschau oder Übernahme."""
    if not content or len(content) > MAX_FILE_BYTES or not content.startswith(b"PK"):
        raise FormError("file_invalid")
    digest = hashlib.sha256(content).hexdigest()
    check_file_duplicate(db, digest)
    try:
        wb = load_workbook(BytesIO(content), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError):
        raise FormError("file_invalid") from None

    found = None
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(max_row=MAX_ROWS + HEADER_SCAN_ROWS, values_only=True))
        found = _find_header(rows)
        if found:
            break
    wb.close()
    if not found:
        raise FormError("form_layout")
    header_idx, mapping = found

    form_no = ""
    for values in rows[:header_idx]:
        for c, v in enumerate(values[:-1]):
            if _text(v).casefold() == "formular-nr.":
                form_no = _text(values[c + 1])
    form = db.scalar(select(DeliveryForm).where(DeliveryForm.form_no == form_no)) if form_no else None
    positions = {p.pos_no: p for p in form.positions} if form else {}

    imp = DeliveryImport(filename=filename[:255], file_hash=digest, form=form, uploaded_by=actor)
    for offset, values in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
        cells = {key: _text(values[c]) if c < len(values) else "" for c, key in mapping.items()}
        if not any(cells.get(k) for k in ENTRY_KEYS):
            continue
        pos_text = cells.get("pos", "")
        position = None
        if pos_text:
            try:
                position = positions.get(int(float(pos_text)))
            except (ValueError, OverflowError):
                position = None
        data = {k: _normalize(k, cells.get(k, "")) for k in EDITABLE_KEYS}
        if position and not data["unit"]:
            data["unit"] = db.get(OrderLine, position.order_line_id).quantity_unit
        imp.rows.append(
            DeliveryImportRow(
                row_no=offset, position=position, position_id=position.id if position else None,
                source={k: cells.get(k, "") for k in mapping.values()}, data=data, status=RowStatus.OPEN,
            )
        )
    if not imp.rows:
        raise FormError("no_rows")
    return imp


# --- Prüfung und Zuordnungsvorschlag -----------------------------------------------------------


@dataclass
class Evaluation:
    article: Article | None = None
    order_line: OrderLine | None = None
    unit: str = ""
    quantity: Decimal | None = None
    material_units: Decimal | None = None
    issues: list[dict] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    proposal: list[tuple[int, Decimal]] = field(default_factory=list)
    allocations: list[tuple[int, Decimal]] = field(default_factory=list)
    needs_confirmation: bool = False
    confirmed: bool = False

    @property
    def ready(self) -> bool:
        return not self.issues


def _issue(ev: Evaluation, field_: str, code: str, **detail) -> None:
    ev.issues.append({"field": field_, "code": code, **detail})


def _resolve_article(db: Session, number: str) -> Article | None:
    found = db.scalars(select(Article).where(func.lower(Article.article_no) == number.strip().lower())).all()
    return found[0] if len(found) == 1 else None


def evaluate(db: Session, row: DeliveryImportRow) -> Evaluation:
    data = row.data
    ev = Evaluation()
    number = (data.get("article_no") or "").strip()
    if row.position is not None:
        ev.order_line = db.get(OrderLine, row.position.order_line_id)
        ev.article = db.get(Article, ev.order_line.article_id)
    elif number:
        ev.article = _resolve_article(db, number)
    if row.status != RowStatus.OPEN:
        return ev

    if row.position is not None:
        if number and number.casefold() != ev.article.article_no.casefold():
            _issue(ev, "article_no", "article_mismatch")
        booked = db.scalar(
            select(DeliveryImportRow.id).where(
                DeliveryImportRow.position_id == row.position_id, DeliveryImportRow.status == RowStatus.BOOKED,
                DeliveryImportRow.id != row.id,
            )
        )
        if booked:
            _issue(ev, "pos", "duplicate_position")
    else:
        if row.source.get("pos"):
            _issue(ev, "pos", "position_unknown")
        if not number:
            _issue(ev, "article_no", "article_missing")
        elif ev.article is None:
            _issue(ev, "article_no", "article_unknown")

    art = ev.article
    au = stock.article_units(art) if art else None

    raw_qty = data.get("quantity", "")
    ev.quantity = parse_quantity(raw_qty)
    if not raw_qty:
        _issue(ev, "quantity", "quantity_missing")
    elif ev.quantity is None or ev.quantity <= 0 or ev.quantity > MAX_QUANTITY:
        ev.quantity = None
        _issue(ev, "quantity", "quantity_invalid")

    ev.unit = (data.get("unit") or "").strip()
    if au is not None:
        known = units.known_units(au)
        match = next((u for u in known if u.casefold() == ev.unit.casefold()), None) if ev.unit else None
        if not ev.unit:
            _issue(ev, "unit", "unit_missing", allowed=known)
        elif match is None:
            _issue(ev, "unit", "unit_mismatch", allowed=known)
        else:
            ev.unit = match
            if ev.quantity is not None:
                ev.material_units = units.to_material_units(ev.quantity, ev.unit, au)

    lot_fr, lot_ua = (data.get("lot_fr") or "").strip(), (data.get("lot_ua") or "").strip()
    if not lot_fr and not lot_ua:
        _issue(ev, "lot_fr", "lot_missing")
    if lot_ua and art is not None and not art.dual_lot:
        _issue(ev, "lot_ua", "dual_lot_not_applicable")

    if not data.get("delivered_on"):
        _issue(ev, "delivered_on", "delivered_on_missing")
    elif parse_date(data["delivered_on"]) is None:
        _issue(ev, "delivered_on", "date_invalid")
    expiry = parse_date(data.get("expiry_date", ""))
    if data.get("expiry_date") and expiry is None:
        _issue(ev, "expiry_date", "date_invalid")
    elif expiry is None and art is not None:
        known_batch = any(
            b.has_lot(x) for b in db.scalars(select(Batch).where(Batch.article_id == art.id)) for x in (lot_fr, lot_ua) if x
        )
        if not known_batch:
            _issue(ev, "expiry_date", "expiry_missing")
    if data.get("bulk_manufacture_date") and parse_date(data["bulk_manufacture_date"]) is None:
        _issue(ev, "bulk_manufacture_date", "date_invalid")

    if art is not None and au is not None:
        _allocate(db, row, ev, art, au, lot_fr, lot_ua, expiry)
    return ev


def _eligible(c: dict, lot_fr: str, lot_ua: str, expiry: date | None) -> bool:
    bound = c["bound_lot"]
    if bound and bound.strip().upper() not in {lot_fr.upper(), lot_ua.upper()} - {""}:
        return False
    return expiry is None or expiry >= stock.required_date(c["study"])


def _allocate(db: Session, row: DeliveryImportRow, ev: Evaluation, art: Article, au, lot_fr: str, lot_ua: str, expiry: date | None):
    candidates = ordering.open_order_lines(db, art)
    ev.candidates = candidates
    if ev.material_units is None:
        return
    preferred = ev.order_line.id if ev.order_line else None
    order = sorted(candidates, key=lambda c: c["line"].id != preferred)  # stabil: eigene Position zuerst
    remaining = ev.material_units
    for c in order:
        if remaining <= 0:
            break
        if not _eligible(c, lot_fr, lot_ua, expiry):
            continue
        take = min(remaining, c["open_units"])
        if take > 0:
            ev.proposal.append((c["line"].id, take))
            remaining -= take
    own_only = len(ev.proposal) == 1 and ev.proposal[0][0] == preferred
    ev.needs_confirmation = bool(candidates) and not own_only
    if row.allocations is None:
        ev.allocations = ev.proposal
        return

    ev.confirmed = bool(row.allocations_confirmed_by)
    open_by_line = {c["line"].id: c["open_units"] for c in candidates}
    total = Decimal(0)
    for item in row.allocations:
        line_id = item["order_line_id"]
        try:
            units_ = units.to_material_units(Decimal(str(item["quantity"])), ev.unit, au)
        except (ValueError, InvalidOperation):
            _issue(ev, "allocations", "allocation_invalid", order_line_id=line_id)
            continue
        if line_id not in open_by_line:
            _issue(ev, "allocations", "allocation_invalid", order_line_id=line_id)
        elif units_ > open_by_line[line_id] + EPS:
            _issue(ev, "allocations", "allocation_exceeds_open", order_line_id=line_id)
        total += units_
        ev.allocations.append((line_id, units_))
    if total > ev.material_units + EPS:
        _issue(ev, "allocations", "allocation_exceeds_delivery")


def with_confirmation_issue(ev: Evaluation) -> Evaluation:
    if ev.needs_confirmation and not ev.confirmed:
        _issue(ev, "allocations", "allocation_unconfirmed")
    return ev


def evaluate_row(db: Session, row: DeliveryImportRow) -> Evaluation:
    return with_confirmation_issue(evaluate(db, row))


# --- Bearbeiten ----------------------------------------------------------------------------------


def update_row(
    db: Session, actor: str, row: DeliveryImportRow, *, data: dict | None = None, allocations: list[dict] | None = None,
    confirm: bool = False, ignore: bool | None = None,
) -> None:
    if row.status == RowStatus.BOOKED:
        raise FormError("row_booked")
    if data:
        unknown = set(data) - EDITABLE_KEYS
        if unknown:
            raise FormError("field_unknown", fields=sorted(unknown))
        changed = {k: _normalize(k, str(v)) for k, v in data.items()}
        if any(row.data.get(k) != v for k, v in changed.items() if k in ("article_no", "quantity", "unit")):
            row.allocations, row.allocations_confirmed_by = None, ""
        row.data = {**row.data, **changed}
    if allocations is not None:
        row.allocations = [
            {"order_line_id": int(a["order_line_id"]), "quantity": format(Decimal(str(a["quantity"])).quantize(Decimal("1e-12")), "f").rstrip("0").rstrip(".")}
            for a in allocations if Decimal(str(a["quantity"])) > 0
        ]
        row.allocations_confirmed_by = actor
    elif confirm:
        ev = evaluate(db, row)
        if ev.article is None or ev.material_units is None:
            raise FormError("row_incomplete")
        au = stock.article_units(ev.article)
        row.allocations = [
            {"order_line_id": lid, "quantity": format(units.from_material_units(u, ev.unit, au).quantize(Decimal("1e-12")), "f").rstrip("0").rstrip(".")}
            for lid, u in ev.proposal
        ]
        row.allocations_confirmed_by = actor
    if ignore is not None:
        row.status = RowStatus.IGNORED if ignore else RowStatus.OPEN


# --- Buchen --------------------------------------------------------------------------------------


def book_rows(db: Session, actor: str, imp: DeliveryImport, row_ids: list[int] | None) -> tuple[list[Delivery], set[int], int]:
    """Bucht vollständige Zeilen; je Lieferdatum und Lieferschein entsteht eine Lieferung (URS-028, 031, 053)."""
    open_rows = [r for r in imp.rows if r.status == RowStatus.OPEN]
    chosen = [r for r in open_rows if row_ids is None or r.id in row_ids]
    if row_ids is not None and len(chosen) != len(set(row_ids)):
        raise FormError("row_not_open")
    evals = {r.id: evaluate_row(db, r) for r in chosen}
    not_ready = [r.id for r in chosen if not evals[r.id].ready]
    if row_ids is not None and not_ready:
        raise FormError("rows_not_ready", row_ids=not_ready)
    chosen = [r for r in chosen if evals[r.id].ready]
    if not chosen:
        raise FormError("nothing_to_book")

    groups: dict[tuple[date, str], list[DeliveryImportRow]] = {}
    for r in chosen:
        groups.setdefault((parse_date(r.data["delivered_on"]), r.data.get("reference", "")), []).append(r)

    deliveries, touched, n_alloc, seen_positions = [], set(), 0, set()
    for (delivered_on, reference), rows in groups.items():
        delivery = stock.new_delivery(db, actor, delivered_on, reference, f"Import {imp.filename}")
        deliveries.append(delivery)
        for r in rows:
            ev = evaluate_row(db, r)  # erneut prüfen: vorherige Zeilen haben offene Mengen verbraucht
            if not ev.ready:
                raise FormError("rows_not_ready", row_ids=[r.id])
            if r.position_id is not None:
                if r.position_id in seen_positions:
                    raise StockError("duplicate_position", row_id=r.id, row_no=r.row_no)
                seen_positions.add(r.position_id)
            try:
                dl, tch, n = stock.book_line(
                    db, actor, delivery, ev.article, lot_fr=r.data.get("lot_fr") or None, lot_ua=r.data.get("lot_ua") or None,
                    expiry=parse_date(r.data.get("expiry_date", "")), bulk=parse_date(r.data.get("bulk_manufacture_date", "")),
                    quantity=ev.quantity, unit=ev.unit, material_units=ev.material_units, location=r.data.get("location", ""),
                    allocations=ev.allocations,
                )
            except StockError as exc:
                raise StockError(exc.code, row_id=r.id, row_no=r.row_no, **exc.detail) from exc
            r.status, r.delivery_line_id, r.booked_at = RowStatus.BOOKED, dl.id, utcnow()
            touched |= tch
            n_alloc += n
    return deliveries, touched, n_alloc
