from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.stock import _check, _f, _refresh
from app.api.studies import load_study
from app.auth.deps import current_user
from app.db import get_db
from app.models.delivery_import import RowStatus
from app.models.masterdata import Assay
from app.models.result_import import ResultImport, ResultMapping, ResultRow
from app.models.stock import Batch
from app.models.study import Study
from app.models.user import User
from app.services import audit, result_import as svc
from app.services.stock import StockError

router = APIRouter(prefix="/api", tags=["result-imports"])
CONFLICT_CODES = {"duplicate_file"}
META_KEYS = ["Start Time", "End Time", "RunSetup", "InstrName", "InstrID", "InstrType", "InstrSerialNo", "SavedBy"]


def _fail(exc: svc.ImportFileError | StockError) -> HTTPException:
    return HTTPException(409 if exc.code in CONFLICT_CODES else 422, {"code": exc.code, **exc.detail})


# --- Ausgabe ---------------------------------------------------------------------------------------


def study_option(study: Study, assay_code: str | None) -> dict:
    return {
        "id": study.id, "code": study.code, "status": study.status, "assay": assay_code,
        "runs": [
            {"run_id": r.run_id, "plan_lot": r.plan_lot or "Lot 1", "device_type": r.device_type, "instrument": r.instrument}
            for r in study.runs
        ],
    }


def row_json(row: ResultRow, ev: svc.RowEval) -> dict:
    return {
        "id": row.id, "seq": row.seq, "status": row.status, "study_id": row.study_id, "run_id": row.run_id,
        "source": {k: row.source.get(k, "") for k in svc.DISPLAY_KEYS}, "flags": ev.flags, "determination": ev.determination,
        "issues": ev.issues, "ready": row.status == RowStatus.OPEN and ev.ready,
        "consumption": [
            {
                "article_no": ln.article.article_no, "article_name": ln.article.name, "lot": ln.batch.label,
                "units": _f(ln.units), "amount": _f(ln.amount), "consumption_unit": ln.article.consumption_unit,
            }
            for ln in ev.lines
        ],
        "booked_by": row.booked_by, "booked_at": row.booked_at,
    }


def _counts(rows: list[ResultRow], evals: dict[int, svc.RowEval]) -> dict:
    by_type: dict[str, int] = {}
    for r in rows:
        by_type[r.source.get("Type", "")] = by_type.get(r.source.get("Type", ""), 0) + 1
    return {
        "rows": len(rows), "open": sum(1 for r in rows if r.status == RowStatus.OPEN),
        "booked": sum(1 for r in rows if r.status == RowStatus.BOOKED),
        "ignored": sum(1 for r in rows if r.status == RowStatus.IGNORED),
        "ready": sum(1 for r in rows if r.status == RowStatus.OPEN and evals[r.id].ready), "by_type": by_type,
    }


def import_json(db: Session, imp: ResultImport) -> dict:
    result = svc.evaluate_import(db, imp)
    study_ids = {imp.study_id} | {r.study_id for r in imp.rows if r.study_id}
    studies = {s.id: s for s in db.scalars(select(Study).where(Study.id.in_(study_ids)))}
    assays = {a.id: a.code for a in db.scalars(select(Assay))}
    lots = []
    for (article_id, lot), info in sorted(result.unresolved["lot"].items()):
        batches = db.scalars(select(Batch).where(Batch.article_id == article_id).order_by(Batch.expiry_date)).all()
        lots.append({**info, "options": [{"batch_id": b.id, "label": b.label} for b in batches]})
    return {
        "id": imp.id, "filename": imp.filename, "file_format": imp.file_format, "uploaded_by": imp.uploaded_by,
        "uploaded_at": imp.uploaded_at, "study_id": imp.study_id, "study_code": studies[imp.study_id].code,
        "meta": {k: imp.meta.get(k, "") for k in META_KEYS}, "counts": _counts(imp.rows, result.rows),
        "overrides": imp.overrides,
        "unresolved": {
            "test": [{"code": c, "count": i["count"]} for c, i in sorted(result.unresolved["test"].items())],
            "type": [{"code": c, "count": i["count"]} for c, i in sorted(result.unresolved["type"].items())],
            "lot": lots,
        },
        "stock": [{**s, "needed": _f(s["needed"]), "assigned": _f(s["assigned"]), "auto_assign": _f(s["auto_assign"])} for s in result.stock],
        "studies": [study_option(s, assays.get(s.assay_id)) for s in studies.values()],
        "rows": [row_json(r, result.rows[r.id]) for r in imp.rows],
    }


def _load(db: Session, import_id: int) -> ResultImport:
    imp = db.get(ResultImport, import_id)
    if imp is None:
        raise HTTPException(404, "Import nicht gefunden")
    return imp


# --- Endpunkte -----------------------------------------------------------------------------------------


@router.get("/result-imports/study-options")
def study_options(db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check("RM-41", user)
    assays = {a.id: a.code for a in db.scalars(select(Assay))}
    studies = db.scalars(select(Study).where(Study.deleted_at.is_(None), Study.status.in_(svc.ELIGIBLE_STATUS)).order_by(Study.code))
    return [study_option(s, assays.get(s.assay_id)) for s in studies]


@router.post("/result-imports", status_code=201)
async def upload(
    request: Request, study_id: int, filename: Annotated[str, Query(min_length=1, max_length=255)],
    db: Session = Depends(get_db), user: User = Depends(current_user),
):
    study = load_study(db, study_id, user)
    _check("RM-41", user)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > svc.MAX_FILE_BYTES:
        raise HTTPException(413, {"code": "file_invalid"})
    content = await request.body()
    try:
        imp = svc.import_file(db, user.username, filename, content, study)
    except svc.ImportFileError as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(db, user.username, "create", "result_import", imp.id, new={"filename": imp.filename, "study": study.code, "rows": len(imp.rows)})
    db.commit()
    return import_json(db, imp)


@router.get("/result-imports")
def list_imports(
    open_only: bool = False, limit: int = Query(100, le=500), db: Session = Depends(get_db), user: User = Depends(current_user)
):
    _check("RM-42", user)
    imports = list(db.scalars(select(ResultImport).order_by(ResultImport.id.desc()).limit(limit)))
    counts: dict[int, dict[str, int]] = {}
    for import_id, status, n in db.execute(
        select(ResultRow.import_id, ResultRow.status, func.count()).where(ResultRow.import_id.in_([i.id for i in imports])).group_by(ResultRow.import_id, ResultRow.status)
    ):
        counts.setdefault(import_id, {})[status] = n
    studies = {s.id: s.code for s in db.scalars(select(Study).where(Study.id.in_({i.study_id for i in imports})))} if imports else {}
    out = [
        {
            "id": i.id, "filename": i.filename, "study_code": studies[i.study_id], "uploaded_by": i.uploaded_by,
            "uploaded_at": i.uploaded_at, "rows": sum(counts.get(i.id, {}).values()),
            "open_rows": counts.get(i.id, {}).get(RowStatus.OPEN, 0), "booked_rows": counts.get(i.id, {}).get(RowStatus.BOOKED, 0),
            "ignored_rows": counts.get(i.id, {}).get(RowStatus.IGNORED, 0),
        }
        for i in imports
    ]
    return [i for i in out if i["open_rows"] > 0] if open_only else out


@router.get("/result-imports/{import_id}")
def get_import(import_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check("RM-42", user)
    return import_json(db, _load(db, import_id))


class AssignBody(BaseModel):
    row_ids: list[int] | None = Field(default=None, max_length=svc.MAX_ROWS)
    study_id: int | None = None
    run_id: str | None = Field(default=None, max_length=50)
    ignore: bool | None = None


@router.patch("/result-imports/{import_id}/rows")
def assign_rows(import_id: int, body: AssignBody, db: Session = Depends(get_db), user: User = Depends(current_user)):
    imp = _load(db, import_id)
    _check("RM-41", user)
    study = load_study(db, body.study_id, user) if body.study_id is not None else None
    try:
        n = svc.assign_rows(db, imp, body.row_ids, study=study, run_id=body.run_id, ignore=body.ignore)
    except svc.ImportFileError as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(
        db, user.username, "update", "result_import", imp.id,
        new={"rows": n, "study": study.code if study else None, "run_id": body.run_id, "ignore": body.ignore},
    )
    db.commit()
    return import_json(db, imp)


class OverrideBody(BaseModel):
    kind: str = Field(max_length=20)
    code: str = Field(max_length=100)
    value: str = Field(default="", max_length=100)
    remember: bool = False


@router.put("/result-imports/{import_id}/overrides")
def set_override(import_id: int, body: OverrideBody, db: Session = Depends(get_db), user: User = Depends(current_user)):
    imp = _load(db, import_id)
    _check("RM-41", user)
    if body.remember:
        _check("RM-18", user)  # dauerhaftes Importprofil pflegen nur Admins/Superuser
    try:
        svc.set_override(db, user.username, imp, body.kind, body.code, body.value, body.remember)
    except svc.ImportFileError as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(
        db, user.username, "update", "result_import", imp.id,
        new={"override": body.kind, "code": body.code, "value": body.value, "remember": body.remember},
    )
    db.commit()
    return import_json(db, imp)


class BookBody(BaseModel):
    row_ids: list[int] | None = Field(default=None, max_length=svc.MAX_ROWS)


@router.post("/result-imports/{import_id}/book")
def book(import_id: int, body: BookBody, db: Session = Depends(get_db), user: User = Depends(current_user)):
    imp = _load(db, import_id)
    _check("RM-41", user)
    try:
        touched, count = svc.book_rows(db, user.username, imp, body.row_ids)
        _refresh(db, touched, user.username)
    except (svc.ImportFileError, StockError) as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(db, user.username, "consume", "result_import", imp.id, new={"movements": count, "studies": sorted(touched)})
    db.commit()
    return {"movements": count, **import_json(db, imp)}


class ReverseBody(BaseModel):
    reason: str = Field(min_length=1)


@router.post("/result-imports/{import_id}/rows/{row_id}/reverse")
def reverse_row(import_id: int, row_id: int, body: ReverseBody, db: Session = Depends(get_db), user: User = Depends(current_user)):
    imp = _load(db, import_id)
    _check("RM-43", user)
    row = next((r for r in imp.rows if r.id == row_id), None)
    if row is None:
        raise HTTPException(404, "Zeile nicht gefunden")
    try:
        touched = svc.reverse_row(db, user.username, row, body.reason)
        _refresh(db, touched, user.username)
    except (svc.ImportFileError, StockError) as exc:
        db.rollback()
        raise _fail(exc) from exc
    audit.record(db, user.username, "reverse", "result_row", row.id, new={"import_id": imp.id, "seq": row.seq}, reason=body.reason)
    db.commit()
    return import_json(db, imp)


# --- Gepflegtes Importprofil ------------------------------------------------------------------------------


@router.get("/result-mappings")
def list_mappings(db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check("RM-15", user)
    return [
        {"id": m.id, "kind": m.kind, "code": m.code, "value": m.value, "created_by": m.created_by}
        for m in db.scalars(select(ResultMapping).order_by(ResultMapping.kind, ResultMapping.code))
    ]


@router.delete("/result-mappings/{mapping_id}", status_code=204)
def delete_mapping(mapping_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check("RM-18", user)
    mapping = db.get(ResultMapping, mapping_id)
    if mapping is None:
        raise HTTPException(404, "Zuordnung nicht gefunden")
    audit.record(db, user.username, "delete", "result_mapping", mapping.id, old={"kind": mapping.kind, "code": mapping.code, "value": mapping.value})
    db.delete(mapping)
    db.commit()
