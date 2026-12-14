from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.models.audit import AuditLog


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def snapshot(obj: Any) -> dict[str, Any]:
    return {c.name: _jsonable(getattr(obj, c.name)) for c in obj.__table__.columns}


def record(
    db: Session,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: Any,
    old: dict | None = None,
    new: dict | None = None,
    reason: str = "",
) -> None:
    """Fügt den Protokolleintrag der laufenden Transaktion hinzu; der Aufrufer committet."""
    db.add(
        AuditLog(
            actor=actor,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            old_value=old,
            new_value=new,
            reason=reason,
        )
    )
