"""Materialbedarf aus Studiendesign, Verbrauchswerten, Buffern, Totvolumen und Rundung (URS-014 bis 019, 048).

Reine Rechenlogik ohne Datenbank. Alle Mengen sind Decimal; gerundet wird erst auf der festgelegten Ebene.

Annahmen (zur fachlichen Bestätigung):
- Das Plan-Lot gehört zum Run und gilt für alle Reagenzien; verschiedene Lots werden nie in einer Einheit zusammengefasst.
- Der Materialbuffer gilt je Reagenz (nicht je Lot); allgemeiner und Materialbuffer werden multipliziert.
- Sample Diluent ist die manuelle Gesamtsumme in µl, wird anteilig nach Probenbestimmungen verteilt und erhält keinen Buffer.
- Totvolumen wird nach dem Buffer addiert.
"""

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, Decimal
from typing import Callable, Iterable

from app.domain.design import Totals

SCOPES = ("run", "block", "timepoint", "condition", "timepoint_condition", "instrument", "lot", "study", "device_type")
DEAD_VOLUME_SCOPES = SCOPES + ("opened_unit",)
ROUND_TO = ("package", "material_unit", "consumption_unit")
WHOLE_UNIT_MODES = ("none", "fresh", "additional")
PACKAGE_UNIT_TYPES = ("Kit", "Kit / Packung")
DILUENT_ROLE = "sample_diluent"

_VOLUME_FACTORS = {
    ("mL", "µl"): Decimal(1000),
    ("µl", "mL"): Decimal(1) / Decimal(1000),
}


@dataclass(frozen=True)
class RunInput:
    run_id: str
    device_type: str
    plan_lot: str
    timepoint: str
    condition: str
    instrument: str
    block_id: str
    totals: Totals


@dataclass(frozen=True)
class ArticleInfo:
    article_no: str
    name: str
    consumption_unit: str
    material_unit: str
    package_unit: str
    capacity: Decimal  # Verbrauchseinheiten je Materialeinheit
    units_per_package: Decimal


@dataclass(frozen=True)
class DeadVolume:
    amount: Decimal
    unit: str
    scope: str
    included_in_capacity: bool


@dataclass(frozen=True)
class WholeUnit:
    mode: str
    scope: str
    unit_type: str
    count: int


@dataclass(frozen=True)
class MaterialInput:
    article: ArticleInfo
    role: str
    device_type: str
    material_buffer_pct: Decimal = Decimal(0)
    dead_volume: DeadVolume | None = None
    whole_unit: WholeUnit | None = None


@dataclass(frozen=True)
class Settings:
    general_buffer_pct: Decimal | None
    sample_diluent_ul: Decimal | None
    rounding_level: str
    round_to: str


@dataclass(frozen=True)
class Rule:
    amount: Decimal
    unit: str


# Schlüssel: (Gerätetyp, Artikelnummer, Bestimmungsart)
Rules = dict[tuple[str, str, str], Rule]


@dataclass(frozen=True)
class DemandIssue:
    code: str
    ref: str = ""
    field: str = ""
    blocking: bool = True


@dataclass
class GroupResult:
    key: str
    consumption: Decimal
    units_exact: Decimal
    quantity: Decimal


@dataclass
class LotResult:
    plan_lot: str
    base_consumption: Decimal = Decimal(0)
    buffered_consumption: Decimal = Decimal(0)
    dead_volume_added: Decimal = Decimal(0)
    material_units: Decimal = Decimal(0)
    packages: Decimal = Decimal(0)
    quantity: Decimal = Decimal(0)
    groups: list[GroupResult] = field(default_factory=list)


@dataclass
class LineResult:
    article_no: str
    name: str
    role: str
    device_type: str
    quantity_unit: str
    complete: bool
    lots: list[LotResult] = field(default_factory=list)

    @property
    def quantity(self) -> Decimal:
        return sum((lot.quantity for lot in self.lots), Decimal(0))

    @property
    def material_units(self) -> Decimal:
        return sum((lot.material_units for lot in self.lots), Decimal(0))

    @property
    def packages(self) -> Decimal:
        return sum((lot.packages for lot in self.lots), Decimal(0))


@dataclass
class DemandResult:
    lines: list[LineResult]
    issues: list[DemandIssue]

    @property
    def complete(self) -> bool:
        return not self.issues


def ceil_decimal(x: Decimal) -> Decimal:
    return x.to_integral_value(rounding=ROUND_CEILING)


def scope_key(run: RunInput, scope: str) -> str:
    if scope == "run":
        return run.run_id
    if scope == "block":
        return run.block_id or run.run_id
    if scope == "timepoint":
        return run.timepoint
    if scope == "condition":
        return run.condition
    if scope == "timepoint_condition":
        return f"{run.timepoint}|{run.condition}"
    if scope == "instrument":
        return run.instrument
    if scope == "lot":
        return run.plan_lot
    if scope == "device_type":
        return run.device_type
    return ""  # study


def _partition(runs: Iterable[RunInput], scope: str) -> dict[str, list[RunInput]]:
    parts: dict[str, list[RunInput]] = {}
    for r in runs:
        parts.setdefault(scope_key(r, scope), []).append(r)
    return parts


def _instances(runs: Iterable[RunInput], scope: str) -> int:
    return len(_partition(runs, scope))


def _det(runs: Iterable[RunInput], det_type: str) -> int:
    attr = {
        "sample": "samples",
        "positive_control": "positive_controls",
        "negative_control": "negative_controls",
        "calibrator": "calibrator",
        "curve_control": "curve_controls",
    }[det_type]
    return sum(getattr(r.totals, attr) for r in runs)


DET_TYPES = ("sample", "positive_control", "negative_control", "calibrator", "curve_control")


def unit_label(art: ArticleInfo, round_to: str) -> str:
    return {"package": art.package_unit, "material_unit": art.material_unit}.get(round_to, art.consumption_unit)


def _round(units: Decimal, art: ArticleInfo, round_to: str) -> tuple[Decimal, Decimal, Decimal]:
    """Rundet den Bedarf in Materialeinheiten auf die Ziel-Einheit: (Menge, Materialeinheiten, Packungen)."""
    if round_to == "package":
        p = ceil_decimal(units / art.units_per_package)
        return p, p * art.units_per_package, p
    if round_to == "material_unit":
        m = ceil_decimal(units)
        return m, m, m / art.units_per_package
    cons = ceil_decimal(units * art.capacity)
    mu = cons / art.capacity
    return cons, mu, mu / art.units_per_package


@dataclass
class _GroupCalc:
    base: Decimal = Decimal(0)
    buffered: Decimal = Decimal(0)
    dead: Decimal = Decimal(0)
    units_exact: Decimal = Decimal(0)
    quantity: Decimal = Decimal(0)
    material_units: Decimal = Decimal(0)
    packages: Decimal = Decimal(0)


def _calc_group(
    mat: MaterialInput,
    runs: list[RunInput],
    base_fn: Callable[[list[RunInput]], Decimal],
    mult: Decimal,
    round_to: str,
    issues: list[DemandIssue],
) -> _GroupCalc:
    art = mat.article
    wu = mat.whole_unit if mat.whole_unit and mat.whole_unit.mode != "none" else None
    count_units = Decimal(0)
    if wu:
        count_units = Decimal(wu.count) * (art.units_per_package if wu.unit_type in PACKAGE_UNIT_TYPES else Decimal(1))

    dv = mat.dead_volume
    dv_amount, dv_scope, opened = Decimal(0), "study", False
    if dv and dv.amount > 0 and not dv.included_in_capacity:  # bereits enthaltenes Totvolumen nicht doppelt ansetzen
        factor = Decimal(1) if dv.unit == art.consumption_unit else _VOLUME_FACTORS.get((dv.unit, art.consumption_unit))
        if factor is None:
            issues.append(DemandIssue("dead_volume.unit_mismatch", art.article_no))
        else:
            dv_amount, dv_scope, opened = dv.amount * factor, dv.scope, dv.scope == "opened_unit"

    capacity = art.capacity - dv_amount if opened else art.capacity
    if opened and capacity <= 0:
        issues.append(DemandIssue("dead_volume.exceeds_capacity", art.article_no))
        return _GroupCalc()

    def part(part_runs: list[RunInput]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        base = base_fn(part_runs)
        buffered = base * mult
        # Je Bezug wird das Totvolumen einmal je Instanz angesetzt; je geöffneter Einheit steckt es in der Kapazität.
        dead = dv_amount * _instances(part_runs, dv_scope) if dv_amount and not opened else Decimal(0)
        return base, buffered, dead, (buffered + dead) / capacity

    result = _GroupCalc()

    def dead_of(dead: Decimal, units: Decimal) -> Decimal:
        return units * dv_amount if opened else dead

    def add(base: Decimal, buffered: Decimal, dead: Decimal, units: Decimal) -> None:
        q, mu, pk = _round(units, art, round_to)
        result.base += base
        result.buffered += buffered
        result.dead += dead
        result.units_exact += units
        result.quantity += q
        result.material_units += mu
        result.packages += pk

    if wu and wu.mode == "fresh":
        # Jeder Bezug deckt seinen Verbrauch mit eigenen frischen Einheiten und wird einzeln gerundet.
        for sub in _partition(runs, wu.scope).values():
            base, buffered, dead, units = part(sub)
            add(base, buffered, dead_of(dead, units), max(units, count_units))
    else:
        base, buffered, dead, units = part(runs)
        if wu and wu.mode == "additional":
            units += count_units * _instances(runs, wu.scope)
        add(base, buffered, dead_of(dead, units), units)
    return result


def calculate(runs: list[RunInput], materials: list[MaterialInput], rules: Rules, settings: Settings) -> DemandResult:
    issues: list[DemandIssue] = []
    if settings.general_buffer_pct is None:
        issues.append(DemandIssue("param.general_buffer_missing"))
    elif settings.general_buffer_pct < 0:
        issues.append(DemandIssue("param.general_buffer_negative"))
    if settings.rounding_level not in SCOPES:
        issues.append(DemandIssue("param.rounding_level_invalid", settings.rounding_level))
    if settings.round_to not in ROUND_TO:
        issues.append(DemandIssue("param.round_to_invalid", settings.round_to))
    global_block = bool(issues)

    for device in sorted({r.device_type for r in runs} - {m.device_type for m in materials}):
        issues.append(DemandIssue("material.missing_for_device", device, blocking=False))

    diluent_weight = sum(
        _det([r for r in runs if r.device_type == m.device_type], "sample") for m in materials if m.role == DILUENT_ROLE
    )

    lines: list[LineResult] = []
    for mat in materials:
        art = mat.article
        line_runs = [r for r in runs if r.device_type == mat.device_type]
        label = unit_label(art, settings.round_to) if settings.round_to in ROUND_TO else ""
        line = LineResult(art.article_no, art.name, mat.role, mat.device_type, label, complete=False)
        lines.append(line)
        local: list[DemandIssue] = []

        if not line_runs:
            issues.append(DemandIssue("material.no_runs", art.article_no, mat.device_type, blocking=False))
            continue

        buffer_pct = mat.material_buffer_pct
        if buffer_pct < 0:
            local.append(DemandIssue("material.buffer_negative", art.article_no))

        if mat.role == DILUENT_ROLE:
            total = settings.sample_diluent_ul
            if total is None:
                local.append(DemandIssue("diluent.total_missing", art.article_no))
            if art.consumption_unit != "µl":
                local.append(DemandIssue("diluent.unit_mismatch", art.article_no))
            if total is not None and total > 0 and diluent_weight == 0:
                local.append(DemandIssue("diluent.no_samples", art.article_no))

            def base_fn(rs: list[RunInput], _t=total, _w=diluent_weight) -> Decimal:
                return Decimal(0) if not _t or not _w else _t * _det(rs, "sample") / _w

            mult = Decimal(1)
        else:
            amounts: dict[str, Decimal] = {}
            for det in DET_TYPES:
                rule = rules.get((mat.device_type, art.article_no, det))
                if rule is None:
                    if _det(line_runs, det) > 0:
                        local.append(DemandIssue("consumption.missing", art.article_no, det))
                    continue
                if rule.unit != art.consumption_unit:
                    local.append(DemandIssue("consumption.unit_mismatch", art.article_no, det))
                amounts[det] = rule.amount

            def base_fn(rs: list[RunInput], _a=amounts) -> Decimal:
                return sum((_det(rs, d) * amt for d, amt in _a.items()), Decimal(0))

            gen = settings.general_buffer_pct or Decimal(0)
            mult = (1 + gen / 100) * (1 + buffer_pct / 100)

        issues.extend(local)
        if global_block or local:
            continue

        by_lot: dict[str, LotResult] = {}
        groups = _partition(line_runs, "lot")
        for lot, lot_runs in groups.items():
            res = by_lot.setdefault(lot, LotResult(lot))
            line_issues: list[DemandIssue] = []
            for key, grp in _partition(lot_runs, settings.rounding_level).items():
                g = _calc_group(mat, grp, base_fn, mult, settings.round_to, line_issues)
                res.base_consumption += g.base
                res.buffered_consumption += g.buffered
                res.dead_volume_added += g.dead
                res.material_units += g.material_units
                res.packages += g.packages
                res.quantity += g.quantity
                res.groups.append(GroupResult(key, g.buffered + g.dead, g.units_exact, g.quantity))
            if line_issues:
                issues.extend(line_issues)
                by_lot.clear()
                break
        else:
            line.lots = list(by_lot.values())
            line.complete = True
    return DemandResult(lines, list(dict.fromkeys(issues)))
