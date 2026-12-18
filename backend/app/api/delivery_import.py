from base64 import b64decode
from binascii import Error as Base64Error
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.stock import _check, _f, _refresh
from app.auth.deps import current_user
from app.db import get_db
from app.domain import units
from app.models.delivery_import import DeliveryImport, DeliveryImportRow, RowStatus
from app.models.order import Order
from app.models.stock import DeliveryLine
from app.models.study import Study
from app.models.user import User
from app.services import audit, delivery_import as svc, stock
from app.services.stock import StockError

router = APIRouter(prefix="/api", tags=["delivery-forms"])

CONFLICT_CODES = {"duplicate_file"}


def _fail(exc: svc.FormError | StockError) -> HTTPException:
    status = 409 if exc.code in CONFLICT_CODES else 422
    return HTTPException(status, {"code": exc.code, **exc.detail})


# --- Ausgabe ---------------------------------------------------------------------------------


def row_json(db: Session, row: DeliveryImportRow) -> dict:
    ev = svc.evaluate_row(db, row)
    art = ev.article
    au = stock.article_units(art) if art else None
    unit_ok = au is not None and ev.unit in units.known_units(au)

    def in_unit(material: Decimal) -> float | None:
        return _f(units.from_material_units(material, ev.unit, au)) if unit_ok else None

    position = None
    if row.position is not None:
        line = ev.order_line
        study = db.get(Study, line.study_id)
        position = {
            "form_no": row.position.form.form_no, "pos_no": row.position.pos_no, "order_line_id": line.id,
            "order_no": db.get(Order, line.order_id).order_no, "study_code": study.code, "plan_lot": line.plan_lot,
            "device_type": line.device_type, "unit": line.quantity_unit,
        }
    proposed = dict(ev.proposal)
    allocated = dict(ev.allocations)
    candidates = [
        {
            "order_line_id": c["line"].id, "order_no": c["order_no"], "study_code": c["study"].code,
            "plan_lot": c["line"].plan_lot, "device_type": c["line"].device_type, "needed_by": c["line"].needed_by,
            "bound_lot": c["bound_lot"], "open_quantity": in_unit(c["open_units"]),
            "proposed": in_unit(proposed[c["line"].id]) if c["line"].id in proposed else None,
            "allocated": in_unit(allocated[c["line"].id]) if c["line"].id in allocated else None,
        }
        for c in ev.candidates
    ]
    surplus = None
    if ev.material_units is not None:
        surplus = in_unit(max(Decimal(0), ev.material_units - sum(allocated.values(), Decimal(0))))
    delivery_no = None
    if row.delivery_line_id:
        delivery_no = db.get(DeliveryLine, row.delivery_line_id).delivery.delivery_no
    return {
        "id": row.id if row.id is not None else row.row_no,
        "row_no": row.row_no, "status": row.status, "source": row.source, "data": row.data,
        "position": position,
        "article": {
            "id": art.id, "article_no": art.article_no, "name": art.name, "dual_lot": art.dual_lot,
            "units": units.known_units(au),
        } if art else None,
        "issues": ev.issues, "ready": row.status == RowStatus.OPEN and ev.ready,
        "needs_confirmation": ev.needs_confirmation, "confirmed": ev.confirmed, "confirmed_by": row.allocations_confirmed_by,
        "candidates": candidates, "surplus": surplus, "delivery_no": delivery_no,
    }


def import_summary(imp: DeliveryImport) -> dict:
    counts = {s: sum(1 for r in imp.rows if r.status == s) for s in (RowStatus.OPEN, RowStatus.BOOKED, RowStatus.IGNORED)}
    return {
        "id": imp.id, "filename": imp.filename, "form_no": imp.form.form_no if imp.form else None,
        "uploaded_by": imp.uploaded_by, "uploaded_at": imp.uploaded_at, "rows": len(imp.rows),
        "open_rows": counts[RowStatus.OPEN], "booked_rows": counts[RowStatus.BOOKED], "ignored_rows": counts[RowStatus.IGNORED],
    }


def import_json(db: Session, imp: DeliveryImport) -> dict:
    return {**import_summary(imp), "items": [row_json(db, r) for r in imp.rows]}


def _load(db: Session, import_id: int) -> DeliveryImport:
    imp = db.get(DeliveryImport, import_id)
    if imp is None:
        raise HTTPException(404, "Import nicht gefunden")
    return imp


# --- Lieferformular erzeugen -------------------------------------------------------------------


class FormIn(BaseModel):
    order_ids: list[int] = Field(default=[], max_length=200)


@router.post("/delivery-forms")
def create_form(body: FormIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check("RM-33", user)
    try:
        form, content = svc.build_form(db, user.username, body.order_ids or None)
    except svc.FormError as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(db, user.username, "create", "delivery_form", form.id, new={"form_no": form.form_no, "positions": len(form.positions)})
    db.commit()
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{form.form_no}.xlsx"'},
    )


# --- Import und UF -----------------------------------------------------------------------------


@router.post("/delivery-imports", status_code=201)
async def upload(
    request: Request, filename: Annotated[str, Query(min_length=1, max_length=255)],
    db: Session = Depends(get_db), user: User = Depends(current_user),
):
    _check("RM-33", user)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > svc.MAX_FILE_BYTES:
        raise HTTPException(413, {"code": "file_invalid"})
    content = await request.body()
    try:
        imp = svc.parse_form(db, user.username, filename, content)
        return _save_import(db, user, imp)
    except svc.FormError as exc:
        db.rollback()
        raise _fail(exc) from exc


@router.get("/delivery-imports")
def list_imports(
    open_only: bool = False, limit: int = Query(100, le=500), db: Session = Depends(get_db), user: User = Depends(current_user)
):
    _check("RM-37", user)
    imports = [import_summary(i) for i in db.scalars(select(DeliveryImport).order_by(DeliveryImport.id.desc()).limit(limit))]
    return [i for i in imports if i["open_rows"] > 0] if open_only else imports


@router.get("/delivery-imports/{import_id}")
def get_import(import_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check("RM-37", user)
    return import_json(db, _load(db, import_id))


class AllocationItem(BaseModel):
    order_line_id: int
    quantity: Annotated[Decimal, Field(ge=0, le=10_000_000)]


class RowPatch(BaseModel):
    data: dict[str, str] | None = None
    allocations: list[AllocationItem] | None = Field(default=None, max_length=100)
    confirm_allocations: bool = False
    ignore: bool | None = None


class PreviewIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(max_length=4 * ((svc.MAX_FILE_BYTES + 2) // 3))
    changes: dict[int, RowPatch] = Field(default_factory=dict, max_length=svc.MAX_ROWS)


def _apply_row_patch(db: Session, user: User, row: DeliveryImportRow, patch: RowPatch) -> None:
    if patch.data is not None or patch.ignore is not None:
        _check("RM-33", user)
    if patch.allocations is not None or patch.confirm_allocations:
        _check("RM-35", user)
    svc.update_row(
        db, user.username, row, data=patch.data,
        allocations=[a.model_dump() for a in patch.allocations] if patch.allocations is not None else None,
        confirm=patch.confirm_allocations, ignore=patch.ignore,
    )


def _prepare_import(db: Session, user: User, body: PreviewIn) -> DeliveryImport:
    try:
        content = b64decode(body.content, validate=True)
    except (Base64Error, ValueError):
        raise svc.FormError("file_invalid") from None
    imp = svc.parse_form(db, user.username, body.filename, content)
    rows = {r.row_no: r for r in imp.rows}
    for row_no, patch in body.changes.items():
        if row_no not in rows:
            raise svc.FormError("row_not_found", row_no=row_no)
        _apply_row_patch(db, user, rows[row_no], patch)
    return imp


def _save_import(db: Session, user: User, imp: DeliveryImport) -> dict:
    digest = imp.file_hash
    db.add(imp)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        svc.check_file_duplicate(db, digest)
        raise
    result = import_json(db, imp)
    audit.record(db, user.username, "create", "delivery_import", imp.id, new={"filename": imp.filename, "rows": len(imp.rows)})
    db.commit()
    return result


@router.post("/delivery-imports/preview")
def preview(
    body: PreviewIn, db: Session = Depends(get_db), user: User = Depends(current_user), row_no: int | None = None,
):
    _check("RM-33", user)
    try:
        imp = _prepare_import(db, user, body)
        rows = [r for r in imp.rows if row_no is None or r.row_no == row_no]
        if not rows:
            raise svc.FormError("row_not_found", row_no=row_no)
        return {"filename": imp.filename, "form_no": imp.form.form_no if imp.form else None,
                "items": [row_json(db, row) for row in rows]}
    except svc.FormError as exc:
        raise _fail(exc) from exc


@router.post("/delivery-imports/confirm", status_code=201)
def confirm_import(body: PreviewIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check("RM-33", user)
    try:
        return _save_import(db, user, _prepare_import(db, user, body))
    except svc.FormError as exc:
        db.rollback()
        raise _fail(exc) from exc


@router.patch("/delivery-imports/{import_id}/rows/{row_id}")
def patch_row(import_id: int, row_id: int, body: RowPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    imp = _load(db, import_id)
    row = next((r for r in imp.rows if r.id == row_id), None)
    if row is None:
        raise HTTPException(404, "Zeile nicht gefunden")
    old = {"data": row.data, "allocations": row.allocations, "status": row.status}
    try:
        _apply_row_patch(db, user, row, body)
    except svc.FormError as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(
        db, user.username, "update", "delivery_import_row", row.id, old=old,
        new={"data": row.data, "allocations": row.allocations, "status": row.status},
    )
    db.commit()
    return row_json(db, row)


class BookIn(BaseModel):
    row_ids: list[int] | None = Field(default=None, max_length=2000)


@router.post("/delivery-imports/{import_id}/book")
def book(import_id: int, body: BookIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check("RM-33", user)
    imp = _load(db, import_id)
    try:
        deliveries, touched, n_alloc = svc.book_rows(db, user.username, imp, body.row_ids)
        if n_alloc > 1:
            _check("RM-34", user)
        _refresh(db, touched, user.username)
    except (svc.FormError, StockError) as exc:
        db.rollback()
        raise _fail(exc) from exc
    except HTTPException:
        db.rollback()
        raise
    audit.record(
        db, user.username, "create", "delivery", ",".join(d.delivery_no for d in deliveries),
        new={"import_id": imp.id, "deliveries": [d.delivery_no for d in deliveries]},
    )
    db.commit()
    return {"deliveries": [{"id": d.id, "delivery_no": d.delivery_no} for d in deliveries], **import_json(db, imp)}
