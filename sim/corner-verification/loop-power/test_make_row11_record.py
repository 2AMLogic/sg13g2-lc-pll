"""Row 11 record: grid coverage, non-results left out, and no path to a pass."""
import json
import os
import sys

import pytest

m_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, m_dir)
import make_requests  # noqa: E402
import make_row11_record as m  # noqa: E402


def corner(proc, t, vdd, i=-5e-3, exit_code=0):
    meas = [{"name": "ipavg", "value": i}, {"name": "idavg", "value": i}, {"name": "tfb", "value": 60e-9},
            {"name": "fbr", "crossings": {"times": [50e-9, 70e-9, 90e-9, 110e-9]}}]
    return {"corner_id": "%s/novdd/%dC/params:vddv=%g" % (proc, t, vdd), "process": proc, "temperature_c": t,
            "engine_exit_code": exit_code, "measurements": meas}


def committed_request(stage):
    with open(os.path.join(m_dir, "request-row11-stage%d.json" % stage)) as f:
        return json.load(f)


def report(*corners):
    paths = ("sim/corner-verification/loop-power/loop_power_body.spice",
             "design/netlist/prescaler.spice", "design/netlist/divider.spice")
    closure = [{"path": path, "sha256": "a" * 64} for path in paths]
    return {"corners": list(corners), "environment": {"netlist_closure": closure}}


def test_grid_is_the_committed_requests_153_units_in_order():
    keys = [(p["name"], t, v)
            for grid in (committed_request(s)["corners"] for s in (1, 2))
            for p in grid["process"] for t in grid["temperature_c"] for v in grid["params"]["vddv"]]
    assert m.expected() == keys
    assert len(keys) == 153 == len(set(keys))


def test_missing_and_nonconverged_units_are_listed_not_counted():
    rep = report(corner("TYP", 27, 2.97), corner("SLOW", 27, 2.97, exit_code=1))
    text = m.record([rep, report()], "abc")
    assert "1 of 153 units are power results" in text and "152 units are not power results" in text
    assert "| SLOW | 27 | 2.97 | inconclusive |" in text and "not returned" in text


def test_over_limit_is_fail_and_under_limit_is_never_pass():
    assert m.verdict(m.rows_of([{"corners": [corner("TYP", 27, 2.97)]}])) == "fail"
    assert m.verdict(m.rows_of([{"corners": [corner("TYP", 27, 2.97, i=-1e-4)]}])) == "not graded"


def lost(proc, message):
    c = corner(proc, 27, 2.97, exit_code=None)
    c["diagnostics"] = [{"code": "lost_shard", "severity": "error", "message": message}]
    return c


def test_lost_units_carry_the_reports_own_reason():
    rep = report(
        lost("TYP", "shard lost: shard 0: job klt-sim-aa11 was cancelled (klt sim --cancel)"),
        lost("SLOW", "shard lost: shard still unfinished (--collect-partial): remote job klt-sim-bb22 is unknown; "
                     "re-run --attach"))
    text = m.record([rep, report()], "abc")
    assert "`klt-sim-aa11` was cancelled" in text
    assert "`klt-sim-bb22` was unfinished (unknown) at partial collection" in text
    assert "never launched" not in text
    assert "2 units lost (1 in cancelled jobs, 1 otherwise unreturned)" in text


def test_capacity_wait_is_reported_only_when_recorded():
    wait = {"requested_s": 1500.0, "source": "flag"}
    rep = {"environment": {"remote": {"fleet": [None, {"capacity_wait": wait}]}}, "corners": []}
    assert "capacity wait 1500 s (from flag) recorded on 1 of 1" in m.provenance(rep)
    assert "no capacity wait is recorded" in m.provenance({"corners": []})


@pytest.mark.parametrize("stage", (1, 2))
def test_requests_wait_for_capacity_and_match_the_generator(stage):
    committed = committed_request(stage)
    assert committed == make_requests.row11(stage)
    assert committed["batch"]["capacity_wait_s"] >= 600
    assert committed["batch"]["max_units_per_job"] == 9


def test_reports_on_different_netlists_are_rejected():
    reports = [report(), report()]
    reports[1]["environment"]["netlist_closure"][-1]["sha256"] = "a" * 63 + "b"
    with pytest.raises(ValueError, match="netlist closures"):
        m.record(reports, "abc")


def test_both_reports_missing_closure_are_rejected():
    with pytest.raises(ValueError, match="netlist closure"):
        m.record([{"corners": []}, {"corners": []}], "abc")


@pytest.mark.parametrize("missing", ["loop_power_body.spice", "prescaler.spice", "divider.spice"])
def test_same_missing_file_in_both_reports_is_rejected(missing):
    reports = [report(), report()]
    for rep in reports:
        env = rep["environment"]
        env["netlist_closure"] = [f for f in env["netlist_closure"] if os.path.basename(f["path"]) != missing]
    with pytest.raises(ValueError, match=missing):
        m.record(reports, "abc")


@pytest.mark.parametrize("digest", [None, "", "a" * 63, "z" * 64])
def test_same_invalid_hash_in_both_reports_is_rejected(digest):
    reports = [report(), report()]
    for rep in reports:
        rep["environment"]["netlist_closure"][-1]["sha256"] = digest
    with pytest.raises(ValueError, match="divider.spice"):
        m.record(reports, "abc")


def test_closures_match_by_path_in_any_order():
    reports = [report(), report()]
    reports[1]["environment"]["netlist_closure"].reverse()
    assert "`design/netlist/divider.spice` `aaaaaaaaaaaa`" in m.record(reports, "abc")
