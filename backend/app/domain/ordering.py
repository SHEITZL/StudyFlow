"""Reine Regeln der Bestellung (URS-021, 023, 024, 050)."""

from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal


def net_quantity(demand: Decimal, covered: Decimal, *, whole: bool = False) -> Decimal:
    """Nachbestellbedarf = max(0, Bedarf − zugeordneter Bestand − offene Lieferungen − neu reservierter Bestand).

    `whole`: Packungen und Materialeinheiten lassen sich nur ganz bestellen, ein Restbruchteil wird aufgerundet."""
    net = max(Decimal(0), demand - covered)
    return net.to_integral_value(rounding=ROUND_CEILING) if whole else net


def shortfall(calculated: Decimal, ordered: Decimal) -> Decimal:
    """Unterdeckung nach manueller Anpassung der Bestellmenge."""
    return max(Decimal(0), calculated - ordered)


def order_by_date(needed_by: date | None, lead_time_days: int | None) -> date | None:
    """Spätester Bestelltermin aus Materialübergabetermin und Lieferzeit; ohne Lieferzeit kein Vorschlag."""
    if needed_by is None or lead_time_days is None:
        return None
    return needed_by - timedelta(days=lead_time_days)


def liters(amount: Decimal, unit: str) -> Decimal | None:
    factor = {"µl": Decimal(1) / Decimal(1_000_000), "mL": Decimal(1) / Decimal(1_000)}.get(unit)
    return None if factor is None else amount * factor
