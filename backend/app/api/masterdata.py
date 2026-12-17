from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, PlainSerializer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth.deps import require
from app.db import get_db
from app.models.masterdata import (
    Article,
    Assay,
    AssaySet,
    AssaySetItem,
    ConsumptionRule,
    DeterminationType,
    ReagentRole,
    StudyGroup,
)
from app.models.user import User
from app.services import audit

router = APIRouter(prefix="/api", tags=["masterdata"])

Dec = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]
PosDec = Annotated[Dec, Field(gt=0)]
NonNegDec = Annotated[Dec, Field(ge=0)]  # 0 = Reagenz wird bei dieser Bestimmungsart bewusst nicht verbraucht


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _save(db: Session, actor: User, action: str, entity: str, obj: Any, old: dict | None = None) -> None:
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Eintrag verletzt eine Eindeutigkeits- oder Verweisregel") from exc
    audit.record(db, actor.username, action, entity, obj.id, old=old, new=audit.snapshot(obj))
    db.commit()


def _get_or_404(db: Session, model: type, obj_id: int, what: str):
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, f"{what} nicht gefunden")
    return obj


# --- Studiengruppen ---------------------------------------------------------


class GroupIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = ""
    active: bool = True


class GroupPatch(BaseModel):
    name: str | None = None
    active: bool | None = None


class GroupOut(_Out):
    id: int
    code: str
    name: str
    active: bool


@router.get("/groups", response_model=list[GroupOut])
def list_groups(db: Session = Depends(get_db), _: User = Depends(require("RM-15"))):
    return db.scalars(select(StudyGroup).order_by(StudyGroup.code)).all()


@router.post("/groups", response_model=GroupOut, status_code=201)
def create_group(body: GroupIn, db: Session = Depends(get_db), actor: User = Depends(require("RM-16"))):
    group = StudyGroup(**body.model_dump())
    db.add(group)
    _save(db, actor, "create", "study_group", group)
    return group


@router.patch("/groups/{group_id}", response_model=GroupOut)
def update_group(
    group_id: int, body: GroupPatch, db: Session = Depends(get_db), actor: User = Depends(require("RM-16"))
):
    group = _get_or_404(db, StudyGroup, group_id, "Gruppe")
    old = audit.snapshot(group)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(group, key, value)
    _save(db, actor, "update", "study_group", group, old)
    return group


# --- Artikel ----------------------------------------------------------------


class ArticleIn(BaseModel):
    article_no: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=300)
    category: str = ""
    platform: str = ""
    is_placeholder: bool = False
    is_semi_finished: bool = False
    dual_lot: bool = False
    consumption_unit: str = "Bestimmung"
    material_unit: str = ""
    package_unit: str = "Kit"
    consumption_per_material_unit: PosDec = Decimal(1)
    material_units_per_package: PosDec = Decimal(1)
    lead_time_days: int | None = Field(default=None, ge=0)
    notes: str = ""
    active: bool = True


class ArticlePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    category: str | None = None
    platform: str | None = None
    is_placeholder: bool | None = None
    is_semi_finished: bool | None = None
    dual_lot: bool | None = None
    consumption_unit: str | None = None
    material_unit: str | None = None
    package_unit: str | None = None
    consumption_per_material_unit: PosDec | None = None
    material_units_per_package: PosDec | None = None
    lead_time_days: int | None = Field(default=None, ge=0)
    notes: str | None = None
    active: bool | None = None


class ArticleOut(_Out):
    id: int
    article_no: str
    name: str
    category: str
    platform: str
    is_placeholder: bool
    is_semi_finished: bool
    dual_lot: bool
    consumption_unit: str
    material_unit: str
    package_unit: str
    consumption_per_material_unit: Dec
    material_units_per_package: Dec
    lead_time_days: int | None
    notes: str
    active: bool


@router.get("/articles", response_model=list[ArticleOut])
def list_articles(
    q: str | None = None,
    category: str | None = None,
    include_inactive: bool = False,
    limit: int = Query(500, le=2000),
    db: Session = Depends(get_db),
    _: User = Depends(require("RM-15")),
):
    stmt = select(Article).order_by(Article.article_no).limit(limit)
    if not include_inactive:
        stmt = stmt.where(Article.active.is_(True))
    if category:
        stmt = stmt.where(Article.category == category)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(Article.article_no.ilike(like) | Article.name.ilike(like))
    return db.scalars(stmt).all()


@router.post("/articles", response_model=ArticleOut, status_code=201)
def create_article(body: ArticleIn, db: Session = Depends(get_db), actor: User = Depends(require("RM-16"))):
    article = Article(**body.model_dump())
    db.add(article)
    _save(db, actor, "create", "article", article)
    return article


@router.patch("/articles/{article_id}", response_model=ArticleOut)
def update_article(
    article_id: int, body: ArticlePatch, db: Session = Depends(get_db), actor: User = Depends(require("RM-16"))
):
    article = _get_or_404(db, Article, article_id, "Artikel")
    old = audit.snapshot(article)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is None and key not in ("lead_time_days",):
            continue
        setattr(article, key, value)
    _save(db, actor, "update", "article", article, old)
    return article


# --- Tests (Assays) -----------------------------------------------------------


class AssayIn(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    name: str = ""
    active: bool = True


class AssayPatch(BaseModel):
    name: str | None = None
    active: bool | None = None


class AssayOut(_Out):
    id: int
    code: str
    name: str
    active: bool


@router.get("/assays", response_model=list[AssayOut])
def list_assays(db: Session = Depends(get_db), _: User = Depends(require("RM-15"))):
    return db.scalars(select(Assay).order_by(Assay.code)).all()


@router.post("/assays", response_model=AssayOut, status_code=201)
def create_assay(body: AssayIn, db: Session = Depends(get_db), actor: User = Depends(require("RM-17"))):
    assay = Assay(**body.model_dump())
    db.add(assay)
    _save(db, actor, "create", "assay", assay)
    return assay


@router.patch("/assays/{assay_id}", response_model=AssayOut)
def update_assay(
    assay_id: int, body: AssayPatch, db: Session = Depends(get_db), actor: User = Depends(require("RM-17"))
):
    assay = _get_or_404(db, Assay, assay_id, "Test")
    old = audit.snapshot(assay)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(assay, key, value)
    _save(db, actor, "update", "assay", assay, old)
    return assay


# --- Reagenzienkombinationen (Assay-Sets) ------------------------------------


class SetItemIO(BaseModel):
    role: ReagentRole
    article_id: int


class SetItemOut(BaseModel):
    role: str
    article_id: int
    article_no: str
    article_name: str


class AssaySetIn(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    assay_id: int
    device_type: str = ""
    active: bool = True
    items: list[SetItemIO] = []


class AssaySetPatch(BaseModel):
    device_type: str | None = None
    active: bool | None = None
    items: list[SetItemIO] | None = None
    reason: str = Field(min_length=1, max_length=1000)
    # Verbrauchswerte des ersetzten Artikels für den neuen Artikel übernehmen (fehlen sonst in der Bedarfsberechnung)
    copy_rules: bool = True


class RoleChange(BaseModel):
    role: ReagentRole
    old_article_id: int | None = None
    new_article_id: int | None = None


class AssaySetOut(BaseModel):
    id: int
    code: str
    assay_id: int
    assay_code: str
    device_type: str
    active: bool
    version: int
    items: list[SetItemOut]
    # Nur in der Antwort auf eine Änderung: geänderte Rollen für die Übernahme in laufende Studien
    changes: list[RoleChange] = []


def _set_out(s: AssaySet, changes: list[RoleChange] | None = None) -> AssaySetOut:
    return AssaySetOut(
        id=s.id,
        code=s.code,
        assay_id=s.assay_id,
        assay_code=s.assay.code,
        device_type=s.device_type,
        active=s.active,
        version=s.version,
        items=[
            SetItemOut(role=i.role, article_id=i.article_id, article_no=i.article.article_no, article_name=i.article.name)
            for i in s.items
        ],
        changes=changes or [],
    )


def role_changes(old: dict[str, int], new: dict[str, int]) -> list[RoleChange]:
    return [
        RoleChange(role=role, old_article_id=old.get(role), new_article_id=new.get(role))
        for role in sorted(set(old) | set(new))
        if old.get(role) != new.get(role)
    ]


def _copy_rules(db: Session, s: AssaySet, changes: list[RoleChange]) -> None:
    for ch in changes:
        if ch.old_article_id is None or ch.new_article_id is None:
            continue
        base = select(ConsumptionRule).where(ConsumptionRule.assay_id == s.assay_id, ConsumptionRule.device_type == s.device_type)
        existing = {r.determination_type for r in db.scalars(base.where(ConsumptionRule.article_id == ch.new_article_id))}
        for r in db.scalars(base.where(ConsumptionRule.article_id == ch.old_article_id)).all():
            if r.determination_type not in existing:
                db.add(ConsumptionRule(
                    assay_id=r.assay_id, device_type=r.device_type, article_id=ch.new_article_id,
                    determination_type=r.determination_type, amount_per_determination=r.amount_per_determination, unit=r.unit,
                ))


def _set_snapshot(s: AssaySet) -> dict:
    snap = audit.snapshot(s)
    snap["items"] = [{"role": i.role, "article_id": i.article_id} for i in s.items]
    return snap


def _replace_items(db: Session, s: AssaySet, items: list[SetItemIO]) -> None:
    if len({i.role for i in items}) != len(items):
        raise HTTPException(422, "Jede Rolle darf nur einmal vorkommen")
    ids = {i.article_id for i in items}
    found = set(db.scalars(select(Article.id).where(Article.id.in_(ids))).all()) if ids else set()
    if ids - found:
        raise HTTPException(422, f"Unbekannte Artikel-IDs: {sorted(ids - found)}")
    s.items.clear()
    db.flush()
    s.items.extend(AssaySetItem(role=i.role.value, article_id=i.article_id) for i in items)


def _load_set(db: Session, set_id: int) -> AssaySet:
    s = db.scalar(
        select(AssaySet)
        .where(AssaySet.id == set_id)
        .options(selectinload(AssaySet.items).selectinload(AssaySetItem.article), selectinload(AssaySet.assay))
    )
    if s is None:
        raise HTTPException(404, "Reagenzienkombination nicht gefunden")
    return s


@router.get("/device-types")
def list_device_types(db: Session = Depends(get_db), _: User = Depends(require("RM-15"))):
    """Gerätetypen aus den aktiven Reagenzienkombinationen; nur dafür findet die Bedarfsberechnung Reagenzien."""
    rows = db.execute(
        select(AssaySet.device_type, AssaySet.assay_id).where(AssaySet.active.is_(True), AssaySet.device_type != "")
    ).all()
    by_type: dict[str, set[int]] = {}
    for device, assay_id in rows:
        by_type.setdefault(device, set()).add(assay_id)
    return [{"device_type": d, "assay_ids": sorted(ids)} for d, ids in sorted(by_type.items())]


@router.get("/assay-sets", response_model=list[AssaySetOut])
def list_assay_sets(
    assay_id: int | None = None,
    device_type: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require("RM-15")),
):
    stmt = (
        select(AssaySet)
        .order_by(AssaySet.code)
        .options(selectinload(AssaySet.items).selectinload(AssaySetItem.article), selectinload(AssaySet.assay))
    )
    if assay_id is not None:
        stmt = stmt.where(AssaySet.assay_id == assay_id)
    if device_type:
        stmt = stmt.where(AssaySet.device_type == device_type)
    return [_set_out(s) for s in db.scalars(stmt)]


@router.post("/assay-sets", response_model=AssaySetOut, status_code=201)
def create_assay_set(body: AssaySetIn, db: Session = Depends(get_db), actor: User = Depends(require("RM-17"))):
    _get_or_404(db, Assay, body.assay_id, "Test")
    s = AssaySet(code=body.code, assay_id=body.assay_id, device_type=body.device_type, active=body.active)
    db.add(s)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Code existiert bereits") from exc
    _replace_items(db, s, body.items)
    db.flush()
    s = _load_set(db, s.id)
    audit.record(db, actor.username, "create", "assay_set", s.id, new=_set_snapshot(s))
    db.commit()
    return _set_out(s)


@router.patch("/assay-sets/{set_id}", response_model=AssaySetOut)
def update_assay_set(
    set_id: int, body: AssaySetPatch, db: Session = Depends(get_db), actor: User = Depends(require("RM-17"))
):
    s = _load_set(db, set_id)
    old = _set_snapshot(s)
    old_items = {i.role: i.article_id for i in s.items}
    data = body.model_dump(exclude_unset=True, exclude={"items", "reason", "copy_rules"})
    for key, value in data.items():
        if value is not None:
            setattr(s, key, value)
    if body.items is not None:
        _replace_items(db, s, body.items)
    db.flush()
    s = _load_set(db, s.id)
    changes = role_changes(old_items, {i.role: i.article_id for i in s.items})
    if body.copy_rules:
        _copy_rules(db, s, changes)
    new = _set_snapshot(s)
    if {k: v for k, v in new.items() if k != "version"} != {k: v for k, v in old.items() if k != "version"}:
        s.version += 1
        new = _set_snapshot(s)
        audit.record(db, actor.username, "update", "assay_set", s.id, old=old, new=new, reason=body.reason)
    db.commit()
    return _set_out(_load_set(db, s.id), changes)


# --- Verbrauchswerte ----------------------------------------------------------


class RuleIn(BaseModel):
    assay_id: int
    device_type: str = Field(min_length=1, max_length=50)
    article_id: int
    determination_type: DeterminationType
    amount_per_determination: NonNegDec
    unit: str = "Bestimmung"


class RulePatch(BaseModel):
    amount_per_determination: NonNegDec | None = None
    unit: str | None = None


class RuleOut(_Out):
    id: int
    assay_id: int
    device_type: str
    article_id: int
    determination_type: str
    amount_per_determination: Dec
    unit: str


@router.get("/consumption-rules", response_model=list[RuleOut])
def list_rules(
    assay_id: int | None = None,
    article_id: int | None = None,
    device_type: str | None = None,
    limit: int = Query(1000, le=5000),
    db: Session = Depends(get_db),
    _: User = Depends(require("RM-15")),
):
    stmt = select(ConsumptionRule).order_by(ConsumptionRule.id).limit(limit)
    if assay_id is not None:
        stmt = stmt.where(ConsumptionRule.assay_id == assay_id)
    if article_id is not None:
        stmt = stmt.where(ConsumptionRule.article_id == article_id)
    if device_type:
        stmt = stmt.where(ConsumptionRule.device_type == device_type)
    return db.scalars(stmt).all()


@router.post("/consumption-rules", response_model=RuleOut, status_code=201)
def create_rule(body: RuleIn, db: Session = Depends(get_db), actor: User = Depends(require("RM-18"))):
    _get_or_404(db, Assay, body.assay_id, "Test")
    _get_or_404(db, Article, body.article_id, "Artikel")
    rule = ConsumptionRule(**{**body.model_dump(), "determination_type": body.determination_type.value})
    db.add(rule)
    _save(db, actor, "create", "consumption_rule", rule)
    return rule


@router.patch("/consumption-rules/{rule_id}", response_model=RuleOut)
def update_rule(
    rule_id: int, body: RulePatch, db: Session = Depends(get_db), actor: User = Depends(require("RM-18"))
):
    rule = _get_or_404(db, ConsumptionRule, rule_id, "Verbrauchswert")
    old = audit.snapshot(rule)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(rule, key, value)
    _save(db, actor, "update", "consumption_rule", rule, old)
    return rule


@router.delete("/consumption-rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = Depends(get_db), actor: User = Depends(require("RM-18"))):
    rule = _get_or_404(db, ConsumptionRule, rule_id, "Verbrauchswert")
    audit.record(db, actor.username, "delete", "consumption_rule", rule.id, old=audit.snapshot(rule))
    db.delete(rule)
    db.commit()
