from types import SimpleNamespace

import pytest

from app.domain.design import (
    Issue,
    check_parameters,
    check_runs,
    coerce_param,
    determination_totals,
    totals_by_device_type,
)


def run(**over):
    base = dict(
        run_id="R1", block_id="", timepoint="T0", condition="", instrument="I1", device_type="Phadia 2.0",
        samples=10, sample_replicates=2, pos_controls=1, pos_replicates=2, neg_controls=1, neg_replicates=2,
        calib_curves=1, calib_points=6, calib_replicates=2, curve_controls=2, cc_replicates=2,
    )
    base.update(over)
    return SimpleNamespace(**base)


def test_totals_are_split_by_determination_type():
    t = determination_totals([run()])
    assert (t.samples, t.positive_controls, t.negative_controls, t.calibrator, t.curve_controls) == (20, 2, 2, 12, 4)
    assert t.total == 40


def test_sample_total_matches_uniform_design_example():
    # 360 Probenbestimmungen vor Buffer: 6 Runs x 30 Proben x 2 Replikate; Kontrollen/Kalibration separat
    runs = [run(run_id=f"R{i}", samples=30, sample_replicates=2) for i in range(6)]
    t = determination_totals(runs)
    assert t.samples == 360
    assert t.calibrator == 6 * 12  # je Run, nicht pauschal multipliziert


def test_calibration_is_per_run_and_runs_can_differ():
    runs = [run(run_id="A", calib_curves=2), run(run_id="B", calib_curves=0, curve_controls=0)]
    t = determination_totals(runs)
    assert t.calibrator == 2 * 6 * 2 + 0
    assert t.curve_controls == 4


def test_zero_is_a_value_and_missing_is_reported():
    assert determination_totals([run(pos_controls=0)]).positive_controls == 0
    issues = check_runs([run(pos_controls=None)])
    assert Issue("run.field_missing", "R1", "pos_controls") in issues
    assert check_runs([run(pos_controls=0)]) == []


def test_run_checks_cover_ids_and_distribution():
    assert check_runs([]) == [Issue("runs.none")]
    dup = check_runs([run(), run()])
    assert Issue("run.id_duplicate", "R1", "run_id") in dup
    assert Issue("run.id_missing", "#1", "run_id") in check_runs([run(run_id="")])
    assert Issue("run.field_missing", "R1", "device_type") in check_runs([run(device_type="")])
    assert Issue("run.field_missing", "R1", "instrument") in check_runs([run(instrument="")])


def test_totals_by_device_type_add_up():
    runs = [run(run_id="A", device_type="Phadia 1.0"), run(run_id="B"), run(run_id="C")]
    by = totals_by_device_type(runs)
    assert by["Phadia 1.0"].total == 40 and by["Phadia 2.0"].total == 80
    assert sum(v.total for v in by.values()) == determination_totals(runs).total


@pytest.mark.parametrize(
    "datatype,raw,expected",
    [
        ("int", "5", 5),
        ("int", 0, 0),
        ("decimal", "10,5", 10.5),
        ("decimal", 0, 0.0),
        ("bool", False, False),
        ("date", "2027-01-31", "2027-01-31"),
        ("text", "  x ", "x"),
        ("int", "", None),
        ("int", None, None),
    ],
)
def test_coerce_param_accepts_valid_values(datatype, raw, expected):
    assert coerce_param(datatype, raw) == expected


@pytest.mark.parametrize(
    "datatype,raw",
    [("int", "abc"), ("int", 1.5), ("int", True), ("decimal", "x"), ("bool", "yes"), ("date", "31.01.2027")],
)
def test_coerce_param_rejects_malformed_values(datatype, raw):
    with pytest.raises(ValueError):
        coerce_param(datatype, raw)


def test_choice_must_be_listed():
    assert coerce_param("choice", "a", ["a", "b"]) == "a"
    with pytest.raises(ValueError):
        coerce_param("choice", "c", ["a", "b"])


def test_missing_parameters_are_reported_but_zero_is_not_missing():
    schema = [{"key": "buffer"}, {"key": "diluent"}]
    assert check_parameters(schema, {"buffer": 0, "diluent": None}) == [Issue("param.missing", "diluent")]
