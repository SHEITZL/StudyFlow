import hmac

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.permissions import Actor, is_allowed
from app.config import Settings
from app.db import get_db
from app.models.user import User, normalize_username


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def resolve_identity(request: Request, settings: Settings) -> tuple[str, str]:
    """Liefert (Benutzername, Anzeigename) der verifizierten Identität oder wirft 401."""
    if settings.auth_mode == "dev":
        # Nur im Entwicklungsmodus: Benutzer per Header wechseln, um Rollen zu testen.
        name = request.headers.get("X-Dev-User") or settings.dev_user
        return name, settings.dev_user_display_name

    secret = request.headers.get(settings.auth_secret_header, "")
    if not settings.auth_shared_secret or not hmac.compare_digest(secret, settings.auth_shared_secret):
        raise HTTPException(status_code=401, detail="Identität nicht verifiziert")
    name = request.headers.get(settings.auth_user_header, "").strip()
    if not name:
        raise HTTPException(status_code=401, detail="Kein Benutzer übergeben")
    return name, request.headers.get("X-Remote-Display-Name", "")


def current_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> User:
    name, display_name = resolve_identity(request, settings)
    user = db.scalar(select(User).where(User.username == normalize_username(name)))
    if user is None or not user.active:
        raise HTTPException(status_code=403, detail="not_registered")
    if display_name and user.display_name != display_name:
        user.display_name = display_name
        db.commit()
    return user


def actor_of(user: User) -> Actor:
    return Actor(username=user.username, role=user.role)


def require(rm_id: str):
    """Abhängigkeit: erlaubt die Aktion nur gemäß Rollenmatrix (ohne Studienbezug)."""

    def dependency(user: User = Depends(current_user)) -> User:
        if not is_allowed(rm_id, actor_of(user)):
            raise HTTPException(status_code=403, detail=f"Aktion {rm_id} nicht erlaubt")
        return user

    return dependency
