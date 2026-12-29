"""Row 11 record: grid coverage, non-results left out, and no path to a pass."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_row11_record as m  # noqa: E402


def corner(proc, t, vdd, i=-5e-3, exit_code=0):
    meas = [{"name": "ipavg", "value": i}, {"name": "idavg", "value": i}, {"name": "tfb", "value": 60e-9},
            {"name": "fbr", "crossings": {"times": [50e-9, 70e-9, 90e-9, 110e-9]}}]
    return {"corner_id": "%s/novdd/%dC/params:vddv=%g" % (proc, t, vdd), "process": proc, "temperature_c": t,
            "engine_exit_code": exit_code, "measurements": meas}


def test_grid_is_153():
    assert len(m.expected()) == 153 == len(set(m.expected()))


def test_missing_and_nonconverged_units_are_listed_not_counted():
    rep = {"corners": [corner("TYP", 27, 2.97), corner("SLOW", 27, 2.97, exit_code=1)]}
    text = m.record([rep, {"corners": []}], "abc")
    assert "1 of 153 units are power results" in text and "152 units are not power results" in text
    assert "| SLOW | 27 | 2.97 | inconclusive |" in text and "not returned" in text


def test_over_limit_is_fail_and_under_limit_is_never_pass():
    assert m.verdict(m.rows_of([{"corners": [corner("TYP", 27, 2.97)]}])) == "fail"
    assert m.verdict(m.rows_of([{"corners": [corner("TYP", 27, 2.97, i=-1e-4)]}])) == "not graded"
