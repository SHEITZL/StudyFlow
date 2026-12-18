from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.studies import load_study
from app.auth.deps import actor_of, current_user, require
from app.auth.permissions import Decision, decide
from app.db import get_db
from app.domain import units
from app.models.masterdata import Article
from app.models.stock import Batch, Delivery, DeliveryLine, MovementKind, StockMovement
from app.models.study import Study, StudyStatus
from app.models.user import User
from app.services import audit, ordering, stock
from app.services.stock import StockError

deliveries = APIRouter(prefix="/api/deliveries", tags=["deliveries"])
stock_router = APIRouter(prefix="/api/stock", tags=["stock"])

Qty = Annotated[Decimal, Field(gt=0, le=10_000_000)]


def _f(x: Decimal | None) -> float | None:
    return None if x is None else float(x)


def _fail(exc: StockError) -> HTTPException:
    return HTTPException(422, {"code": exc.code, **exc.detail})


def _check(rm_id: str, user: User, owners: list[str] | None = None) -> list[str]:
    """Rollenprüfung; Bedingt (Benutzer) liefert die zu informierenden Study Owner."""
    notify: set[str] = set()
    for owner in owners or [None]:
        decision = decide(rm_id, actor_of(user), owner=owner)
        if decision is Decision.NO:
            raise HTTPException(403, f"Aktion {rm_id} nicht erlaubt")
        if decision is Decision.CONDITIONAL and owner and owner != user.username:
            notify.add(owner)
    return sorted(notify)


def _owners(db: Session, study_ids: set[int]) -> list[str]:
    return sorted({s.owner for s in db.scalars(select(Study).where(Study.id.in_(study_ids)))}) if study_ids else []


def _refresh(db: Session, study_ids: set[int], actor: str) -> None:
    for study in db.scalars(select(Study).where(Study.id.in_(study_ids))):
        if study.deleted_at is None:
            stock.refresh(db, study, actor)


# --- Chargen: Ausgabe ------------------------------------------------------------------


def batch_json(db: Session, batch: Batch, article: Article, bal: dict, assignments: list[dict], today: date) -> dict:
    physical, assigned = bal["physical"], bal["assigned"]
    free = physical - assigned
    expired = batch.expiry_date < today
    upp = article.material_units_per_package
    return {
        "id": batch.id,
        "article_id": article.id,
        "article_no": article.article_no,
        "article_name": article.name,
        "category": article.category,
        "lot_fr": batch.lot_fr,
        "lot_ua": batch.lot_ua,
        "label": batch.label,
        "dual_lot": article.dual_lot,
        "expiry_date": batch.expiry_date,
        "expired": expired,
        "days_to_expiry": (batch.expiry_date - today).days,
        "bulk_manufacture_date": batch.bulk_manufacture_date,
        "dates_source": batch.dates_source,
        "material_unit": article.material_unit,
        "package_unit": article.package_unit,
        "units_per_package": _f(upp),
        "consumption_unit": article.consumption_unit,
        "physical": _f(physical),
        "assigned": _f(assigned),
        "consumed": _f(bal.get("consumed", Decimal(0))),
        "free": _f(free),
        "free_usable": 0.0 if expired else _f(free),
        "physical_packages": _f(physical / upp),
        "free_packages": _f(free / upp),
        "physical_consumption": _f(physical * article.consumption_per_material_unit),
        "assignments": assignments,
    }


def _assignments_for(db: Session, batch_ids: list[int]) -> dict[int, list[dict]]:
    amap = stock.assignment_map(db, batch_ids=batch_ids)
    studies = {s.id: s for s in db.scalars(select(Study).where(Study.id.in_({k[1] for k in amap})))} if amap else {}
    out: dict[int, list[dict]] = {b: [] for b in batch_ids}
    for (batch_id, study_id, plan_lot, device), qty in sorted(amap.items()):
        out[batch_id].append(
            {"study_id": study_id, "study_code": studies[study_id].code, "plan_lot": plan_lot, "device_type": device, "units": _f(qty)}
        )
    return out


def _batches_out(db: Session, batches: list[Batch], today: date) -> list[dict]:
    if not batches:
        return []
    arts = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({b.article_id for b in batches})))}
    ids = [b.id for b in batches]
    bal = stock.balances(db, ids)
    consumed: dict[int, Decimal] = {}
    for (batch_id, *_rest), qty in stock.consumption_map(db, batch_ids=ids).items():
        consumed[batch_id] = consumed.get(batch_id, Decimal(0)) + qty
    asg = _assignments_for(db, ids)
    return [batch_json(db, b, arts[b.article_id], {**bal[b.id], "consumed": consumed.get(b.id, Decimal(0))}, asg[b.id], today) for b in batches]


# --- Wareneingang ------------------------------------------------------------------------


class AllocationIn(BaseModel):
    order_line_id: int
    quantity: Qty  # in der Einheit der Lieferposition


class DeliveryLineIn(BaseModel):
    article_id: int
    lot_fr: str | None = Field(default=None, max_length=50)
    lot_ua: str | None = Field(default=None, max_length=50)
    expiry_date: date | None = None
    bulk_manufacture_date: date | None = None
    quantity: Qty
    unit: str = Field(min_length=1, max_length=30)
    location: str = Field(default="", max_length=100)
    allocations: list[AllocationIn] = []


class DeliveryIn(BaseModel):
    delivered_on: date
    reference: str = Field(default="", max_length=100)
    comment: str = ""
    lines: list[DeliveryLineIn] = Field(min_length=1, max_length=100)


def _delivery_json(db: Session, d: Delivery) -> dict:
    arts = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({ln.batch.article_id for ln in d.lines})))} if d.lines else {}
    moves = stock.movements(db, batch_ids=[ln.batch_id for ln in d.lines]) if d.lines else []
    reversed_ids = {m.reverses_id for m in moves if m.reverses_id}
    studies = {s.id: s for s in db.scalars(select(Study).where(Study.id.in_({m.study_id for m in moves if m.study_id})))} if moves else {}
    out_lines = []
    for ln in d.lines:
        receipt = next((m for m in moves if m.kind == MovementKind.RECEIPT.value and m.delivery_line_id == ln.id), None)
        allocs = [
            {
                "movement_id": m.id, "study_code": studies[m.study_id].code, "plan_lot": m.plan_lot, "device_type": m.device_type,
                "order_line_id": m.order_line_id, "units": _f(m.delta_assigned), "reversed": m.id in reversed_ids,
            }
            for m in moves
            if m.kind == MovementKind.ASSIGN.value and m.order_line_id and m.reason == f"Wareneingang {d.delivery_no}"
            and m.batch_id == ln.batch_id
        ]
        art = arts[ln.batch.article_id]
        out_lines.append(
            {
                "id": ln.id, "article_id": art.id, "article_no": art.article_no, "article_name": art.name,
                "batch_id": ln.batch_id, "lot": ln.batch.label, "expiry_date": ln.batch.expiry_date,
                "bulk_manufacture_date": ln.batch.bulk_manufacture_date, "quantity": _f(ln.quantity), "unit": ln.unit,
                "material_units": _f(ln.material_units), "location": ln.location,
                "receipt_movement_id": receipt.id if receipt else None,
                "receipt_reversed": bool(receipt and receipt.id in reversed_ids),
                "allocations": allocs,
            }
        )
    return {
        "id": d.id, "delivery_no": d.delivery_no, "delivered_on": d.delivered_on, "reference": d.reference,
        "comment": d.comment, "received_by": d.received_by, "created_at": d.created_at, "lines": out_lines,
    }


@deliveries.get("")
def list_deliveries(
    q: str | None = None, limit: int = Query(200, le=1000), db: Session = Depends(get_db), _: User = Depends(require("RM-37"))
):
    stmt = select(Delivery).order_by(Delivery.id.desc()).limit(limit)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(Delivery.delivery_no.ilike(like) | Delivery.reference.ilike(like))
    out = []
    for d in db.scalars(stmt):
        arts = sorted({a.article_no for a in db.scalars(select(Article).where(Article.id.in_({ln.batch.article_id for ln in d.lines})))}) if d.lines else []
        out.append(
            {
                "id": d.id, "delivery_no": d.delivery_no, "delivered_on": d.delivered_on, "reference": d.reference,
                "received_by": d.received_by, "positions": len(d.lines), "articles": arts,
            }
        )
    return out


@deliveries.get("/suggestions")
def suggestions(article_id: int, db: Session = Depends(get_db), user: User = Depends(require("RM-33"))):
    """Offene Bestellpositionen eines Artikels als Zuordnungsvorschlag für den Wareneingang (URS-027)."""
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(404, "Artikel nicht gefunden")
    out = [
        {
            "order_line_id": c["line"].id, "order_no": c["order_no"], "study_code": c["study"].code,
            "device_type": c["line"].device_type, "plan_lot": c["line"].plan_lot, "unit": c["line"].quantity_unit,
            "ordered_quantity": _f(c["line"].ordered_quantity), "open_quantity": _f(c["open_quantity"]),
            "needed_by": c["line"].needed_by, "bound_lot": c["bound_lot"],
        }
        for c in ordering.open_order_lines(db, article)
    ]
    return {"units": units.known_units(stock.article_units(article)), "dual_lot": article.dual_lot, "lines": out}


@deliveries.post("", status_code=201)
def book_delivery(body: DeliveryIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check("RM-33", user)
    delivery = stock.new_delivery(db, user.username, body.delivered_on, body.reference, body.comment)

    touched_studies: set[int] = set()
    allocation_lines = 0
    try:
        for ln in body.lines:
            article = db.get(Article, ln.article_id)
            if article is None:
                raise HTTPException(422, {"code": "article_unknown", "article_id": ln.article_id})
            au = stock.article_units(article)
            try:
                material_units = units.to_material_units(ln.quantity, ln.unit, au)
                allocations = [(a.order_line_id, units.to_material_units(a.quantity, ln.unit, au)) for a in ln.allocations]
            except ValueError:
                raise HTTPException(422, {"code": "unit_mismatch", "unit": ln.unit, "allowed": units.known_units(au)}) from None
            _, touched, n_alloc = stock.book_line(
                db, user.username, delivery, article, lot_fr=ln.lot_fr, lot_ua=ln.lot_ua, expiry=ln.expiry_date,
                bulk=ln.bulk_manufacture_date, quantity=ln.quantity, unit=ln.unit, material_units=material_units,
                location=ln.location, allocations=allocations,
            )
            touched_studies |= touched
            allocation_lines += n_alloc
    except StockError as exc:
        db.rollback()
        raise _fail(exc) from exc
    except HTTPException:
        db.rollback()
        raise

    if allocation_lines > 1:
        _check("RM-34", user)
    _refresh(db, touched_studies, user.username)
    audit.record(
        db, user.username, "create", "delivery", delivery.id,
        new={"delivery_no": delivery.delivery_no, "lines": [{"batch_id": ln.batch_id, "units": float(ln.material_units)} for ln in delivery.lines]},
    )
    db.commit()
    return _delivery_json(db, delivery)


@deliveries.get("/{delivery_id}")
def get_delivery(delivery_id: int, db: Session = Depends(get_db), _: User = Depends(require("RM-37"))):
    d = db.get(Delivery, delivery_id)
    if d is None:
        raise HTTPException(404, "Lieferung nicht gefunden")
    return _delivery_json(db, d)


# --- Bestand ---------------------------------------------------------------------------------


class BatchFilter:
    def __init__(
        self,
        q: str | None = None,
        article_id: int | None = None,
        status: Literal["all", "free", "assigned", "expired", "usable"] = "all",
        study_id: int | None = None,
        expiry_within: int | None = None,
        location: str | None = None,
        category: str | None = None,
        unit: str | None = None,
        expiry_from: date | None = None,
        expiry_to: date | None = None,
        group_id: int | None = None,
    ):
        self.q, self.article_id, self.status = q, article_id, status
        self.study_id, self.expiry_within, self.location = study_id, expiry_within, location
        self.category, self.unit, self.expiry_from, self.expiry_to = category, unit, expiry_from, expiry_to
        self.group_id = group_id


def _filtered_batches(db: Session, f: BatchFilter) -> list[dict]:
    today = date.today()
    stmt = select(Batch).order_by(Batch.expiry_date, Batch.id)
    if f.article_id is not None:
        stmt = stmt.where(Batch.article_id == f.article_id)
    if f.expiry_from:
        stmt = stmt.where(Batch.expiry_date >= f.expiry_from)
    if f.expiry_to:
        stmt = stmt.where(Batch.expiry_date <= f.expiry_to)
    if f.category or f.unit:
        arts = select(Article.id)
        if f.category:
            arts = arts.where(Article.category == f.category)
        if f.unit:
            arts = arts.where(Article.material_unit == f.unit)
        stmt = stmt.where(Batch.article_id.in_(arts))
    batches = list(db.scalars(stmt))
    if f.q:
        needle = f.q.strip().casefold()
        arts = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({b.article_id for b in batches})))} if batches else {}
        batches = [
            b for b in batches
            if needle in b.label.casefold() or needle in arts[b.article_id].article_no.casefold() or needle in arts[b.article_id].name.casefold()
        ]
    if f.location:
        loc_batches = {
            ln.batch_id for ln in db.scalars(select(DeliveryLine).where(DeliveryLine.location.ilike(f"%{f.location.strip()}%")))
        }
        batches = [b for b in batches if b.id in loc_batches]
    rows = _batches_out(db, batches, today)
    if f.study_id is not None:
        rows = [r for r in rows if any(a["study_id"] == f.study_id for a in r["assignments"])]
    if f.group_id is not None:
        # Freier Bestand gehört keiner Gruppe; gezählt werden Chargen mit Zuordnung zu Studien der Gruppe
        group_studies = set(db.scalars(select(Study.id).where(Study.group_id == f.group_id)))
        rows = [r for r in rows if any(a["study_id"] in group_studies for a in r["assignments"])]
    if f.expiry_within is not None:
        rows = [r for r in rows if not r["expired"] and r["days_to_expiry"] <= f.expiry_within]
    if f.status == "expired":
        rows = [r for r in rows if r["expired"] and r["physical"] > 0]
    elif f.status == "free":
        rows = [r for r in rows if r["free"] > 0]
    elif f.status == "usable":
        rows = [r for r in rows if r["free_usable"] > 0]
    elif f.status == "assigned":
        rows = [r for r in rows if r["assigned"] > 0]
    return rows


@stock_router.get("/batches")
def list_batches(f: BatchFilter = Depends(), db: Session = Depends(get_db), _: User = Depends(require("RM-37"))):
    return _filtered_batches(db, f)


@stock_router.get("/summary")
def stock_summary(f: BatchFilter = Depends(), db: Session = Depends(get_db), _: User = Depends(require("RM-37"))):
    """Kennzahlen zählen Chargen, nicht ihre Lot-Aliasse (Abschnitt 4.5.2)."""
    rows = [r for r in _filtered_batches(db, f) if r["physical"] > 0]
    return {
        "batches": len(rows),
        "expired": sum(1 for r in rows if r["expired"]),
        "expiring_30": sum(1 for r in rows if not r["expired"] and r["days_to_expiry"] <= 30),
        "expiring_60": sum(1 for r in rows if not r["expired"] and r["days_to_expiry"] <= 60),
        "expiring_90": sum(1 for r in rows if not r["expired"] and r["days_to_expiry"] <= 90),
        "with_free_usable_stock": sum(1 for r in rows if r["free_usable"] > 0),
        "assigned_batches": sum(1 for r in rows if r["assigned"] > 0),
    }


def _movement_json(m: StockMovement, studies: dict[int, Study], reversed_ids: set[int]) -> dict:
    return {
        "id": m.id, "ts": m.ts, "actor": m.actor, "kind": m.kind, "delta_physical": _f(m.delta_physical),
        "delta_assigned": _f(m.delta_assigned), "study_code": studies[m.study_id].code if m.study_id else None,
        "plan_lot": m.plan_lot, "device_type": m.device_type, "order_line_id": m.order_line_id,
        "reverses_id": m.reverses_id, "reversed": m.id in reversed_ids, "reason": m.reason,
    }


@stock_router.get("/batches/{batch_id}")
def get_batch(batch_id: int, db: Session = Depends(get_db), _: User = Depends(require("RM-37"))):
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise HTTPException(404, "Charge nicht gefunden")
    row = _batches_out(db, [batch], date.today())[0]
    moves = stock.movements(db, batch_ids=[batch.id])
    studies = {s.id: s for s in db.scalars(select(Study).where(Study.id.in_({m.study_id for m in moves if m.study_id})))} if moves else {}
    reversed_ids = {m.reverses_id for m in moves if m.reverses_id}
    locations = sorted({ln.location for ln in db.scalars(select(DeliveryLine).where(DeliveryLine.batch_id == batch.id)) if ln.location})
    return {**row, "locations": locations, "movements": [_movement_json(m, studies, reversed_ids) for m in reversed(moves)]}


class BatchPatch(BaseModel):
    expiry_date: date | None = None
    bulk_manufacture_date: date | None = None
    reason: str = Field(min_length=1)


@stock_router.patch("/batches/{batch_id}")
def correct_batch(batch_id: int, body: BatchPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Korrektur der manuell erfassten Datumswerte; bei Zuordnungen sind die Study Owner zu informieren (RM-36)."""
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise HTTPException(404, "Charge nicht gefunden")
    studies = {k[1] for k in stock.assignment_map(db, batch_ids=[batch.id])}
    notify = _check("RM-36", user, _owners(db, studies))
    old = {"expiry_date": batch.expiry_date.isoformat(), "bulk_manufacture_date": batch.bulk_manufacture_date.isoformat() if batch.bulk_manufacture_date else None}
    fields = body.model_fields_set
    if "expiry_date" in fields and body.expiry_date:
        batch.expiry_date = body.expiry_date
    if "bulk_manufacture_date" in fields:
        batch.bulk_manufacture_date = body.bulk_manufacture_date
    new = {"expiry_date": batch.expiry_date.isoformat(), "bulk_manufacture_date": batch.bulk_manufacture_date.isoformat() if batch.bulk_manufacture_date else None}
    audit.record(db, user.username, "update", "batch", batch.id, old=old, new=new, reason=body.reason)
    _refresh(db, studies, user.username)
    db.commit()
    return {**_batches_out(db, [batch], date.today())[0], "notify_owners": notify}


class Assignment(BaseModel):
    batch_id: int
    plan_lot: str = Field(min_length=1, max_length=50)
    device_type: str = Field(default="", max_length=50)
    units: Qty  # Materialeinheiten
    reason: str = ""


class AssignBody(Assignment):
    study_id: int


class ReservationBody(Assignment):
    article_id: int


def _get_batch(db: Session, batch_id: int) -> Batch:
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise HTTPException(404, "Charge nicht gefunden")
    return batch


def _assignment_study(db: Session, study_id: int, user: User) -> Study:
    study = load_study(db, study_id, user)
    if study.status in (StudyStatus.DRAFT.value, StudyStatus.DONE.value):
        raise HTTPException(422, {"code": "study_status"})
    return study


def _lock_stock_for_reservation(db: Session) -> None:
    # SQLite serialisiert die Mengenprüfung und die anschließende Journalbuchung.
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")


def _save_assignment(db: Session, user: User, study: Study, batch: Batch, body: Assignment) -> dict:
    try:
        m = stock.assign(db, user.username, batch, study, body.plan_lot, body.device_type, body.units, reason=body.reason)
    except StockError as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(db, user.username, "assign", "batch", batch.id, new={"study": study.code, "plan_lot": body.plan_lot, "units": float(body.units)}, reason=body.reason)
    _refresh(db, {study.id}, user.username)
    db.commit()
    return {"movement_id": m.id}


@stock_router.post("/assign", status_code=201)
def assign_stock(body: AssignBody, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Reserviert freien Bestand verbindlich für eine Studie (RM-38, RM-40)."""
    _check("RM-38", user)
    _lock_stock_for_reservation(db)
    study = _assignment_study(db, body.study_id, user)
    return _save_assignment(db, user, study, _get_batch(db, body.batch_id), body)


@stock_router.get("/studies/{study_id}/reservations")
def reservation_options(study_id: int, db: Session = Depends(get_db), user: User = Depends(require("RM-38"))):
    study = _assignment_study(db, study_id, user)
    return stock.to_json(stock.reservation_options(db, study, date.today()))


@stock_router.post("/studies/{study_id}/reservations", status_code=201)
def reserve_for_demand(
    study_id: int, body: ReservationBody, db: Session = Depends(get_db), user: User = Depends(require("RM-38")),
):
    _lock_stock_for_reservation(db)
    study = _assignment_study(db, study_id, user)
    batch = _get_batch(db, body.batch_id)
    if batch.article_id != body.article_id:
        raise _fail(StockError("reservation_article_mismatch"))
    today = date.today()
    needed = stock.reservation_date(study, today)
    if batch.expiry_date < needed:
        raise _fail(StockError("expired", expiry=batch.expiry_date.isoformat(), needed=needed.isoformat()))
    line = next(
        (line for line in stock.reservation_lines(db, study, today)
         if (line["article_id"], line["device_type"], line["plan_lot"]) == (body.article_id, body.device_type, body.plan_lot)),
        None,
    )
    if line is None or body.units > line["missing_units"]:
        raise _fail(StockError("reservation_exceeds_need"))
    return _save_assignment(db, user, study, batch, body)


@stock_router.post("/release", status_code=201)
def release_stock(body: AssignBody, db: Session = Depends(get_db), user: User = Depends(current_user)):
    study = load_study(db, body.study_id, user)
    _check("RM-39", user)
    batch = _get_batch(db, body.batch_id)
    try:
        m = stock.release(db, user.username, batch, study.id, body.plan_lot, body.device_type, body.units, body.reason)
    except StockError as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(db, user.username, "release", "batch", batch.id, new={"study": study.code, "plan_lot": body.plan_lot, "units": float(body.units)}, reason=body.reason)
    _refresh(db, {study.id}, user.username)
    db.commit()
    return {"movement_id": m.id}


class ReverseBody(BaseModel):
    reason: str = Field(min_length=1)


@stock_router.post("/movements/{movement_id}/reverse", status_code=201)
def reverse_movement(movement_id: int, body: ReverseBody, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Korrektur durch Gegenbuchung mit Bezug zur ursprünglichen Buchung (URS-033, 055)."""
    original = db.get(StockMovement, movement_id)
    if original is None:
        raise HTTPException(404, "Buchung nicht gefunden")
    study_ids = {original.study_id} if original.study_id else set()
    if original.kind == MovementKind.RECEIPT.value:
        notify = _check("RM-36", user, _owners(db, {k[1] for k in stock.assignment_map(db, batch_ids=[original.batch_id])}))
    else:
        notify = _check("RM-39", user)
    try:
        rev = stock.reverse(db, user.username, original, body.reason)
    except StockError as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(db, user.username, "reverse", "stock_movement", original.id, old={"kind": original.kind}, new={"reversal_id": rev.id}, reason=body.reason)
    study_ids |= {k[1] for k in stock.assignment_map(db, batch_ids=[original.batch_id])}
    _refresh(db, study_ids, user.username)
    db.commit()
    return {"movement_id": rev.id, "notify_owners": notify}
