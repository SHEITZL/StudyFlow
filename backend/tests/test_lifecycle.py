from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db import utcnow
from app.domain.archive import is_visible, visible_until
from app.domain.templates import STANDARD_PARAMETERS
from app.models import Study
from tests.conftest import ADMIN, NORMAL

RUN = dict(
    run_id="R1", plan_lot="Lot 1", timepoint="T0", instrument="I1", device_type="Phadia 2.0",
    samples=10, sample_replicates=2, pos_controls=1, pos_replicates=2, neg_controls=1, neg_replicates=2,
    calib_curves=1, calib_points=6, calib_replicates=2, curve_controls=2, cc_replicates=2,
)
PARAMS = {"general_buffer_pct": 0, "sample_diluent_ul": 0, "rounding_level": "study", "round_to": "package"}


@pytest.fixture
def env(client):
    template = client.post("/api/templates", json={"name": "T", "parameters": STANDARD_PARAMETERS}).json()
    assay = client.post("/api/assays", json={"code": "70"}).json()
    group = client.post("/api/groups", json={"code": "VER"}).json()
    return dict(template=template, assay=assay, group=group)


def make_study(client, env, code="S1", headers=None, complete=True, **extra):
    h = headers or {}
    # Eigene IDs vergibt nur der Admin; er setzt den auftretenden Benutzer als Study Owner
    if "X-Dev-User" in h:
        extra.setdefault("owner", h["X-Dev-User"])
    s = client.post(
        "/api/studies",
        json={"code": code, "template_id": env["template"]["id"], "assay_id": env["assay"]["id"], "group_id": env["group"]["id"], **extra},
    ).json()
    if complete:
        body = dict(
            assay_id=env["assay"]["id"], group_id=env["group"]["id"], owner=s["owner"], planned_start="2027-03-01",
            parameters=PARAMS, runs=[RUN],
        )
        assert client.put(f"/api/studies/{s['id']}", json=body, headers=h).status_code == 200
    return s


def move(client, sid, to, headers=None, **body):
    return client.post(f"/api/studies/{sid}/status", json={"to": to, "confirm": True, **body}, headers=headers or {})


def get(client, sid, headers=None):
    return client.get(f"/api/studies/{sid}", headers=headers or {})


def start(client, env, **kw):
    s = make_study(client, env, **kw)
    assert move(client, s["id"], "design_done", kw.get("headers")).status_code == 200
    return s


# --- Statusfluss -----------------------------------------------------------------


def test_full_lifecycle_start_complete_archive(client, env):
    s = start(client, env)
    run = move(client, s["id"], "running")
    assert run.status_code == 200 and run.json()["status"] == "running"
    ready = run.json()["readiness"]
    assert (ready["condition"], ready["evaluated"], ready["has_requirements"], ready["ready"]) == ("full", True, False, True)

    done = move(client, s["id"], "done").json()
    assert done["status"] == "done" and done["archived_at"] is not None and done["archive_visible_until"] is not None
    history = client.get(f"/api/studies/{s['id']}/status-history").json()
    assert [(h["from"], h["to"]) for h in history] == [
        ("running", "done"), ("design_done", "running"), ("draft", "design_done"), (None, "draft"),
    ]


def test_manual_start_and_close_need_owner_or_privileged(client, env, user_headers):
    s = start(client, env)  # Owner ist der Admin
    stranger = user_headers
    assert move(client, s["id"], "running", stranger).status_code == 403
    assert move(client, s["id"], "running").status_code == 200
    assert move(client, s["id"], "done", stranger).status_code == 403

    own = start(client, env, code="OWN", headers=user_headers)
    assert move(client, own["id"], "running", user_headers).status_code == 200
    assert move(client, own["id"], "done", user_headers).status_code == 200


def test_manual_transitions_need_confirmation(client, env):
    s = start(client, env)
    r = client.post(f"/api/studies/{s['id']}/status", json={"to": "running"})
    assert r.status_code == 422 and get(client, s["id"]).json()["status"] == "design_done"


def test_early_close_needs_a_reason(client, env):
    s = start(client, env)
    assert move(client, s["id"], "done").status_code == 422
    assert move(client, s["id"], "done", reason="  ").status_code == 422
    done = move(client, s["id"], "done", reason="Studie abgebrochen")
    assert done.status_code == 200 and done.json()["status"] == "done"
    assert client.get(f"/api/studies/{s['id']}/status-history").json()[0]["reason"] == "Studie abgebrochen"


def test_invalid_transitions_are_rejected(client, env):
    d = make_study(client, env)
    assert move(client, d["id"], "running").status_code == 409  # Entwurf kann nicht direkt starten
    assert move(client, d["id"], "done", reason="x").status_code == 409
    s = start(client, env, code="S2")
    move(client, s["id"], "running")
    assert move(client, s["id"], "draft").status_code == 409
    assert move(client, s["id"], "design_done").status_code == 409


def test_actions_list_reason_requirement(client, env):
    s = start(client, env)
    acts = get(client, s["id"]).json()["actions"]
    by_target = {t["to"]: t["reason_required"] for t in acts["status_transitions"]}
    assert by_target == {"draft": False, "running": False, "done": True}
    assert acts["can_reopen"] is False


# --- Archiv und Wiederöffnung ------------------------------------------------------


def test_archive_visibility_rule():
    now = utcnow()
    archived = now - timedelta(days=100)
    assert is_visible(archived, False, now) and is_visible(None, False, now)
    old = now - timedelta(days=400)
    assert not is_visible(old, False, now) and is_visible(old, True, now)
    leap = visible_until(archived.replace(year=2028, month=2, day=29))
    assert (leap.year, leap.month, leap.day) == (2029, 2, 28)


def age_archive(client, sid, days):
    with client.app.state.session_factory() as db:
        study = db.scalar(select(Study).where(Study.id == sid))
        study.archived_at = utcnow() - timedelta(days=days)
        db.commit()


def test_expired_archive_is_only_visible_to_privileged_users_everywhere(client, env, user_headers):
    s = start(client, env)
    move(client, s["id"], "running")
    move(client, s["id"], "done")
    sid = s["id"]
    age_archive(client, sid, 100)
    assert get(client, sid, user_headers).status_code == 200
    assert [x["code"] for x in client.get("/api/studies", params={"archive": "archived"}, headers=user_headers).json()] == ["S1"]

    age_archive(client, sid, 400)
    assert get(client, sid, user_headers).status_code == 404
    for path in ("demand", "versions", "status-history", "material-proposal"):
        assert client.get(f"/api/studies/{sid}/{path}", headers=user_headers).status_code in (403, 404), path
    assert client.get(f"/api/studies/{sid}/versions/1", headers=user_headers).status_code in (403, 404)
    assert client.get("/api/studies", params={"archive": "all", "q": "S1"}, headers=user_headers).json() == []
    assert client.get("/api/studies/summary", params={"archive": "all"}, headers=user_headers).json()["studies"] == 0
    assert client.get("/api/studies/filter-options", params={"status": "done"}, headers=user_headers).json() == {
        "studies": [], "owners": [], "device_types": [],
    }
    assert client.get("/api/studies", params={"archive": "all", "study_id": sid}, headers=user_headers).json() == []
    assert client.delete(f"/api/studies/{sid}", headers=user_headers).status_code == 404
    assert client.post(f"/api/studies/{sid}/copy", json={"code": "C"}, headers=user_headers).status_code == 404

    assert get(client, sid).status_code == 200  # Admin sieht es weiterhin
    assert len(client.get("/api/studies", params={"archive": "archived"}).json()) == 1
    options = client.get("/api/studies/filter-options", params={"archive": "archived"}).json()
    assert [option["id"] for option in options["studies"]] == [sid]


def test_reopen_is_privileged_confirmed_and_needs_a_reason(client, env, user_headers):
    s = start(client, env, headers=user_headers)
    move(client, s["id"], "running", user_headers)
    move(client, s["id"], "done", user_headers)
    url = f"/api/studies/{s['id']}/reopen"

    assert client.post(url, json={"confirm": True, "reason": "x"}, headers=user_headers).status_code == 403
    assert client.post(url, json={"reason": "Nachmessung"}).status_code == 422  # ohne Bestätigung
    assert client.post(url, json={"confirm": True, "reason": " "}).status_code == 422
    assert get(client, s["id"], user_headers).json()["actions"]["can_reopen"] is False
    assert get(client, s["id"]).json()["actions"]["can_reopen"] is True

    reopened = client.post(url, json={"confirm": True, "reason": "Nachmessung nötig"}).json()
    assert reopened["status"] == "running" and reopened["archived_at"] is None
    hist = client.get(f"/api/studies/{s['id']}/status-history").json()[0]
    assert (hist["from"], hist["to"], hist["reason"]) == ("done", "running", "Nachmessung nötig")
    assert client.post(url, json={"confirm": True, "reason": "again"}).status_code == 409  # nicht mehr abgeschlossen
    # erneuter Abschluss archiviert wieder, mit neuer Frist
    assert move(client, s["id"], "done").json()["archived_at"] is not None


def test_reopen_after_early_close_returns_to_the_status_before(client, env):
    s = start(client, env)
    move(client, s["id"], "done", reason="nicht durchgeführt")
    r = client.post(f"/api/studies/{s['id']}/reopen", json={"confirm": True, "reason": "doch nötig"}).json()
    assert r["status"] == "design_done"


def test_reopen_is_audited(client, env):
    s = start(client, env)
    move(client, s["id"], "done", reason="x")
    client.post(f"/api/studies/{s['id']}/reopen", json={"confirm": True, "reason": "Grund"})
    entry = client.get("/api/audit", params={"entity_type": "study", "entity_id": s["id"]}).json()[0]
    assert entry["action"] == "reopen" and entry["reason"] == "Grund"


def test_archived_design_can_only_be_changed_by_privileged_users_with_a_reason(client, env, user_headers):
    s = start(client, env, headers=user_headers)
    move(client, s["id"], "running", user_headers)
    move(client, s["id"], "done", user_headers)
    body = dict(
        assay_id=env["assay"]["id"], group_id=env["group"]["id"], owner=s["owner"], planned_start="2027-03-01",
        parameters=PARAMS, runs=[RUN], comment="Korrektur",
    )
    assert client.put(f"/api/studies/{s['id']}", json=body, headers=user_headers).status_code == 403
    assert client.put(f"/api/studies/{s['id']}", json=body).status_code == 422  # Begründung fehlt
    ok = client.put(f"/api/studies/{s['id']}", json={**body, "reason": "Tippfehler"})
    assert ok.status_code == 200 and ok.json()["comment"] == "Korrektur"
    assert ok.json()["status"] == "done"  # Wiederöffnung ist eine eigene Aktion


# --- Filter und Kennzahlen -----------------------------------------------------------


def test_default_list_hides_archived_and_filters_combine(client, env):
    a = start(client, env, code="A")
    make_study(client, env, code="B", complete=False)
    move(client, a["id"], "running")
    move(client, a["id"], "done")
    codes = lambda **p: sorted(x["code"] for x in client.get("/api/studies", params=p).json())  # noqa: E731
    assert codes() == ["B"]
    assert codes(archive="archived") == ["A"]
    assert codes(archive="all") == ["A", "B"]
    assert codes(status="done") == ["A"]
    assert codes(archive="all", group_id=env["group"]["id"], assay_id=env["assay"]["id"]) == ["A", "B"]
    assert codes(archive="all", template_id=999) == []
    assert codes(archive="all", device_type="Phadia 2.0") == ["A"]  # nur A hat Runs
    assert codes(archive="all", start_from="2027-03-01", start_to="2027-03-31") == ["A"]
    assert codes(archive="all", start_from="2027-04-01") == []
    assert codes(archive="all", start_condition="full") == ["A", "B"]
    assert codes(archive="all", start_condition="per_run") == []


def test_summary_counts_follow_the_filter_selection(client, env):
    start(client, env, code="D1")
    r = start(client, env, code="R1")
    move(client, r["id"], "running")
    make_study(client, env, code="E1", complete=False)
    done = start(client, env, code="X1")
    move(client, done["id"], "done", reason="x")

    s = client.get("/api/studies/summary").json()
    assert (s["studies"], s["running"], s["ready_to_start"], s["archived"]) == (3, 1, 0, 0)
    assert s["by_status"]["draft"] == 1 and s["by_status"]["design_done"] == 1

    all_ = client.get("/api/studies/summary", params={"archive": "all"}).json()
    assert (all_["studies"], all_["archived"]) == (4, 1)
    assert client.get("/api/studies/summary", params={"q": "R1"}).json()["running"] == 1


def test_summary_is_available_to_plain_users(client, env, user_headers):
    make_study(client, env, complete=False)
    assert client.get("/api/studies/summary", headers=user_headers).json()["studies"] == 1


def test_study_filter_options_match_scope_and_selection_filters_list_and_summary(client, env, user_headers):
    a = start(client, env, code="A-1")
    b = make_study(client, env, code="A-10", headers=user_headers)
    options = client.get("/api/studies/filter-options", headers=user_headers).json()
    assert [(s["id"], s["code"], s["assay_code"]) for s in options["studies"]] == [
        (a["id"], "A-1", "70"), (b["id"], "A-10", "70"),
    ]
    assert set(options["owners"]) == {ADMIN.upper(), NORMAL.upper()}
    assert options["device_types"] == ["Phadia 2.0"]
    scoped = client.get("/api/studies/filter-options", params={"archive": "archived", "status": "draft"}).json()
    assert [s["id"] for s in scoped["studies"]] == [b["id"]] and scoped["owners"] == [NORMAL.upper()]

    params = {"study_id": a["id"], "owner": ADMIN, "device_type": "Phadia 2.0"}
    assert [s["id"] for s in client.get("/api/studies", params=params).json()] == [a["id"]]
    assert client.get("/api/studies/summary", params=params).json()["studies"] == 1
    params["owner"] = NORMAL
    assert client.get("/api/studies", params=params).json() == []
    assert client.get("/api/studies/summary", params=params).json()["studies"] == 0


def test_study_filter_rejects_invalid_values(client):
    assert client.get("/api/studies", params={"archive": "everything"}).status_code == 422
    assert client.get("/api/studies", params={"start_from": "01.03.2027"}).status_code == 422
