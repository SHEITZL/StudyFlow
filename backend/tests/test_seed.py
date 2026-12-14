import sys
from pathlib import Path

import openpyxl
from sqlalchemy import select

from app.db import make_engine, make_session_factory
from app.migrate import upgrade
from app.models import Article, AssaySet, ConsumptionRule, StudyGroup, StudyTemplate

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from seed_from_tetris import seed  # noqa: E402


def _workbook(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Reagents"
    ws.append(["Material Number", "Product Name", "", "", "", "", "mL", "Kit size", "Unit", "total", "Platform", "Cat", "", "", "", "Notes"])
    ws.append(["16-1", "Well A", "", "", "", "", None, 1, "Well", 64, "Phadia 2.0", "Wells", "", "", "", ""])
    ws.append(["34-1", "Wash Add", "", "", "", "", 850, 4, "Bottle", 600, "Phadia 2.0", "System", "", "", "", ""])
    sets = wb.create_sheet("INPUT_AssaySets")
    sets.append(["Assay Set", "Assay Shortname", "Well", "Washing Additive", "EliA Sample Diluent", "Other"])
    sets.append(["70_L", 70, "16-1 | Well A", "34-1 | Wash Add", "86-9 | Diluent Missing", "N/A"])
    sets.append(["70", 70, "16-1 | Well A", None, None, None])
    info = wb.create_sheet("INFO_Studies")
    info.append(["Study ID", "Group", "Notes"])
    info.append(["linearity", "VER", "50% extra on top; input ready"])
    info.append(["x", "VER", ""])
    wb.save(path)


def test_seed_derives_master_data_and_is_idempotent(tmp_path):
    src = tmp_path / "tetris.xlsx"
    _workbook(src)
    url = f"sqlite:///{(tmp_path / 's.db').as_posix()}"
    upgrade(url)
    engine = make_engine(url)
    with make_session_factory(engine)() as db:
        first = seed(db, src)
        assert first["articles"] == 2 and first["sets"] == 2 and first["groups"] == 1
        assert first["placeholders"] == 1

        wash = db.scalar(select(Article).where(Article.article_no == "34-1"))
        assert wash.material_units_per_package == 4 and wash.consumption_per_material_unit == 600
        assert db.scalar(select(Article).where(Article.article_no == "86-9")).is_placeholder

        diluent = db.scalar(select(Article).where(Article.article_no == "86-9"))
        assert diluent.consumption_unit == "µl" and diluent.consumption_per_material_unit == 180

        devices = {s.code: s.device_type for s in db.scalars(select(AssaySet))}
        assert devices == {"70_L": "Phadia 2.0", "70": "Phadia 1.0"}

        # Diluent bekommt keinen Verbrauchswert; Wash Additive wirkt auf alle fünf Bestimmungsarten, Well explizit nur auf drei
        rules = db.scalars(select(ConsumptionRule)).all()
        assert len([r for r in rules if r.article_id == wash.id]) == 5
        well = db.scalar(select(Article).where(Article.article_no == "16-1"))
        amounts = {r.determination_type: r.amount_per_determination for r in rules if r.article_id == well.id}
        assert amounts == {"sample": 1, "positive_control": 1, "negative_control": 1, "calibrator": 0, "curve_control": 0}
        assert not [r for r in rules if r.article_id == diluent.id]
        assert db.scalar(select(StudyGroup.code)) == "VER"

        templates = {t.name: t for t in db.scalars(select(StudyTemplate))}
        assert first["templates"] == 2 and set(templates) == {"linearity", "x"}
        buffers = {n: next(p for p in t.parameters if p.key == "general_buffer_pct").default_value for n, t in templates.items()}
        assert buffers == {"linearity": "50", "x": "0"}

        assert seed(db, src) == {k: 0 for k in first}
