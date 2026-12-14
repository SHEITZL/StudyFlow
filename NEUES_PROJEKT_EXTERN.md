# Neues Projekt — extern entwickeln, hier betreiben

Für Entwicklung **außerhalb** des Servers VC07-TFSPAI1P, mit anderem
Benutzerkonto und eigener Maschine.

Ziel ist ein Repo, das sich hier ohne Codeänderung in Betrieb nehmen lässt:

```
git clone → D:\Programmierung\<Projekt>\ → venv + npm build → .env füllen
→ Port zuweisen → in start_all eintragen → läuft, auch nach einem Neustart
```

Alles, was dieses Ziel gefährdet, hat genau eine Ursache: **etwas
Umgebungsspezifisches steht im Code statt in der Konfiguration.** Wenn du nur
eine Regel aus diesem Dokument mitnimmst, dann diese.

Das interne Gegenstück mit allen Server-Details ist `NEUES_PROJEKT.md`.

---

## 1. Der Zielserver in Stichworten

| | |
|---|---|
| Host | `VC07-TFSPAI1P` (FQDN `vc07-tfspai1p.emea.thermo.com`), Windows Server 2025 |
| Projektwurzel | `D:\Programmierung\<Projekt>\` |
| Python | 3.12.8 (`C:\Python312`) und 3.13.11 — Zielversion **3.12 oder 3.13** |
| Node / npm | Node 24.13, npm 11.8 |
| Docker / WSL | **nicht vorhanden** — keine Container, kein `docker-compose` als Betriebsform |
| Prozessmodell | ein `uvicorn`-Prozess je App, gestartet aus `<Projekt>\start.bat` |
| Autostart | Aufgabenplanung → `start_all\start_all_boot.bat` → alle `start.bat` nacheinander |
| Ports | einer je Dienst aus dem Bereich 8000–8599, **wird hier vergeben** |
| Netz | Firewallregel „Interne Portfreigabe 8000 bis 8599" (Domain/Private) ist gesetzt |

Es gibt keinen Reverse-Proxy vor den Apps: das Python-Backend liefert das
gebaute React-Frontend selbst aus, unter **einem** Port.

---

## 2. Zugriff auf die bestehenden Dienste — nur über den Hostnamen

Zwei laufende APIs halten die Datenzugänge (SAP, QIMS, PCM, RAG, Knowledge
Graph, DOCAN). Baue nichts davon selbst nach. Von deiner Maschine aus erreichst
du sie im Firmennetz bzw. über VPN unter dem **Hostnamen**, nicht unter
`localhost`:

| Dienst | von außen | auf dem Server |
|---|---|---|
| ProductD Tools API | `http://vc07-tfspai1p:8001` | `http://localhost:8001` |
| DOCAN Facade API | `http://vc07-tfspai1p:8521` | `http://localhost:8521` |

Beide antworten auf `GET /health`; der maßgebliche Kontrakt ist jeweils
`GET /openapi.json`, dazu `GET /docs` (Swagger). Die Facade hat zusätzlich
`GET /readme` mit Fehlertabelle und Fallstricken.

**So, und nicht anders, in den Code:**

```python
import os
TOOLS_API_URL = os.environ.get("TOOLS_API_URL", "http://vc07-tfspai1p:8001")
DOCAN_API_URL = os.environ.get("DOCAN_API_URL", "http://vc07-tfspai1p:8521")
```

Damit läuft es bei dir sofort, und wir setzen beim Deploy nur die beiden
Variablen auf `localhost` — kürzere Wege, unabhängig von DNS. Ein hartkodiertes
`http://localhost:8001` dagegen funktioniert bei dir **nie** und wird still zu
einem Connection-Refused, das wie ein Bug in deiner App aussieht.

Drei Punkte dazu:

- **Die Facade schreibt gegen PROD-DOCAN.** Beim Entwickeln nur lesen
  (`GET /documents/...`); Import, Check-in, Lock und Freigabe-Workflows sind
  echte Änderungen am Produktivsystem.
- **Authentifizierung:** Die Tools-API (8001) braucht keine. Die Facade (8521)
  verlangt HTTP Basic mit **deinen eigenen** DOCAN-Zugangsdaten, bei jedem
  Request — sie werden durchgereicht und nirgends gespeichert. Also aus einer
  Env-Variablen oder Benutzereingabe lesen, niemals ins Repo.
- **Ohne Netz muss dein Code trotzdem laufen:** Timeouts setzen (`timeout=30`),
  Verbindungsfehler abfangen und verständlich melden, und Tests gegen
  aufgezeichnete Antworten (Fixtures) laufen lassen. Echte API-Aufrufe in Tests
  mit `@pytest.mark.integration` markieren, damit sie einzeln abwählbar sind.

---

## 3. Dein Benutzername ist hier ein anderer

Auf dem Server läuft alles unter einem anderen Konto — und beim Autostart
möglicherweise unter `SYSTEM`, also ganz ohne Benutzerprofil. Alles
Benutzerbezogene muss daher aus der Konfiguration kommen:

**Verboten im Code**

- Pfade mit Benutzernamen: `C:\Users\<name>\...`, `~/Documents/...`
- Laufwerksbuchstaben und gemappte Netzlaufwerke (`I:\...`) — beim Autostart
  gibt es keine Laufwerksverbindungen. Wenn Netzpfad, dann UNC:
  `\\SERVER\share\...`
- `getpass.getuser()` / `%USERNAME%` als Berechtigungsnachweis
- fest verdrahtete Kontonamen (`RSTORK`, dein eigener Login)
- Annahmen über `%APPDATA%`, `%USERPROFILE%`, OneDrive-Ordner

**Stattdessen**

```python
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent      # Projektwurzel
DATA_DIR = Path(os.environ.get("APP_DATA_DIR", BASE_DIR / "data"))
```

Wenn deine App weiß, *wer* sie bedient: baue einen Schalter
`AUTH_MODE=dev|prod` — `dev` nimmt einen konfigurierbaren Testbenutzer, `prod`
die Identität, die wir hier vor die App setzen. So macht es TD_Pflege; du kannst
dir das Muster ansehen, wenn du Zugriff aufs Repo bekommst.

**Secrets und Schlüssel:** Auf dem Server liegen API-Schlüssel in
Windows-Systemvariablen, **eine eigene je App**. Der Variablenname gehört
in die Konfiguration, nicht in den Code:

```python
KEY_VAR = os.environ.get("APP_LLM_KEY_VAR", "API_KEY_<PROJEKT>")
api_key = os.environ.get(KEY_VAR, "")
if not api_key:
    raise RuntimeError(f"Umgebungsvariable {KEY_VAR} ist nicht gesetzt")
```

Nie den Schlüssel selbst, seine Länge oder sein Präfix loggen. Bei dir setzt du
die Variable lokal in der Shell — für den Server sagst du uns nur den
Variablennamen, den Wert hinterlegen wir.

Falls du KI brauchst: **native OpenAI-API** (`from openai import OpenAI`), kein
Azure-Client, kein `api_version`. Die Stolperfallen (Tools + `reasoning_effort`,
`temperature`, `*-pro`-Modelle über die Responses-API) stehen in
`NEUES_PROJEKT.md`, Abschnitt 3 — lies das, bevor du LLM-Code schreibst; wir
schicken dir die Datei mit.

---

## 4. Technik-Vorgaben

Gleich wie intern, damit dein Projekt zum Rest passt:

- **Python** für Backend, Skripte, Datenzugriff. Bevorzugt **FastAPI + Uvicorn**.
- **Eigenes venv im Projektordner** (`venv\` oder `.venv\`), niemals ein
  geteiltes Environment. `requirements.txt` mit **gepinnten Versionen**.
- **React als Frontend** (Vite + TypeScript) in `frontend/`, Build nach
  `frontend/dist/`, ausgeliefert vom Python-Backend. Kein separater Dev-Server
  im Betrieb.
- Abweichungen nur nach Absprache, mit Begründung in der README.

Zwei Windows-Details, wenn du auf macOS oder Linux entwickelst:

- **Groß-/Kleinschreibung:** Importe und Dateinamen müssen exakt stimmen. Auf
  deinem Mac funktioniert `import Utils` bei einer Datei `utils.py` — hier auch,
  aber ein Linux-CI würde es zerlegen; halte es sauber.
- **Keine POSIX-Annahmen:** kein `/dev/null`, kein `os.fork`, keine
  Shell-Pipelines in `subprocess(..., shell=True)`, keine Signale außer
  `SIGINT`/`SIGTERM`. Pakete brauchen **Windows-Wheels** für Python 3.12/3.13 —
  nichts, was einen C-Compiler voraussetzt.

---

## 5. Was im Repo liegen muss

```
<Projekt>/
  backend/            FastAPI-App
  frontend/           React (Vite + TypeScript)
  requirements.txt    gepinnt
  .env.example        alle Variablen mit Kommentar, KEINE echten Werte
  .gitignore
  .gitattributes
  start.bat           Startskript für den Server (siehe 6)
  README.md           Zweck, Env-Variablen, benötigte Fremddienste, Port
```

**`.gitignore`** mindestens:

```
venv/
.venv/
node_modules/
frontend/dist/
__pycache__/
*.pyc
.env
*.log
data/
```

**`.gitattributes`** — nicht optional:

```
* text=auto
*.bat text eol=crlf
*.cmd text eol=crlf
*.ps1 text eol=crlf
```

Grund: `cmd.exe` merkt sich beim Ausführen von Batchdateien Byte-Positionen. Eine
`.bat` mit LF-Zeilenenden — was du von macOS/Linux automatisch produzierst —
springt nach einem `call :label` an die falsche Stelle: Aufrufe werden
übersprungen, Blöcke laufen doppelt, ohne Fehlermeldung. Das ist hier real
passiert und hat einen halben Tag gekostet.

**Nicht ins Repo:** Schlüssel, Passwörter, DOCAN-Zugangsdaten, Firmendokumente,
Kunden- oder Produktionsdaten, `venv/`, `node_modules/`, große Binärdateien.
Das Frontend-`dist/` bauen wir beim Deploy — Node ist hier vorhanden.

---

## 6. `start.bat` — dein Teil der Inbetriebnahme

Liefere sie mit, sie ist die Schnittstelle zu unserem Autostart. Sie wird auch
**ohne angemeldeten Benutzer, ohne sichtbares Fenster und ohne Tastatur**
ausgeführt. Daraus folgt:

- **kein `pause`, `set /p`, `choice` oder `timeout` vor dem Serverstart**
  (`timeout` bricht ohne Eingabe-Handle ab; zum Warten `ping -n 6 127.0.0.1 >nul`)
- **kein Setup im Startpfad**: kein `python -m venv`, `pip install`,
  `npm install`, `npm run build` — nur prüfen und mit klarer Meldung abbrechen
- **absoluter Interpreterpfad** `%~dp0venv\Scripts\python.exe`, nie `python` oder
  `py -3` aus dem PATH
- `cd /d "%~dp0"` als erste Zeile
- Bindung an **`0.0.0.0`** und an den Port aus einer Variablen
- CRLF-Zeilenenden (siehe `.gitattributes`)

```bat
@echo off
title <Projekt> (Port %APP_PORT%)
setlocal
cd /d "%~dp0"

if "%APP_PORT%"=="" set "APP_PORT=8530"
set "VENV_PY=%~dp0venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo [ERROR] venv fehlt: "%VENV_PY%"  - einmalig manuell anlegen.
    exit /b 1
)
if not exist "%~dp0frontend\dist\index.html" (
    echo [ERROR] frontend\dist fehlt - vor dem Start bauen: npm ci ^&^& npm run build
    exit /b 1
)

for /f "tokens=5" %%P in ('netstat -ano ^| findstr /c:"0.0.0.0:%APP_PORT%"') do (
    echo   Beende alte Instanz auf Port %APP_PORT% ^(PID %%P^) ...
    taskkill /F /PID %%P >nul 2>&1
)
ping -n 3 127.0.0.1 >nul 2>&1

cd /d "%~dp0backend"
echo Starte <Projekt> auf http://0.0.0.0:%APP_PORT% ...
"%VENV_PY%" -m uvicorn app.main:app --host 0.0.0.0 --port %APP_PORT%
```

**Den endgültigen Port vergeben wir**, nicht du: er muss zur zentralen
Portbelegung passen. Halte ihn deshalb über `APP_PORT` konfigurierbar; der
Default im Repo ist ein Platzhalter.

---

## 7. `.env.example` — die vollständige Liste

Jede Variable, die dein Code liest, gehört hier hinein, mit Kommentar und einem
gefahrlosen Beispielwert. Diese Datei ist beim Deploy unsere Arbeitsanweisung:

```ini
# Port, wird beim Deploy vergeben
APP_PORT=8530

# Bestehende Dienste. Auf dem Server: localhost, extern: vc07-tfspai1p
TOOLS_API_URL=http://vc07-tfspai1p:8001
DOCAN_API_URL=http://vc07-tfspai1p:8521

# DOCAN-Zugangsdaten des aufrufenden Benutzers - hier NIE echte Werte
DOCAN_USER=
DOCAN_PASSWORD=

# Name der Systemvariablen mit dem LLM-Schluessel (nicht der Schluessel selbst)
APP_LLM_KEY_VAR=API_KEY_<PROJEKT>

# Ablage ausserhalb des Repos, absolute Pfade erst auf dem Server
APP_DATA_DIR=./data

AUTH_MODE=dev
```

---

## 8. Was beim Übernehmen auf dem Server passiert

Zur Orientierung, welchen Aufwand dein Repo auf unserer Seite verursacht:

1. `git clone` nach `D:\Programmierung\<Projekt>\`
2. `python -m venv venv` + `pip install -r requirements.txt`
3. `npm ci` + `npm run build` in `frontend\`
4. `.env` aus `.env.example` füllen, Schlüssel als Systemvariable hinterlegen
5. Port vergeben und in der zentralen Portbelegung eintragen
6. `start.bat` prüfen: CRLF, Testlauf ohne Eingabe (`start.bat < NUL`)
7. Eintrag in `start_all.bat`, `check_status.bat`, `stop_all.bat`
8. Boot-Test

Schritte 5–8 sind unsere Sache. Alles, was uns bei 1–4 zum Editieren deines
Codes zwingt, ist ein Fehler in der Abgabe — genau das soll dieses Dokument
verhindern.

---

## 9. Abgabe-Checkliste

- [ ] Keine `localhost`-URLs im Code — alles über `TOOLS_API_URL` / `DOCAN_API_URL`
- [ ] Keine Benutzernamen, Home-Verzeichnisse, Laufwerksbuchstaben oder
      absoluten Pfade; Pfade relativ zu `Path(__file__)` oder aus Env
- [ ] Keine Secrets im Repo; Schlüssel nur über konfigurierbare Variablennamen
- [ ] `.env.example` vollständig, jede gelesene Variable dokumentiert
- [ ] `requirements.txt` gepinnt, alle Pakete mit Windows-Wheels für 3.12/3.13
- [ ] Frontend baut mit `npm ci && npm run build` auf Node 24 durch
- [ ] `.gitattributes` vorhanden, `start.bat` mit CRLF
- [ ] `start.bat` ohne Eingabe, ohne Setup, absoluter venv-Pfad, `0.0.0.0:%APP_PORT%`
- [ ] Port über `APP_PORT` konfigurierbar, Default als Platzhalter markiert
- [ ] Tests laufen ohne Serverzugang; Integrationstests markiert
- [ ] README: Zweck, Env-Variablen, benötigte Fremddienste, Startbefehl
- [ ] Ein Durchlauf auf einer frischen Kopie: klonen, venv, build, starten —
      ohne eine einzige Codeänderung
