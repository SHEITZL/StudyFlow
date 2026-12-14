from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth.deps import actor_of, current_user, require
from app.auth.permissions import Decision, decide
from app.db import get_db, utcnow
from app.domain import design
from app.domain.demand import DEAD_VOLUME_SCOPES, SCOPES, WHOLE_UNIT_MODES
from app.domain.status import MANUAL_TRANSITIONS
from app.models.masterdata import Article, Assay, AssaySet, ReagentRole, StudyGroup
from app.models.study import (
    Study,
    StudyMaterial,
    StudyRun,
    StudyStatus,
    StudyStatusEvent,
    StudyTemplate,
    StudyVersion,
)
from app.models.user import User, normalize_username
from app.services import audit, demand as demand_service

router = APIRouter(prefix="/api/studies", tags=["studies"])

Count = Annotated[int | None, Field(ge=0, le=1_000_000)]
TEXT_RUN_FIELDS = ("run_id", "block_id", "plan_lot", "timepoint", "condition", "instrument", "device_type")
RUN_FIELDS = TEXT_RUN_FIELDS + design.REQUIRED_INT_RUN_FIELDS

ScopeName = Literal[SCOPES]  # type: ignore[valid-type]
DeadScopeName = Literal[DEAD_VOLUME_SCOPES]  # type: ignore[valid-type]
WholeUnitMode = Literal[WHOLE_UNIT_MODES]  # type: ignore[valid-type]
WholeUnitType = Literal["Kit", "Kit / Packung", "Well-Träger", "Flasche", "Kartusche", "Stück"]


class RunIO(BaseModel):
    run_id: str = Field(default="", max_length=50)
    block_id: str = Field(default="", max_length=50)
    plan_lot: str = Field(default="Lot 1", max_length=50)
    timepoint: str = Field(default="", max_length=100)
    condition: str = Field(default="", max_length=100)
    instrument: str = Field(default="", max_length=100)
    device_type: str = Field(default="", max_length=50)
    samples: Count = None
    sample_replicates: Count = None
    pos_controls: Count = None
    pos_replicates: Count = None
    neg_controls: Count = None
    neg_replicates: Count = None
    calib_curves: Count = None
    calib_points: Count = None
    calib_replicates: Count = None
    curve_controls: Count = None
    cc_replicates: Count = None


class MaterialIO(BaseModel):
    article_id: int
    role: ReagentRole
    device_type: str = Field(default="", max_length=50)
    material_buffer_pct: Annotated[Decimal, Field(ge=0, le=1000)] = Decimal(0)
    source: str = ""
    dead_volume_amount: Annotated[Decimal, Field(ge=0)] | None = None
    dead_volume_unit: str = Field(default="", max_length=10)
    dead_volume_scope: DeadScopeName = "study"
    dead_volume_included: bool = False
    whole_unit_mode: WholeUnitMode = "none"
    whole_unit_scope: ScopeName = "timepoint"
    whole_unit_type: WholeUnitType = "Flasche"
    whole_unit_count: int = Field(default=0, ge=0, le=1000)


class StudyCreate(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    template_id: int
    assay_id: int | None = None
    group_id: int | None = None
    owner: str | None = None
    planned_start: date | None = None
    comment: str = ""


class StudyUpdate(BaseModel):
    assay_id: int | None = None
    group_id: int | None = None
    owner: str
    planned_start: date | None = None
    comment: str = ""
    parameters: dict[str, Any] = {}
    runs: list[RunIO] = []
    materials: list[MaterialIO] = []
    reason: str = ""


class StatusChange(BaseModel):
    to: StudyStatus
    confirm: bool = False
    reason: str = ""


class CopyBody(BaseModel):
    code: str = Field(min_length=1, max_length=100)


# --- Hilfsfunktionen -----------------------------------------------------------


def _template_snapshot(t: StudyTemplate) -> dict:
    return {
        "id": t.id,
        "name": t.name,
        "version": t.version,
        "start_condition": t.start_condition,
        "parameters": [
            {
                "key": p.key,
                "label": p.label,
                "datatype": p.datatype,
                "unit": p.unit,
                "default_value": p.default_value,
                "choices": p.choices,
                "effect": p.effect,
            }
            for p in t.parameters
        ],
    }


def _run_dict(r: StudyRun | RunIO) -> dict:
    return {f: getattr(r, f) for f in RUN_FIELDS}


MATERIAL_FIELDS = (
    "article_id", "role", "device_type", "material_buffer_pct", "source", "dead_volume_amount", "dead_volume_unit",
    "dead_volume_scope", "dead_volume_included", "whole_unit_mode", "whole_unit_scope", "whole_unit_type", "whole_unit_count",
)


def _material_dict(m: StudyMaterial | MaterialIO) -> dict:
    out = {}
    for f in MATERIAL_FIELDS:
        v = getattr(m, f)
        out[f] = float(v) if isinstance(v, Decimal) else (v.value if hasattr(v, "value") else v)
    return out


def design_snapshot(s: Study) -> dict:
    return {
        "code": s.code,
        "template": {k: v for k, v in s.template_snapshot.items() if k != "parameters"},
        "assay_id": s.assay_id,
        "group_id": s.group_id,
        "owner": s.owner,
        "planned_start": s.planned_start.isoformat() if s.planned_start else None,
        "comment": s.comment,
        "parameters": s.parameters,
        "runs": [_run_dict(r) for r in s.runs],
        "materials": [_material_dict(m) for m in s.materials],
    }


def _load(db: Session, study_id: int) -> Study:
    s = db.scalar(
        select(Study)
        .where(Study.id == study_id, Study.deleted_at.is_(None))
        .options(selectinload(Study.runs), selectinload(Study.materials), selectinload(Study.template))
    )
    if s is None:
        raise HTTPException(404, "Studie nicht gefunden")
    return s


def _issues(s: Study) -> list[design.Issue]:
    issues: list[design.Issue] = []
    if s.assay_id is None:
        issues.append(design.Issue("general.assay_missing"))
    if s.group_id is None:
        issues.append(design.Issue("general.group_missing"))
    if s.planned_start is None:
        issues.append(design.Issue("general.planned_start_missing"))
    issues += design.check_parameters(s.template_snapshot["parameters"], s.parameters)
    issues += design.check_runs(list(s.runs))
    return issues


def _edit_permission(s: Study) -> str:
    return "RM-11" if s.status == StudyStatus.DRAFT.value else "RM-12"


def _allowed(rm_id: str, user: User, s: Study | None = None) -> bool:
    return decide(rm_id, actor_of(user), owner=s.owner if s else None) is not Decision.NO


def _forbid_unless(rm_id: str, user: User, s: Study | None = None) -> None:
    if not _allowed(rm_id, user, s):
        raise HTTPException(403, f"Aktion {rm_id} nicht erlaubt")


def _issue_dicts(issues: list[design.Issue]) -> list[dict]:
    return [{"code": i.code, "ref": i.ref, "field": i.field} for i in issues]


def _actions(s: Study, user: User) -> dict:
    transitions = [
        to for (frm, to), rm in MANUAL_TRANSITIONS.items() if frm == s.status and _allowed(rm, user, s)
    ]
    return {
        "can_edit": _allowed(_edit_permission(s), user, s),
        "can_delete": _allowed("RM-08" if s.status == StudyStatus.DRAFT.value else "RM-09", user, s),
        "can_copy": _allowed("RM-06", user, s),
        "status_transitions": transitions,
        "can_view_versions": _allowed("RM-13", user, s),
    }


def _names(db: Session, s: Study) -> tuple[str | None, str | None]:
    assay = db.get(Assay, s.assay_id) if s.assay_id else None
    group = db.get(StudyGroup, s.group_id) if s.group_id else None
    return (assay.code if assay else None, group.code if group else None)


def _study_out(db: Session, s: Study, user: User) -> dict:
    assay_code, group_code = _names(db, s)
    runs = list(s.runs)
    return {
        "id": s.id,
        "code": s.code,
        "template": s.template_snapshot,
        "assay_id": s.assay_id,
        "assay_code": assay_code,
        "group_id": s.group_id,
        "group_code": group_code,
        "owner": s.owner,
        "planned_start": s.planned_start,
        "comment": s.comment,
        "parameters": s.parameters,
        "status": s.status,
        "version": s.version,
        "created_by": s.created_by,
        "created_at": s.created_at,
        "updated_at": s.updated_at,
        "runs": [{"id": r.id, **_run_dict(r)} for r in runs],
        "materials": [_material_out(db, m) for m in s.materials],
        "totals": design.determination_totals(runs).to_dict(),
        "totals_by_device_type": {k: v.to_dict() for k, v in design.totals_by_device_type(runs).items()},
        "issues": _issue_dicts(_issues(s)),
        "actions": _actions(s, user),
    }


def _check_refs(db: Session, assay_id: int | None, group_id: int | None) -> None:
    if assay_id is not None and db.get(Assay, assay_id) is None:
        raise HTTPException(422, "Test nicht gefunden")
    if group_id is not None and db.get(StudyGroup, group_id) is None:
        raise HTTPException(422, "Studiengruppe nicht gefunden")


def _check_owner(db: Session, owner: str) -> str:
    name = normalize_username(owner)
    user = db.scalar(select(User).where(User.username == name, User.active.is_(True)))
    if user is None:
        raise HTTPException(422, "Study Owner ist kein freigeschalteter Benutzer")
    return name


def _coerce_parameters(schema: list[dict], values: dict[str, Any]) -> dict[str, Any]:
    known = {p["key"]: p for p in schema}
    unknown = set(values) - set(known)
    if unknown:
        raise HTTPException(422, f"Unbekannte Parameter: {sorted(unknown)}")
    result: dict[str, Any] = {}
    for key, p in known.items():
        try:
            result[key] = design.coerce_param(p["datatype"], values.get(key), p.get("choices"))
        except ValueError as exc:
            raise HTTPException(422, f"Parameter {key}: {exc}") from exc
    return result


def _set_runs(s: Study, runs: list[RunIO]) -> None:
    s.runs.clear()
    s.runs.extend(StudyRun(position=i, **_run_dict(r)) for i, r in enumerate(runs))


def _material_out(db: Session, m: StudyMaterial) -> dict:
    art = db.get(Article, m.article_id)
    return {
        **_material_dict(m),
        "id": m.id,
        "article_no": art.article_no if art else "",
        "article_name": art.name if art else "",
    }


def _set_materials(db: Session, s: Study, materials: list[MaterialIO]) -> None:
    keys = [(m.article_id, m.device_type) for m in materials]
    if len(set(keys)) != len(keys):
        raise HTTPException(422, "Ein Artikel darf je Gerätetyp nur einmal vorkommen")
    ids = {m.article_id for m in materials}
    found = set(db.scalars(select(Article.id).where(Article.id.in_(ids))).all()) if ids else set()
    if ids - found:
        raise HTTPException(422, f"Unbekannte Artikel-IDs: {sorted(ids - found)}")
    s.materials.clear()
    s.materials.extend(StudyMaterial(position=i, **_material_dict(m)) for i, m in enumerate(materials))


def _store_version(db: Session, s: Study, actor: str, reason: str = "") -> None:
    db.add(StudyVersion(study_id=s.id, version=s.version, actor=actor, reason=reason, snapshot=design_snapshot(s)))


def _status_event(db: Session, s: Study, actor: str, frm: str | None, to: str, reason: str = "") -> None:
    db.add(
        StudyStatusEvent(
            study_id=s.id, actor=actor, from_status=frm, to_status=to, study_version=s.version, reason=reason
        )
    )


def _new_study(db: Session, actor: User, **fields) -> Study:
    s = Study(created_by=actor.username, status=StudyStatus.DRAFT.value, **fields)
    db.add(s)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Studien-ID existiert bereits") from exc
    return s


# --- Endpunkte -----------------------------------------------------------------


@router.get("")
def list_studies(
    status: str | None = None,
    group_id: int | None = None,
    owner: str | None = None,
    q: str | None = None,
    limit: int = Query(300, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require("RM-49")),
):
    stmt = (
        select(Study)
        .where(Study.deleted_at.is_(None))
        .order_by(Study.id.desc())
        .limit(limit)
        .options(selectinload(Study.runs), selectinload(Study.template))
    )
    if status:
        stmt = stmt.where(Study.status == status)
    if group_id is not None:
        stmt = stmt.where(Study.group_id == group_id)
    if owner:
        stmt = stmt.where(Study.owner == normalize_username(owner))
    if q:
        stmt = stmt.where(Study.code.ilike(f"%{q.strip()}%"))
    out = []
    for s in db.scalars(stmt):
        assay_code, group_code = _names(db, s)
        out.append(
            {
                "id": s.id,
                "code": s.code,
                "template_name": s.template_snapshot["name"],
                "assay_code": assay_code,
                "group_code": group_code,
                "owner": s.owner,
                "status": s.status,
                "planned_start": s.planned_start,
                "runs": len(s.runs),
                "determinations": design.determination_totals(s.runs).total,
                "version": s.version,
            }
        )
    return out


@router.post("", status_code=201)
def create_study(body: StudyCreate, db: Session = Depends(get_db), actor: User = Depends(require("RM-05"))):
    template = db.scalar(
        select(StudyTemplate).where(StudyTemplate.id == body.template_id).options(selectinload(StudyTemplate.parameters))
    )
    if template is None or not template.active:
        raise HTTPException(422, "Vorlage nicht gefunden oder inaktiv")
    _check_refs(db, body.assay_id, body.group_id)
    owner = actor.username
    if body.owner and normalize_username(body.owner) != actor.username:
        _forbid_unless("RM-07", actor)
        owner = _check_owner(db, body.owner)

    snap = _template_snapshot(template)
    params = {p["key"]: design.default_value(p) for p in snap["parameters"]}
    s = _new_study(
        db,
        actor,
        code=body.code,
        template_id=template.id,
        template_snapshot=snap,
        assay_id=body.assay_id,
        group_id=body.group_id,
        owner=owner,
        planned_start=body.planned_start,
        comment=body.comment,
        parameters=params,
    )
    _store_version(db, s, actor.username)
    _status_event(db, s, actor.username, None, s.status)
    audit.record(db, actor.username, "create", "study", s.id, new=design_snapshot(s))
    db.commit()
    return _study_out(db, _load(db, s.id), actor)


@router.get("/{study_id}")
def get_study(study_id: int, db: Session = Depends(get_db), user: User = Depends(require("RM-10"))):
    return _study_out(db, _load(db, study_id), user)


@router.get("/{study_id}/demand")
def get_demand(study_id: int, db: Session = Depends(get_db), _: User = Depends(require("RM-19"))):
    """Bedarf auf Basis des gespeicherten Designstands."""
    return demand_service.to_json(demand_service.compute(db, _load(db, study_id)))


@router.get("/{study_id}/material-proposal")
def material_proposal(study_id: int, db: Session = Depends(get_db), _: User = Depends(require("RM-19"))):
    """Hinterlegte Reagenzienkombinationen des Tests je Gerätetyp (URS-010); übernommen wird im Design."""
    s = _load(db, study_id)
    if s.assay_id is None:
        return []
    sets = db.scalars(
        select(AssaySet)
        .where(AssaySet.assay_id == s.assay_id, AssaySet.active.is_(True))
        .options(selectinload(AssaySet.items))
        .order_by(AssaySet.code)
    ).all()
    wanted = {r.device_type for r in s.runs if r.device_type}
    devices = sorted(wanted or {a.device_type for a in sets})
    articles = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({i.article_id for a in sets for i in a.items})))}
    return [
        {
            "device_type": d,
            "sets": [
                {
                    "code": a.code,
                    "items": [
                        {
                            "role": i.role,
                            "article_id": i.article_id,
                            "article_no": articles[i.article_id].article_no,
                            "article_name": articles[i.article_id].name,
                        }
                        for i in a.items
                    ],
                }
                for a in sets
                if a.device_type == d
            ],
        }
        for d in devices
    ]


@router.put("/{study_id}")
def update_study(
    study_id: int, body: StudyUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    s = _load(db, study_id)
    _forbid_unless(_edit_permission(s), user, s)
    _check_refs(db, body.assay_id, body.group_id)
    owner = _check_owner(db, body.owner)
    if owner != s.owner:
        _forbid_unless("RM-07", user, s)

    before = design_snapshot(s)
    s.assay_id = body.assay_id
    s.group_id = body.group_id
    s.owner = owner
    s.planned_start = body.planned_start
    s.comment = body.comment
    s.parameters = _coerce_parameters(s.template_snapshot["parameters"], body.parameters)
    _set_runs(s, body.runs)
    _set_materials(db, s, body.materials)
    db.flush()
    db.refresh(s)

    after = design_snapshot(s)
    if after == before:
        db.rollback()
        return _study_out(db, _load(db, study_id), user)
    if s.status != StudyStatus.DRAFT.value:
        issues = _issues(s)
        if issues:
            db.rollback()
            raise HTTPException(422, {"message": "Ein abgeschlossenes Design muss vollständig bleiben", "issues": _issue_dicts(issues)})
    s.version += 1
    s.updated_at = utcnow()
    _store_version(db, s, user.username, body.reason)
    audit.record(db, user.username, "update", "study", s.id, old=before, new=after, reason=body.reason)
    db.commit()
    return _study_out(db, _load(db, study_id), user)


@router.post("/{study_id}/status")
def change_status(
    study_id: int, body: StatusChange, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    s = _load(db, study_id)
    rm_id = MANUAL_TRANSITIONS.get((s.status, body.to.value))
    if rm_id is None:
        raise HTTPException(409, f"Übergang {s.status} -> {body.to.value} ist nicht möglich")
    _forbid_unless(rm_id, user, s)
    if not body.confirm:
        raise HTTPException(422, "Bestätigung erforderlich")
    if body.to is StudyStatus.DESIGN_DONE:
        issues = _issues(s)
        if issues:
            raise HTTPException(422, {"message": "Das Design ist unvollständig", "issues": _issue_dicts(issues)})

    old = s.status
    s.status = body.to.value
    s.updated_at = utcnow()
    _status_event(db, s, user.username, old, s.status, body.reason)
    audit.record(
        db, user.username, "status", "study", s.id,
        old={"status": old, "version": s.version}, new={"status": s.status, "version": s.version}, reason=body.reason,
    )
    db.commit()
    return _study_out(db, _load(db, study_id), user)


@router.post("/{study_id}/copy", status_code=201)
def copy_study(study_id: int, body: CopyBody, db: Session = Depends(get_db), user: User = Depends(require("RM-06"))):
    src = _load(db, study_id)
    s = _new_study(
        db,
        user,
        code=body.code,
        template_id=src.template_id,
        template_snapshot=src.template_snapshot,
        assay_id=src.assay_id,
        group_id=src.group_id,
        owner=user.username,
        planned_start=src.planned_start,
        comment=src.comment,
        parameters=dict(src.parameters),
    )
    s.runs.extend(StudyRun(position=i, **_run_dict(r)) for i, r in enumerate(src.runs))
    s.materials.extend(StudyMaterial(position=i, **_material_dict(m)) for i, m in enumerate(src.materials))
    db.flush()
    db.refresh(s)
    _store_version(db, s, user.username, f"Kopie von {src.code}")
    _status_event(db, s, user.username, None, s.status, f"Kopie von {src.code}")
    audit.record(db, user.username, "copy", "study", s.id, new=design_snapshot(s), reason=f"Kopie von {src.code}")
    db.commit()
    return _study_out(db, _load(db, s.id), user)


@router.delete("/{study_id}", status_code=204)
def delete_study(study_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Entfernt die Studie aus allen Ansichten; Datensatz, Versionen und Protokoll bleiben erhalten."""
    s = _load(db, study_id)
    _forbid_unless("RM-08" if s.status == StudyStatus.DRAFT.value else "RM-09", user, s)
    s.deleted_at = utcnow()
    audit.record(db, user.username, "delete", "study", s.id, old=design_snapshot(s) | {"status": s.status})
    db.commit()


@router.get("/{study_id}/versions")
def list_versions(study_id: int, db: Session = Depends(get_db), _: User = Depends(require("RM-13"))):
    _load(db, study_id)
    rows = db.scalars(select(StudyVersion).where(StudyVersion.study_id == study_id).order_by(StudyVersion.version.desc()))
    return [{"version": v.version, "ts": v.ts, "actor": v.actor, "reason": v.reason} for v in rows]


@router.get("/{study_id}/versions/{version}")
def get_version(study_id: int, version: int, db: Session = Depends(get_db), _: User = Depends(require("RM-13"))):
    v = db.scalar(select(StudyVersion).where(StudyVersion.study_id == study_id, StudyVersion.version == version))
    if v is None:
        raise HTTPException(404, "Version nicht gefunden")
    return {"version": v.version, "ts": v.ts, "actor": v.actor, "reason": v.reason, "snapshot": v.snapshot}


@router.get("/{study_id}/status-history")
def status_history(study_id: int, db: Session = Depends(get_db), _: User = Depends(require("RM-51"))):
    _load(db, study_id)
    rows = db.scalars(
        select(StudyStatusEvent).where(StudyStatusEvent.study_id == study_id).order_by(StudyStatusEvent.id.desc())
    )
    return [
        {
            "ts": e.ts,
            "actor": e.actor,
            "from": e.from_status,
            "to": e.to_status,
            "study_version": e.study_version,
            "trigger": e.trigger,
            "reason": e.reason,
        }
        for e in rows
    ]
