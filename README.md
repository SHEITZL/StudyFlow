# StudyFlow

Studienplanung und Materialnachverfolgung. Die versionierten URS-Dokumente liegen im gemeinsamen Projektordner
neben dem Repository. Der Ordnername ist die kurze Git-Commit-ID des dokumentierten Code-Stands
(`git rev-parse --short=7 HEAD`). Diese README beschreibt die Bedienung im Stand des Repositories.

Stand: Anmeldung und Rollenmatrix, Änderungsprotokoll, Stammdaten, Studienvorlagen, Studiendesign mit Versionen und
Status (Start, Abschluss, Archiv, Wiederöffnung), Materialbedarfsberechnung, Studien-Dashboard, Bestellungen
(Einzel- und Sammelbestellung, Nachbestellung, Export als GEFO0802-Formular und Positionsliste), Wareneingang
(FR-/UA-Chargen, Verfalls- und Bulk-Datum, Zuordnung zu Bestellpositionen), Bestand (Buchungsjournal mit Stornos,
Reservierung und Freigabe, Chargenbindung) und Materialdeckung (Startbedingung, Systemstatus "Material verfügbar").
Lieferformular (Excel-Export mit Formular-/Positionsnummern, Import mit Dublettenschutz, Prüf- und Zuordnungsdialog)
sind ebenfalls umgesetzt. **Verbrauch buchen** (UniCAP-Ergebnisdatei, Verbrauchsbuchung je Einzelbestimmung mit Zuordnung zu
Studie, Run und Charge, Dublettenschutz, Korrektur durch Gegenbuchung) ist umgesetzt. Die Dashboards (Studien,
Bestellungen/Lieferungen, Materialbestand, gemeinsame Liste offener Importzuordnungen und eine Übersicht) sind
vorhanden. SAP-Datumsabfrage und Fortschritt je Run folgen.

## Navigation

**Übersicht**, **Studien** und **Bestellungen** sind direkt in der einzeiligen Kopfzeile erreichbar.

| Menü | Inhalt |
|---|---|
| **Material** | Wareneingang, Bestand, Verbrauch buchen und Offene Zuordnungen |
| **Stammdaten** | Vorlagen, Artikel und Reagenzienkombinationen |
| **Verwaltung** | Benutzer und Protokoll, je nach Berechtigung |
| **Profil** | Benutzername, Rolle und Sprachwahl |

Der Eintrag für die aktuelle Seite ist hervorgehoben. Auf schmalen Fenstern bündelt **Menü** die Direktlinks und
dieselben Gruppen. **Feedback** bleibt auf der rechten Seite der Kopfzeile direkt erreichbar.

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

## Studienliste und Archiv

Jeder Benutzer kann eine Standardgruppe haben (Pflege unter **Verwaltung → Benutzer**, RM-52). Sie ist beim
Anlegen einer Studie vorausgewählt und filtert Übersicht und Studienliste vor; in der Übersicht lässt sich die Gruppe
wechseln (`/dashboard?group=<id>` bzw. `?group=all`). Bestand und offene Importzuordnungen zählen bei Gruppenfilter nur
Einträge mit Bezug zu Studien der Gruppe.

In der Studienliste ist **Studien-ID / Test** ein durchsuchbares Auswahlfeld. Ein Treffer wählt genau eine Studie aus.
Für alle Studien eines Tests gibt es den separaten Filter **Test**. **Gerätetyp** und **Study Owner** sind ebenfalls
Auswahlfelder. Ihre Werte stammen aus den Studien, die im gewählten Status- oder Archivbereich sichtbar sind.
Die Auswahl filtert Studienliste und Kennzahlen gemeinsam. **Zurücksetzen** leert die Auswahl.

Archivierte Studien findest du unter **Studien** im Filter **Archiv → Archiv**. Ist bereits ein Status gewählt,
stelle **Status** zuerst auf **– alle –**. Für Studien aus allen Gruppen stelle auch **Gruppe** auf **– alle –**.
Ab einem Jahr nach der Archivierung bleibt die Studie für Admins und Superuser sichtbar.

## Studienansicht

Die Studienansicht hat fünf unabhängig aufklappbare Bereiche: **Studiendaten**, **Studiendesign**,
**Material und Bestand**, **Prüfung und Hinweise** sowie **Verlauf und Versionen**. Im Entwurf öffnen sich
Studiendaten und Studiendesign. Nach dem Designabschluss steht Material und Bestand im Vordergrund. Bei
abgeschlossenen Studien öffnet sich der Verlauf. Eingaben bleiben beim Einklappen verfügbar.

Studien-ID, Status und die verfügbaren Hauptaktionen stehen im Studienkopf. Vor Studienstart zeigt der Kopf auch
die Startbereitschaft. Offene Punkte führen direkt zu **Prüfung und Hinweise**. Der Zugriff auf Designversionen
richtet sich nach der Rollenmatrix.

## Run-Pläne in Vorlagen und Studien

Unter **Stammdaten → Vorlagen → Run-Plan (optional)** können Admins und Superuser Run-Gruppen hinterlegen.
Beim Anlegen einer Studie übernimmt StudyFlow den Plan mit seinen Einzelruns und der Gruppenzuordnung. Ein leerer
Run-Plan startet die Studie mit einer leeren Run-Liste. Bearbeite den übernommenen Plan unter **Studiendesign**.

- **Gemeinsames Design bearbeiten.** Ändere in der Gruppenzeile Proben, Kontrollen, Kalibration, Gerätetyp, Bedingung
  oder Plan-Lot für alle zugehörigen Runs. Beim Öffnen älterer Pläne fasst StudyFlow Zeilen mit übereinstimmenden
  Designwerten zusammen. Einzelruns können unterschiedliche Zeitpunkte, Instrumente und Messblöcke haben.
- **Anzahl ändern.** Bestätige die Eingabe mit Enter oder verlasse das Feld. Weitere Runs erhalten eigene Run-IDs.
  Unterschiedliche Zeitpunkte, Instrumente und Messblöcke werden bei neu hinzugefügten Runs zur Einzelplanung
  freigelassen. Beim Verkleinern entfallen die letzten Runs der Gruppe.
- **Einzelruns aufklappen.** Über den Pfeil siehst und bearbeitest du die Run-ID und die individuellen Planungsangaben.
  **Aus Gruppe lösen** macht den Run mit seinen bisherigen Angaben eigenständig. Danach lässt sich sein Design separat
  bearbeiten. **Kopieren** erzeugt einen eigenständigen Run mit neuer ID. Änderungen werden mit der Vorlage oder dem
  Studiendesign gespeichert.

**Run-Gruppe hinzufügen** übernimmt für den ersten Run die Standardwerte der Vorlage. Voreingestellt sind 12
Kalibrierpunkte, 2 Replikate je Kalibrierpunkt und 2 Replikate je Curve Control. Der Gerätetyp stammt aus den aktiven
Reagenzienkombinationen (`GET /api/device-types`). Die Bedarfsberechnung, die runweise Startprüfung und der Ergebnisimport
verwenden weiterhin die Einzelruns. Die gewählte Rundungsebene gilt auch für Runs in einer Gruppe.

Bei Precision Single-site mit etablierter Kalibration kannst du eine Gruppe für den Initiallauf und eine zweite Gruppe
für die 39 Folgeläufe mit Curve Control anlegen. Die Verteilung auf 20 Messtage wird je Einzelrun erfasst.

## Artikel anlegen

Unter **Stammdaten → Artikel → Neu** steht neben den folgenden elf Feldern ein ⓘ mit einer Beschreibung beim Darüberfahren:

- **Artikeldaten:** Artikelnummer, Name, Kategorie und Plattform.
- **Einheiten und Lieferzeit:** Materialeinheit, Bestimmungen je Einheit, Einheiten je Kit und Lieferzeit (Tage).
- **Checkboxen:** Platzhalter, Halbfertigware und FR-/UA-Lot.

Die Hilfen erscheinen beim Anlegen. Beim Bearbeiten und in der Artikeltabelle sind sie ausgeblendet.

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

## Bestellungen und Bestellformular

Die Spaltenköpfe in der Bestellübersicht, unter **Bedarf & Bestellung** und in den Bestelldetails zeigen beim
Überfahren mit der Maus Hinweise zu Mengen, Terminen und anderen Feldern. In der Bestellübersicht zeigen
**Angelegt** und **Versendet** das Datum als `yyyy-mm-dd`. Bei noch nicht versendeten Bestellungen bleibt das
Versanddatum leer.

Das verbindliche Formular GEFO0802 ist ein Firmendokument und liegt nicht im Repo. Die `.xls`-Vorlage kommt nach
`<APP_DATA_DIR>/templates/GEFO0802 Materialanforderung.xls` oder wird mit `ORDER_FORM_TEMPLATE` angegeben. Der Export
befüllt das Blatt "Bestellanforderung" (13 Positionen je Formular, mehrere Formulare als ZIP) und prüft vorher, ob das
Layout zur erwarteten Formularversion passt.

## Wareneingang und Teilmengen

1. Öffne **Material → Wareneingang → Wareneingang buchen**. Wähle den Artikel und erfasse Charge, Einheit und die tatsächlich
   gelieferte Gesamtmenge.
2. Unter **Zuordnung zu offenen Bestellpositionen** stehen die Bestellnummer, Studien-ID und offene Menge je
   Position. Trage in **Menge** ein, wie viel auf die jeweilige Position gebucht werden soll. Bei zehn gelieferten
   Flaschen kannst du zum Beispiel sechs Flaschen der Position von Studie A und vier der Position von Studie B
   zuordnen.
3. Klicke auf **Buchen**. Die gebuchten Teilmengen reduzieren die offenen Mengen der jeweiligen Bestellposition
   und werden den zugehörigen Studien zugeordnet. Ein nicht zugeordneter Rest geht als freier Bestand ein.

Die Teilmenge darf weder die offene Menge der jeweiligen Bestellposition noch in Summe die gelieferte Menge
überschreiten. Ist ein Mengenfeld im manuellen Wareneingang ausgegraut, prüfe, ob die gewählte Liefereinheit
mit der Bestelleinheit dieser Position übereinstimmt. Fehlt für eine Studie eine passende offene Position,
kannst du die Menge zunächst als freien Bestand buchen und anschließend für die Studie reservieren.

## Lieferformular importieren

Das Excel-Lieferformular wird für offene Positionen versendeter Bestellungen erzeugt. Der Operator ergänzt die
tatsächlichen Lieferdaten und öffnet die Datei unter **Material → Wareneingang → Ausgefülltes Lieferformular prüfen**.
Formular- und Positionsnummer stellen den Bezug zur Bestellung her. In der Vorschau lassen sich Angaben und
Zuordnungen prüfen. Admins und Superuser können die Teilmengen im Abschnitt **Zuordnung zu offenen
Bestellpositionen** bestätigen.

**Abbrechen** verwirft die Vorschau. Es entstehen keine Importzeilen, offenen Zuordnungen oder Bestandsbuchungen.
Dieselbe Datei kann erneut ausgewählt werden. **Import übernehmen** speichert die Zeilen zur weiteren Prüfung.
Gebucht wird anschließend über **Ausgewählte Zeilen buchen** oder **Alle bereiten Zeilen buchen**.

## Freien Bestand für eine Studie reservieren

Öffne eine Studie mit abgeschlossenem Design und klappe **Material und Bestand** auf. Zwischen **Materialbedarf**
und **Deckung durch Bestand** steht **Vorhandene Reagenzien für Studie reservieren**. Für jede Bedarfszeile mit
Fehlmenge siehst du die offene Bestellmenge, den verwendbaren freien Bestand und den Reservierungsvorschlag.

Über **Reservieren** wählst du eine passende Charge und die Menge. Artikel, Gerätetyp und Plan-Lot kommen aus
der Zeile. Die Auswahl berücksichtigt Chargenbindung und Verfall. Der Vorschlag zieht offene Bestellmengen ab.
Nach dem Bestätigen aktualisiert StudyFlow **Zugeordnet**, **Fehlt** und die Startbereitschaft. Offene Liefermengen
zählen zur Bestandsdeckung, sobald sie geliefert, gebucht und der Studie zugeordnet sind.

Alternativ kannst du unter **Material → Bestand** eine freie Charge öffnen und dort Studie, Plan-Lot, Gerätetyp und Menge
für die Reservierung angeben.

## Verbrauch buchen

Unter **Material → Verbrauch buchen** wird die UniCAP-Ergebnisdatei geladen. StudyFlow wertet die Einzelbestimmungen aus
`[RESULTS]` bis vor `[MEAN]` aus und prüft Test, Studie, Run, Charge, Verbrauchsregel und verfügbaren Bestand.
Die Datei wird beim Hochladen als Import gespeichert. Verbrauch entsteht erst durch die Buchung.

Mit **Alle offenen Zeilen auswählen** im Kopf der Ergebnistabelle markierst du alle offenen Zeilen, auch solche
mit fehlender Zuordnung. Gebuchte und bereits ignorierte Zeilen bleiben bei der Sammelauswahl außen vor.
Du kannst einzelne Zeilen abwählen. Die Schaltfläche **Ignorieren** zeigt die Anzahl der markierten offenen
Zeilen, etwa **12 Zeilen ignorieren**. Nach der Aktion aktualisiert sich die Tabelle, und die Auswahl wird geleert.

Ignorierte Zeilen bleiben im Import nachvollziehbar und lassen sich über **Wieder öffnen** erneut bearbeiten.
Bei bereits gebuchten Zeilen öffnet **Verbrauch zurückbuchen** die Zeile per Gegenbuchung zur Korrektur.
**Material → Offene Zuordnungen** bündelt offene Zeilen beider Importe und führt zur Bearbeitung in den jeweiligen Importdialog.

## Feedback geben

Ein Klick auf **Feedback** in der Kopfzeile öffnet ein Formular über der aktuellen Seite. Ungespeicherte Eingaben
auf dieser Seite bleiben beim Öffnen und Schließen des Formulars erhalten. Wähle **Fehler**,
**Verbesserungsvorschlag** oder **Frage** und beschreibe dein Anliegen. Der aktuelle Bereich ist vorausgefüllt.
Eine Studien-ID oder Bestellnummer kannst du bei Bedarf ergänzen.

Screenshots lassen sich mit **Strg+V**, per Drag-and-drop oder über **Bild hinzufügen** direkt zwischen
Textabschnitte setzen. Bis zu drei PNG- oder JPEG-Bilder mit jeweils bis zu 5 MB sind möglich.
Die Vorschau lässt sich vor dem Absenden entfernen. Erst beim Absenden werden Text und Bilder zusammen gespeichert.

Die Bestätigung enthält eine Referenz wie `FB-0001`. Über **Feedback → Meine Rückmeldungen** findest du deine Einträge,
ihren Status und die Antworten. Admins können **Alle Rückmeldungen** anzeigen, nach Kategorie und Status filtern,
kommentieren und den Status auf **Neu**, **In Prüfung**, **Geplant** oder **Erledigt** stellen. Die Bilder sind
für die Person sichtbar, die das Feedback abgegeben hat, sowie für Admins.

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
