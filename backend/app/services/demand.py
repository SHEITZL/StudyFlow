"""Bedarfsberechnung einer gespeicherten Studie: lädt Stammdaten und ruft die reine Rechenlogik auf."""

from dataclasses import replace
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import demand as calc
from app.domain.design import run_totals
from app.models.masterdata import Article, ConsumptionRule
from app.models.study import Study


def _dec(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _settings(study: Study) -> calc.Settings:
    """Liest die Rechenwirkungen der Vorlagenparameter; fehlt ein Parameter in der Vorlage, gilt der Standard."""
    by_effect = {p["effect"]: study.parameters.get(p["key"]) for p in study.template_snapshot["parameters"]}
    has = {p["effect"] for p in study.template_snapshot["parameters"]}
    return calc.Settings(
        general_buffer_pct=_dec(by_effect.get("general_buffer_pct")) if "general_buffer_pct" in has else Decimal(0),
        sample_diluent_ul=_dec(by_effect.get("sample_diluent_ul")),
        rounding_level=by_effect.get("rounding_level") or ("study" if "rounding_level" not in has else ""),
        round_to=by_effect.get("round_to") or ("package" if "round_to" not in has else ""),
    )


def compute(
    db: Session, study: Study, *, only_runs: set[str] | None = None, round_to: str | None = None
) -> calc.DemandResult:
    """`only_runs` und `round_to` erlauben die Bedarfsermittlung einzelner Runs (runweise Startbedingung)."""
    runs = [
        calc.RunInput(
            run_id=r.run_id,
            device_type=r.device_type,
            plan_lot=r.plan_lot or "Lot 1",
            timepoint=r.timepoint,
            condition=r.condition,
            instrument=r.instrument,
            block_id=r.block_id,
            totals=run_totals(r),
        )
        for r in study.runs
        if only_runs is None or r.run_id in only_runs
    ]

    articles = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_({m.article_id for m in study.materials})))}
    materials = []
    for m in study.materials:
        a = articles[m.article_id]
        info = calc.ArticleInfo(
            a.article_no, a.name, a.consumption_unit, a.material_unit, a.package_unit,
            a.consumption_per_material_unit, a.material_units_per_package,
        )
        dv = (
            calc.DeadVolume(m.dead_volume_amount, m.dead_volume_unit or a.consumption_unit, m.dead_volume_scope, m.dead_volume_included)
            if m.dead_volume_amount is not None
            else None
        )
        wu = calc.WholeUnit(m.whole_unit_mode, m.whole_unit_scope, m.whole_unit_type, m.whole_unit_count)
        materials.append(calc.MaterialInput(info, m.role, m.device_type, m.material_buffer_pct, dv, wu))

    rules: calc.Rules = {}
    if study.assay_id is not None:
        article_ids = set(articles)
        no_by_id = {i: a.article_no for i, a in articles.items()}
        for r in db.scalars(
            select(ConsumptionRule).where(ConsumptionRule.assay_id == study.assay_id, ConsumptionRule.article_id.in_(article_ids))
        ):
            rules[(r.device_type, no_by_id[r.article_id], r.determination_type)] = calc.Rule(r.amount_per_determination, r.unit)

    settings = _settings(study)
    if round_to:
        settings = replace(settings, round_to=round_to)
    result = calc.calculate(runs, materials, rules, settings)
    if study.assay_id is None:
        result.issues.insert(0, calc.DemandIssue("general.assay_missing"))
    return result


def _f(x: Decimal) -> float:
    return float(x)


def to_json(result: calc.DemandResult) -> dict:
    return {
        "complete": result.complete,
        "issues": [{"code": i.code, "ref": i.ref, "field": i.field, "blocking": i.blocking} for i in result.issues],
        "lines": [
            {
                "article_no": line.article_no,
                "name": line.name,
                "role": line.role,
                "device_type": line.device_type,
                "complete": line.complete,
                "quantity_unit": line.quantity_unit,
                "quantity": _f(line.quantity),
                "material_units": _f(line.material_units),
                "packages": _f(line.packages),
                "lots": [
                    {
                        "plan_lot": lot.plan_lot,
                        "base_consumption": _f(lot.base_consumption),
                        "buffered_consumption": _f(lot.buffered_consumption),
                        "dead_volume_added": _f(lot.dead_volume_added),
                        "material_units": _f(lot.material_units),
                        "packages": _f(lot.packages),
                        "quantity": _f(lot.quantity),
                        "groups": [
                            {"key": g.key, "consumption": _f(g.consumption), "units_exact": _f(g.units_exact), "quantity": _f(g.quantity)}
                            for g in lot.groups
                        ],
                    }
                    for lot in line.lots
                ],
            }
            for line in result.lines
        ],
    }
