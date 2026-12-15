"""Bestellvorschlag aus dem Bedarf gewählter Studien und Aufbau von Bestellungen (URS-021 bis 026, 044, 050)."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.domain import ordering, units
from app.models.masterdata import Article
from app.models.order import Order, OrderKind, OrderLine, OrderStatus
from app.models.study import Study, StudyStatus, StudyStatusEvent
from app.services import audit, demand as demand_service, stock

ORDERABLE = (
    StudyStatus.DESIGN_DONE.value,
    StudyStatus.ORDERED.value,
    StudyStatus.MATERIALS_AVAILABLE.value,
    StudyStatus.RUNNING.value,
)
# Offene Bestellungen decken Bedarf, bis ihre Menge geliefert oder die Restmenge geschlossen ist
PENDING = (OrderStatus.FORM_FILLED.value, OrderStatus.FORM_SENT.value)


def _f(x: Decimal | None) -> float | None:
    return None if x is None else float(x)


def line_progress(db: Session, lines: list[OrderLine]) -> dict[int, dict]:
    """Gelieferte und noch offene Menge je Bestellposition in der Einheit der Position."""
    if not lines:
        return {}
    arts = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({ln.article_id for ln in lines})))}
    delivered = stock.delivered_units(db, [ln.id for ln in lines])
    out = {}
    for ln in lines:
        au = stock.article_units(arts[ln.article_id])
        got = units.from_material_units(delivered.get(ln.id, Decimal(0)), ln.quantity_unit, au)
        open_q = Decimal(0) if ln.closed_at is not None else max(Decimal(0), ln.ordered_quantity - got)
        out[ln.id] = {"delivered": got, "open": open_q}
    return out


def open_order_lines(db: Session, article: Article) -> list[dict]:
    """Offene Bestellpositionen eines Artikels nach Bedarfstermin sortiert; Grundlage der Zuordnungsvorschläge (URS-027)."""
    lines = list(
        db.execute(
            select(OrderLine).join(Order).where(
                OrderLine.article_id == article.id, Order.status == OrderStatus.FORM_SENT.value, OrderLine.closed_at.is_(None)
            )
        ).scalars()
    )
    if not lines:
        return []
    progress = line_progress(db, lines)
    studies = {s.id: s for s in db.scalars(select(Study).where(Study.id.in_({ln.study_id for ln in lines})))}
    orders = {o.id: o for o in db.scalars(select(Order).where(Order.id.in_({ln.order_id for ln in lines})))}
    au = stock.article_units(article)
    out = []
    for ln in lines:
        study = studies[ln.study_id]
        if progress[ln.id]["open"] <= 0 or study.status == StudyStatus.DONE.value or study.deleted_at is not None:
            continue
        bound = next((m.lot_binding.get(ln.plan_lot) for m in study.materials if m.article_id == ln.article_id and m.device_type == ln.device_type), None)
        out.append(
            {
                "line": ln, "order_no": orders[ln.order_id].order_no, "study": study, "bound_lot": bound,
                "open_quantity": progress[ln.id]["open"], "open_units": units.to_material_units(progress[ln.id]["open"], ln.quantity_unit, au),
            }
        )
    out.sort(key=lambda x: (x["line"].needed_by is None, x["line"].needed_by, x["order_no"]))
    return out


def study_state(study: Study, result) -> tuple[bool, str | None]:
    if study.status not in ORDERABLE:
        return False, "status"
    if not study.materials:
        return False, "no_materials"
    if any(i.blocking for i in result.issues) or any(not line.complete for line in result.lines):
        return False, "demand_incomplete"
    return True, None


def build_proposal(db: Session, studies: list[Study]) -> dict:
    covered = stock.coverage(db, studies)
    out_studies, lines = [], []
    for study in studies:
        result = demand_service.compute(db, study)
        orderable, reason = study_state(study, result)
        out_studies.append(
            {
                "id": study.id,
                "code": study.code,
                "status": study.status,
                "owner": study.owner,
                "planned_start": study.planned_start,
                "orderable": orderable,
                "reason": reason,
                "issues": [
                    {"code": i.code, "ref": i.ref, "field": i.field, "blocking": i.blocking} for i in result.issues
                ],
            }
        )
        if not orderable:
            continue
        articles = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({m.article_id for m in study.materials})))}
        by_no = {a.article_no: a for a in articles.values()}
        for line in result.lines:
            art = by_no[line.article_no]
            consumption_unit = art.consumption_unit
            au = stock.article_units(art)
            whole = line.quantity_unit.strip().casefold() != consumption_unit.strip().casefold()
            for lot in line.lots:
                demand_q = lot.quantity
                c = covered.get((study.id, art.id, line.device_type, lot.plan_lot), stock.Cover())
                # Zugeordneter Bestand und offene Bestellmengen decken den Bedarf (URS-050)
                cov = units.from_material_units(c.assigned + c.consumed + c.open_orders, line.quantity_unit, au)
                needed_by = study.planned_start
                total_consumption = lot.buffered_consumption + lot.dead_volume_added
                lit = ordering.liters(total_consumption, consumption_unit)
                lines.append(
                    {
                        "study_id": study.id,
                        "study_code": study.code,
                        "article_id": art.id,
                        "article_no": art.article_no,
                        "article_name": art.name,
                        "role": line.role,
                        "device_type": line.device_type,
                        "plan_lot": lot.plan_lot,
                        "quantity_unit": line.quantity_unit,
                        "demand_quantity": _f(demand_q),
                        "covered_quantity": _f(cov),
                        "calculated_quantity": _f(ordering.net_quantity(demand_q, cov, whole=whole)),
                        "buffered_consumption": _f(lot.buffered_consumption),
                        "dead_volume_added": _f(lot.dead_volume_added),
                        "consumption_unit": consumption_unit,
                        "liters": _f(lit),
                        "needed_by": needed_by,
                        "lead_time_days": art.lead_time_days,
                        "order_by": ordering.order_by_date(needed_by, art.lead_time_days),
                    }
                )
    return {"studies": out_studies, "lines": lines, "articles": aggregate(lines, "calculated_quantity")}


def aggregate(lines: list[dict], quantity_key: str) -> list[dict]:
    """Summe je Reagenz und Einheit über Studien und Lots (Sammelbestellung)."""
    groups: dict[tuple[str, str], dict] = {}
    for ln in lines:
        key = (ln["article_no"], ln["quantity_unit"])
        g = groups.setdefault(
            key,
            {
                "article_no": ln["article_no"], "article_name": ln["article_name"], "quantity_unit": ln["quantity_unit"],
                "quantity": 0.0, "demand_quantity": 0.0, "covered_quantity": 0.0, "liters": None, "studies": set(),
            },
        )
        g["quantity"] += ln[quantity_key] or 0.0
        g["demand_quantity"] += ln.get("demand_quantity") or 0.0
        g["covered_quantity"] += ln.get("covered_quantity") or 0.0
        if ln.get("liters") is not None:
            g["liters"] = (g["liters"] or 0.0) + ln["liters"]
        g["studies"].add(ln["study_code"])
    return [{**g, "studies": sorted(g["studies"])} for g in sorted(groups.values(), key=lambda g: g["article_no"])]


def create_order(db: Session, actor: str, studies: list[Study], proposal: dict, follow_up: bool, comment: str) -> Order:
    order = Order(
        kind=(OrderKind.FOLLOW_UP if follow_up else OrderKind.INITIAL).value,
        status=OrderStatus.DRAFT.value,
        comment=comment,
        created_by=actor,
    )
    for ln in proposal["lines"]:
        if ln["calculated_quantity"] <= 0:
            continue
        order.lines.append(
            OrderLine(
                study_id=ln["study_id"],
                article_id=ln["article_id"],
                device_type=ln["device_type"],
                plan_lot=ln["plan_lot"],
                quantity_unit=ln["quantity_unit"],
                demand_quantity=Decimal(str(ln["demand_quantity"])),
                covered_quantity=Decimal(str(ln["covered_quantity"])),
                calculated_quantity=Decimal(str(ln["calculated_quantity"])),
                needed_by=ln["needed_by"],
            )
        )
    db.add(order)
    db.flush()
    order.order_no = f"B-{utcnow().year}-{order.id:05d}"
    return order


def order_to_json(db: Session, order: Order) -> dict:
    study_ids = {ln.study_id for ln in order.lines}
    studies = {s.id: s for s in db.scalars(select(Study).where(Study.id.in_(study_ids)))} if study_ids else {}
    articles = {
        a.id: a for a in db.scalars(select(Article).where(Article.id.in_({ln.article_id for ln in order.lines})))
    } if order.lines else {}
    today = date.today()
    progress = line_progress(db, list(order.lines))
    lines = []
    for ln in order.lines:
        art, study = articles[ln.article_id], studies[ln.study_id]
        ordered = ln.ordered_quantity
        order_by = ordering.order_by_date(ln.needed_by, art.lead_time_days)
        p = progress[ln.id]
        lines.append(
            {
                "id": ln.id,
                "study_id": ln.study_id,
                "study_code": study.code,
                "article_id": ln.article_id,
                "article_no": art.article_no,
                "article_name": art.name,
                "device_type": ln.device_type,
                "plan_lot": ln.plan_lot,
                "quantity_unit": ln.quantity_unit,
                "demand_quantity": _f(ln.demand_quantity),
                "covered_quantity": _f(ln.covered_quantity),
                "calculated_quantity": _f(ln.calculated_quantity),
                "manual_quantity": _f(ln.manual_quantity),
                "ordered_quantity": _f(ordered),
                "delivered_quantity": _f(p["delivered"]),
                "open_quantity": _f(p["open"]),
                "closed": ln.closed_at is not None,
                "closed_reason": ln.closed_reason,
                "shortfall": _f(ordering.shortfall(ln.calculated_quantity, ordered)),
                "needed_by": ln.needed_by,
                "lead_time_days": art.lead_time_days,
                "order_by": order_by,
                "overdue": bool(ln.needed_by and ln.needed_by < today and order.status in PENDING and p["open"] > 0),
                "notes": ln.notes,
            }
        )
    totals = defaultdict(lambda: {"calculated": 0.0, "ordered": 0.0})
    for ln in lines:
        t = totals[(ln["study_code"], ln["article_no"], ln["device_type"], ln["quantity_unit"])]
        t["calculated"] += ln["calculated_quantity"]
        t["ordered"] += ln["ordered_quantity"]
    return {
        "id": order.id,
        "order_no": order.order_no,
        "external_ref": order.external_ref,
        "kind": order.kind,
        "status": order.status,
        "comment": order.comment,
        "created_by": order.created_by,
        "created_at": order.created_at,
        "updated_at": order.updated_at,
        "sent_at": order.sent_at,
        "sent_by": order.sent_by,
        "studies": sorted({ln["study_code"] for ln in lines}),
        "delivery_state": delivery_state(order.status, lines),
        "lines": lines,
        # Reagenz-Gesamtmenge je Studie = Summe der Lot-Mengen (URS-023)
        "study_totals": [
            {
                "study_code": k[0], "article_no": k[1], "device_type": k[2], "quantity_unit": k[3],
                "calculated": v["calculated"], "ordered": v["ordered"],
            }
            for k, v in sorted(totals.items())
        ],
        "articles": aggregate(
            [{**ln, "quantity": ln["ordered_quantity"], "liters": None} for ln in lines], "ordered_quantity"
        ),
    }


def delivery_state(status: str, lines: list[dict]) -> str:
    """Lieferübersicht einer Bestellung, getrennt vom Bestellstatus (URS-034)."""
    if status != OrderStatus.FORM_SENT.value or not lines:
        return "not_sent"
    if all(ln["open_quantity"] == 0 for ln in lines):
        return "complete"
    return "partial" if any(ln["delivered_quantity"] > 0 for ln in lines) else "open"


def activate_studies(db: Session, order: Order, actor: str) -> list[str]:
    """Studien im Status Design abgeschlossen wechseln mit der ersten versendeten Bestellung auf Bestellt (URS-038)."""
    changed = []
    for study in db.scalars(select(Study).where(Study.id.in_({ln.study_id for ln in order.lines}))):
        if study.status != StudyStatus.DESIGN_DONE.value:
            continue
        study.status = StudyStatus.ORDERED.value
        study.updated_at = utcnow()
        db.add(
            StudyStatusEvent(
                study_id=study.id, actor=actor, from_status=StudyStatus.DESIGN_DONE.value, to_status=study.status,
                study_version=study.version, trigger="system", reason=f"Bestellung {order.order_no} versendet",
            )
        )
        audit.record(
            db, actor, "status", "study", study.id,
            old={"status": StudyStatus.DESIGN_DONE.value}, new={"status": study.status}, reason=f"Bestellung {order.order_no}",
        )
        changed.append(study.code)
    return changed
