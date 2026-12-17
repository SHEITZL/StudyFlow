# StudyFlow

Studienplanung und Materialnachverfolgung. Anforderungen: `URS_StudyFlow.md` (liegt neben dem Repo, nicht darin).

Stand: Anmeldung und Rollenmatrix, Änderungsprotokoll, Stammdaten, Studienvorlagen, Studiendesign mit Versionen und
Status (Start, Abschluss, Archiv, Wiederöffnung), Materialbedarfsberechnung, Studien-Dashboard, Bestellungen
(Einzel- und Sammelbestellung, Nachbestellung, Export als GEFO0802-Formular und Positionsliste), Wareneingang
(FR-/UA-Chargen, Verfalls- und Bulk-Datum, Zuordnung zu Bestellpositionen), Bestand (Buchungsjournal mit Stornos,
Reservierung und Freigabe, Chargenbindung) und Materialdeckung (Startbedingung, Systemstatus "Material verfügbar").
Lieferformular (Excel-Export mit Formular-/Positionsnummern, Import mit Dublettenschutz, Prüf- und Zuordnungsdialog)
sind ebenfalls umgesetzt. Geräteimport (UniCAP-Ergebnisdatei, Verbrauchsbuchung je Einzelbestimmung mit Zuordnung zu
Studie, Run und Charge, Dublettenschutz, Korrektur durch Gegenbuchung) ist umgesetzt. Die Dashboards (Studien,
Bestellungen/Lieferungen, Materialbestand, gemeinsame Liste offener Importzuordnungen und eine Übersicht) sind
vorhanden. SAP-Datumsabfrage und Fortschritt je Run folgen.

## Aufbau

- `backend/` FastAPI, SQLAlchemy, SQLite (Datei in `APP_DATA_DIR`)
- `frontend/` React, Vite, TypeScript; `npm run build` erzeugt `frontend/dist`, das das Backend selbst ausliefert
- `start.bat` Startskript für den Server (ohne Eingabe, ohne Setup)

## Entwicklung

```bat
python -m venv venv
venv\Scripts\pip install -r requirements-dev.txt
cd backend && ..\venv\Scripts\python -m pytest
cd ..\frontend && npm ci && npm run build
```

Lokaler Start: `.env` aus `.env.example` kopieren, `start.bat` ausführen. Frontend-Entwicklung mit
`npm run dev` (Proxy auf `VITE_API_TARGET`, Standard `http://127.0.0.1:8530`).

Demo-Stammdaten aus der Tetris-Arbeitsmappe (Quelldatei nicht im Repo):

```bat
cd backend && ..\venv\Scripts\python scripts\seed_from_tetris.py --source <pfad.xlsx>
```

## Datenbank

SQLite; das Schema verwaltet Alembic (`backend/migrations`) und wird beim Start automatisch auf den neuesten Stand gebracht.
Neue Migration nach Modelländerung: `cd backend && ..\venv\Scripts\python -c "from alembic import command; from app.migrate import alembic_config; from app.config import get_settings; command.revision(alembic_config(get_settings().resolved_database_url), message='...', autogenerate=True)"`
(gegen eine auf dem aktuellen Stand migrierte Datenbank ausführen).

## Studien-ID

Das System vergibt die Studien-ID beim Anlegen und Kopieren als `<Vorlagenkürzel>-<Testkürzel>-<Nr.>` (z. B.
`PREC-Acp-001`); die Nummer läuft je Kombination aus Vorlage und Test und wird nie wiederverwendet. Das Kürzel wird je
Vorlage im Vorlagen-Editor gepflegt. Admins/Superuser dürfen beim Anlegen oder Kopieren eine eigene ID vergeben.

## Studiengruppen

Jeder Benutzer kann eine Standardgruppe haben (Pflege durch Admins in der Benutzerverwaltung, RM-52). Sie ist beim
Anlegen einer Studie vorausgewählt und filtert Übersicht und Studienliste vor; in der Übersicht lässt sich die Gruppe
wechseln (`/dashboard?group=<id>` bzw. `?group=all`). Bestand und offene Importzuordnungen zählen bei Gruppenfilter nur
Einträge mit Bezug zu Studien der Gruppe.

## Run-Eingabe

Run-Zeilen lassen sich kopieren (neue Run-ID, sonst gleiche Werte). Der Gerätetyp wird aus den Gerätetypen der aktiven
Reagenzienkombinationen gewählt (`GET /api/device-types`), damit die Bedarfsberechnung passende Reagenzien findet.
Neue Zeilen werden mit den Run-Standardwerten der Vorlage vorbelegt (Standard: 12 Kalibrierpunkte, 2 Replikate je
Punkt, 2 Replikate je Curve Control); bestehende Zeilen bleiben unverändert. Spaltenköpfe erklären ihre Felder beim
Darüberfahren.

## Reagenzienkombinationen

Alle Benutzer können die Kombinationen durchsuchen (Set, Test, Artikelnummer, Artikelname) und nach Test, Gerätetyp,
Rolle und Status filtern. Admins/Superuser (RM-17) bearbeiten sie mit Pflichtbegründung; jede Änderung erhöht die
Version. Studien enthalten eine Kopie der Reagenzien: Die Änderung wirkt sofort auf neue Materialvorschläge, laufende
Studien (Entwurf bis Durchführung) übernehmen sie nur nach ausdrücklicher Auswahl im Dialog „Betroffene laufende
Studien“ (neue Designversion mit Begründung). Bestellungen, Bestand und Verbrauch des alten Artikels bleiben
unverändert und werden dort als Hinweis angezeigt.

Der Reagenzienvorschlag einer Studie folgt dem Test im Formular, auch vor dem Speichern. Nach einem Testwechsel (z. B.
in einer kopierten Studie) stellt „Auf neuen Test umstellen“ die Reagenzien je Gerätetyp und Rolle auf eine
Kombination des neuen Tests um (Vorschau: ersetzen / hinzufügen / entfernen; manuell ergänzte Reagenzien bleiben).
Reagenzien aus Kombinationen eines anderen Tests erscheinen als nicht blockierender Hinweis der Studie.

## Bestellformular

Das verbindliche Formular GEFO0802 ist ein Firmendokument und liegt nicht im Repo. Die `.xls`-Vorlage kommt nach
`<APP_DATA_DIR>/templates/GEFO0802 Materialanforderung.xls` oder wird mit `ORDER_FORM_TEMPLATE` angegeben. Der Export
befüllt das Blatt "Bestellanforderung" (13 Positionen je Formular, mehrere Formulare als ZIP) und prüft vorher, ob das
Layout zur erwarteten Formularversion passt.

## Umgebungsvariablen

Siehe `.env.example`; jede vom Code gelesene Variable steht dort.

## Anmeldung

- `AUTH_MODE=dev`: fester Testbenutzer `DEV_USER`; mit dem Header `X-Dev-User` lässt sich der Benutzer zum Testen von Rollen wechseln.
- `AUTH_MODE=prod`: Das IIS-Gateway authentifiziert per Windows-Anmeldung und reicht die Identität als Header weiter
  (`AUTH_USER_HEADER`, optional `X-Remote-Display-Name`) zusammen mit dem gemeinsamen Geheimnis
  (`AUTH_SECRET_HEADER` = `AUTH_SHARED_SECRET`). Ohne gültiges Geheimnis antwortet die App mit 401; ohne
  `AUTH_SHARED_SECRET` startet sie im Produktivmodus nicht. Der App-Port darf nur vom Gateway erreichbar sein.
- Nur freigeschaltete Benutzer haben Zugang; Rollen vergibt ein Admin/Superuser (RM-52). `INITIAL_ADMINS` legt die ersten Administratoren an.
- Rechte folgen der Rollenmatrix OF-01 (`backend/app/auth/permissions.py`) und werden serverseitig geprüft.

## Fremddienste

Noch keine. Die ProductD-Tools-API und die DOCAN-Facade werden mit `TOOLS_API_URL` bzw. `DOCAN_API_URL` angebunden, sobald sie gebraucht werden.

## Port

`APP_PORT` (Platzhalter 8530; der endgültige Port wird beim Deploy vergeben).
