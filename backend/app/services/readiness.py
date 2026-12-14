"""Startbereitschaft und Abschlussprüfung einer Studie auf Basis von Bestand und Bestellungen."""

from sqlalchemy.orm import Session

from app.models.study import Study
from app.services import stock


def start_readiness(db: Session, study: Study) -> dict:
    return stock.evaluate(db, study)


def closing_blockers(db: Session, study: Study) -> list[dict]:
    return stock.closing_blockers(db, study)
