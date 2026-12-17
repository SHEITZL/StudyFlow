from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import actor_of, current_user, require
from app.auth.permissions import matrix_for
from app.db import get_db
from app.models.audit import AuditLog
from app.models.masterdata import StudyGroup
from app.models.user import Role, User, normalize_username
from app.services import audit

router = APIRouter(prefix="/api", tags=["auth"])


class UserOut(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    username: str
    display_name: str
    role: str
    active: bool
    group_id: int | None = None


class UserIn(BaseModel):
    username: str
    display_name: str = ""
    role: Role = Role.USER
    active: bool = True
    group_id: int | None = None


class UserPatch(BaseModel):
    display_name: str | None = None
    role: Role | None = None
    active: bool | None = None
    # None setzt die Standardgruppe zur?ck; nicht ?bergeben = unver?ndert
    group_id: int | None = None


def _check_group(db: Session, group_id: int | None) -> None:
    if group_id is not None and db.get(StudyGroup, group_id) is None:
        raise HTTPException(422, "Studiengruppe nicht gefunden")


class MeOut(BaseModel):
    user: UserOut
    permissions: dict[str, str]


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user)):
    return MeOut(user=UserOut.model_validate(user), permissions=matrix_for(actor_of(user)))


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require("RM-52"))):
    return db.scalars(select(User).order_by(User.username)).all()


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserIn, db: Session = Depends(get_db), actor: User = Depends(require("RM-52"))):
    username = normalize_username(body.username)
    if not username:
        raise HTTPException(422, "Benutzername fehlt")
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(409, "Benutzer existiert bereits")
    _check_group(db, body.group_id)
    user = User(
        username=username,
        display_name=body.display_name,
        role=body.role.value,
        active=body.active,
        group_id=body.group_id,
        created_by=actor.username,
    )
    db.add(user)
    db.flush()
    audit.record(db, actor.username, "create", "user", user.id, new=audit.snapshot(user))
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, body: UserPatch, db: Session = Depends(get_db), actor: User = Depends(require("RM-52"))
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Benutzer nicht gefunden")
    old = audit.snapshot(user)
    changes = body.model_dump(exclude_unset=True)
    if "role" in changes and changes["role"] is not None:
        changes["role"] = changes["role"].value
    # Der letzte aktive Admin/Superuser darf sich nicht selbst aussperren.
    demoting = changes.get("role") == Role.USER.value or changes.get("active") is False
    if demoting and user.role in _PRIVILEGED and user.active and _active_privileged(db) <= 1:
        raise HTTPException(409, "Der letzte aktive Administrator kann nicht herabgestuft oder deaktiviert werden")
    if "group_id" in changes:
        _check_group(db, changes["group_id"])
        user.group_id = changes.pop("group_id")
    for key, value in changes.items():
        if value is not None:
            setattr(user, key, value)
    audit.record(db, actor.username, "update", "user", user.id, old=old, new=audit.snapshot(user))
    db.commit()
    return user


_PRIVILEGED = (Role.ADMIN.value, Role.SUPERUSER.value)


def _active_privileged(db: Session) -> int:
    return len(db.scalars(select(User.id).where(User.role.in_(_PRIVILEGED), User.active.is_(True))).all())


class AuditOut(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    ts: str
    actor: str
    action: str
    entity_type: str
    entity_id: str
    old_value: dict | None
    new_value: dict | None
    reason: str


@router.get("/audit", response_model=list[AuditOut])
def list_audit(
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(require("RM-13")),
):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))
    if entity_type:
        q = q.where(AuditLog.entity_type == entity_type)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    return [
        AuditOut(
            id=r.id,
            ts=r.ts.isoformat(),
            actor=r.actor,
            action=r.action,
            entity_type=r.entity_type,
            entity_id=r.entity_id,
            old_value=r.old_value,
            new_value=r.new_value,
            reason=r.reason,
        )
        for r in db.scalars(q)
    ]
