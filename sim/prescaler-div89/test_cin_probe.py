import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import cin_probe as cp

HERE = Path(__file__).resolve().parent


def unit(p, t, v, cctl, c=1.9e-15, status="pass"):
    ms = [{"name": "op.i_vdd", "value": 2e-3}]
    for n, f in cp.FREQS:
        for s in "pn":
            ms += [{"name": "%s.b%s" % (n, s), "value": 2 * math.pi * f * (c + cctl)},
                   {"name": "%s.g%s" % (n, s), "value": -3e-5}]
    return {"process": p, "temperature_c": t, "status": status, "params": {"vddv": v, "cctl": cctl},
            "measurements": ms if status == "pass" else [], "diagnostics": []}


def report(sha=None, **kw):
    cs = [unit(p, t, v, cc, **kw) for p in ("SLOW", "TYP", "FAST") for t in (-40, 27, 125)
          for v in cp.SUPPLIES for cc in (0, cp.CONTROL_F)]
    return {"corners": cs, "environment": {"netlist_closure": [
        {"path": "design/netlist/prescaler.spice", "sha256": sha or cp.PINNED_SHA256}]}}


def test_committed_netlist_and_request_are_current():
    cp.check_netlist()
    assert cp.REQUEST.read_text() == cp.request_text()


def test_serial_bound_fits_one_job():
    req = cp.request()
    assert req["batch"]["max_units_per_job"] * req["options"]["timeout_s"] + 120 <= req["batch"]["job_timeout_s"]
    assert req["options"]["timeout_s"] >= 300  # the nominal unit alone takes 87 s


def test_inductive_reading_is_named():
    r = report(c=-1e-15)
    rows, v = cp.grade(r)
    assert v["budget"]["ac5p0"] == "INCOMPLETE" and "not capacitive" in rows[0]["unit"]["reason"]
    assert "not capacitive" in cp.render(r, "id", "c", "r.gz", "h", "h")


def test_unit_without_params_is_a_missing_corner():
    r = report()
    r["corners"][0]["params"] = None
    assert sum(not x["ok"] for x in cp.grade(r)[0]) == 1


def test_grade_pass_and_control():
    rows, v = cp.grade(report())
    assert len(rows) == 27 and v["budget"] == {"ac5p0": "PASS", "ac5p5": "PASS"} and v["control"] == "PASS"


def test_over_budget_is_a_failure():
    assert cp.grade(report(c=2.2e-15))[1]["budget"]["ac5p0"] == "FAIL"


def test_dead_control_fails():
    r = report()
    for c in r["corners"]:
        if c["params"]["cctl"]:
            c.update(unit(c["process"], c["temperature_c"], c["params"]["vddv"], 0), params=c["params"])
    assert cp.grade(r)[1]["control"] == "FAIL"


def test_failed_or_missing_corner_is_ungraded():
    r = report()
    r["corners"][0].update(status="error", measurements=[])
    del r["corners"][-2]
    rows, v = cp.grade(r)
    assert sum(not x["ok"] for x in rows) == 2 and v["budget"]["ac5p0"] == "INCOMPLETE"
    assert "UNGRADED" in cp.render(r, "id", "c", "r.gz", "h", "h")


def test_nominal_comparison_uses_verified_netlist_hash():
    md = cp.render(report(), "id", "c", "r.gz", "h", "h")
    header = next(line for line in md.splitlines() if line.startswith("- **Netlist**"))
    nominal = next(line for line in md.splitlines() if line.startswith("| this run,"))
    sha = header.split("sha256 `")[1].split("`")[0]
    assert sha == cp.PINNED_SHA256
    assert nominal.split("`")[1] == sha[:8]


def test_record_refuses_another_netlist(tmp_path):
    rep = tmp_path / "report.json"
    rep.write_text(json.dumps(report(sha="0" * 64)))
    with pytest.raises(SystemExit, match="not the pinned"):
        cp.main(["record", "--report", str(rep), "--out-dir", str(tmp_path / "out"), "--id", "x", "--commit", "y"])
    assert not (tmp_path / "out").exists()


def test_run_stops_on_a_changed_netlist_before_submitting(tmp_path):
    """A copy of the tree with one netlist byte changed: `run` exits without calling klt (a stub that leaves a mark)."""
    root = tmp_path / "repo"
    shutil.copytree(HERE.parent, root / "sim", ignore=shutil.ignore_patterns("records", "__pycache__"))
    net = root / "design/netlist/prescaler.spice"
    net.parent.mkdir(parents=True)
    net.write_text(cp.NETLIST.read_text() + "* changed\n")
    stub = tmp_path / "bin/klt"
    stub.parent.mkdir()
    stub.write_text("#!/bin/sh\ntouch %s\n" % (tmp_path / "called"))
    stub.chmod(0o755)
    p = subprocess.run([sys.executable, str(root / "sim/prescaler-div89/cin_probe.py"), "run", "-o", str(tmp_path / "o")],
                       capture_output=True, text=True, env={"PATH": "%s:/usr/bin:/bin" % stub.parent})
    assert p.returncode != 0 and "not the pinned" in p.stderr and not (tmp_path / "called").exists()
