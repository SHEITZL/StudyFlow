from datetime import date, timedelta
from decimal import Decimal as D

from app.domain.ordering import liters, net_quantity, order_by_date, shortfall


def test_follow_up_example_from_the_urs():
    # 30 noch benötigte Kits - 8 zugeordnet - 5 ausstehend - 7 neu reserviert = 10 nachzubestellen
    assert net_quantity(D(30), D(8) + D(5) + D(7)) == 10


def test_net_quantity_never_goes_negative():
    assert net_quantity(D(5), D(9)) == 0 and net_quantity(D(5), D(5)) == 0 and net_quantity(D(5), D(0)) == 5


def test_whole_units_round_a_remainder_up_but_consumption_units_do_not():
    assert net_quantity(D(5), D("0.75"), whole=True) == 5  # 4,25 Kits werden als 5 ganze Kits bestellt
    assert net_quantity(D(5), D("0.75")) == D("4.25")
    assert net_quantity(D(5), D(5), whole=True) == 0


def test_shortfall_shows_under_coverage_after_manual_adjustment():
    assert shortfall(D(6), D(4)) == 2
    assert shortfall(D(6), D(6)) == 0 and shortfall(D(6), D(9)) == 0


def test_order_date_is_lead_time_before_the_material_handover():
    assert order_by_date(date(2027, 3, 1), 21) == date(2027, 2, 8)
    assert order_by_date(date(2027, 3, 1), 0) == date(2027, 3, 1)
    assert order_by_date(None, 21) is None and order_by_date(date(2027, 3, 1), None) is None


def test_liquid_demand_is_shown_in_liters():
    assert liters(D(2_500_000), "µl") == D("2.5")
    assert liters(D(1500), "mL") == D("1.5")
    assert liters(D(10), "Bestimmung") is None
    assert order_by_date(date(2027, 1, 1), 1) == date(2027, 1, 1) - timedelta(days=1)
