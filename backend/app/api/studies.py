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
from app.domain import archive, design, study_code
from app.domain.demand import DEAD_VOLUME_SCOPES, SCOPES, WHOLE_UNIT_MODES
from app.domain.status import MANUAL_TRANSITIONS
from app.domain.templates import STANDARD_RUN_DEFAULTS
from app.models.masterdata import Article, Assay, AssaySet, AssaySetItem, ReagentRole, StudyGroup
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
from app.services import audit, demand as demand_service, stock
from app.services.readiness import closing_blockers, start_readiness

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
    lot_binding: dict[str, str] = {}


class StudyCreate(BaseModel):
    # Leer = systemvergebene ID; eine eigene ID dürfen nur Admin/Superuser setzen
    code: str = Field(default="", max_length=100)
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
    code: str = Field(default="", max_length=100)


class ReopenBody(BaseModel):
    confirm: bool = False
    reason: str = ""


class StudyFilter:
    """Gemeinsame Filter von Studienliste und Kennzahlen (URS-037, 042; Abschnitt 4.5.2)."""

    def __init__(
        self,
        status: str | None = None,
        group_id: int | None = None,
        owner: str | None = None,
        q: str | None = None,
        study_id: int | None = None,
        template_id: int | None = None,
        assay_id: int | None = None,
        device_type: str | None = None,
        archive: Literal["active", "archived", "all"] = "active",
        start_from: date | None = None,
        start_to: date | None = None,
        start_condition: Literal["full", "per_run"] | None = None,
        ready: bool | None = None,
        material_status: Literal["none", "ordered", "partial", "complete"] | None = None,
    ):
        self.status, self.group_id, self.owner, self.q = status, group_id, owner, q
        self.study_id = study_id
        self.template_id, self.assay_id, self.device_type = template_id, assay_id, device_type
        self.archive, self.start_from, self.start_to = archive, start_from, start_to
        self.start_condition, self.ready, self.material_status = start_condition, ready, material_status


# --- Hilfsfunktionen -----------------------------------------------------------


def _template_snapshot(t: StudyTemplate) -> dict:
    return {
        "id": t.id,
        "name": t.name,
        "version": t.version,
        "start_condition": t.start_condition,
        "run_defaults": dict(t.run_defaults or {}),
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
    "lot_binding",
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


def _load(db: Session, study_id: int, user: User) -> Study:
    s = db.scalar(
        select(Study)
        .where(Study.id == study_id, Study.deleted_at.is_(None))
        .options(selectinload(Study.runs), selectinload(Study.materials), selectinload(Study.template))
    )
    # Abgelaufene Archive sind auch im direkten Zugriff nicht sichtbar (URS-040, RM-47)
    if s is None or not archive.is_visible(s.archived_at, actor_of(user).privileged, utcnow()):
        raise HTTPException(404, "Studie nicht gefunden")
    return s


load_study = _load  # gemeinsam genutzt von Bestellungen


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
    if s.status == StudyStatus.DRAFT.value:
        return "RM-11"
    return "RM-48" if s.status == StudyStatus.DONE.value else "RM-12"


def _allowed(rm_id: str, user: User, s: Study | None = None) -> bool:
    return decide(rm_id, actor_of(user), owner=s.owner if s else None) is not Decision.NO


def _forbid_unless(rm_id: str, user: User, s: Study | None = None) -> None:
    if not _allowed(rm_id, user, s):
        raise HTTPException(403, f"Aktion {rm_id} nicht erlaubt")


def _issue_dicts(issues: list[design.Issue]) -> list[dict]:
    return [{"code": i.code, "ref": i.ref, "field": i.field} for i in issues]


def _actions(s: Study, user: User) -> dict:
    transitions = [
        {"to": to, "reason_required": t.reason_required}
        for (frm, to), t in MANUAL_TRANSITIONS.items()
        if frm == s.status and _allowed(t.rm_id, user, s)
    ]
    return {
        "can_edit": _allowed(_edit_permission(s), user, s),
        "can_delete": _allowed("RM-08" if s.status == StudyStatus.DRAFT.value else "RM-09", user, s),
        "can_copy": _allowed("RM-06", user, s),
        "can_reopen": s.status == StudyStatus.DONE.value and _allowed("RM-48", user, s),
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
        # Vorlagenstände vor Einführung der Run-Standardwerte erhalten die Standardvorbelegung
        "template": {"run_defaults": STANDARD_RUN_DEFAULTS, **s.template_snapshot},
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
        "archived_at": s.archived_at,
        "archive_visible_until": archive.visible_until(s.archived_at) if s.archived_at else None,
        "readiness": stock.to_json(start_readiness(db, s)),
        "material_status": s.material_status,
        "start_ready": s.start_ready,
        "runs": [{"id": r.id, **_run_dict(r)} for r in runs],
        "materials": [_material_out(db, m) for m in s.materials],
        "totals": design.determination_totals(runs).to_dict(),
        "totals_by_device_type": {k: v.to_dict() for k, v in design.totals_by_device_type(runs).items()},
        "issues": _issue_dicts(_issues(s)),
        "warnings": _issue_dicts(_material_warnings(db, s)),
        "closing_blockers": closing_blockers(db, s) if s.status == StudyStatus.RUNNING.value else [],
        "actions": _actions(s, user),
    }


def _material_warnings(db: Session, s: Study) -> list[design.Issue]:
    """Nicht blockierend: Reagenzien aus Kombinationen anderer Tests, z. B. nach Testwechsel einer kopierten Studie."""
    if s.assay_id is None or not s.materials:
        return []
    rows = db.execute(
        select(AssaySet.assay_id, AssaySet.device_type, AssaySetItem.article_id)
        .join(AssaySetItem, AssaySetItem.assay_set_id == AssaySet.id)
        .where(AssaySet.active.is_(True), AssaySetItem.article_id.in_({m.article_id for m in s.materials}))
    ).all()
    own = {(dev, art) for assay, dev, art in rows if assay == s.assay_id}
    foreign = {(dev, art) for assay, dev, art in rows if assay != s.assay_id}
    out = []
    for m in s.materials:
        key = (m.device_type, m.article_id)
        if key in foreign and key not in own:
            art = db.get(Article, m.article_id)
            out.append(design.Issue("material.other_assay", f"{art.article_no if art else m.article_id} ({m.device_type})"))
    return out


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


# gemeinsam genutzt von der Übernahme geänderter Reagenzienkombinationen
store_version = _store_version
edit_permission = _edit_permission
is_allowed_for = _allowed


def _study_code(db: Session, actor: User, manual: str, template: StudyTemplate, assay_id: int | None) -> str:
    manual = manual.strip()
    if manual:
        if not actor_of(actor).privileged:
            raise HTTPException(403, "Eine eigene Studien-ID dürfen nur Admins/Superuser vergeben")
        return manual
    assay = db.get(Assay, assay_id) if assay_id else None
    if assay is None:
        raise HTTPException(422, "Für die Studien-ID wird ein Test benötigt")
    try:
        return study_code.next_code(template.id_prefix, assay.code, db.scalars(select(Study.code)))
    except study_code.CodeError as exc:
        raise HTTPException(422, str(exc)) from exc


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


def _filtered(db: Session, user: User, f: StudyFilter) -> list[Study]:
    stmt = (
        select(Study)
        .where(Study.deleted_at.is_(None))
        .order_by(Study.id.desc())
        .options(selectinload(Study.runs), selectinload(Study.template))
    )
    if f.status:
        stmt = stmt.where(Study.status == f.status)
    elif f.archive == "active":
        stmt = stmt.where(Study.status != StudyStatus.DONE.value)
    elif f.archive == "archived":
        stmt = stmt.where(Study.status == StudyStatus.DONE.value)
    if f.ready:
        stmt = stmt.where(Study.start_ready.is_(True))
    if f.material_status:
        stmt = stmt.where(Study.material_status == f.material_status)
    if f.study_id is not None:
        stmt = stmt.where(Study.id == f.study_id)
    if f.group_id is not None:
        stmt = stmt.where(Study.group_id == f.group_id)
    if f.template_id is not None:
        stmt = stmt.where(Study.template_id == f.template_id)
    if f.assay_id is not None:
        stmt = stmt.where(Study.assay_id == f.assay_id)
    if f.owner:
        stmt = stmt.where(Study.owner == normalize_username(f.owner))
    if f.q:
        like = f"%{f.q.strip()}%"
        stmt = stmt.where(Study.code.ilike(like) | Study.assay_id.in_(select(Assay.id).where(Assay.code.ilike(like) | Assay.name.ilike(like))))
    if f.device_type:
        stmt = stmt.where(Study.runs.any(StudyRun.device_type == f.device_type))
    if f.start_from:
        stmt = stmt.where(Study.planned_start >= f.start_from)
    if f.start_to:
        stmt = stmt.where(Study.planned_start <= f.start_to)
    privileged, now = actor_of(user).privileged, utcnow()
    studies = [s for s in db.scalars(stmt) if archive.is_visible(s.archived_at, privileged, now)]
    if f.start_condition:
        studies = [s for s in studies if s.template_snapshot["start_condition"] == f.start_condition]
    return studies


@router.get("")
def list_studies(
    f: StudyFilter = Depends(),
    limit: int = Query(300, le=1000),
    db: Session = Depends(get_db),
    user: User = Depends(require("RM-49")),
):
    out = []
    for s in _filtered(db, user, f)[:limit]:
        assay_code, group_code = _names(db, s)
        out.append(
            {
                "id": s.id,
                "code": s.code,
                "template_name": s.template_snapshot["name"],
                "start_condition": s.template_snapshot["start_condition"],
                "assay_code": assay_code,
                "group_code": group_code,
                "owner": s.owner,
                "status": s.status,
                "material_status": s.material_status,
                "start_ready": s.start_ready,
                "planned_start": s.planned_start,
                "archived_at": s.archived_at,
                "runs": len(s.runs),
                "determinations": design.determination_totals(s.runs).total,
                "version": s.version,
            }
        )
    return out


@router.get("/summary")
def study_summary(f: StudyFilter = Depends(), db: Session = Depends(get_db), user: User = Depends(require("RM-50"))):
    """Kennzahlen der aktuellen Filterauswahl; startbereit = Reagenzien verfügbar (Startbedingung der Vorlage erfüllt)."""
    studies = _filtered(db, user, f)
    count = lambda status: sum(1 for s in studies if s.status == status)  # noqa: E731
    return {
        "studies": len(studies),
        "ready_to_start": sum(1 for s in studies if s.start_ready and s.status in stock.PRE_START),
        "running": count(StudyStatus.RUNNING.value),
        "archived": count(StudyStatus.DONE.value),
        "by_status": {st.value: count(st.value) for st in StudyStatus},
    }


@router.get("/filter-options")
def study_filter_options(
    status: StudyStatus | None = None,
    archive: Literal["active", "archived", "all"] = "active",
    db: Session = Depends(get_db),
    user: User = Depends(require("RM-49")),
):
    """Auswahlwerte aus sichtbaren Studien im gewählten Status- und Archivbereich."""
    studies = _filtered(db, user, StudyFilter(status=status.value if status else None, archive=archive))
    assay_ids = {study.assay_id for study in studies if study.assay_id is not None}
    assays = {assay.id: assay for assay in db.scalars(select(Assay).where(Assay.id.in_(assay_ids)))}
    options = []
    for study in sorted(studies, key=lambda s: s.code.casefold()):
        assay = assays.get(study.assay_id)
        options.append({
            "id": study.id, "code": study.code,
            "assay_code": assay.code if assay else None, "assay_name": assay.name if assay else None,
        })
    return {
        "studies": options,
        "owners": sorted({study.owner for study in studies if study.owner}, key=str.casefold),
        "device_types": sorted({run.device_type for study in studies for run in study.runs if run.device_type.strip()}, key=str.casefold),
    }


@router.get("/next-code")
def preview_code(
    template_id: int, assay_id: int, db: Session = Depends(get_db), actor: User = Depends(require("RM-05"))
):
    """Vorschau der ID, die beim Anlegen vergeben würde (verbindlich ist erst die Vergabe beim Speichern)."""
    template = db.get(StudyTemplate, template_id)
    if template is None:
        raise HTTPException(404, "Vorlage nicht gefunden")
    return {"code": _study_code(db, actor, "", template, assay_id)}


@router.post("", status_code=201)
def create_study(body: StudyCreate, db: Session = Depends(get_db), actor: User = Depends(require("RM-05"))):
    template = db.scalar(
        select(StudyTemplate).where(StudyTemplate.id == body.template_id).options(selectinload(StudyTemplate.parameters))
    )
    if template is None or not template.active:
        raise HTTPException(422, "Vorlage nicht gefunden oder inaktiv")
    _check_refs(db, body.assay_id, body.group_id)
    code = _study_code(db, actor, body.code, template, body.assay_id)
    owner = actor.username
    if body.owner and normalize_username(body.owner) != actor.username:
        _forbid_unless("RM-07", actor)
        owner = _check_owner(db, body.owner)

    snap = _template_snapshot(template)
    params = {p["key"]: design.default_value(p) for p in snap["parameters"]}
    s = _new_study(
        db,
        actor,
        code=code,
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
    return _study_out(db, _load(db, s.id, actor), actor)


@router.get("/{study_id}")
def get_study(study_id: int, db: Session = Depends(get_db), user: User = Depends(require("RM-10"))):
    return _study_out(db, _load(db, study_id, user), user)


@router.get("/{study_id}/demand")
def get_demand(study_id: int, db: Session = Depends(get_db), user: User = Depends(require("RM-19"))):
    """Bedarf auf Basis des gespeicherten Designstands."""
    return demand_service.to_json(demand_service.compute(db, _load(db, study_id, user)))


@router.get("/{study_id}/material-proposal")
def material_proposal(
    study_id: int,
    assay_id: int | None = None,
    device_types: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require("RM-19")),
):
    """Hinterlegte Reagenzienkombinationen des Tests je Gerätetyp (URS-010); übernommen wird im Design.

    `assay_id` und `device_types` (kommagetrennt) erlauben den Vorschlag für noch nicht gespeicherte Formularwerte.
    """
    s = _load(db, study_id, user)
    assay_id = assay_id if assay_id is not None else s.assay_id
    if assay_id is None:
        return []
    sets = db.scalars(
        select(AssaySet)
        .where(AssaySet.assay_id == assay_id, AssaySet.active.is_(True))
        .options(selectinload(AssaySet.items))
        .order_by(AssaySet.code)
    ).all()
    wanted = {d.strip() for d in device_types.split(",") if d.strip()} if device_types is not None else {r.device_type for r in s.runs if r.device_type}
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
    s = _load(db, study_id, user)
    _forbid_unless(_edit_permission(s), user, s)
    if s.status == StudyStatus.DONE.value and not body.reason.strip():
        raise HTTPException(422, "Für Änderungen an einer archivierten Studie ist eine Begründung erforderlich")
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
        return _study_out(db, _load(db, study_id, user), user)
    if s.status != StudyStatus.DRAFT.value:
        issues = _issues(s)
        if issues:
            db.rollback()
            raise HTTPException(422, {"message": "Ein abgeschlossenes Design muss vollständig bleiben", "issues": _issue_dicts(issues)})
    s.version += 1
    s.updated_at = utcnow()
    _store_version(db, s, user.username, body.reason)
    audit.record(db, user.username, "update", "study", s.id, old=before, new=after, reason=body.reason)
    if s.status in stock.PRE_START:
        stock.refresh(db, s, user.username)
    db.commit()
    return _study_out(db, _load(db, study_id, user), user)


@router.get("/{study_id}/readiness")
def get_readiness(study_id: int, db: Session = Depends(get_db), user: User = Depends(require("RM-10"))):
    """Deckung des Bedarfs durch zugeordneten Bestand und Startbereitschaft nach Startbedingung (URS-057)."""
    return stock.to_json(start_readiness(db, _load(db, study_id, user)))


@router.post("/{study_id}/status")
def change_status(
    study_id: int, body: StatusChange, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    s = _load(db, study_id, user)
    transition = MANUAL_TRANSITIONS.get((s.status, body.to.value))
    if transition is None:
        raise HTTPException(409, f"Übergang {s.status} -> {body.to.value} ist nicht möglich")
    _forbid_unless(transition.rm_id, user, s)
    if not body.confirm:
        raise HTTPException(422, "Bestätigung erforderlich")
    if transition.reason_required and not body.reason.strip():
        raise HTTPException(422, "Für den vorzeitigen Abschluss ist eine Begründung erforderlich")
    if body.to is StudyStatus.DESIGN_DONE:
        issues = _issues(s)
        if issues:
            raise HTTPException(422, {"message": "Das Design ist unvollständig", "issues": _issue_dicts(issues)})
    if transition.start:
        readiness = start_readiness(db, s)
        if not readiness["ready"]:
            raise HTTPException(
                409,
                {"message": "Die Startbedingung der Vorlage ist nicht erfüllt", "readiness": stock.to_json(readiness)},
            )
    if transition.close:
        blockers = closing_blockers(db, s)
        if blockers:
            raise HTTPException(409, {"message": "Der Abschluss ist noch nicht möglich", "blockers": blockers})

    old = s.status
    s.status = body.to.value
    s.updated_at = utcnow()
    if transition.close:
        s.archived_at = utcnow()
    _status_event(db, s, user.username, old, s.status, body.reason)
    audit.record(
        db, user.username, "status", "study", s.id,
        old={"status": old, "version": s.version}, new={"status": s.status, "version": s.version}, reason=body.reason,
    )
    if transition.close:
        # Unverbrauchter zugeordneter Restbestand wird frei und ist für andere Studien reservierbar (URS-043)
        for m in stock.release_study(db, s, user.username, "Studienabschluss"):
            audit.record(db, user.username, "release", "batch", m.batch_id, new={"study": s.code, "units": float(-m.delta_assigned)}, reason="Studienabschluss")
        s.start_ready = False
    elif s.status in stock.PRE_START:
        stock.refresh(db, s, user.username)
    db.commit()
    return _study_out(db, _load(db, study_id, user), user)


@router.post("/{study_id}/reopen")
def reopen_study(
    study_id: int, body: ReopenBody, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    """Begründete Wiedereröffnung einer archivierten Studie (nur Admin/Superuser). Freigegebener Bestand wird nicht zurückreserviert."""
    s = _load(db, study_id, user)
    if s.status != StudyStatus.DONE.value:
        raise HTTPException(409, "Nur abgeschlossene Studien können wiedereröffnet werden")
    _forbid_unless("RM-48", user, s)
    if not body.confirm:
        raise HTTPException(422, "Bestätigung erforderlich")
    if not body.reason.strip():
        raise HTTPException(422, "Begründung erforderlich")

    closing = db.scalar(
        select(StudyStatusEvent)
        .where(StudyStatusEvent.study_id == s.id, StudyStatusEvent.to_status == StudyStatus.DONE.value)
        .order_by(StudyStatusEvent.id.desc())
    )
    target = (closing.from_status if closing and closing.from_status else StudyStatus.DESIGN_DONE.value)
    s.status = target
    s.archived_at = None
    s.updated_at = utcnow()
    _status_event(db, s, user.username, StudyStatus.DONE.value, target, body.reason)
    audit.record(
        db, user.username, "reopen", "study", s.id,
        old={"status": StudyStatus.DONE.value, "version": s.version}, new={"status": target, "version": s.version},
        reason=body.reason,
    )
    db.commit()
    return _study_out(db, _load(db, study_id, user), user)


@router.post("/{study_id}/copy", status_code=201)
def copy_study(study_id: int, body: CopyBody, db: Session = Depends(get_db), user: User = Depends(require("RM-06"))):
    src = _load(db, study_id, user)
    s = _new_study(
        db,
        user,
        code=_study_code(db, user, body.code, src.template, src.assay_id),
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
    return _study_out(db, _load(db, s.id, user), user)


@router.delete("/{study_id}", status_code=204)
def delete_study(study_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Entfernt die Studie aus allen Ansichten; Datensatz, Versionen und Protokoll bleiben erhalten."""
    s = _load(db, study_id, user)
    _forbid_unless("RM-08" if s.status == StudyStatus.DRAFT.value else "RM-09", user, s)
    s.deleted_at = utcnow()
    audit.record(db, user.username, "delete", "study", s.id, old=design_snapshot(s) | {"status": s.status})
    db.commit()


@router.get("/{study_id}/versions")
def list_versions(study_id: int, db: Session = Depends(get_db), user: User = Depends(require("RM-13"))):
    _load(db, study_id, user)
    rows = db.scalars(select(StudyVersion).where(StudyVersion.study_id == study_id).order_by(StudyVersion.version.desc()))
    return [{"version": v.version, "ts": v.ts, "actor": v.actor, "reason": v.reason} for v in rows]


@router.get("/{study_id}/versions/{version}")
def get_version(study_id: int, version: int, db: Session = Depends(get_db), user: User = Depends(require("RM-13"))):
    _load(db, study_id, user)
    v = db.scalar(select(StudyVersion).where(StudyVersion.study_id == study_id, StudyVersion.version == version))
    if v is None:
        raise HTTPException(404, "Version nicht gefunden")
    return {"version": v.version, "ts": v.ts, "actor": v.actor, "reason": v.reason, "snapshot": v.snapshot}


@router.get("/{study_id}/status-history")
def status_history(study_id: int, db: Session = Depends(get_db), user: User = Depends(require("RM-51"))):
    _load(db, study_id, user)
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
