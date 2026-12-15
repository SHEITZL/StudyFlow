from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from typing import Annotated, Literal
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.studies import load_study
from app.auth.deps import actor_of, current_user, get_settings_dep, require
from app.auth.permissions import Decision, decide
from app.config import Settings
from app.db import get_db, utcnow
from app.domain import archive
from app.models.masterdata import Article
from app.models.order import Order, OrderKind, OrderLine, OrderStatus
from app.models.stock import Batch, StockMovement
from app.models.study import Study
from app.models.user import User, normalize_username
from app.services import audit, order_export, order_form, ordering, stock

router = APIRouter(prefix="/api/orders", tags=["orders"])

# Manuelle Statusübergänge einer Bestellung (URS-026)
TRANSITIONS = {
    (OrderStatus.DRAFT.value, OrderStatus.FORM_FILLED.value),
    (OrderStatus.FORM_FILLED.value, OrderStatus.DRAFT.value),
    (OrderStatus.FORM_FILLED.value, OrderStatus.FORM_SENT.value),
}

Qty = Annotated[Decimal, Field(ge=0, le=10_000_000)]


class PreviewBody(BaseModel):
    study_ids: list[int] = Field(min_length=1, max_length=100)


class CreateBody(PreviewBody):
    follow_up: bool = False
    comment: str = ""


class OrderPatch(BaseModel):
    external_ref: str | None = Field(default=None, max_length=100)
    comment: str | None = None


class LinePatch(BaseModel):
    manual_quantity: Qty | None = None
    needed_by: date | None = None
    notes: str | None = None
    reason: str = ""


class StatusBody(BaseModel):
    to: Literal["draft", "form_filled", "form_sent"]
    confirm: bool = False
    external_ref: str | None = Field(default=None, max_length=100)


class CloseBody(BaseModel):
    reason: str = Field(min_length=1)


class OrderFilter:
    def __init__(
        self,
        status: str | None = None,
        kind: Literal["initial", "follow_up"] | None = None,
        study_id: int | None = None,
        q: str | None = None,
        overdue: bool | None = None,
        created_from: date | None = None,
        created_to: date | None = None,
        group_id: int | None = None,
        owner: str | None = None,
        needed_from: date | None = None,
        needed_to: date | None = None,
    ):
        self.status, self.kind, self.study_id, self.q = status, kind, study_id, q
        self.overdue, self.created_from, self.created_to = overdue, created_from, created_to
        self.group_id, self.owner, self.needed_from, self.needed_to = group_id, owner, needed_from, needed_to


# --- Hilfsfunktionen -----------------------------------------------------------


def _invisible_study_ids(db: Session, user: User) -> set[int]:
    """Studien mit abgelaufener Archivfrist, die dieser Benutzer nicht sehen darf (URS-040)."""
    if actor_of(user).privileged:
        return set()
    now = utcnow()
    return {
        s.id for s in db.scalars(select(Study).where(Study.archived_at.is_not(None))) if not archive.is_visible(s.archived_at, False, now)
    }


def _load_order(db: Session, order_id: int, user: User) -> Order:
    order = db.scalar(select(Order).where(Order.id == order_id).options(selectinload(Order.lines)))
    if order is None:
        raise HTTPException(404, "Bestellung nicht gefunden")
    hidden = _invisible_study_ids(db, user)
    if any(ln.study_id in hidden for ln in order.lines):
        raise HTTPException(404, "Bestellung nicht gefunden")
    return order


def _owners(db: Session, study_ids: set[int]) -> list[str]:
    return sorted({s.owner for s in db.scalars(select(Study).where(Study.id.in_(study_ids)))}) if study_ids else []


def _check(rm_id: str, user: User, owners: list[str]) -> list[str]:
    """Prüft die Aktion je Study Owner; Bedingt (Benutzer) liefert die zu informierenden Study Owner (RM-30, 31, 32, 36)."""
    notify: set[str] = set()
    for owner in owners or [None]:
        decision = decide(rm_id, actor_of(user), owner=owner)
        if decision is Decision.NO:
            raise HTTPException(403, f"Aktion {rm_id} nicht erlaubt")
        if decision is Decision.CONDITIONAL and owner and owner != user.username:
            notify.add(owner)
    return sorted(notify)


def _snapshot(order: Order) -> dict:
    return {
        "order_no": order.order_no,
        "external_ref": order.external_ref,
        "kind": order.kind,
        "status": order.status,
        "comment": order.comment,
        "lines": [
            {
                "id": ln.id, "study_id": ln.study_id, "article_id": ln.article_id, "device_type": ln.device_type,
                "plan_lot": ln.plan_lot, "calculated": float(ln.calculated_quantity),
                "manual": None if ln.manual_quantity is None else float(ln.manual_quantity),
                "needed_by": ln.needed_by.isoformat() if ln.needed_by else None, "notes": ln.notes,
            }
            for ln in order.lines
        ],
    }


def _out(db: Session, order: Order, notify: list[str] | None = None) -> dict:
    return {**ordering.order_to_json(db, order), "notify_owners": notify or []}


def _filtered(db: Session, user: User, f: OrderFilter) -> list[Order]:
    stmt = select(Order).order_by(Order.id.desc()).options(selectinload(Order.lines))
    if f.status:
        stmt = stmt.where(Order.status == f.status)
    if f.kind:
        stmt = stmt.where(Order.kind == f.kind)
    if f.study_id is not None:
        stmt = stmt.where(Order.lines.any(OrderLine.study_id == f.study_id))
    if f.q:
        like = f"%{f.q.strip()}%"
        article_ids = select(Article.id).where(Article.article_no.ilike(like) | Article.name.ilike(like))
        delivered_lines = (
            select(StockMovement.order_line_id)
            .join(Batch, Batch.id == StockMovement.batch_id)
            .where(StockMovement.order_line_id.is_not(None), Batch.lot_fr.ilike(like) | Batch.lot_ua.ilike(like))
        )
        stmt = stmt.where(
            or_(
                Order.order_no.ilike(like), Order.external_ref.ilike(like),
                Order.lines.any(OrderLine.article_id.in_(article_ids)), Order.lines.any(OrderLine.plan_lot.ilike(like)),
                Order.lines.any(OrderLine.id.in_(delivered_lines)),
            )
        )
    if f.group_id is not None:
        stmt = stmt.where(Order.lines.any(OrderLine.study_id.in_(select(Study.id).where(Study.group_id == f.group_id))))
    if f.owner:
        stmt = stmt.where(Order.lines.any(OrderLine.study_id.in_(select(Study.id).where(Study.owner == normalize_username(f.owner)))))
    if f.needed_from or f.needed_to:
        window = [OrderLine.needed_by.is_not(None)]
        if f.needed_from:
            window.append(OrderLine.needed_by >= f.needed_from)
        if f.needed_to:
            window.append(OrderLine.needed_by <= f.needed_to)
        stmt = stmt.where(Order.lines.any(and_(*window)))
    if f.created_from:
        stmt = stmt.where(Order.created_at >= datetime.combine(f.created_from, time.min, tzinfo=timezone.utc))
    if f.created_to:
        stmt = stmt.where(Order.created_at < datetime.combine(f.created_to + timedelta(days=1), time.min, tzinfo=timezone.utc))
    hidden = _invisible_study_ids(db, user)
    orders = [o for o in db.scalars(stmt) if not any(ln.study_id in hidden for ln in o.lines)]
    if f.overdue:
        today = date.today()
        progress = ordering.line_progress(db, [ln for o in orders for ln in o.lines])
        orders = [
            o for o in orders
            if o.status in ordering.PENDING
            and any(ln.needed_by and ln.needed_by < today and progress[ln.id]["open"] > 0 for ln in o.lines)
        ]
    return orders


# --- Endpunkte -----------------------------------------------------------------


@router.get("")
def list_orders(f: OrderFilter = Depends(), db: Session = Depends(get_db), user: User = Depends(require("RM-50"))):
    today = date.today()
    orders = _filtered(db, user, f)
    progress = ordering.line_progress(db, [ln for o in orders for ln in o.lines])
    out = []
    for o in orders:
        study_codes = {s.code for s in db.scalars(select(Study).where(Study.id.in_({ln.study_id for ln in o.lines})))} if o.lines else set()
        pending = o.status in ordering.PENDING
        open_lines = [ln for ln in o.lines if pending and progress[ln.id]["open"] > 0]
        out.append(
            {
                "id": o.id, "order_no": o.order_no, "external_ref": o.external_ref, "kind": o.kind, "status": o.status,
                "studies": sorted(study_codes), "lines": len(o.lines), "created_by": o.created_by, "created_at": o.created_at,
                "sent_at": o.sent_at, "open_lines": len(open_lines),
                "next_needed_by": min((ln.needed_by for ln in open_lines if ln.needed_by), default=None),
                "overdue_lines": sum(1 for ln in open_lines if ln.needed_by and ln.needed_by < today),
            }
        )
    return out


@router.get("/summary")
def order_summary(f: OrderFilter = Depends(), db: Session = Depends(get_db), user: User = Depends(require("RM-50"))):
    orders = _filtered(db, user, f)
    today = date.today()
    progress = ordering.line_progress(db, [ln for o in orders for ln in o.lines])
    open_lines = [
        ln for o in orders if o.status in ordering.PENDING for ln in o.lines if progress[ln.id]["open"] > 0
    ]
    open_order_ids = {ln.order_id for ln in open_lines}
    return {
        "orders": len(orders),
        "drafts": sum(1 for o in orders if o.status == OrderStatus.DRAFT.value),
        "open_orders": len(open_order_ids),
        "open_positions": len(open_lines),
        "overdue_positions": sum(1 for ln in open_lines if ln.needed_by and ln.needed_by < today),
    }


@router.post("/preview")
def preview(body: PreviewBody, db: Session = Depends(get_db), user: User = Depends(require("RM-24"))):
    """Bedarfs- und Bestellübersicht für beliebige Studien, ohne etwas zu speichern (URS-022)."""
    studies = [load_study(db, sid, user) for sid in dict.fromkeys(body.study_ids)]
    return ordering.build_proposal(db, studies)


@router.post("", status_code=201)
def create_order(body: CreateBody, db: Session = Depends(get_db), user: User = Depends(current_user)):
    studies = [load_study(db, sid, user) for sid in dict.fromkeys(body.study_ids)]
    owners = sorted({s.owner for s in studies})
    notify = _check("RM-29" if len(studies) > 1 else "RM-28", user, owners)
    if body.follow_up:
        notify = sorted(set(notify) | set(_check("RM-32", user, owners)))

    proposal = ordering.build_proposal(db, studies)
    blocked = [{"code": s["code"], "reason": s["reason"]} for s in proposal["studies"] if not s["orderable"]]
    if blocked:
        raise HTTPException(422, {"message": "Für mindestens eine Studie kann nicht bestellt werden", "studies": blocked})
    order = ordering.create_order(db, user.username, studies, proposal, body.follow_up, body.comment)
    if not order.lines:
        db.rollback()
        raise HTTPException(422, "Kein Bestellbedarf: der Bedarf ist bereits vollständig gedeckt")
    audit.record(db, user.username, "create", "order", order.id, new=_snapshot(order))
    db.commit()
    return _out(db, _load_order(db, order.id, user), notify)


@router.get("/{order_id}")
def get_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(require("RM-50"))):
    return _out(db, _load_order(db, order_id, user))


@router.patch("/{order_id}")
def update_order(order_id: int, body: OrderPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    order = _load_order(db, order_id, user)
    notify = _check("RM-30", user, _owners(db, {ln.study_id for ln in order.lines}))
    old = _snapshot(order)
    if body.external_ref is not None:
        order.external_ref = body.external_ref.strip()
    if body.comment is not None:
        order.comment = body.comment
    order.updated_at = utcnow()
    audit.record(db, user.username, "update", "order", order.id, old=old, new=_snapshot(order))
    db.commit()
    return _out(db, order, notify)


@router.patch("/{order_id}/lines/{line_id}")
def update_line(
    order_id: int, line_id: int, body: LinePatch, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    order = _load_order(db, order_id, user)
    line = next((ln for ln in order.lines if ln.id == line_id), None)
    if line is None:
        raise HTTPException(404, "Position nicht gefunden")
    # Mengen vor dem Versand anpassen (RM-26); eine bereits ausgelöste Bestellung ändern RM-31
    rm_id = "RM-31" if order.status == OrderStatus.FORM_SENT.value else "RM-26"
    notify = _check(rm_id, user, _owners(db, {line.study_id}))
    old = _snapshot(order)
    fields = body.model_fields_set
    if "manual_quantity" in fields:
        line.manual_quantity = body.manual_quantity  # None nimmt den rechnerischen Vorschlag wieder auf
    if "needed_by" in fields:
        line.needed_by = body.needed_by
    if "notes" in fields and body.notes is not None:
        line.notes = body.notes
    order.updated_at = utcnow()
    _refresh_studies(db, order, user.username)
    audit.record(db, user.username, "update", "order", order.id, old=old, new=_snapshot(order), reason=body.reason)
    db.commit()
    return _out(db, order, notify)


@router.post("/{order_id}/status")
def change_status(order_id: int, body: StatusBody, db: Session = Depends(get_db), user: User = Depends(current_user)):
    order = _load_order(db, order_id, user)
    if (order.status, body.to) not in TRANSITIONS:
        raise HTTPException(409, f"Übergang {order.status} -> {body.to} ist nicht möglich")
    notify = _check("RM-30", user, _owners(db, {ln.study_id for ln in order.lines}))
    if not body.confirm:
        raise HTTPException(422, "Bestätigung erforderlich")
    if body.to != OrderStatus.DRAFT.value and not order.lines:
        raise HTTPException(422, "Die Bestellung hat keine Positionen")

    old = _snapshot(order)
    order.status = body.to
    order.updated_at = utcnow()
    if body.external_ref is not None:
        order.external_ref = body.external_ref.strip()
    if body.to == OrderStatus.FORM_SENT.value:
        order.sent_at, order.sent_by = utcnow(), user.username
        ordering.activate_studies(db, order, user.username)
    _refresh_studies(db, order, user.username)
    audit.record(db, user.username, "status", "order", order.id, old=old, new=_snapshot(order))
    db.commit()
    return _out(db, order, notify)


def _refresh_studies(db: Session, order: Order, actor: str) -> None:
    for study in db.scalars(select(Study).where(Study.id.in_({ln.study_id for ln in order.lines}))):
        stock.refresh(db, study, actor)


@router.post("/{order_id}/lines/{line_id}/close")
def close_line(
    order_id: int, line_id: int, body: CloseBody, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    """Schließt die Restmenge einer Position als geklärt (z. B. nicht mehr erwartet); sie zählt dann nicht mehr als Deckung."""
    order = _load_order(db, order_id, user)
    line = next((ln for ln in order.lines if ln.id == line_id), None)
    if line is None:
        raise HTTPException(404, "Position nicht gefunden")
    if order.status != OrderStatus.FORM_SENT.value:
        raise HTTPException(409, "Nur Positionen versendeter Bestellungen können geschlossen werden")
    if line.closed_at is not None:
        raise HTTPException(409, "Die Position ist bereits geschlossen")
    notify = _check("RM-31", user, _owners(db, {line.study_id}))
    old = _snapshot(order)
    line.closed_at, line.closed_reason = utcnow(), body.reason.strip()
    order.updated_at = utcnow()
    audit.record(db, user.username, "close_line", "order", order.id, old=old, new=_snapshot(order), reason=body.reason)
    _refresh_studies(db, order, user.username)
    db.commit()
    return _out(db, order, notify)


@router.get("/{order_id}/export")
def export_order(
    order_id: int,
    format: Literal["form", "list"] = "form",
    requester: str = "",
    department: str = "",
    phone: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(require("RM-27")),
    settings: Settings = Depends(get_settings_dep),
):
    """`form`: verbindliches Bestellformular GEFO0802 (ab 13 Positionen mehrere Formulare als ZIP); `list`: Positionsliste."""
    order = _load_order(db, order_id, user)
    data = ordering.order_to_json(db, order)
    if format == "list":
        return Response(
            order_export.build_workbook(data),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{order.order_no}.xlsx"'},
        )

    if not order_form.form_rows(data):
        raise HTTPException(422, "Die Bestellung enthält keine Position mit Bestellmenge")
    try:
        forms = order_form.build_forms(
            settings.resolved_order_form_template,
            data,
            requester=requester.strip() or user.display_name or user.username,
            department=department.strip(),
            phone=phone.strip(),
        )
    except order_form.TemplateError as exc:
        raise HTTPException(409, f"order_form_{exc}") from exc

    if len(forms) == 1:
        return Response(
            forms[0],
            media_type="application/vnd.ms-excel",
            headers={"Content-Disposition": f'attachment; filename="GEFO0802 {order.order_no}.xls"'},
        )
    archive_file = BytesIO()
    with ZipFile(archive_file, "w", ZIP_DEFLATED) as zf:
        for i, content in enumerate(forms, start=1):
            zf.writestr(f"GEFO0802 {order.order_no} Teil {i} von {len(forms)}.xls", content)
    return Response(
        archive_file.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="GEFO0802 {order.order_no}.zip"'},
    )
