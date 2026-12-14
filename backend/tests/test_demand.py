from decimal import Decimal as D

import pytest

from app.domain.demand import (
    ArticleInfo,
    DeadVolume,
    DemandIssue,
    MaterialInput,
    Rule,
    RunInput,
    Settings,
    WholeUnit,
    calculate,
    ceil_decimal,
)
from app.domain.design import Totals


def art(no="A1", unit="Bestimmung", capacity=1, per_package=1, material_unit="Flasche", package_unit="Kit"):
    return ArticleInfo(no, f"Artikel {no}", unit, material_unit, package_unit, D(capacity), D(per_package))


def run(run_id="R1", samples=0, lot="Lot 1", tp="T0", cond="", device="Phadia 2.0", instrument="I1", **tot):
    return RunInput(run_id, device, lot, tp, cond, instrument, "", Totals(samples=samples, **tot))


def mat(article=None, role="conjugate", device="Phadia 2.0", buffer=0, **kw):
    return MaterialInput(article or art(), role, device, D(buffer), **kw)


def settings(general=0, diluent=None, level="study", round_to="consumption_unit"):
    return Settings(D(general), None if diluent is None else D(diluent), level, round_to)


def rules(article="A1", device="Phadia 2.0", amount=1, unit="Bestimmung", dets=("sample",)):
    return {(device, article, d): Rule(D(amount), unit) for d in dets}


def one(result, index=0):
    line = result.lines[index]
    assert line.complete, result.issues
    return line


def test_ceil_decimal():
    assert ceil_decimal(D("1.0000001")) == 2 and ceil_decimal(D(3)) == 3 and ceil_decimal(D("0.1")) == 1


def test_combined_buffers_are_multiplied_in_sequence():
    # 100 x 1,10 x 1,20 = 132 (URS-014)
    res = calculate([run(samples=100)], [mat(buffer=20)], rules(), settings(general=10))
    assert one(res).quantity == D(132)


def test_sample_buffer_example_360_to_540():
    res = calculate([run(samples=360)], [mat()], rules(), settings(general=50))
    assert one(res).quantity == D(540)


def test_zero_buffer_means_no_surcharge():
    res = calculate([run(samples=100)], [mat(buffer=0)], rules(), settings(general=0))
    assert one(res).quantity == D(100)


def test_consumption_uses_the_rule_per_determination_type():
    runs = [run(samples=10, positive_controls=2, calibrator=12)]
    r = rules(dets=("sample", "calibrator"), amount=2)
    # Positivkontrollen haben keinen Verbrauchswert, verbrauchen aber (>0) -> fehlend statt 0
    res = calculate(runs, [mat()], r, settings())
    assert not res.lines[0].complete
    assert DemandIssue("consumption.missing", "A1", "positive_control") in res.issues
    runs = [run(samples=10, calibrator=12)]
    assert one(calculate(runs, [mat()], r, settings())).quantity == D(44)


def test_missing_rule_is_not_treated_as_zero_when_nothing_is_measured():
    res = calculate([run(samples=0)], [mat()], {}, settings())
    assert one(res).quantity == 0 and res.complete


def test_rounding_level_study_versus_timepoint():
    runs = [run(f"R{i}", samples=40, tp=f"T{i}") for i in range(3)]
    m = [mat(article=art(capacity=100))]
    by_study = calculate(runs, m, rules(), settings(level="study", round_to="material_unit"))
    by_tp = calculate(runs, m, rules(), settings(level="timepoint", round_to="material_unit"))
    assert one(by_study).quantity == 2  # ceil(120/100)
    assert one(by_tp).quantity == 3  # je Zeitpunkt aufgerundet


def test_package_rounding_uses_units_per_package():
    # 540 Bestimmungen bei 64 je Einheit und 4 Einheiten je Kit -> 8,44 Einheiten -> 3 Kits
    m = [mat(article=art(capacity=64, per_package=4))]
    line = one(calculate([run(samples=540)], m, rules(), settings(round_to="package")))
    assert line.quantity == 3 and line.quantity_unit == "Kit"
    assert line.material_units == 12 and line.packages == 3


def test_material_unit_rounding_reports_fractional_packages():
    m = [mat(article=art(capacity=64, per_package=4))]
    line = one(calculate([run(samples=540)], m, rules(), settings(round_to="material_unit")))
    assert line.quantity == 9 and line.quantity_unit == "Flasche" and line.packages == D(9) / 4


def test_lots_are_never_combined():
    runs = [run("R1", samples=40, lot="Lot 1"), run("R2", samples=40, lot="Lot 2")]
    m = [mat(article=art(capacity=100))]
    line = one(calculate(runs, m, rules(), settings(round_to="material_unit")))
    assert [(lot.plan_lot, lot.quantity) for lot in line.lots] == [("Lot 1", 1), ("Lot 2", 1)]
    assert line.quantity == 2  # zusammengefasst wären es ceil(80/100) = 1


def test_different_lot_amounts_stay_separate():
    # URS-044: Lot 1 mit mehr Bestimmungen als Lot 2 bis 7
    runs = [run("R0", samples=300, lot="Lot 1")] + [run(f"R{i}", samples=100, lot=f"Lot {i}") for i in range(2, 8)]
    line = one(calculate(runs, [mat()], rules(), settings()))
    by_lot = {lot.plan_lot: lot.quantity for lot in line.lots}
    assert by_lot["Lot 1"] == 300 and all(by_lot[f"Lot {i}"] == 100 for i in range(2, 8))
    assert line.quantity == 900


def test_fresh_unit_per_timepoint_covers_each_timepoint_separately():
    runs = [run(f"R{i}", samples=10, tp=f"T{i}") for i in range(3)]
    base = mat(article=art(capacity=1000))
    plain = calculate(runs, [base], rules(), settings(round_to="material_unit"))
    fresh = calculate(
        runs,
        [mat(article=art(capacity=1000), whole_unit=WholeUnit("fresh", "timepoint", "Flasche", 1))],
        rules(),
        settings(round_to="material_unit"),
    )
    assert one(plain).quantity == 1 and one(fresh).quantity == 3


def test_fresh_unit_count_is_a_minimum_per_scope():
    runs = [run(f"R{i}", samples=10, tp=f"T{i}") for i in range(2)]
    wu = WholeUnit("fresh", "timepoint", "Kit", 1)  # ein ganzes Kit = 4 Einheiten je Zeitpunkt
    m = mat(article=art(capacity=1000, per_package=4), whole_unit=wu)
    line = one(calculate(runs, [m], rules(), settings(round_to="package")))
    assert line.quantity == 2 and line.material_units == 8


def test_additional_units_are_added_on_top_of_consumption():
    runs = [run(f"R{i}", samples=10, tp=f"T{i}") for i in range(3)]
    m = mat(article=art(capacity=1000), whole_unit=WholeUnit("additional", "timepoint", "Flasche", 1))
    line = one(calculate(runs, [m], rules(), settings(round_to="material_unit")))
    assert line.quantity == 4  # 0,03 + 3 Einheiten


def test_whole_unit_mode_none_has_no_effect():
    m = mat(article=art(capacity=1000), whole_unit=WholeUnit("none", "timepoint", "Flasche", 5))
    assert one(calculate([run(samples=10)], [m], rules(), settings(round_to="material_unit"))).quantity == 1


def test_dead_volume_is_added_per_reference_unless_already_in_capacity():
    runs = [run("R1", samples=60), run("R2", samples=40, tp="T1")]
    separate = mat(dead_volume=DeadVolume(D(50), "Bestimmung", "run", False))
    included = mat(dead_volume=DeadVolume(D(50), "Bestimmung", "run", True))
    assert one(calculate(runs, [separate], rules(), settings())).quantity == 200  # 100 + 2 x 50
    assert one(calculate(runs, [included], rules(), settings())).quantity == 100  # nicht doppelt angesetzt


def test_dead_volume_per_study_is_applied_once():
    runs = [run("R1", samples=60), run("R2", samples=40, tp="T1")]
    m = mat(dead_volume=DeadVolume(D(50), "Bestimmung", "study", False))
    assert one(calculate(runs, [m], rules(), settings())).quantity == 150


def test_dead_volume_per_opened_unit_reduces_usable_capacity():
    m = lambda: mat(article=art(capacity=1000), dead_volume=DeadVolume(D(100), "Bestimmung", "opened_unit", False))
    s = settings(round_to="material_unit")
    assert one(calculate([run(samples=900)], [m()], rules(), s)).quantity == 1
    assert one(calculate([run(samples=901)], [m()], rules(), s)).quantity == 2


def test_dead_volume_unit_conversion_and_mismatch():
    ul = art(unit="µl", capacity=1000)
    r = rules(unit="µl")
    ok = mat(article=ul, dead_volume=DeadVolume(D("0.05"), "mL", "study", False))
    line = one(calculate([run(samples=100)], [ok], r, settings()))
    assert line.lots[0].dead_volume_added == 50 and line.quantity == 150
    bad = mat(article=art(), dead_volume=DeadVolume(D(5), "mL", "study", False))
    res = calculate([run(samples=100)], [bad], rules(), settings())
    assert DemandIssue("dead_volume.unit_mismatch", "A1") in res.issues and not res.lines[0].complete


def test_missing_consumption_value_blocks_the_line_instead_of_returning_zero():
    res = calculate([run(samples=10)], [mat()], {}, settings())
    assert not res.complete and not res.lines[0].complete and res.lines[0].lots == []
    assert DemandIssue("consumption.missing", "A1", "sample") in res.issues


def test_consumption_unit_mismatch_is_reported():
    res = calculate([run(samples=10)], [mat()], rules(unit="µl"), settings())
    assert DemandIssue("consumption.unit_mismatch", "A1", "sample") in res.issues


def test_sample_diluent_is_a_manual_total_split_by_sample_determinations_without_buffer():
    runs = [run("R1", samples=10, lot="Lot 1"), run("R2", samples=30, lot="Lot 2")]
    d = mat(article=art("D1", unit="µl", capacity=100000), role="sample_diluent")
    # 50 % allgemeiner Buffer darf die manuelle Summe nicht verändern
    res = calculate(runs, [d], {}, settings(general=50, diluent=1000))
    line = one(res)
    assert {lot.plan_lot: lot.quantity for lot in line.lots} == {"Lot 1": 250, "Lot 2": 750}
    assert sum(lot.buffered_consumption for lot in line.lots) == 1000


def test_sample_diluent_is_not_multiplied_by_design_factors():
    one_run = [run("R1", samples=10)]
    many_runs = [run(f"R{i}", samples=10, tp=f"T{i}") for i in range(5)]
    d = lambda: mat(article=art("D1", unit="µl", capacity=100000), role="sample_diluent")
    a = one(calculate(one_run, [d()], {}, settings(diluent=500)))
    b = one(calculate(many_runs, [d()], {}, settings(diluent=500)))
    assert a.quantity == b.quantity == 500


def test_sample_diluent_checks():
    d = mat(article=art("D1", unit="µl"), role="sample_diluent")
    assert DemandIssue("diluent.total_missing", "D1") in calculate([run(samples=1)], [d], {}, settings()).issues
    wrong_unit = mat(article=art("D1"), role="sample_diluent")
    assert DemandIssue("diluent.unit_mismatch", "D1") in calculate([run(samples=1)], [wrong_unit], {}, settings(diluent=5)).issues
    no_samples = calculate([run(samples=0, positive_controls=4)], [d], {}, settings(diluent=5))
    assert DemandIssue("diluent.no_samples", "D1") in no_samples.issues


def test_controls_and_calibration_cause_no_diluent_demand():
    runs = [run(samples=10, positive_controls=4, calibrator=12)]
    d = mat(article=art("D1", unit="µl", capacity=1000), role="sample_diluent")
    line = one(calculate(runs, [d], {}, settings(diluent=100, round_to="consumption_unit")))
    assert line.quantity == 100


def test_missing_general_buffer_blocks_everything():
    res = calculate([run(samples=10)], [mat()], rules(), Settings(None, None, "study", "package"))
    assert DemandIssue("param.general_buffer_missing") in res.issues
    assert not res.lines[0].complete


def test_invalid_rounding_settings_are_reported():
    res = calculate([run(samples=10)], [mat()], rules(), settings(level="weekly", round_to="pallet"))
    assert {i.code for i in res.issues} >= {"param.rounding_level_invalid", "param.round_to_invalid"}


def test_device_without_material_and_material_without_runs_are_non_blocking_hints():
    runs = [run(samples=10, device="Phadia 1.0")]
    res = calculate(runs, [mat(device="Phadia 2.0")], rules(), settings())
    codes = {(i.code, i.blocking) for i in res.issues}
    assert ("material.missing_for_device", False) in codes and ("material.no_runs", False) in codes
    assert not res.complete


def test_devices_use_their_own_consumption_rules():
    runs = [run("R1", samples=10, device="Phadia 1.0"), run("R2", samples=10, device="Phadia 2.0")]
    r = {**rules(device="Phadia 1.0", amount=1), **rules(device="Phadia 2.0", amount=3)}
    ms = [mat(device="Phadia 1.0"), mat(device="Phadia 2.0")]
    res = calculate(runs, ms, r, settings())
    assert [one(res, 0).quantity, one(res, 1).quantity] == [10, 30]


@pytest.mark.parametrize("round_to,expected", [("package", 1), ("material_unit", 4), ("consumption_unit", 200)])
def test_round_to_target_unit(round_to, expected):
    m = mat(article=art(capacity=64, per_package=4))
    assert one(calculate([run(samples=200)], [m], rules(), settings(round_to=round_to))).quantity == expected
