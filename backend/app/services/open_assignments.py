"""Gemeinsame Liste offener Importzuordnungen aus Lieferformular- und Ergebnisdatei-Importen (URS-041, Abschnitt 4.5.2)."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.delivery_import import DeliveryImport, DeliveryImportRow, RowStatus
from app.models.result_import import ResultImport
from app.models.study import Study
from app.services import delivery_import as deliveries, result_import as results

KINDS = ("delivery", "result")
# Fehlende Zuordnungsart je Hinweiscode der beiden Importe
CATEGORIES = {
    "article_missing": "article", "article_unknown": "article", "article_mismatch": "article",
    "position_unknown": "position", "duplicate_position": "position", "already_booked": "duplicate",
    "quantity_missing": "data", "quantity_invalid": "data", "unit_missing": "data", "unit_mismatch": "data",
    "lot_missing": "data", "dual_lot_not_applicable": "data", "delivered_on_missing": "data", "date_invalid": "data",
    "expiry_missing": "data",
    "allocation_unconfirmed": "allocation", "allocation_invalid": "allocation", "allocation_exceeds_open": "allocation",
    "allocation_exceeds_delivery": "allocation",
    "study_missing": "study", "study_not_eligible": "study", "assay_missing": "study",
    "run_missing": "run", "test_unmapped": "test", "test_other_assay": "test", "type_unmapped": "type",
    "rule_missing": "rule", "no_materials": "rule", "lot_unknown": "lot", "lot_unresolved": "lot", "lot_binding": "lot",
}
MISSING_TYPES = sorted(set(CATEGORIES.values()))


def _delivery_items(db: Session) -> list[dict]:
    out = []
    for imp in db.scalars(select(DeliveryImport).order_by(DeliveryImport.id.desc())):
        for row in imp.rows:
            if row.status != RowStatus.OPEN:
                continue
            ev = deliveries.evaluate_row(db, row)
            study = db.get(Study, ev.order_line.study_id) if ev.order_line is not None else None
            d = row.data
            value = " · ".join(x for x in (ev.article.article_no if ev.article else d.get("article_no", ""), d.get("lot_fr", ""), f"{d.get('quantity', '')} {d.get('unit', '')}".strip()) if x)
            out.append(_item("delivery", imp.id, imp.filename, imp.uploaded_at, imp.uploaded_by, row.id, str(row.row_no), "", value, study, ev.issues))
    return out


def _result_items(db: Session) -> list[dict]:
    out = []
    for imp in db.scalars(select(ResultImport).order_by(ResultImport.id.desc())):
        if not any(r.status == RowStatus.OPEN for r in imp.rows):
            continue
        evals = results.evaluate_import(db, imp).rows
        studies = {s.id: s for s in db.scalars(select(Study).where(Study.id.in_({r.study_id for r in imp.rows if r.study_id})))}
        for row in imp.rows:
            if row.status != RowStatus.OPEN:
                continue
            s = row.source
            value = " · ".join(x for x in (s.get("Sample", ""), f"{s.get('Test', '')}/{s.get('Type', '')}") if x)
            out.append(_item("result", imp.id, imp.filename, imp.uploaded_at, imp.uploaded_by, row.id, str(row.seq), row.run_id, value, studies.get(row.study_id), evals[row.id].issues))
    return out


def _item(kind, import_id, filename, uploaded_at, uploaded_by, row_id, ref, run_id, value, study, issues) -> dict:
    missing = sorted({CATEGORIES.get(i["code"], "data") for i in issues})
    return {
        "kind": kind, "import_id": import_id, "filename": filename, "uploaded_at": uploaded_at, "uploaded_by": uploaded_by,
        "row_id": row_id, "ref": ref, "run_id": run_id, "value": value, "study_id": study.id if study else None,
        "study_code": study.code if study else "", "missing": missing, "issues": [i["code"] for i in issues], "ready": not issues,
    }


def collect(
    db: Session, *, kind: str | None = None, missing: str | None = None, study_id: int | None = None, q: str | None = None,
    date_from: date | None = None, date_to: date | None = None, group_id: int | None = None,
) -> dict:
    items = (_delivery_items(db) if kind in (None, "delivery") else []) + (_result_items(db) if kind in (None, "result") else [])
    if missing:
        items = [i for i in items if missing in i["missing"] or (missing == "none" and i["ready"])]
    if study_id is not None:
        items = [i for i in items if i["study_id"] == study_id]
    if group_id is not None:
        # Zeilen ohne Studienbezug (z. B. Lieferformular-Importe) gehören keiner Gruppe
        group_studies = set(db.scalars(select(Study.id).where(Study.group_id == group_id)))
        items = [i for i in items if i["study_id"] in group_studies]
    if date_from:
        items = [i for i in items if i["uploaded_at"].date() >= date_from]
    if date_to:
        items = [i for i in items if i["uploaded_at"].date() <= date_to]
    if q:
        needle = q.strip().casefold()
        items = [i for i in items if needle in " ".join((i["filename"], i["ref"], i["run_id"], i["value"], i["study_code"])).casefold()]
    items.sort(key=lambda i: (i["uploaded_at"], i["import_id"], i["kind"]), reverse=True)
    imports = {(i["kind"], i["import_id"]) for i in items}
    return {
        "items": items,
        "kpis": {
            "open_rows": len(items), "incomplete": sum(1 for i in items if not i["ready"]), "ready": sum(1 for i in items if i["ready"]),
            "delivery_imports": sum(1 for k, _ in imports if k == "delivery"), "result_imports": sum(1 for k, _ in imports if k == "result"),
        },
    }
