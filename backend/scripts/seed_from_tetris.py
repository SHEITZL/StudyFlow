"""Leitet Demo-Stammdaten aus der Tetris-Beispielarbeitsmappe ab (Artikel, Tests, Reagenzienkombinationen,
Gruppen, Studienvorlagen).

Die Werte sind Demo-/Testdaten, keine freigegebenen Stammdaten: die Quelle enthält Schätzwerte und defekte
Lookup-Verweise. Verbrauch je Bestimmung wird einheitlich mit 1 angesetzt; die Kapazität je Materialeinheit
stammt aus "total measurements per unit/kit". Die Quelldatei gehört nicht ins Repo.

Aufruf:  python scripts/seed_from_tetris.py --source <pfad.xlsx>
"""

import argparse
import re
import sys
import warnings
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import openpyxl  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app import models  # noqa: E402,F401
from app.config import get_settings  # noqa: E402
from app.db import make_engine, make_session_factory  # noqa: E402
from app.domain.study_code import suggest_prefix  # noqa: E402
from app.domain.templates import STANDARD_PARAMETERS, STANDARD_RUN_DEFAULTS  # noqa: E402
from app.migrate import upgrade  # noqa: E402
from app.models.masterdata import (  # noqa: E402
    Article,
    Assay,
    AssaySet,
    AssaySetItem,
    ConsumptionRule,
    DeterminationType as D,
    ReagentRole as R,
    StudyGroup,
)
from app.models.study import StudyTemplate, TemplateParameter  # noqa: E402

ROLE_COLUMNS = {
    "Well": R.WELL,
    "Calibrator Well": R.CALIBRATOR_WELL,
    "Calibrator": R.CALIBRATOR,
    "Curve Control": R.CURVE_CONTROL,
    "Conjugate": R.CONJUGATE,
    "Development": R.DEVELOPMENT,
    "Stop Solution": R.STOP_SOLUTION,
    "Positive Control": R.POSITIVE_CONTROL,
    "Negative Control": R.NEGATIVE_CONTROL,
    "Washing Concentrate": R.WASHING_CONCENTRATE,
    "Washing Additive": R.WASHING_ADDITIVE,
    "EliA Sample Diluent": R.SAMPLE_DILUENT,
    "Other": R.OTHER,
}

ALL_DET = (D.SAMPLE, D.POSITIVE_CONTROL, D.NEGATIVE_CONTROL, D.CALIBRATOR, D.CURVE_CONTROL)

# Annahme für die Demo: welche Bestimmungsarten verbrauchen welche Reagenzrolle (alle anderen erhalten den Wert 0).
# Sample Diluent und Sonstiges bekommen keinen Verbrauchswert (Diluent: manuelle Gesamtsumme je Studie).
ROLE_DETERMINATIONS = {
    R.WELL: (D.SAMPLE, D.POSITIVE_CONTROL, D.NEGATIVE_CONTROL),
    R.CALIBRATOR_WELL: (D.CALIBRATOR, D.CURVE_CONTROL),
    R.CALIBRATOR: (D.CALIBRATOR,),
    R.CURVE_CONTROL: (D.CURVE_CONTROL,),
    R.POSITIVE_CONTROL: (D.POSITIVE_CONTROL,),
    R.NEGATIVE_CONTROL: (D.NEGATIVE_CONTROL,),
    R.CONJUGATE: ALL_DET,
    R.DEVELOPMENT: ALL_DET,
    R.STOP_SOLUTION: ALL_DET,
    R.WASHING_CONCENTRATE: ALL_DET,
    R.WASHING_ADDITIVE: ALL_DET,
}

TETRIS_SUFFIXES = {"L", "S", "SL"}
DILUENT_UL_PER_DETERMINATION = Decimal(180)


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _positive(value) -> Decimal:
    try:
        d = Decimal(str(value))
    except Exception:
        return Decimal(1)
    return d if d > 0 else Decimal(1)


def _split_article(cell) -> tuple[str, str] | None:
    text = _text(cell)
    if "|" not in text:
        return None
    no, name = (p.strip() for p in text.split("|", 1))
    if not no or no.upper() == "N/A" or not re.fullmatch(r"[\w.-]+", no):
        return None
    return no, name


def _device_type(set_code: str) -> str:
    return "Phadia 2.0" if "_" in set_code and set_code.rsplit("_", 1)[1] in TETRIS_SUFFIXES else "Phadia 1.0"


def _buffer_from_notes(notes: str) -> str:
    """"50% extra on top" aus den Studienhinweisen als Standardwert des allgemeinen Buffers."""
    m = re.search(r"(\d+)\s*%\s*ex", notes, re.IGNORECASE)
    return m.group(1) if m else "0"


def seed(db: Session, source: Path) -> dict[str, int]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(source, data_only=True, read_only=True)
        reagents = list(wb["Reagents"].iter_rows(min_row=2, values_only=True))
        sets = list(wb["INPUT_AssaySets"].iter_rows(values_only=True))
        studies = list(wb["INFO_Studies"].iter_rows(min_row=2, values_only=True))

    counts = {"articles": 0, "placeholders": 0, "assays": 0, "sets": 0, "rules": 0, "groups": 0, "templates": 0}
    articles = {a.article_no: a for a in db.scalars(select(Article))}

    for r in reagents:
        no = _text(r[0])
        if not no or no in articles:
            continue
        art = Article(
            article_no=no,
            name=_text(r[1]),
            category=_text(r[11]),
            platform=_text(r[10]),
            material_unit=_text(r[8]),
            consumption_per_material_unit=_positive(r[9]),
            material_units_per_package=_positive(r[7]),
            notes=_text(r[15]),
        )
        db.add(art)
        articles[no] = art
        counts["articles"] += 1
    db.flush()

    header = [_text(h) for h in sets[0]]
    col = {name: i for i, name in enumerate(header)}
    assays = {a.code: a for a in db.scalars(select(Assay))}
    set_codes = {s.code for s in db.scalars(select(AssaySet))}
    rules = {
        (r.assay_id, r.device_type, r.article_id, r.determination_type)
        for r in db.scalars(select(ConsumptionRule))
    }

    for row in sets[1:]:
        set_code = _text(row[col["Assay Set"]])
        assay_code = _text(row[col["Assay Shortname"]])
        if not set_code or not assay_code or set_code in set_codes:
            continue
        assay = assays.get(assay_code)
        if assay is None:
            assay = Assay(code=assay_code, name=assay_code)
            db.add(assay)
            db.flush()
            assays[assay_code] = assay
            counts["assays"] += 1
        device = _device_type(set_code)
        aset = AssaySet(code=set_code, assay_id=assay.id, device_type=device)
        db.add(aset)
        set_codes.add(set_code)
        counts["sets"] += 1

        for column, role in ROLE_COLUMNS.items():
            parsed = _split_article(row[col[column]]) if column in col else None
            if parsed is None:
                continue
            no, name = parsed
            art = articles.get(no)
            if art is None:
                art = Article(article_no=no, name=name, is_placeholder=True)
                db.add(art)
                db.flush()
                articles[no] = art
                counts["placeholders"] += 1
            aset.items.append(AssaySetItem(role=role.value, article_id=art.id))
            if role is R.SAMPLE_DILUENT and art.consumption_unit == "Bestimmung":
                # Diluent wird als µl-Gesamtsumme geplant; die Quelle rechnet mit 180 µl je Bestimmung
                art.consumption_unit = "µl"
                art.consumption_per_material_unit *= DILUENT_UL_PER_DETERMINATION
            if role in ROLE_DETERMINATIONS:
                for det in ALL_DET:
                    key = (assay.id, device, art.id, det.value)
                    if key not in rules:
                        rules.add(key)
                        consumed = det in ROLE_DETERMINATIONS[role]
                        db.add(
                            ConsumptionRule(
                                assay_id=assay.id,
                                device_type=device,
                                article_id=art.id,
                                determination_type=det.value,
                                amount_per_determination=Decimal(1 if consumed else 0),
                            )
                        )
                        counts["rules"] += 1

    existing_groups = {g.code for g in db.scalars(select(StudyGroup))}
    existing_templates = {t.name for t in db.scalars(select(StudyTemplate))}
    taken_prefixes = {t.id_prefix for t in db.scalars(select(StudyTemplate)) if t.id_prefix}
    for row in studies:
        code = _text(row[1])
        if code and code not in existing_groups:
            db.add(StudyGroup(code=code, name=code))
            existing_groups.add(code)
            counts["groups"] += 1
        name = _text(row[0])
        if name and name not in existing_templates:
            prefix = suggest_prefix(name, taken_prefixes)
            taken_prefixes.add(prefix)
            template = StudyTemplate(
                name=name, id_prefix=prefix, run_defaults=dict(STANDARD_RUN_DEFAULTS), description=_text(row[2]), created_by="seed"
            )
            for i, p in enumerate(STANDARD_PARAMETERS):
                default = _buffer_from_notes(_text(row[2])) if p["key"] == "general_buffer_pct" else p["default_value"]
                template.parameters.append(
                    TemplateParameter(**{**p, "default_value": default, "position": i})
                )
            db.add(template)
            existing_templates.add(name)
            counts["templates"] += 1

    db.commit()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True, type=Path)
    args = parser.parse_args()

    url = get_settings().resolved_database_url
    upgrade(url)
    engine = make_engine(url)
    with make_session_factory(engine)() as db:
        print(seed(db, args.source))


if __name__ == "__main__":
    main()
