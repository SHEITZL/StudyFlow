from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.run_schema import RunIO
from app.auth.deps import require
from app.db import get_db
from app.domain.demand import ROUND_TO, SCOPES
from app.domain.design import REQUIRED_INT_RUN_FIELDS, coerce_param
from app.domain.study_code import suggest_prefix
from app.domain.templates import STANDARD_RUN_DEFAULTS
from app.models.study import ParamEffect, ParamType, StartCondition, StudyTemplate, TemplateParameter
from app.models.user import User
from app.services import audit

router = APIRouter(prefix="/api/templates", tags=["templates"])

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,49}$")]

_EFFECT_TYPES = {
    ParamEffect.GENERAL_BUFFER_PCT: ParamType.DECIMAL,
    ParamEffect.SAMPLE_DILUENT_UL: ParamType.DECIMAL,
    ParamEffect.ROUNDING_LEVEL: ParamType.CHOICE,
    ParamEffect.ROUND_TO: ParamType.CHOICE,
}

# Auswahlwerte, die die Bedarfsberechnung für diese Wirkungen versteht
_EFFECT_CHOICES = {
    ParamEffect.ROUNDING_LEVEL: SCOPES,
    ParamEffect.ROUND_TO: ROUND_TO,
}


class ParamIO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: Key
    label: str = Field(min_length=1, max_length=200)
    datatype: ParamType
    unit: str = ""
    default_value: str | None = None
    choices: list[str] | None = None
    effect: ParamEffect = ParamEffect.NONE


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    id_prefix: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{0,12}$")] = ""
    run_defaults: dict[str, Annotated[int, Field(ge=0, le=1_000_000)]] = Field(default_factory=lambda: dict(STANDARD_RUN_DEFAULTS))
    run_plan: list[RunIO] = Field(default_factory=list)
    description: str = ""
    start_condition: StartCondition = StartCondition.FULL
    active: bool = True
    parameters: list[ParamIO] = []


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    id_prefix: str
    run_defaults: dict[str, int]
    run_plan: list[RunIO]
    description: str
    start_condition: str
    version: int
    active: bool
    parameters: list[ParamIO]


def validate_parameters(params: list[ParamIO]) -> None:
    errors: list[str] = []
    keys = [p.key for p in params]
    if len(set(keys)) != len(keys):
        errors.append("Parameterschlüssel müssen eindeutig sein")
    effects = [p.effect for p in params if p.effect is not ParamEffect.NONE]
    if len(set(effects)) != len(effects):
        errors.append("Jede Rechenwirkung darf nur einem Parameter zugeordnet werden")
    for p in params:
        if p.datatype is ParamType.CHOICE and not p.choices:
            errors.append(f"{p.key}: Auswahlwerte fehlen")
        if p.datatype is not ParamType.CHOICE and p.choices:
            errors.append(f"{p.key}: Auswahlwerte nur beim Typ choice")
        if p.choices:
            if any(not c.strip() for c in p.choices):
                errors.append(f"{p.key}: leere Auswahlwerte")
            if len(set(p.choices)) != len(p.choices):
                errors.append(f"{p.key}: doppelte Auswahlwerte")
            allowed = _EFFECT_CHOICES.get(p.effect)
            if allowed is not None and (invalid := [c for c in p.choices if c not in allowed]):
                errors.append(f"{p.key}: Auswahlwerte {', '.join(invalid)} sind für {p.effect.value} nicht erlaubt")
        needed = _EFFECT_TYPES.get(p.effect)
        if needed and p.datatype is not needed:
            errors.append(f"{p.key}: Rechenwirkung {p.effect.value} erfordert den Typ {needed.value}")
        if p.default_value is not None:
            try:
                raw = p.default_value.strip().lower() in ("1", "true", "ja", "yes") if p.datatype is ParamType.BOOL else p.default_value
                coerce_param(p.datatype.value, raw, p.choices)
            except ValueError:
                errors.append(f"{p.key}: Standardwert passt nicht zum Typ")
    if errors:
        raise HTTPException(422, "; ".join(errors))


def snapshot_of(t: StudyTemplate) -> dict:
    snap = audit.snapshot(t)
    snap["parameters"] = [ParamIO.model_validate(p).model_dump(mode="json") for p in t.parameters]
    return snap


def _fill(t: StudyTemplate, body: TemplateIn) -> None:
    existing = {p.key: p for p in t.parameters}
    parameters = []
    for i, p in enumerate(body.parameters):
        parameter = existing.get(p.key) or TemplateParameter(key=p.key)
        parameter.label = p.label
        parameter.datatype = p.datatype.value
        parameter.unit = p.unit
        parameter.default_value = p.default_value
        parameter.choices = p.choices
        parameter.effect = p.effect.value
        parameter.position = i
        parameters.append(parameter)
    t.parameters = parameters


def _load(db: Session, template_id: int) -> StudyTemplate:
    t = db.scalar(
        select(StudyTemplate).where(StudyTemplate.id == template_id).options(selectinload(StudyTemplate.parameters))
    )
    if t is None:
        raise HTTPException(404, "Vorlage nicht gefunden")
    return t


def _check_run_defaults(defaults: dict[str, int]) -> None:
    unknown = sorted(set(defaults) - set(REQUIRED_INT_RUN_FIELDS))
    if unknown:
        raise HTTPException(422, f"Unbekannte Run-Felder für Standardwerte: {', '.join(unknown)}")


def _check_prefix(db: Session, prefix: str, template_id: int | None = None) -> None:
    if not prefix:
        return
    clash = db.scalar(select(StudyTemplate.name).where(StudyTemplate.id_prefix == prefix, StudyTemplate.id != (template_id or 0)))
    if clash:
        raise HTTPException(409, f"ID-Kürzel {prefix} wird bereits von der Vorlage {clash} verwendet")


@router.get("/suggest-prefix")
def suggest_prefix_for(name: str, db: Session = Depends(get_db), _: User = Depends(require("RM-01"))):
    taken = set(db.scalars(select(StudyTemplate.id_prefix).where(StudyTemplate.id_prefix != "")))
    return {"id_prefix": suggest_prefix(name, taken)}


@router.get("", response_model=list[TemplateOut])
def list_templates(include_inactive: bool = False, db: Session = Depends(get_db), _: User = Depends(require("RM-01"))):
    stmt = select(StudyTemplate).order_by(StudyTemplate.name).options(selectinload(StudyTemplate.parameters))
    if not include_inactive:
        stmt = stmt.where(StudyTemplate.active.is_(True))
    return db.scalars(stmt).all()


@router.get("/{template_id}", response_model=TemplateOut)
def get_template(template_id: int, db: Session = Depends(get_db), _: User = Depends(require("RM-01"))):
    return _load(db, template_id)


@router.post("", response_model=TemplateOut, status_code=201)
def create_template(body: TemplateIn, db: Session = Depends(get_db), actor: User = Depends(require("RM-02"))):
    validate_parameters(body.parameters)
    _check_run_defaults(body.run_defaults)
    _check_prefix(db, body.id_prefix)
    t = StudyTemplate(
        name=body.name,
        id_prefix=body.id_prefix,
        run_defaults=body.run_defaults,
        run_plan=[run.model_dump() for run in body.run_plan],
        description=body.description,
        start_condition=body.start_condition.value,
        active=body.active,
        created_by=actor.username,
    )
    _fill(t, body)
    db.add(t)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Vorlagenname existiert bereits") from exc
    audit.record(db, actor.username, "create", "study_template", t.id, new=snapshot_of(t))
    db.commit()
    return t


@router.put("/{template_id}", response_model=TemplateOut)
def update_template(
    template_id: int, body: TemplateIn, db: Session = Depends(get_db), actor: User = Depends(require("RM-03"))
):
    validate_parameters(body.parameters)
    t = _load(db, template_id)
    _check_run_defaults(body.run_defaults)
    _check_prefix(db, body.id_prefix, t.id)
    old = snapshot_of(t)
    t.name = body.name
    t.id_prefix = body.id_prefix
    t.run_defaults = body.run_defaults
    if "run_plan" in body.model_fields_set:
        t.run_plan = [run.model_dump() for run in body.run_plan]
    t.description = body.description
    t.start_condition = body.start_condition.value
    t.active = body.active
    t.version += 1
    _fill(t, body)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Vorlagenname existiert bereits") from exc
    audit.record(db, actor.username, "update", "study_template", t.id, old=old, new=snapshot_of(t))
    db.commit()
    return t


@router.delete("/{template_id}", status_code=204)
def delete_template(template_id: int, db: Session = Depends(get_db), actor: User = Depends(require("RM-04"))):
    """Löschen deaktiviert die Vorlage; bestehende Studien behalten ihren Vorlagenstand."""
    t = _load(db, template_id)
    old = snapshot_of(t)
    t.active = False
    audit.record(db, actor.username, "delete", "study_template", t.id, old=old, new=snapshot_of(t))
    db.commit()
