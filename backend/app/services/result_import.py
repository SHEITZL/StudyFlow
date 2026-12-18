"""Geräteimport: Ergebnisdatei lesen, Verbrauch aus Einzelbestimmungen ableiten und buchen (URS-036, 052, 054, 055).

Format: UniCAP DATA MANAGER ASSAY RESULT FILE 1.0 mit [INFORMATION] als Metadaten und den Einzelbestimmungen in
[RESULTS] bis vor [MEAN]. Mittelwertzeilen zählen nicht; gleiche Probenkennungen sind echte Replikate.
"""

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.domain import units
from app.models.delivery_import import RowStatus
from app.models.masterdata import Article, Assay, ConsumptionRule, DeterminationType, ReagentRole
from app.models.result_import import ResultImport, ResultMapping, ResultRow
from app.models.stock import Batch, MovementKind, StockMovement
from app.models.study import Study, StudyStatus
from app.services import stock
from app.services.stock import EPS, StockError

MAX_FILE_BYTES = 10_000_000
MAX_ROWS = 20_000
FILE_TYPE = "UniCAP DATA MANAGER ASSAY RESULT FILE"
FILE_VERSION = "1.0"
ELIGIBLE_STATUS = (
    StudyStatus.DESIGN_DONE.value, StudyStatus.ORDERED.value, StudyStatus.MATERIALS_AVAILABLE.value, StudyStatus.RUNNING.value,
)

# Standardprofil; Abweichungen werden je Import oder dauerhaft als Zuordnung gepflegt
DEFAULT_TYPES = {"CAL": DeterminationType.CALIBRATOR.value, "SAM": DeterminationType.SAMPLE.value}
LOT_COLUMNS = {
    ReagentRole.WELL.value: "Lot-CAP", ReagentRole.CALIBRATOR_WELL.value: "Lot-CAP",
    ReagentRole.CALIBRATOR.value: "Lot-Sample", ReagentRole.CURVE_CONTROL.value: "Lot-Sample",
    ReagentRole.POSITIVE_CONTROL.value: "Lot-Sample", ReagentRole.NEGATIVE_CONTROL.value: "Lot-Sample",
    ReagentRole.CONJUGATE.value: "Lot-Conj", ReagentRole.DEVELOPMENT.value: "Lot-Subs",
    ReagentRole.STOP_SOLUTION.value: "Lot-Stop", ReagentRole.WASHING_CONCENTRATE.value: "Lot-Wash",
    ReagentRole.WASHING_ADDITIVE.value: "Lot-Wash",
}
# Sample Diluent wird als manuelle Gesamtsumme geplant und hat keinen Verbrauch je Bestimmung
SKIPPED_ROLES = {ReagentRole.SAMPLE_DILUENT.value}
DISPLAY_KEYS = [
    "Identity", "MeasTime", "Sample", "Test", "Type", "Status", "Errors", "ErrorCode",
    "Lot-CAP", "Lot-Sample", "Lot-Conj", "Lot-Subs", "Lot-Stop", "Lot-Wash",
]
KINDS = ("test", "type")


class ImportFileError(Exception):
    def __init__(self, code: str, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail


# --- Datei lesen -------------------------------------------------------------------------------


@dataclass
class ParsedFile:
    file_format: str
    meta: dict[str, str]
    rows: list[tuple[int, dict[str, str]]]


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _names(line: str) -> list[str]:
    return [n.strip().strip("()") for n in line.split("=", 1)[1].split(";")]


def parse_file(content: bytes) -> ParsedFile:
    if not content or len(content) > MAX_FILE_BYTES:
        raise ImportFileError("file_invalid")
    section, names = "", None
    head: dict[str, str] = {}
    meta: dict[str, str] = {}
    rows: list[tuple[int, dict[str, str]]] = []
    for number, raw in enumerate(_decode(content).splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section, names = line[1:-1].upper(), None
            if section == "MEAN":
                break
            continue
        if "=" not in line:
            continue
        if section == "FILE":
            key, value = line.split("=", 1)
            head[key.strip()] = value.strip()
        elif section in ("INFORMATION", "RESULTS"):
            if names is None:
                if not line.startswith("("):
                    raise ImportFileError("row_malformed", line=number)
                names = _names(line)
                continue
            key, rest = line.split("=", 1)
            values = [v.strip() for v in rest.split(";")]
            if len(values) > len(names):
                raise ImportFileError("row_malformed", line=number)
            fields = dict(zip(names, values + [""] * (len(names) - len(values))))
            if section == "INFORMATION":
                meta = {"Identity": key.strip(), **fields}
            else:
                if not key.strip().isdigit():
                    raise ImportFileError("row_malformed", line=number)
                if len(rows) >= MAX_ROWS:
                    raise ImportFileError("file_invalid")
                rows.append((int(key), fields))
    if head.get("Type") != FILE_TYPE:
        raise ImportFileError("format_unknown")
    if head.get("FormatVersion") != FILE_VERSION:
        raise ImportFileError("format_unsupported", version=head.get("FormatVersion", ""))
    if not rows:
        raise ImportFileError("no_rows")
    return ParsedFile(f"{FILE_TYPE} {FILE_VERSION}", meta, rows)


def det_key(meta: dict[str, str], seq: int, fields: dict[str, str]) -> str:
    """Kennzeichnet eine Einzelbestimmung; echte Replikate unterscheiden sich in Messzeit und Reihenfolge (URS-052)."""
    parts = [meta.get("InstrSerialNo", ""), meta.get("InstrID", ""), fields.get("Identity", ""), fields.get("MeasTime", ""),
             fields.get("Sample", ""), fields.get("Test", ""), fields.get("Type", "")]
    if not fields.get("MeasTime"):
        parts.append(str(seq))
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def eligible(study: Study) -> bool:
    return study.deleted_at is None and study.status in ELIGIBLE_STATUS


def import_file(db: Session, actor: str, filename: str, content: bytes, study: Study) -> ResultImport:
    if not eligible(study):
        raise ImportFileError("study_not_eligible")
    parsed = parse_file(content)
    digest = hashlib.sha256(content).hexdigest()
    existing = db.scalar(select(ResultImport).where(ResultImport.file_hash == digest))
    if existing:
        raise ImportFileError("duplicate_file", import_id=existing.id)
    imp = ResultImport(
        filename=filename[:255], file_hash=digest, file_format=parsed.file_format, study_id=study.id, meta=parsed.meta,
        overrides={}, uploaded_by=actor,
    )
    run_id = _guess_run(study, parsed.meta)
    for seq, fields in parsed.rows:
        imp.rows.append(ResultRow(seq=seq, det_key=det_key(parsed.meta, seq, fields), source=fields, study_id=study.id, run_id=run_id))
    db.add(imp)
    db.flush()
    return imp


def _guess_run(study: Study, meta: dict[str, str]) -> str:
    """Eindeutiger Run: einziger Run der Studie oder einziger Run mit passender Instrumentbezeichnung."""
    if len(study.runs) == 1:
        return study.runs[0].run_id
    names = {meta.get(k, "").casefold() for k in ("InstrName", "InstrID", "InstrSerialNo")} - {""}
    matching = [r for r in study.runs if r.instrument and r.instrument.casefold() in names]
    return matching[0].run_id if len(matching) == 1 else ""


# --- Prüfung -------------------------------------------------------------------------------------


@dataclass
class Line:
    article: Article
    batch: Batch
    units: Decimal  # Materialeinheiten
    amount: Decimal  # Verbrauchseinheiten


@dataclass
class RowEval:
    issues: list[dict] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    determination: str | None = None
    flags: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.issues


def _lot_value(value: str | None) -> str:
    value = (value or "").strip()
    return "" if value in ("0", "-") else value


def row_flags(source: dict[str, str]) -> list[str]:
    """Fehler- und Statuscodes bleiben sichtbar; die Messung zählt dennoch als Verbrauch (URS-052)."""
    flags = []
    if source.get("Status", "1") not in ("1", ""):
        flags.append("status")
    if source.get("Errors", "0") not in ("0", ""):
        flags.append("errors")
    if source.get("ErrorCode", "") not in ("", "0"):
        flags.append("error_code")
    return flags


class Context:
    """Lädt Stammdaten, Zuordnungen und Bestand einmal je Import, damit viele Zeilen schnell geprüft werden."""

    def __init__(self, db: Session, imp: ResultImport):
        self.db, self.imp = db, imp
        self._studies: dict[int, Study] = {}
        self._assays: dict[int, Assay] = {}
        self._articles: dict[int, Article] = {}
        self._batches: dict[int, list[Batch]] = {}
        self._rules: dict[int, dict[tuple, Decimal]] = {}
        self._assigned: dict[int, dict[tuple, Decimal]] = {}
        self.profile = {(m.kind, m.code): m.value for m in db.scalars(select(ResultMapping))}
        self.booked_keys = set(
            db.scalars(
                select(ResultRow.det_key).where(
                    ResultRow.det_key.in_({r.det_key for r in imp.rows}), ResultRow.status == RowStatus.BOOKED,
                    ResultRow.import_id != imp.id,
                )
            )
        ) if imp.rows else set()

    def study(self, study_id: int) -> Study:
        if study_id not in self._studies:
            self._studies[study_id] = self.db.get(Study, study_id)
        return self._studies[study_id]

    def assay(self, assay_id: int) -> Assay:
        if assay_id not in self._assays:
            self._assays[assay_id] = self.db.get(Assay, assay_id)
        return self._assays[assay_id]

    def article(self, article_id: int) -> Article:
        if article_id not in self._articles:
            self._articles[article_id] = self.db.get(Article, article_id)
        return self._articles[article_id]

    def batches(self, article_id: int) -> list[Batch]:
        if article_id not in self._batches:
            self._batches[article_id] = list(self.db.scalars(select(Batch).where(Batch.article_id == article_id)))
        return self._batches[article_id]

    def rules(self, assay_id: int) -> dict[tuple, Decimal]:
        if assay_id not in self._rules:
            self._rules[assay_id] = {
                (r.device_type, r.article_id, r.determination_type): r.amount_per_determination
                for r in self.db.scalars(select(ConsumptionRule).where(ConsumptionRule.assay_id == assay_id))
            }
        return self._rules[assay_id]

    def assigned(self, study_id: int) -> dict[tuple, Decimal]:
        if study_id not in self._assigned:
            self._assigned[study_id] = stock.assignment_map(self.db, study_ids=[study_id])
        return self._assigned[study_id]

    def mapped(self, kind: str, code: str) -> str | None:
        return self.imp.overrides.get(kind, {}).get(code) or self.profile.get((kind, code))

    def lot_override(self, article_id: int, lot: str) -> Batch | None:
        batch_id = self.imp.overrides.get("lot", {}).get(f"{article_id}|{lot}")
        return next((b for b in self.batches(article_id) if str(b.id) == str(batch_id)), None)


def evaluate_row(ctx: Context, row: ResultRow, unresolved: dict | None = None) -> RowEval:
    ev = RowEval(flags=row_flags(row.source))
    if row.status != RowStatus.OPEN:
        return ev
    src = row.source

    def issue(code: str, **detail) -> None:
        ev.issues.append({"code": code, **detail})

    def note(kind: str, key, **extra) -> None:
        if unresolved is not None:
            unresolved[kind].setdefault(key, {"count": 0, **extra})["count"] += 1

    if row.det_key in ctx.booked_keys:
        issue("already_booked")
    study = ctx.study(row.study_id) if row.study_id else None
    if study is None:
        issue("study_missing")
        return ev
    if not eligible(study):
        issue("study_not_eligible")
        return ev
    if study.assay_id is None:
        issue("assay_missing")
        return ev
    assay = ctx.assay(study.assay_id)

    code = src.get("Test", "")
    mapped_assay = ctx.mapped("test", code) or (assay.code if code.casefold() == assay.code.casefold() else None)
    if mapped_assay is None:
        issue("test_unmapped", value=code)
        note("test", code)
    elif mapped_assay.casefold() != assay.code.casefold():
        issue("test_other_assay", value=code, assay=mapped_assay)

    type_code = src.get("Type", "")
    ev.determination = ctx.mapped("type", type_code) or DEFAULT_TYPES.get(type_code)
    if ev.determination is None:
        issue("type_unmapped", value=type_code)
        note("type", type_code)

    run = next((r for r in study.runs if r.run_id == row.run_id), None)
    if run is None:
        issue("run_missing")
    if run is None or ev.determination is None or any(i["code"].startswith("test_") for i in ev.issues):
        return ev

    plan_lot = run.plan_lot or "Lot 1"
    materials = [m for m in study.materials if m.device_type == run.device_type and m.role not in SKIPPED_ROLES]
    if not materials:
        issue("no_materials", device_type=run.device_type)
        return ev
    rules = ctx.rules(study.assay_id)
    amap = ctx.assigned(study.id)
    for m in materials:
        art = ctx.article(m.article_id)
        amount = rules.get((run.device_type, m.article_id, ev.determination))
        if amount is None:
            issue("rule_missing", article_no=art.article_no, determination=ev.determination)
            continue
        if amount == 0:
            continue  # bewusst kein Verbrauch hinterlegt
        column = LOT_COLUMNS.get(m.role)
        lot = _lot_value(src.get(column)) if column else ""
        batch = None
        if lot:
            batch = next((b for b in ctx.batches(art.id) if b.has_lot(lot)), None) or ctx.lot_override(art.id, lot)
            if batch is None:
                issue("lot_unknown", article_no=art.article_no, lot=lot)
                note("lot", (art.id, lot), article_id=art.id, article_no=art.article_no, lot=lot)
                continue
        else:
            batch = ctx.lot_override(art.id, "")
            if batch is None:
                assigned = {k[0] for k, v in amap.items() if k[1:] == (study.id, plan_lot, run.device_type) and v > 0}
                candidates = [b for b in ctx.batches(art.id) if b.id in assigned]
                if len(candidates) == 1:
                    batch = candidates[0]
                else:
                    issue("lot_unresolved", article_no=art.article_no)
                    note("lot", (art.id, ""), article_id=art.id, article_no=art.article_no, lot="")
                    continue
        bound = (m.lot_binding or {}).get(plan_lot)
        if bound and not batch.has_lot(bound):
            issue("lot_binding", article_no=art.article_no, expected=bound, lot=batch.label)
            continue
        ev.lines.append(Line(art, batch, units.to_material_units(amount, art.consumption_unit, stock.article_units(art)), amount))
    return ev


@dataclass
class ImportEval:
    rows: dict[int, RowEval]
    unresolved: dict[str, dict]
    stock: list[dict]


def evaluate_import(db: Session, imp: ResultImport) -> ImportEval:
    ctx = Context(db, imp)
    unresolved: dict[str, dict] = {"test": {}, "type": {}, "lot": {}}
    rows = {r.id: evaluate_row(ctx, r, unresolved) for r in imp.rows}
    return ImportEval(rows, unresolved, _stock_check(ctx, [r for r in imp.rows if rows[r.id].ready and r.status == RowStatus.OPEN], rows))


def _needs(ctx: Context, chosen: list[ResultRow], evals: dict[int, RowEval]) -> dict[tuple, Decimal]:
    needs: dict[tuple, Decimal] = defaultdict(Decimal)
    for r in chosen:
        study = ctx.study(r.study_id)
        run = next(x for x in study.runs if x.run_id == r.run_id)
        for ln in evals[r.id].lines:
            needs[(ln.batch.id, study.id, run.plan_lot or "Lot 1", run.device_type)] += ln.units
    return needs


def _stock_check(ctx: Context, chosen: list[ResultRow], evals: dict[int, RowEval]) -> list[dict]:
    """Vorschau: benötigte Menge je Charge und Studie gegenüber Zuordnung und freiem Bestand."""
    needs = _needs(ctx, chosen, evals)
    if not needs:
        return []
    batches = {b.id: b for b in ctx.db.scalars(select(Batch).where(Batch.id.in_({k[0] for k in needs})))}
    bal = stock.balances(ctx.db, list(batches))
    out = []
    for (batch_id, study_id, plan_lot, device), need in sorted(needs.items()):
        batch = batches[batch_id]
        assigned = ctx.assigned(study_id).get((batch_id, study_id, plan_lot, device), Decimal(0))
        short = max(Decimal(0), need - assigned)
        free = bal[batch_id]["physical"] - bal[batch_id]["assigned"]
        out.append(
            {
                "article_no": ctx.article(batch.article_id).article_no, "lot": batch.label, "study_code": ctx.study(study_id).code,
                "plan_lot": plan_lot, "device_type": device, "needed": need, "assigned": assigned, "auto_assign": short,
                "ok": short <= free + EPS,
            }
        )
    return out


# --- Zuordnung ---------------------------------------------------------------------------------------


def set_override(db: Session, actor: str, imp: ResultImport, kind: str, code: str, value: str, remember: bool) -> None:
    """Löst einen unbekannten Code für diesen Import auf; optional wird er dauerhaft ins Profil übernommen."""
    overrides = {k: dict(v) for k, v in imp.overrides.items()}
    section = overrides.setdefault(kind, {})
    if not value:
        section.pop(code, None)
    else:
        if kind == "test":
            if db.scalar(select(Assay.id).where(Assay.code == value)) is None:
                raise ImportFileError("assay_unknown")
        elif kind == "type":
            if value not in {d.value for d in DeterminationType}:
                raise ImportFileError("determination_unknown")
        elif kind == "lot":
            try:
                article_id = int(code.split("|", 1)[0])
                batch_id = int(value)
            except ValueError:
                raise ImportFileError("lot_invalid") from None
            batch = db.get(Batch, batch_id)
            if batch is None or batch.article_id != article_id:
                raise ImportFileError("lot_invalid")
        else:
            raise ImportFileError("kind_unknown")
        section[code] = value
    imp.overrides = overrides
    if remember and kind in KINDS and value:
        existing = db.scalar(select(ResultMapping).where(ResultMapping.kind == kind, ResultMapping.code == code))
        if existing:
            existing.value = value
        else:
            db.add(ResultMapping(kind=kind, code=code, value=value, created_by=actor))


def assign_rows(
    db: Session, imp: ResultImport, row_ids: list[int] | None, *, study: Study | None = None, run_id: str | None = None,
    ignore: bool | None = None,
) -> int:
    selected_ids = set(row_ids) if row_ids is not None else None
    rows = [r for r in imp.rows if r.status != RowStatus.BOOKED and (selected_ids is None or r.id in selected_ids)]
    if selected_ids is not None and len(rows) != len(selected_ids):
        raise ImportFileError("row_not_open")
    if study is not None:
        if not eligible(study):
            raise ImportFileError("study_not_eligible")
        if run_id is None:
            run_id = _guess_run(study, imp.meta)
    if run_id:
        if study is None:
            studies = {r.study_id for r in rows}
            if len(studies) != 1 or None in studies:
                raise ImportFileError("study_missing")
            study = db.get(Study, studies.pop())
        if all(r.run_id != run_id for r in study.runs):
            raise ImportFileError("run_unknown")
    for r in rows:
        if study is not None:
            r.study_id = study.id
        if run_id is not None:
            r.run_id = run_id
        if ignore is not None:
            r.status = RowStatus.IGNORED if ignore else RowStatus.OPEN
    return len(rows)


# --- Buchen und Korrigieren ----------------------------------------------------------------------------


def book_rows(db: Session, actor: str, imp: ResultImport, row_ids: list[int] | None) -> tuple[set[int], int]:
    ctx = Context(db, imp)
    open_rows = [r for r in imp.rows if r.status == RowStatus.OPEN]
    chosen = [r for r in open_rows if row_ids is None or r.id in row_ids]
    if row_ids is not None and len(chosen) != len(set(row_ids)):
        raise ImportFileError("row_not_open")
    evals = {r.id: evaluate_row(ctx, r) for r in chosen}
    blocked = [r.id for r in chosen if not evals[r.id].ready]
    if row_ids is not None and blocked:
        raise ImportFileError("rows_not_ready", row_ids=blocked)
    chosen = [r for r in chosen if evals[r.id].ready]
    if not chosen:
        raise ImportFileError("nothing_to_book")

    # Fehlende Zuordnung wird aus freiem Bestand ergänzt; reicht er nicht, wird nichts gebucht
    for (batch_id, study_id, plan_lot, device), need in sorted(_needs(ctx, chosen, evals).items()):
        shortfall = need - ctx.assigned(study_id).get((batch_id, study_id, plan_lot, device), Decimal(0))
        if shortfall <= EPS:
            continue
        batch = db.get(Batch, batch_id)
        free = stock.free_units(db, batch)
        if shortfall > free + EPS:
            raise StockError(
                "insufficient_stock", article_no=ctx.article(batch.article_id).article_no, lot=batch.label, missing=str(shortfall - free)
            )
        stock.assign(
            db, actor, batch, ctx.study(study_id), plan_lot, device, min(shortfall, free),
            reason=f"Verbrauch Import {imp.filename}: automatische Zuordnung",
        )

    touched, count = set(), 0
    for r in chosen:
        study = ctx.study(r.study_id)
        run = next(x for x in study.runs if x.run_id == r.run_id)
        for ln in evals[r.id].lines:
            stock.consume(
                db, actor, ln.batch, study, run.plan_lot or "Lot 1", run.device_type, ln.units, result_row_id=r.id,
                reason=f"Geräteimport {imp.filename}, Seq {r.seq}", verified=True,
            )
            count += 1
        r.status, r.booked_at, r.booked_by = RowStatus.BOOKED, utcnow(), actor
        touched.add(study.id)
    return touched, count


def reverse_row(db: Session, actor: str, row: ResultRow, reason: str) -> set[int]:
    """Gegenbuchung des Verbrauchs einer Zeile; die Zeile ist danach wieder offen (URS-055)."""
    if row.status != RowStatus.BOOKED:
        raise ImportFileError("row_not_booked")
    moves = [
        m for m in db.scalars(select(StockMovement).where(StockMovement.result_row_id == row.id).order_by(StockMovement.id))
    ]
    reversed_ids = {m.reverses_id for m in moves if m.kind == MovementKind.REVERSAL.value}
    touched = set()
    for m in moves:
        if m.kind == MovementKind.CONSUME.value and m.id not in reversed_ids:
            stock.reverse(db, actor, m, reason)
            touched.add(m.study_id)
    row.status, row.booked_at, row.booked_by = RowStatus.OPEN, None, ""
    return touched
