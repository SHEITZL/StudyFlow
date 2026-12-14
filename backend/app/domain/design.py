"""Reine Rechen- und Prüflogik des Studiendesigns (ohne Datenbank)."""

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Protocol

REQUIRED_TEXT_RUN_FIELDS = ("run_id", "instrument", "device_type")
REQUIRED_INT_RUN_FIELDS = (
    "samples",
    "sample_replicates",
    "pos_controls",
    "pos_replicates",
    "neg_controls",
    "neg_replicates",
    "calib_curves",
    "calib_points",
    "calib_replicates",
    "curve_controls",
    "cc_replicates",
)


class RunLike(Protocol):
    run_id: str
    device_type: str
    samples: int | None
    sample_replicates: int | None
    pos_controls: int | None
    pos_replicates: int | None
    neg_controls: int | None
    neg_replicates: int | None
    calib_curves: int | None
    calib_points: int | None
    calib_replicates: int | None
    curve_controls: int | None
    cc_replicates: int | None


@dataclass(frozen=True)
class Totals:
    """Bestimmungen ohne Buffer, getrennt nach Art (URS-009, 046)."""

    samples: int = 0
    positive_controls: int = 0
    negative_controls: int = 0
    calibrator: int = 0
    curve_controls: int = 0

    @property
    def total(self) -> int:
        return self.samples + self.positive_controls + self.negative_controls + self.calibrator + self.curve_controls

    def to_dict(self) -> dict[str, int]:
        return {**asdict(self), "total": self.total}


@dataclass(frozen=True)
class Issue:
    code: str
    ref: str = ""
    field: str = ""


def _n(value: int | None) -> int:
    return value or 0


def run_totals(run: RunLike) -> Totals:
    """Proben und Kontrollen aus dem Design; Kalibration und Curve Controls je Run."""
    return Totals(
        samples=_n(run.samples) * _n(run.sample_replicates),
        positive_controls=_n(run.pos_controls) * _n(run.pos_replicates),
        negative_controls=_n(run.neg_controls) * _n(run.neg_replicates),
        calibrator=_n(run.calib_curves) * _n(run.calib_points) * _n(run.calib_replicates),
        curve_controls=_n(run.curve_controls) * _n(run.cc_replicates),
    )


def sum_totals(parts: Iterable[Totals]) -> Totals:
    parts = list(parts)
    return Totals(
        samples=sum(p.samples for p in parts),
        positive_controls=sum(p.positive_controls for p in parts),
        negative_controls=sum(p.negative_controls for p in parts),
        calibrator=sum(p.calibrator for p in parts),
        curve_controls=sum(p.curve_controls for p in parts),
    )


def determination_totals(runs: Iterable[RunLike]) -> Totals:
    return sum_totals(run_totals(r) for r in runs)


def totals_by_device_type(runs: Iterable[RunLike]) -> dict[str, Totals]:
    groups: dict[str, list[Totals]] = {}
    for r in runs:
        groups.setdefault(r.device_type or "", []).append(run_totals(r))
    return {k: sum_totals(v) for k, v in groups.items()}


def check_runs(runs: list[RunLike]) -> list[Issue]:
    issues: list[Issue] = []
    if not runs:
        issues.append(Issue("runs.none"))
    seen: set[str] = set()
    for i, run in enumerate(runs, start=1):
        ref = run.run_id or f"#{i}"
        if not run.run_id:
            issues.append(Issue("run.id_missing", ref, "run_id"))
        elif run.run_id in seen:
            issues.append(Issue("run.id_duplicate", ref, "run_id"))
        seen.add(run.run_id)
        for field in REQUIRED_TEXT_RUN_FIELDS[1:]:
            if not getattr(run, field):
                issues.append(Issue("run.field_missing", ref, field))
        for field in REQUIRED_INT_RUN_FIELDS:
            if getattr(run, field) is None:
                issues.append(Issue("run.field_missing", ref, field))
    return issues


def coerce_param(datatype: str, raw: Any, choices: list | None = None) -> Any:
    """Wandelt einen Eingabewert in den Typ des Parameters um. None und leerer Text bedeuten fehlend; 0 ist gültig."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        if datatype == "int":
            if isinstance(raw, bool) or (isinstance(raw, float) and not raw.is_integer()):
                raise ValueError
            return int(raw)
        if datatype == "decimal":
            if isinstance(raw, bool):
                raise ValueError
            value = Decimal(str(raw).strip().replace(",", "."))
            if not value.is_finite():
                raise ValueError
            return float(value)
        if datatype == "bool":
            if not isinstance(raw, bool):
                raise ValueError
            return raw
        if datatype == "date":
            return date.fromisoformat(str(raw)).isoformat()
        if datatype == "choice":
            if raw not in (choices or []):
                raise ValueError
            return raw
        if datatype == "text":
            return str(raw).strip()
    except (ValueError, InvalidOperation) as exc:
        raise ValueError(f"Ungültiger Wert für Typ {datatype}") from exc
    raise ValueError(f"Unbekannter Typ {datatype}")


def check_parameters(schema: list[dict], values: dict[str, Any]) -> list[Issue]:
    return [Issue("param.missing", p["key"]) for p in schema if values.get(p["key"]) is None]


def default_value(param: dict) -> Any:
    raw = param.get("default_value")
    if raw is None:
        return None
    if param["datatype"] == "bool":
        raw = str(raw).strip().lower() in ("1", "true", "ja", "yes")
    return coerce_param(param["datatype"], raw, param.get("choices"))
