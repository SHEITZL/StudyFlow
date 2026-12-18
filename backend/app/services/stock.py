"""Chargen, Wareneingang, Bestandsjournal, Zuordnung und Startbereitschaft (URS-027 bis 035, 043, 049, 055).

Alle Mengen werden in Materialeinheiten geführt. Das Journal ist unveränderlich; Korrekturen sind Gegenbuchungen mit
Bezug zur ursprünglichen Buchung.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.domain import units
from app.domain.units import ArticleUnits
from app.models.delivery_import import RowStatus
from app.models.masterdata import Article
from app.models.order import Order, OrderLine, OrderStatus
from app.models.result_import import ResultRow
from app.models.stock import Batch, Delivery, DeliveryLine, MovementKind, StockMovement
from app.models.study import Study, StudyStatus, StudyStatusEvent
from app.services import audit, demand as demand_service

ZERO = Decimal(0)
PRE_START = (StudyStatus.DESIGN_DONE.value, StudyStatus.ORDERED.value, StudyStatus.MATERIALS_AVAILABLE.value)
PENDING_ORDERS = (OrderStatus.FORM_FILLED.value, OrderStatus.FORM_SENT.value)


class StockError(Exception):
    def __init__(self, code: str, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail


def article_units(a: Article) -> ArticleUnits:
    return ArticleUnits(a.consumption_unit, a.material_unit, a.package_unit, a.consumption_per_material_unit, a.material_units_per_package)


def _lot(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def required_date(study: Study, today: date | None = None) -> date:
    return study.planned_start or today or date.today()


def is_usable(batch: Batch, study: Study, today: date | None = None) -> bool:
    """Charge ist zum vorgesehenen Einsatztermin der Studie noch nicht abgelaufen (URS-035)."""
    return batch.expiry_date >= required_date(study, today)


# --- Chargen ---------------------------------------------------------------------


def resolve_batch(
    db: Session, article: Article, lot_fr: str | None, lot_ua: str | None, expiry: date | None,
    bulk: date | None, actor: str,
) -> Batch:
    lot_fr, lot_ua = _lot(lot_fr), _lot(lot_ua)
    if not lot_fr and not lot_ua:
        raise StockError("lot_missing")
    if lot_ua and not article.dual_lot:
        raise StockError("dual_lot_not_applicable", article_no=article.article_no)

    existing = db.scalars(select(Batch).where(Batch.article_id == article.id)).all()
    matches = {b.id: b for b in existing if any(x and b.has_lot(x) for x in (lot_fr, lot_ua))}
    if len(matches) > 1:
        raise StockError("lot_ambiguous", lots=[b.label for b in matches.values()])
    if matches:
        batch = next(iter(matches.values()))
        for attr, value in (("lot_fr", lot_fr), ("lot_ua", lot_ua)):
            current = getattr(batch, attr)
            if value and current and current.upper() != value.upper():
                raise StockError("lot_conflict", lot=batch.label)
            if value and not current:
                setattr(batch, attr, value)
        if expiry and expiry != batch.expiry_date:
            raise StockError("expiry_conflict", lot=batch.label, expiry=batch.expiry_date.isoformat())
        if bulk and batch.bulk_manufacture_date and bulk != batch.bulk_manufacture_date:
            raise StockError("bulk_date_conflict", lot=batch.label)
        if bulk and not batch.bulk_manufacture_date:
            batch.bulk_manufacture_date = bulk
        return batch

    if expiry is None:
        raise StockError("expiry_missing")
    batch = Batch(
        article_id=article.id, lot_fr=lot_fr, lot_ua=lot_ua, expiry_date=expiry, bulk_manufacture_date=bulk, created_by=actor
    )
    db.add(batch)
    db.flush()
    return batch


# --- Journal -------------------------------------------------------------------------


def movements(db: Session, *, batch_ids=None, study_ids=None, line_ids=None) -> list[StockMovement]:
    stmt = select(StockMovement).order_by(StockMovement.id)
    if batch_ids is not None:
        stmt = stmt.where(StockMovement.batch_id.in_(list(batch_ids)))
    if study_ids is not None:
        stmt = stmt.where(StockMovement.study_id.in_(list(study_ids)))
    if line_ids is not None:
        stmt = stmt.where(StockMovement.order_line_id.in_(list(line_ids)))
    return list(db.scalars(stmt))


def balances(db: Session, batch_ids=None) -> dict[int, dict[str, Decimal]]:
    out: dict[int, dict[str, Decimal]] = defaultdict(lambda: {"physical": ZERO, "assigned": ZERO})
    for m in movements(db, batch_ids=batch_ids):
        out[m.batch_id]["physical"] += m.delta_physical
        out[m.batch_id]["assigned"] += m.delta_assigned
    return out


def assignment_map(db: Session, *, batch_ids=None, study_ids=None) -> dict[tuple, Decimal]:
    """Zugeordnete Menge je Charge, Studie, Plan-Lot und Gerätetyp."""
    out: dict[tuple, Decimal] = defaultdict(Decimal)
    for m in movements(db, batch_ids=batch_ids, study_ids=study_ids):
        if m.study_id is not None and m.delta_assigned:
            out[(m.batch_id, m.study_id, m.plan_lot, m.device_type)] += m.delta_assigned
    return {k: v for k, v in out.items() if v != 0}


def _add(db: Session, **fields) -> StockMovement:
    m = StockMovement(**fields)
    db.add(m)
    db.flush()
    return m


def free_units(db: Session, batch: Batch) -> Decimal:
    bal = balances(db, [batch.id])[batch.id]
    return bal["physical"] - bal["assigned"]


def receive(db: Session, actor: str, delivery: Delivery, line: DeliveryLine) -> StockMovement:
    return _add(
        db, actor=actor, kind=MovementKind.RECEIPT.value, batch_id=line.batch_id, delta_physical=line.material_units,
        delivery_line_id=line.id, reason=f"Wareneingang {delivery.delivery_no}",
    )


def _bound_lot(study: Study, article_id: int, plan_lot: str, device: str) -> str | None:
    for m in study.materials:
        if m.article_id == article_id and m.device_type == device:
            return (m.lot_binding or {}).get(plan_lot)
    raise StockError("not_in_design")


def _check_binding(study: Study, batch: Batch, plan_lot: str, device: str) -> None:
    bound = _bound_lot(study, batch.article_id, plan_lot, device)
    if bound and not batch.has_lot(bound):
        raise StockError("lot_binding", expected=bound, lot=batch.label)


def assign(
    db: Session, actor: str, batch: Batch, study: Study, plan_lot: str, device: str, units_: Decimal,
    *, order_line: OrderLine | None = None, reason: str = "",
) -> StockMovement:
    if units_ <= 0:
        raise StockError("quantity_invalid")
    _check_binding(study, batch, plan_lot, device)
    if plan_lot not in {r.plan_lot or "Lot 1" for r in study.runs}:
        raise StockError("unknown_lot", plan_lot=plan_lot)
    if not is_usable(batch, study):
        raise StockError("expired", expiry=batch.expiry_date.isoformat(), needed=required_date(study).isoformat())
    free = free_units(db, batch)
    if units_ > free:
        raise StockError("insufficient_free", free=str(free))
    return _add(
        db, actor=actor, kind=MovementKind.ASSIGN.value, batch_id=batch.id, delta_assigned=units_, study_id=study.id,
        plan_lot=plan_lot, device_type=device, order_line_id=order_line.id if order_line else None, reason=reason,
    )


def release(
    db: Session, actor: str, batch: Batch, study_id: int, plan_lot: str, device: str, units_: Decimal, reason: str = ""
) -> StockMovement:
    if units_ <= 0:
        raise StockError("quantity_invalid")
    assigned = assignment_map(db, batch_ids=[batch.id], study_ids=[study_id]).get((batch.id, study_id, plan_lot, device), ZERO)
    if units_ > assigned:
        raise StockError("insufficient_assigned", assigned=str(assigned))
    return _add(
        db, actor=actor, kind=MovementKind.RELEASE.value, batch_id=batch.id, delta_assigned=-units_, study_id=study_id,
        plan_lot=plan_lot, device_type=device, reason=reason,
    )


def reverse(db: Session, actor: str, original: StockMovement, reason: str) -> StockMovement:
    """Gegenbuchung; der Bestand darf dadurch weder negativ noch unterzugeordnet werden (URS-033, 055)."""
    reversible = (MovementKind.RECEIPT.value, MovementKind.ASSIGN.value, MovementKind.RELEASE.value, MovementKind.CONSUME.value)
    if original.kind not in reversible:
        raise StockError("not_reversible")
    if db.scalar(select(StockMovement.id).where(StockMovement.reverses_id == original.id)):
        raise StockError("already_reversed")
    if original.kind == MovementKind.CONSUME.value:
        study = db.get(Study, original.study_id)
        if study is None or study.status == StudyStatus.DONE.value:
            raise StockError("study_closed")  # sonst bliebe die zurückgebuchte Menge dauerhaft reserviert
    rev = StockMovement(
        actor=actor, kind=MovementKind.REVERSAL.value, batch_id=original.batch_id,
        delta_physical=-original.delta_physical, delta_assigned=-original.delta_assigned, study_id=original.study_id,
        plan_lot=original.plan_lot, device_type=original.device_type,
        # Lieferbezug bleibt erhalten, damit die gelieferte Menge der Bestellposition mitkorrigiert wird
        order_line_id=original.order_line_id if original.kind == MovementKind.ASSIGN.value else None,
        delivery_line_id=original.delivery_line_id, result_row_id=original.result_row_id, reverses_id=original.id, reason=reason,
    )
    bal = balances(db, [original.batch_id])[original.batch_id]
    physical = bal["physical"] + rev.delta_physical
    assigned_total = bal["assigned"] + rev.delta_assigned
    if physical < 0 or assigned_total < 0 or assigned_total > physical:
        raise StockError("insufficient_free", free=str(bal["physical"] - bal["assigned"]))
    if rev.delta_assigned:
        key = (original.batch_id, original.study_id, original.plan_lot, original.device_type)
        current = assignment_map(db, batch_ids=[original.batch_id], study_ids=[original.study_id]).get(key, ZERO)
        if current + rev.delta_assigned < 0:
            raise StockError("insufficient_assigned", assigned=str(current))
    db.add(rev)
    db.flush()
    return rev


def release_study(db: Session, study: Study, actor: str, reason: str) -> list[StockMovement]:
    """Gibt alle Zuordnungen einer Studie frei, z. B. beim Abschluss (URS-043)."""
    out = []
    for (batch_id, _sid, plan_lot, device), units_ in assignment_map(db, study_ids=[study.id]).items():
        if units_ > 0:
            out.append(
                _add(
                    db, actor=actor, kind=MovementKind.RELEASE.value, batch_id=batch_id, delta_assigned=-units_,
                    study_id=study.id, plan_lot=plan_lot, device_type=device, reason=reason,
                )
            )
    return out


# --- Verbrauch --------------------------------------------------------------------------------


def consume(
    db: Session, actor: str, batch: Batch, study: Study, plan_lot: str, device: str, units_: Decimal,
    *, result_row_id: int, reason: str = "", verified: bool = False,
) -> StockMovement:
    """Bucht Istverbrauch aus zugeordnetem Bestand: physisch und zugeordnet sinken gemeinsam (URS-036, 054).

    `verified`: der Aufrufer hat die zugeordnete Menge insgesamt bereits geprüft (Massenbuchung).
    """
    if units_ <= 0:
        raise StockError("quantity_invalid")
    if not verified:
        assigned = assignment_map(db, batch_ids=[batch.id], study_ids=[study.id]).get((batch.id, study.id, plan_lot, device), ZERO)
        if units_ > assigned + EPS:
            raise StockError("insufficient_assigned", assigned=str(assigned))
        units_ = min(units_, assigned)
    return _add(
        db, actor=actor, kind=MovementKind.CONSUME.value, batch_id=batch.id, delta_physical=-units_, delta_assigned=-units_,
        study_id=study.id, plan_lot=plan_lot, device_type=device, result_row_id=result_row_id, reason=reason,
    )


def consumption_map(db: Session, *, study_ids=None, batch_ids=None) -> dict[tuple, Decimal]:
    """Netto verbrauchte Menge je Charge, Studie, Plan-Lot und Gerätetyp (Verbrauch abzüglich Gegenbuchungen)."""
    moves = movements(db, study_ids=study_ids, batch_ids=batch_ids)
    consume_ids = {m.id for m in moves if m.kind == MovementKind.CONSUME.value}
    out: dict[tuple, Decimal] = defaultdict(Decimal)
    for m in moves:
        if m.kind == MovementKind.CONSUME.value or (m.kind == MovementKind.REVERSAL.value and m.reverses_id in consume_ids):
            out[(m.batch_id, m.study_id, m.plan_lot, m.device_type)] -= m.delta_physical
    return {k: v for k, v in out.items() if v != 0}


# --- Wareneingang buchen ------------------------------------------------------------------


# Rundungstoleranz bei der Umrechnung zwischen Lieferungs- und Materialeinheit
EPS = Decimal("0.000000001")


def new_delivery(db: Session, actor: str, delivered_on: date, reference: str = "", comment: str = "") -> Delivery:
    delivery = Delivery(delivered_on=delivered_on, reference=reference, comment=comment, received_by=actor)
    db.add(delivery)
    db.flush()
    delivery.delivery_no = f"WE-{utcnow().year}-{delivery.id:05d}"
    return delivery


def book_line(
    db: Session, actor: str, delivery: Delivery, article: Article, *, lot_fr: str | None, lot_ua: str | None,
    expiry: date | None, bulk: date | None, quantity: Decimal, unit: str, material_units: Decimal, location: str,
    allocations: list[tuple[int, Decimal]],
) -> tuple[DeliveryLine, set[int], int]:
    """Bucht eine Lieferposition samt Zuordnung zu Bestellpositionen (Materialeinheiten); StockError bei Verstoß."""
    batch = resolve_batch(db, article, lot_fr, lot_ua, expiry, bulk, actor)
    dl = DeliveryLine(
        delivery_id=delivery.id, batch_id=batch.id, quantity=quantity, unit=unit, material_units=material_units, location=location
    )
    delivery.lines.append(dl)
    db.flush()
    receive(db, actor, delivery, dl)

    allocated = ZERO
    touched: set[int] = set()
    for order_line_id, units_ in allocations:
        oline = db.get(OrderLine, order_line_id)
        order = db.get(Order, oline.order_id) if oline else None
        if oline is None or order is None or oline.article_id != article.id:
            raise StockError("order_line_mismatch", order_line_id=order_line_id)
        if order.status != OrderStatus.FORM_SENT.value or oline.closed_at is not None:
            raise StockError("order_not_open", order_line_id=oline.id)
        study = db.get(Study, oline.study_id)
        if study is None or study.deleted_at is not None or study.status == StudyStatus.DONE.value:
            raise StockError("study_closed", order_line_id=oline.id)
        open_ = open_units(oline, article, delivered_units(db, [oline.id]).get(oline.id, ZERO))
        if units_ > open_ + EPS:
            raise StockError("allocation_exceeds_open", order_line_id=oline.id, open_units=str(open_))
        units_ = min(units_, open_)
        allocated += units_
        if allocated > material_units + EPS:
            raise StockError("allocation_exceeds_delivery", article_no=article.article_no)
        units_ -= max(ZERO, allocated - material_units)
        allocated = min(allocated, material_units)
        assign(
            db, actor, batch, study, oline.plan_lot, oline.device_type, units_, order_line=oline,
            reason=f"Wareneingang {delivery.delivery_no}",
        )
        touched.add(study.id)
    return dl, touched, len(allocations)


# --- Bestellungen: Liefermenge ------------------------------------------------------------


def delivered_units(db: Session, line_ids: list[int]) -> dict[int, Decimal]:
    out: dict[int, Decimal] = defaultdict(Decimal)
    if not line_ids:
        return out
    for m in movements(db, line_ids=line_ids):
        if m.kind in (MovementKind.ASSIGN.value, MovementKind.REVERSAL.value):
            out[m.order_line_id] += m.delta_assigned
    return out


def open_units(line: OrderLine, art: Article, delivered: Decimal) -> Decimal:
    """Noch erwartete Menge einer Bestellposition in Materialeinheiten; geschlossene Positionen erwarten nichts mehr."""
    if line.closed_at is not None:
        return ZERO
    ordered = units.to_material_units(line.ordered_quantity, line.quantity_unit, article_units(art))
    return max(ZERO, ordered - delivered)


# --- Deckung und Startbereitschaft ------------------------------------------------------------


@dataclass
class Cover:
    assigned: Decimal = ZERO
    unusable: Decimal = ZERO
    open_orders: Decimal = ZERO
    consumed: Decimal = ZERO  # bereits verbraucht und damit nicht mehr zu beschaffen


def coverage(db: Session, studies: list[Study], today: date | None = None) -> dict[tuple, Cover]:
    """Deckung je Studie, Reagenz, Gerätetyp und Plan-Lot: verwendbarer zugeordneter Bestand und offene Bestellungen."""
    out: dict[tuple, Cover] = defaultdict(Cover)
    by_id = {s.id: s for s in studies}
    ids = list(by_id)
    if not ids:
        return out
    amap = assignment_map(db, study_ids=ids)
    cmap = consumption_map(db, study_ids=ids)
    batches = {b.id: b for b in db.scalars(select(Batch).where(Batch.id.in_({k[0] for k in amap} | {k[0] for k in cmap})))} if amap or cmap else {}
    for (batch_id, study_id, plan_lot, device), qty in amap.items():
        batch = batches[batch_id]
        cover = out[(study_id, batch.article_id, device, plan_lot)]
        if is_usable(batch, by_id[study_id], today):
            cover.assigned += qty
        else:
            cover.unusable += qty
    for (batch_id, study_id, plan_lot, device), qty in cmap.items():
        out[(study_id, batches[batch_id].article_id, device, plan_lot)].consumed += qty

    lines = list(
        db.execute(select(OrderLine).join(Order).where(OrderLine.study_id.in_(ids), Order.status.in_(PENDING_ORDERS))).scalars()
    )
    if lines:
        arts = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({ln.article_id for ln in lines})))}
        delivered = delivered_units(db, [ln.id for ln in lines])
        for ln in lines:
            out[(ln.study_id, ln.article_id, ln.device_type, ln.plan_lot)].open_orders += open_units(
                ln, arts[ln.article_id], delivered.get(ln.id, ZERO)
            )
    return out


def _requirement_lines(db: Session, study: Study, result, cover: dict[tuple, Cover]) -> list[dict]:
    arts = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({m.article_id for m in study.materials})))}
    by_no = {a.article_no: a for a in arts.values()}
    lines = []
    for line in result.lines:
        if not line.complete:
            continue
        art = by_no[line.article_no]
        for lot in line.lots:
            c = cover.get((study.id, art.id, line.device_type, lot.plan_lot), Cover())
            required = lot.material_units
            lines.append(
                {
                    "article_id": art.id,
                    "article_no": art.article_no,
                    "article_name": art.name,
                    "role": line.role,
                    "device_type": line.device_type,
                    "plan_lot": lot.plan_lot,
                    "required_units": required,
                    "assigned_units": c.assigned,
                    "consumed_units": c.consumed,
                    "unusable_units": c.unusable,
                    "open_order_units": c.open_orders,
                    "missing_units": max(ZERO, required - c.assigned - c.consumed),
                    "material_unit": art.material_unit,
                    "units_per_package": art.material_units_per_package,
                }
            )
    return lines


def evaluate(db: Session, study: Study, today: date | None = None) -> dict:
    """Startbereitschaft nach Startbedingung der Vorlage (URS-057) und Deckung des Gesamtbedarfs."""
    condition = study.template_snapshot["start_condition"]
    result = demand_service.compute(db, study)
    blockers = sorted({i.code for i in result.issues if i.blocking}) + (
        ["demand_incomplete"] if any(not ln.complete for ln in result.lines) else []
    )
    cover = coverage(db, [study], today)
    lines = _requirement_lines(db, study, result, cover)
    fully = not blockers and all(ln["missing_units"] == 0 for ln in lines)
    out = {
        "condition": condition, "evaluated": True, "has_requirements": bool(lines), "fully_covered": fully and bool(lines),
        "blockers": blockers, "lines": lines, "next_run": None,
    }
    if condition == "per_run" and study.runs and not blockers:
        first = study.runs[0]
        run_result = demand_service.compute(db, study, only_runs={first.run_id}, round_to="consumption_unit")
        run_lines = _requirement_lines(db, study, run_result, cover)
        out["next_run"] = {"run_id": first.run_id, "lines": run_lines, "covered": all(ln["missing_units"] == 0 for ln in run_lines)}
        out["ready"] = out["next_run"]["covered"]
    else:
        out["ready"] = fully
    return out


def reservation_date(study: Study, today: date) -> date:
    return max(today, required_date(study, today))


def reservation_lines(db: Session, study: Study, today: date) -> list[dict]:
    return [line for line in evaluate(db, study, today)["lines"] if line["missing_units"] > 0]


def reservation_options(db: Session, study: Study, today: date) -> list[dict]:
    lines = reservation_lines(db, study, today)
    if not lines:
        return []
    batches = list(
        db.scalars(
            select(Batch)
            .where(Batch.article_id.in_({line["article_id"] for line in lines}), Batch.expiry_date >= reservation_date(study, today))
            .order_by(Batch.expiry_date, Batch.id)
        )
    )
    batch_ids = [batch.id for batch in batches]
    balances_by_id = balances(db, batch_ids)
    locations: dict[int, set[str]] = defaultdict(set)
    for batch_id, location in db.execute(
        select(DeliveryLine.batch_id, DeliveryLine.location)
        .where(DeliveryLine.batch_id.in_(batch_ids), DeliveryLine.location != "")
        .distinct()
    ):
        locations[batch_id].add(location)
    by_article: dict[int, list[tuple[Batch, Decimal]]] = defaultdict(list)
    for batch in batches:
        balance = balances_by_id[batch.id]
        free = balance["physical"] - balance["assigned"]
        if free > 0:
            by_article[batch.article_id].append((batch, free))

    for line in lines:
        bound = _bound_lot(study, line["article_id"], line["plan_lot"], line["device_type"])
        available = [(batch, free) for batch, free in by_article[line["article_id"]] if not bound or batch.has_lot(bound)]
        line["free_units"] = sum((free for _, free in available), ZERO)
        line["uncovered_after_orders"] = max(ZERO, line["missing_units"] - line["open_order_units"])
        line["batches"] = [
            {"id": batch.id, "label": batch.label, "expiry_date": batch.expiry_date,
             "locations": sorted(locations[batch.id]), "free_units": free}
            for batch, free in available
        ]
    return lines


def material_state(db: Session, study: Study, readiness: dict) -> str:
    """Liefer-/Materialstand getrennt vom Studienfortschritt (URS-034)."""
    if readiness["fully_covered"]:
        return "complete"
    if any(ln["assigned_units"] > 0 or ln["consumed_units"] > 0 for ln in readiness["lines"]):
        return "partial"
    if db.scalar(select(OrderLine.id).join(Order).where(OrderLine.study_id == study.id, Order.status == OrderStatus.FORM_SENT.value)):
        return "ordered"
    return "none"


def refresh(db: Session, study: Study, actor: str) -> dict:
    """Aktualisiert abgeleiteten Material-/Startstand und die Systemübergänge Bestellt / Reagenzien verfügbar."""
    readiness = evaluate(db, study)
    study.material_status = material_state(db, study, readiness)
    study.start_ready = bool(readiness["ready"] and readiness["has_requirements"])
    sent = bool(
        db.scalar(select(OrderLine.id).join(Order).where(OrderLine.study_id == study.id, Order.status == OrderStatus.FORM_SENT.value))
    )

    target = None
    if study.status in (StudyStatus.DESIGN_DONE.value, StudyStatus.ORDERED.value) and readiness["fully_covered"]:
        target = StudyStatus.MATERIALS_AVAILABLE.value
        reason = "Bedarf vollständig durch zugeordneten Bestand gedeckt"
    elif study.status == StudyStatus.MATERIALS_AVAILABLE.value and not readiness["fully_covered"]:
        target = StudyStatus.ORDERED.value if sent else StudyStatus.DESIGN_DONE.value
        reason = "Deckung durch zugeordneten Bestand nicht mehr vollständig"
    elif study.status == StudyStatus.DESIGN_DONE.value and sent:
        target = StudyStatus.ORDERED.value
        reason = "Bestellung versendet"
    if target and target != study.status:
        old = study.status
        study.status = target
        study.updated_at = utcnow()
        db.add(
            StudyStatusEvent(
                study_id=study.id, actor=actor, from_status=old, to_status=target, study_version=study.version,
                trigger="system", reason=reason,
            )
        )
        audit.record(db, actor, "status", "study", study.id, old={"status": old}, new={"status": target}, reason=reason)
    return readiness


def to_json(value):
    """Wandelt Decimal-Werte der Auswertung rekursiv in Zahlen für die API."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: to_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_json(v) for v in value]
    return value


def closing_blockers(db: Session, study: Study) -> list[dict]:
    """Offene Bestellrestmengen und nicht gebuchte Ergebniszeilen müssen vor dem Abschluss geklärt sein (RM-45, URS-036)."""
    out = []
    open_rows = db.scalar(
        select(func.count()).select_from(ResultRow).where(ResultRow.study_id == study.id, ResultRow.status == RowStatus.OPEN)
    )
    if open_rows:
        out.append({"result_rows": open_rows})
    lines = list(
        db.execute(select(OrderLine).join(Order).where(OrderLine.study_id == study.id, Order.status.in_(PENDING_ORDERS))).scalars()
    )
    if not lines:
        return out
    arts = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({ln.article_id for ln in lines})))}
    delivered = delivered_units(db, [ln.id for ln in lines])
    for ln in lines:
        rest = open_units(ln, arts[ln.article_id], delivered.get(ln.id, ZERO))
        if rest > 0:
            out.append({"order_line_id": ln.id, "article_no": arts[ln.article_id].article_no, "plan_lot": ln.plan_lot, "open_units": float(rest)})
    return out
