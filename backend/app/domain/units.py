"""Umrechnung zwischen Verbrauchs-, Material- und Verpackungseinheit eines Artikels (URS-017, 029).

Bestände und Zuordnungen werden einheitlich in Materialeinheiten geführt (Flasche, Kartusche, Well-Träger, ...).
"""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ArticleUnits:
    consumption_unit: str
    material_unit: str
    package_unit: str
    capacity: Decimal  # Verbrauchseinheiten je Materialeinheit
    units_per_package: Decimal


def _same(a: str, b: str) -> bool:
    return bool(a) and a.strip().casefold() == b.strip().casefold()


def factor(unit: str, art: ArticleUnits) -> Decimal:
    """Materialeinheiten je 1 `unit`; ValueError, wenn die Einheit zum Artikel nicht passt."""
    if _same(unit, art.package_unit):
        return art.units_per_package
    if _same(unit, art.material_unit):
        return Decimal(1)
    if _same(unit, art.consumption_unit):
        return Decimal(1) / art.capacity
    raise ValueError(f"Einheit {unit!r} passt nicht zum Artikel")


def to_material_units(quantity: Decimal, unit: str, art: ArticleUnits) -> Decimal:
    return quantity * factor(unit, art)


def from_material_units(units: Decimal, unit: str, art: ArticleUnits) -> Decimal:
    return units / factor(unit, art)


def known_units(art: ArticleUnits) -> list[str]:
    return [u for u in dict.fromkeys([art.package_unit, art.material_unit, art.consumption_unit]) if u]
