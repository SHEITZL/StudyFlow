"""Rollen- und Aktionsmatrix OF-01 (Stand 0.4). Spalten: Admin/Superuser, StudyOwner, User.

J = Ja, N = Nein, B = Bedingt (erlaubt, Study Owner ist zu informieren).
"""

from dataclasses import dataclass
from enum import StrEnum

from app.models.user import Role


class Decision(StrEnum):
    YES = "yes"
    NO = "no"
    CONDITIONAL = "conditional"


_CODES = {"J": Decision.YES, "N": Decision.NO, "B": Decision.CONDITIONAL}

# id: (Aktion, Admin/Superuser, StudyOwner, User)
MATRIX: dict[str, tuple[str, str]] = {
    "RM-01": ("Studienvorlagen ansehen", "JJJ"),
    "RM-02": ("Studienvorlagen anlegen", "JNN"),
    "RM-03": ("Studienvorlagen ändern", "JNN"),
    "RM-04": ("Studienvorlagen löschen", "JNN"),
    "RM-05": ("Studie aus Vorlage anlegen", "JJJ"),
    "RM-06": ("Bestehende Studie kopieren", "JJJ"),
    "RM-07": ("Studiengruppe und Verantwortliche zuordnen", "JJJ"),
    "RM-08": ("Studienentwurf löschen", "JJJ"),
    "RM-09": ("Studie nach Entwurfsphase löschen", "JJJ"),
    "RM-10": ("Studiendesign und Parameter ansehen", "JJJ"),
    "RM-11": ("Studiendesign im Entwurf bearbeiten", "JJJ"),
    "RM-12": ("Abgeschlossenes Design nachträglich ändern", "JNN"),
    "RM-13": ("Frühere Versionen und Änderungsprotokoll einsehen", "JNN"),
    "RM-14": ("Studienstatus ändern / Design abschließen", "JJN"),
    "RM-15": ("Test- und Materialstammdaten ansehen", "JJJ"),
    "RM-16": ("Artikel und Reagenzien anlegen oder ändern", "JNN"),
    "RM-17": ("Test-Reagenzienkombinationen pflegen", "JNN"),
    "RM-18": ("Verbrauch, Einheiten und Lieferzeiten pflegen", "JNN"),
    "RM-19": ("Reagenzienvorschlag und berechneten Bedarf ansehen", "JJJ"),
    "RM-20": ("Reagenzien für eine Studie hinzufügen oder entfernen", "JJJ"),
    "RM-21": ("Lotanzahl, Buffer und ESD eingeben oder ändern", "JJJ"),
    "RM-22": ("Zusätzliche Einheiten je Bedingung / Zeitpunkt festlegen", "JJJ"),
    "RM-23": ("Bestelltermin und Zeitleiste einsehen", "JJJ"),
    "RM-24": ("Studien für Bedarfs- und Bestellübersicht auswählen", "JJJ"),
    "RM-25": ("Vorgeschlagene Gesamtmenge vor Bestellung anpassen", "JJJ"),
    "RM-26": ("Bestellmengen je geplantem Lot anpassen", "JJJ"),
    "RM-27": ("Bestellformular ausfüllen / Bestelldaten übernehmen", "JJJ"),
    "RM-28": ("Einzelbestellung auslösen", "JJJ"),
    "RM-29": ("Sammelbestellung auslösen", "JJJ"),
    "RM-30": ("Bestell-ID und Bestellstatus erfassen / ändern", "JJB"),
    "RM-31": ("Bereits ausgelöste Bestellung ändern", "JJB"),
    "RM-32": ("Nachbestellung anlegen", "JJB"),
    "RM-33": ("Lieferung erfassen und Lieferdaten eingeben", "JJJ"),
    "RM-34": ("Lieferung mehreren Bestellungen zuordnen", "JJJ"),
    "RM-35": ("Zuordnungsvorschläge bestätigen / korrigieren", "JJN"),
    "RM-36": ("Erfassten Wareneingang nachträglich korrigieren", "JJB"),
    "RM-37": ("Bestand und Lieferstatus einsehen", "JJJ"),
    "RM-38": ("Material einer Studie zuordnen", "JJJ"),
    "RM-39": ("Bestehende Materialzuordnung korrigieren", "JJJ"),
    "RM-40": ("Freigegebenen Restbestand anderer Studie zuordnen", "JJJ"),
    "RM-41": ("Ergebnisdatei hochladen und Studie zuordnen", "JJJ"),
    "RM-42": ("Erfassten Verbrauch einsehen", "JJJ"),
    "RM-43": ("Fehlerhaften Verbrauch korrigieren", "JJJ"),
    "RM-44": ("Studie auf Durchführung setzen", "JJN"),
    "RM-45": ("Studie als abgeschlossen markieren", "JJN"),
    "RM-46": ("Archivierte Studie innerhalb eines Jahres ansehen", "JJJ"),
    "RM-47": ("Archivierte Studie nach einem Jahr ansehen", "JNN"),
    "RM-48": ("Archivierte Studie wieder öffnen oder ändern", "JNN"),
    "RM-49": ("Studienübersicht einsehen und filtern", "JJJ"),
    "RM-50": ("Dashboard zu Bestellungen und Fortschritt einsehen", "JJJ"),
    "RM-51": ("Statushistorie und Zeitstempel einsehen", "JJJ"),
    "RM-52": ("Benutzerrollen und Berechtigungen verwalten", "JNN"),
}

_PRIVILEGED = {Role.ADMIN.value, Role.SUPERUSER.value}


@dataclass(frozen=True)
class Actor:
    username: str
    role: str

    @property
    def privileged(self) -> bool:
        return self.role in _PRIVILEGED


def decide(rm_id: str, actor: Actor, *, owner: str | None = None) -> Decision:
    """Wirksame Entscheidung der Matrix; `owner` ist der Study Owner des betroffenen Datensatzes."""
    _, codes = MATRIX[rm_id]
    if actor.privileged:
        column = 0
    elif owner is not None and owner == actor.username:
        column = 1
    else:
        column = 2
    return _CODES[codes[column]]


def is_allowed(rm_id: str, actor: Actor, *, owner: str | None = None) -> bool:
    return decide(rm_id, actor, owner=owner) is not Decision.NO


def matrix_for(actor: Actor) -> dict[str, str]:
    """Entscheidung je Aktion ohne Studienbezug (für die Oberfläche; die Prüfung bleibt serverseitig)."""
    return {rm_id: decide(rm_id, actor).value for rm_id in MATRIX}
