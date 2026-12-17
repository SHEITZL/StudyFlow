from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.stock import _check
from app.auth.deps import current_user
from app.db import get_db
from app.models.user import User
from app.services import open_assignments

router = APIRouter(prefix="/api/open-assignments", tags=["open-assignments"])


class Filter:
    def __init__(
        self,
        kind: Literal["delivery", "result"] | None = None,
        missing: str | None = Query(default=None, max_length=30),
        study_id: int | None = None,
        q: str | None = Query(default=None, max_length=100),
        date_from: date | None = None,
        date_to: date | None = None,
        group_id: int | None = None,
    ):
        self.kind, self.missing, self.study_id, self.q, self.date_from, self.date_to = kind, missing, study_id, q, date_from, date_to
        self.group_id = group_id


@router.get("")
def list_open(f: Filter = Depends(), db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Offene Zeilen beider Imports mit fehlender Angabe, UF-Bezug und Buchungsstand; Kennzahlen folgen den Filtern."""
    _check("RM-37", user)
    _check("RM-42", user)
    result = open_assignments.collect(
        db, kind=f.kind, missing=f.missing, study_id=f.study_id, q=f.q, date_from=f.date_from, date_to=f.date_to,
        group_id=f.group_id,
    )
    return {**result, "missing_types": open_assignments.MISSING_TYPES}
