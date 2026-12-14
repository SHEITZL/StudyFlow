"""Manuelle Statusübergänge der Studie (URS-038, 039, 043, 057, 058; Rollenmatrix RM-14, RM-44, RM-45).

Die Systemübergänge Bestellt und Reagenzien verfügbar folgen mit Bestellung und Bestand.
"""

from dataclasses import dataclass

from app.models.study import StudyStatus as S

BEFORE_START = (S.DESIGN_DONE.value, S.ORDERED.value, S.MATERIALS_AVAILABLE.value)


@dataclass(frozen=True)
class Transition:
    rm_id: str
    reason_required: bool = False  # begründeter vorzeitiger Abschluss
    start: bool = False  # Startbedingung der Vorlage prüfen
    close: bool = False  # archiviert und gibt Restbestand frei


MANUAL_TRANSITIONS: dict[tuple[str, str], Transition] = {
    (S.DRAFT.value, S.DESIGN_DONE.value): Transition("RM-14"),
    # Zurück in die Bearbeitung, solange keine Bestellung ausgelöst und kein Verbrauch gebucht wurde
    (S.DESIGN_DONE.value, S.DRAFT.value): Transition("RM-14"),
    **{(frm, S.RUNNING.value): Transition("RM-44", start=True) for frm in BEFORE_START},
    (S.RUNNING.value, S.DONE.value): Transition("RM-45", close=True),
    **{(frm, S.DONE.value): Transition("RM-45", reason_required=True, close=True) for frm in BEFORE_START},
}
