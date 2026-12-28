#!/usr/bin/env python3
"""The stage-2 classifier's outcomes (issue #97). `tfb` alone reads "fewer than four FB rises"
the same way whether the divider stopped, divided by the wrong modulus, or was still one edge
short of the window: these tests pin the `fbr` series as the evidence that tells them apart."""
import importlib.util
import json
import os
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_module():
    spec = importlib.util.spec_from_file_location("lp_classify_stage2", os.path.join(HERE, "classify_stage2.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cs = _load_module()
N = 1e-9


def _corner(times, tfb=60 * N, proc="TYP", t=27, vdd=3.63, fbmax=3.6, fbmin=0.03, **kw):
    """A finished corner whose FB rose at `times` (seconds); `tfb=None` when the fourth rise is missing."""
    c = {
        "corner_id": "%s/novdd/%dC/params:vddv=%s" % (proc, t, vdd), "process": proc, "temperature_c": t,
        "status": "pass", "runtime_s": 500.0, "engine_exit_code": 0, "engine_killed_by_signal": None,
        "measurements": [
            {"name": "ipavg", "value": -2e-3, "status": "pass"}, {"name": "idavg", "value": -6e-3, "status": "pass"},
            {"name": "tfb", "value": tfb, "status": "pass" if tfb is not None else "not_reached"},
            {"name": "fbmax", "value": fbmax, "status": "pass"}, {"name": "fbmin", "value": fbmin, "status": "pass"},
            {"name": "fbr", "value": len(times), "status": "pass", "crossings": {"times": list(times), "edges": ["rise"] * len(times)}},
        ],
        "diagnostics": [],
    }
    c.update(kw)
    return c


def test_four_rises_20_ns_apart_divide():
    r = cs.grade([cs.classify(_corner([47.0268 * N, 67.0267 * N, 87.0267 * N, 107.0268 * N]))])[0]
    assert r["outcome"] == "divides" and r["reason"] == ""
    assert r["pp"] == 7.26 and r["pd"] == 21.78 and r["sum"] == 30.75


def test_three_rises_20_ns_apart_is_short_of_the_grade_not_a_failure():
    """The fourth edge fell after 120 ns: the window ended too early to call it either way."""
    r = cs.classify(_corner([78 * N, 98 * N, 118 * N], tfb=None))
    assert r["outcome"] == "divides_partial"
    assert "window ends before another expected rise" in r["reason"]


@pytest.mark.parametrize("times", [[42, 62], [42, 62, 82]])
def test_incomplete_sequence_with_time_for_another_rise_is_missing_division(times):
    r = cs.classify(_corner([t * N for t in times], tfb=None))
    assert r["outcome"] == "missing_division"
    assert "time for another" in r["reason"]


def test_44_ns_spacing_is_wrong_division_with_only_two_rises():
    """The TYP/27 C/3.63 V failure of the November record: two rises, 44 ns apart, tfb unreached."""
    r = cs.classify(_corner([45 * N, 89 * N], tfb=None))
    assert r["outcome"] == "wrong_division"
    assert r["reason"] == "FB rises 44.00 ns apart, outside the stage-2 window"


def test_divide_by_99_is_inside_the_stage2_window_and_is_still_wrong_division():
    """19.80 ns from 5.0 GHz is N = 99: the SLOW/125 C corners of the 2026-12-21 grid. The 19.5-20.5 ns
    window and tfb (59.4 ns) both admit it; only the implied modulus shows it."""
    r = cs.classify(_corner([54.43 * N, 74.23 * N, 94.02 * N, 113.82 * N], tfb=59.395 * N))
    assert r["outcome"] == "wrong_division" and r["modulus"] == 99
    assert r["reason"] == "FB period 19.80 ns divides by 99: inside the stage-2 window, not N = 100"
    assert r["tfb"] is not None and cs.TFB_LO <= r["tfb"] <= cs.TFB_HI


def test_divide_by_101_is_wrong_division_too():
    r = cs.classify(_corner([50 * N, 70.2 * N, 90.4 * N, 110.6 * N], tfb=60.6 * N))
    assert r["outcome"] == "wrong_division" and r["modulus"] == 101


def test_measured_jitter_of_the_dividing_corners_stays_a_divide():
    """The grid's N = 100 corners read 19.997-20.007 ns per period."""
    r = cs.classify(_corner([54.87 * N, 74.877 * N, 94.88 * N, 114.882 * N], tfb=60.012 * N))
    assert r["outcome"] == "divides" and r["modulus"] == 100


def test_faster_than_50_mhz_is_wrong_division_even_with_four_rises():
    r = cs.classify(_corner([42 * N, 52 * N, 62 * N, 72 * N, 82 * N], tfb=30 * N))
    assert r["outcome"] == "wrong_division"


def test_no_rise_is_missing_division():
    r = cs.classify(_corner([], tfb=None, fbmax=0.2, fbmin=0.02))
    assert r["outcome"] == "missing_division" and r["edges"] == []


def test_one_rise_then_no_further_rise_is_missing_division():
    r = cs.classify(_corner([45 * N], tfb=None))
    assert r["outcome"] == "missing_division"
    assert "no further rise" in r["reason"]


def test_one_rise_just_before_the_window_end_is_inconclusive():
    r = cs.classify(_corner([112 * N], tfb=None))
    assert r["outcome"] == "inconclusive"
    assert "less than a period before 120 ns" in r["reason"]


def test_timeout_killed_engine_is_inconclusive():
    r = cs.classify(_corner([], tfb=None, engine_killed_by_signal="SIGTERM", status="error"))
    assert r["outcome"] == "inconclusive" and "SIGTERM" in r["reason"]


def test_error_diagnostic_is_inconclusive_even_with_a_zero_exit():
    c = _corner([47 * N, 67 * N, 87 * N, 107 * N])
    c["diagnostics"] = [{"code": "ngspice_fatal", "severity": "error", "message": "timestep too small"}]
    r = cs.classify(c)
    assert r["outcome"] == "inconclusive" and r["reason"] == "ngspice_fatal"


def test_nonzero_exit_is_inconclusive():
    assert cs.classify(_corner([], tfb=None, engine_exit_code=1))["outcome"] == "inconclusive"


def test_non_dividing_corner_keeps_its_rail_power_but_has_no_row_11_sum():
    rows = cs.grade([cs.classify(_corner([], tfb=None)),
                     cs.classify(_corner([54.43 * N, 74.23 * N, 94.02 * N, 113.82 * N], tfb=59.395 * N)),
                     cs.classify(_corner([47 * N, 67 * N, 87 * N, 107 * N])),
                     cs.classify(_corner([], tfb=None, engine_killed_by_signal="SIGTERM"))])
    assert rows[0]["sum"] is None and rows[0]["pp"] == 7.26 and rows[2]["sum"] > 0
    assert rows[1]["sum"] is None and rows[1]["pd"] == 21.78
    assert rows[3]["pp"] is None and rows[3]["sum"] is None


@pytest.mark.parametrize("tfb", [60 * N, 59.4 * N, 60.6 * N, None])
def test_without_the_edge_series_tfb_is_inconclusive(tfb):
    c = _corner([47 * N, 67 * N, 87 * N, 107 * N], tfb=tfb)
    for m in c["measurements"]:
        if m["name"] == "fbr":
            m.pop("crossings")
    r = cs.classify(c)
    assert r["outcome"] == "inconclusive"
    assert "tfb cannot establish N" in r["reason"]


def test_truncated_edge_series_is_inconclusive():
    c = _corner([47 * N, 67 * N, 87 * N, 107 * N])
    c["measurements"][-1]["crossings"]["truncated"] = True
    assert cs.classify(c)["outcome"] == "inconclusive"


def test_report_jobs_and_versions_are_collected_from_the_fleet_blocks():
    report = {"environment": {"engine_version": 47, "remote": {
        "job_id": "klt-sim-aaaa", "runner_klt_version": "0.10.0", "client_klt_version": "0.10.10.dev164",
        "instance_type": "c7i.4xlarge",
        "fleet": [{"job_id": "klt-sim-aaaa", "instance_type": "c7i.4xlarge", "runner_klt_version": "0.10.0", "engine_version": 47},
                  {"job_id": "klt-sim-bbbb", "instance_type": "m7i.4xlarge", "runner_klt_version": "0.10.0", "engine_version": 47}]}}}
    assert cs.jobs_of(report) == ["klt-sim-aaaa", "klt-sim-bbbb"]
    assert cs.instances_of(report) == ["c7i.4xlarge", "m7i.4xlarge"]
    assert cs.runner_version(report) == ["0.10.0"]


def test_model_pin_check_reads_the_fleet_digests_against_pins():
    pins = json.load(open(cs.ngpin.PINS))
    libs = [{"name": n, "sha256": h} for n, h in sorted(pins["pdk"]["model_libs_sha256"].items())]
    osdi = [{"entry": "$PDK_ROOT/x/" + os.path.basename(pins[k]["osdi"]), "sha256": pins[k]["osdi_sha256"]}
            for k in ("psp103", "psp103_nqs", "r3_cmc")]
    ok = cs.model_pin_check({"environment": {"corner_section_libs": libs, "osdi_preload_runner_resolved": osdi}})
    assert ok == "the %d model and OSDI libraries the fleet loaded hash to `sim/pins.json`" % (len(libs) + len(osdi))
    bad = json.loads(json.dumps(libs))
    bad[0]["sha256"] = "0" * 64
    text = cs.model_pin_check({"environment": {"corner_section_libs": bad}})
    assert text.startswith("**mismatch**") and "`%s`" % bad[0]["name"] in text
    assert "no model-library digests" in cs.model_pin_check({"environment": {}})


def test_record_reads_gzipped_report_and_states_the_pin(tmp_path):
    report = {"environment": {"engine_version": 47, "remote": {"job_id": "klt-sim-aaaa", "client_klt_version": "x"}},
              "corners": [_corner([47 * N, 67 * N, 87 * N, 107 * N])]}
    import gzip
    p = tmp_path / "r.json.gz"
    p.write_bytes(gzip.compress(json.dumps(report).encode()))
    assert cs.read_report(str(p))["corners"] == report["corners"]
    rows = cs.grade([cs.classify(c) for c in report["corners"]])
    text = cs.record(report, rows, "abc1234", "deadbeef", "klt sim request-stage2-res.json")
    assert "**Simulated, not measured. 1 of 18 corners divide" in text
    assert "17 of 18 grid corners are unreported" in text
    assert "`ngspice-47`" in text and "**match**" in text
    assert "`klt-sim-aaaa`" in text and "deadbeef" in text
    assert "| TYP | 27 | 3.63 | divides |" in text
    out = tmp_path / "rec.md"
    out.write_text("old")
    import pytest
    with pytest.raises(SystemExit):
        import sys
        sys.argv = ["classify_stage2.py", "--report", str(p), "--out", str(out)]
        cs.main()
    assert out.read_text() == "old"


def test_record_rejects_overlapping_retries_of_the_same_grid_corner(tmp_path, monkeypatch, capsys):
    corner = _corner([47 * N, 67 * N, 87 * N, 107 * N])
    retry = dict(corner, corner_id=corner["corner_id"] + "/retry")
    report = tmp_path / "r.json"
    report.write_text(json.dumps({"corners": [corner, retry] * 9}))
    out = tmp_path / "record.md"
    monkeypatch.setattr(cs.sys, "argv", ["classify_stage2.py", "--report", str(report), "--out", str(out)])
    with pytest.raises(SystemExit) as exc:
        cs.main()
    assert exc.value.code == 2
    assert "duplicate stage-2 corner" in capsys.readouterr().err
    assert not out.exists()


def test_record_rejects_non_grid_corner():
    corner = _corner([47 * N, 67 * N, 87 * N, 107 * N], vdd=3.3)
    report = {"corners": [corner]}
    rows = cs.grade([cs.classify(corner)])
    with pytest.raises(ValueError, match="outside the stage-2 C-grid"):
        cs.record(report, rows, "abc1234", "deadbeef", "")


def test_archived_grid_reports_complete_coverage():
    report = cs.read_report(os.path.join(HERE, "records/20261221-45e9833-stage2-division-klt-report.json.gz"))
    rows = cs.grade([cs.classify(c) for c in report["corners"]])
    text = cs.record(report, rows, "45e9833", "deadbeef", "")
    assert "14 of 18 corners divide by 100" in text
    assert "4 converge with wrong division" in text
    assert "grid corners are unreported" not in text


def test_nominal_ramped_run_supports_row_11_subtotal():
    # The DC-start bench produced no measurements on this divider. Check the
    # separate fleet run's edge series before using its rail currents.
    report = cs.read_report(os.path.join(
        HERE, "..", "..", "loop-power", "records", "20261221-1eb2590-ramped-nominal-klt-report.json.gz"
    ))
    corner, = report["corners"]
    row, = cs.grade([cs.classify(corner)])
    assert (row["t"], row["vdd"]) == (27, 3.3)
    assert row["outcome"] == cs.DIVIDES
    assert row["modulus"] == 100
    assert len(row["edges"]) == 4
    assert round(row["pp"], 2) == 6.37
    assert round(row["pd"], 2) == 20.24
    assert round(row["sum"], 2) == 28.32
