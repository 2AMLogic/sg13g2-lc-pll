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


def test_grid_is_the_committed_requests_153_units_in_order():
    keys = [(p["name"], t, v)
            for grid in (committed_request(s)["corners"] for s in (1, 2))
            for p in grid["process"] for t in grid["temperature_c"] for v in grid["params"]["vddv"]]
    assert m.expected() == keys
    assert len(keys) == 153 == len(set(keys))


def test_missing_and_nonconverged_units_are_listed_not_counted():
    rep = {"corners": [corner("TYP", 27, 2.97), corner("SLOW", 27, 2.97, exit_code=1)]}
    text = m.record([rep, {"corners": []}], "abc")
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
    rep = {"corners": [
        lost("TYP", "shard lost: shard 0: job klt-sim-aa11 was cancelled (klt sim --cancel)"),
        lost("SLOW", "shard lost: shard still unfinished (--collect-partial): remote job klt-sim-bb22 is unknown; "
                     "re-run --attach")]}
    text = m.record([rep, {"corners": []}], "abc")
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
    def rep(sha):
        return {"corners": [], "environment": {"netlist_closure": [{"path": "a.spice", "sha256": sha}]}}

    assert "`a.spice` `1111`" in m.record([rep("1111"), rep("1111")], "abc")
    with pytest.raises(ValueError, match="netlist closures"):
        m.record([rep("1111"), rep("2222")], "abc")
