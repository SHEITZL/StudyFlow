"""Übernahme einer geänderten Reagenzienkombination in laufende Studien.

Studien enthalten eine Kopie der Reagenzien; eine Änderung der Kombination wirkt deshalb nur auf neue Vorschläge.
Laufende Studien (Entwurf bis Durchführung) übernehmen sie nur auf ausdrückliche Auswahl mit Begründung.
Bestellungen, zugeordneter Bestand und gebuchter Verbrauch des alten Artikels bleiben unverändert und werden als
Konflikt angezeigt.
"""

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.masterdata import RoleChange, _load_set
from app.api.studies import design_snapshot, edit_permission, is_allowed_for, load_study, store_version
from app.auth.deps import require
from app.db import get_db, utcnow
from app.models.masterdata import AssaySet
from app.models.order import OrderLine
from app.models.stock import Batch
from app.models.study import Study, StudyMaterial, StudyStatus
from app.models.user import User
from app.services import audit, ordering, stock

router = APIRouter(prefix="/api/assay-sets", tags=["masterdata"])
study_router = APIRouter(prefix="/api/studies", tags=["studies"])

OPEN_STATES = tuple(s.value for s in StudyStatus if s is not StudyStatus.DONE)


class ChangesIn(BaseModel):
    changes: list[RoleChange] = Field(min_length=1)


class PropagateIn(ChangesIn):
    study_ids: list[int] = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=1000)


def _check_current(aset: AssaySet, changes: list[RoleChange]) -> None:
    """Die Änderungen müssen zum aktuellen Stand der Kombination passen."""
    current = {i.role: i.article_id for i in aset.items}
    for ch in changes:
        if ch.old_article_id == ch.new_article_id or current.get(ch.role.value) != ch.new_article_id:
            raise HTTPException(422, f"Änderung für {ch.role.value} entspricht nicht dem aktuellen Stand der Kombination")


def _applies(s: Study, device: str, ch: RoleChange) -> bool:
    same_role = [m for m in s.materials if m.device_type == device and m.role == ch.role.value]
    if ch.old_article_id is not None:
        return any(m.article_id == ch.old_article_id for m in same_role)
    # Neue Rolle: nur Studien, die die Kombination für diesen Gerätetyp nutzen und die Rolle noch nicht haben
    return not same_role and any(m.device_type == device for m in s.materials)


def _candidates(db: Session, aset: AssaySet, changes: list[RoleChange]) -> list[tuple[Study, list[RoleChange]]]:
    studies = db.scalars(
        select(Study)
        .where(Study.assay_id == aset.assay_id, Study.deleted_at.is_(None), Study.status.in_(OPEN_STATES))
        .options(selectinload(Study.materials))
        .order_by(Study.code)
    )
    out = []
    for s in studies:
        hits = [ch for ch in changes if _applies(s, aset.device_type, ch)]
        if hits:
            out.append((s, hits))
    return out


def _conflicts(db: Session, s: Study, device: str, old_ids: set[int]) -> dict:
    if not old_ids:
        return {"open_order_lines": 0, "assigned_units": 0.0, "consumed_units": 0.0}
    lines = db.scalars(
        select(OrderLine).where(OrderLine.study_id == s.id, OrderLine.article_id.in_(old_ids), OrderLine.device_type == device)
    ).all()
    progress = ordering.line_progress(db, list(lines))
    batches = set(db.scalars(select(Batch.id).where(Batch.article_id.in_(old_ids))))

    def total(amounts: dict[tuple, Decimal]) -> float:
        return float(sum((v for (b, _, _, dev), v in amounts.items() if b in batches and dev == device), Decimal(0)))

    return {
        "open_order_lines": sum(1 for ln in lines if progress[ln.id]["open"] > 0),
        "assigned_units": total(stock.assignment_map(db, study_ids=[s.id])),
        "consumed_units": total(stock.consumption_map(db, study_ids=[s.id])),
    }


@router.post("/{set_id}/impact")
def impact(set_id: int, body: ChangesIn, db: Session = Depends(get_db), user: User = Depends(require("RM-17"))):
    aset = _load_set(db, set_id)
    _check_current(aset, body.changes)
    return [
        {
            "study_id": s.id,
            "code": s.code,
            "status": s.status,
            "owner": s.owner,
            "roles": [ch.role.value for ch in hits],
            "conflicts": _conflicts(db, s, aset.device_type, {ch.old_article_id for ch in hits if ch.old_article_id}),
            "can_apply": is_allowed_for(edit_permission(s), user, s),
        }
        for s, hits in _candidates(db, aset, body.changes)
    ]


def _apply(s: Study, device: str, hits: list[RoleChange], source: str) -> None:
    for ch in hits:
        matching = [m for m in s.materials if m.device_type == device and m.role == ch.role.value and m.article_id == ch.old_article_id]
        if ch.old_article_id is None:
            s.materials.append(
                StudyMaterial(article_id=ch.new_article_id, role=ch.role.value, device_type=device, source=source, position=len(s.materials))
            )
        elif ch.new_article_id is None:
            for m in matching:
                s.materials.remove(m)
        else:
            for m in matching:
                m.article_id = ch.new_article_id


@router.post("/{set_id}/propagate")
def propagate(set_id: int, body: PropagateIn, db: Session = Depends(get_db), user: User = Depends(require("RM-17"))):
    aset = _load_set(db, set_id)
    _check_current(aset, body.changes)
    affected = {s.id: (s, hits) for s, hits in _candidates(db, aset, body.changes)}
    missing = [sid for sid in body.study_ids if sid not in affected]
    if missing:
        raise HTTPException(422, f"Studien sind nicht (mehr) betroffen: {missing}")
    reason = f"Reagenzienkombination {aset.code} v{aset.version}: {body.reason.strip()}"
    updated, owners = [], set()
    for sid in dict.fromkeys(body.study_ids):
        s, hits = affected[sid]
        if not is_allowed_for(edit_permission(s), user, s):
            raise HTTPException(403, f"Studie {s.code} darf nicht geändert werden")
        before = design_snapshot(s)
        _apply(s, aset.device_type, hits, f"Reagenzienkombination {aset.code} v{aset.version}")
        db.flush()
        db.refresh(s)
        s.version += 1
        s.updated_at = utcnow()
        store_version(db, s, user.username, reason)
        audit.record(db, user.username, "update", "study", s.id, old=before, new=design_snapshot(s), reason=reason)
        if s.status in stock.PRE_START:
            stock.refresh(db, s, user.username)
        updated.append(s.code)
        if s.owner and s.owner != user.username:
            owners.add(s.owner)
    db.commit()
    return {"updated": updated, "notify_owners": sorted(owners)}


class MaterialRef(BaseModel):
    device_type: str = ""
    article_id: int


class MaterialRefs(BaseModel):
    items: list[MaterialRef] = Field(min_length=1, max_length=200)


@study_router.post("/{study_id}/material-conflicts")
def material_conflicts(study_id: int, body: MaterialRefs, db: Session = Depends(get_db), user: User = Depends(require("RM-19"))):
    """Bestellungen, Bestand und Verbrauch je Reagenz, bevor es z. B. beim Testwechsel ersetzt oder entfernt wird."""
    s = load_study(db, study_id, user)
    return [
        {"device_type": i.device_type, "article_id": i.article_id, "conflicts": _conflicts(db, s, i.device_type, {i.article_id})}
        for i in body.items
    ]
