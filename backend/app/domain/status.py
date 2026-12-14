"""Manuelle Statusübergänge. Weitere Übergänge (Bestellt, Reagenzien verfügbar, Durchführung, Abgeschlossen)
folgen mit den Bestell-, Bestands- und Archivfunktionen."""

from app.models.study import StudyStatus as S

MANUAL_TRANSITIONS: dict[tuple[str, str], str] = {
    (S.DRAFT.value, S.DESIGN_DONE.value): "RM-14",
    # Zurück in die Bearbeitung, solange keine Bestellung ausgelöst und kein Verbrauch gebucht wurde
    (S.DESIGN_DONE.value, S.DRAFT.value): "RM-14",
}
