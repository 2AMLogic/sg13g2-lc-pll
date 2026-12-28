"""Envelope tests, incl. the negative controls: an out-of-range Kvco or I_cp must be flagged."""
import hashlib
import json
import re
import subprocess
import sys

import pytest

import envelope as env
import loop_model as lm


def _icp(a):
    return [("TYP/test", "I_up", a)]


def test_nominal_point_reproduces_loop_model_json():
    import json
    flt = env._flt()
    ref = json.loads((lm.HERE / "results" / "loop-model.json").read_text())["design_point"]
    (r,) = env.envelope(flt, _icp(lm.ICP_DESIGN_A), [lm.KVCO_DESIGN_HZ_PER_V])
    assert abs(r["f_c_hz"] - ref["f_c_hz"]) < 1.0 and abs(r["pm_deg"] - ref["pm_deg"]) < 1e-9


def test_extracted_icp_spread_stays_in_row5():
    rows = env.envelope(env._flt(), [("c", "I_up", 191.35e-6), ("c", "I_dn", 205.52e-6)])
    assert not [r for r in rows if r["violations"]]


def test_negative_control_kvco_out_of_range_is_flagged():
    rows = env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A), [3 * lm.KVCO_RANGE_HZ_PER_V[1]])
    assert rows[0]["violations"] and "f_c outside" in rows[0]["violations"][0]


def test_negative_control_icp_out_of_range_is_flagged():
    rows = env.envelope(env._flt(), _icp(20e-6), [lm.KVCO_DESIGN_HZ_PER_V])
    assert rows[0]["violations"]


def test_binding_picks_extremes():
    rows = env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A))
    b = env.binding(rows)
    assert b["f_c_min"]["kvco_hz_per_v"] == min(lm.KVCO_GRID) and b["f_c_max"]["kvco_hz_per_v"] == max(lm.KVCO_GRID)


def _doc(rows):
    verdict = "PASS" if not [r for r in rows if r["violations"]] else "FAIL"
    b = env.binding(rows)
    return env.model_run_doc(verdict, env._flt(), b, rows, "icp-corners-klt-report.json.gz",
                             "ab" * 32, "sim/cp-dc/records/icp-corners-klt-report.json.gz")


def test_model_run_doc_carries_required_keys():
    doc = _doc(env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A)))
    assert {"schema_version", "kind", "status", "method", "measurements"} <= set(doc)
    assert doc["kind"] == "model-run"
    assert isinstance(doc["schema_version"], int) and not isinstance(doc["schema_version"], bool)
    assert doc["schema_version"] == 1
    assert doc["status"] == "pass" and doc["verdict"] == "PASS"
    assert {"verdict", "points", "binding", "loop_filter"} <= set(doc)


def test_model_run_doc_status_is_lowercase_not_the_verdict():
    rows = env.envelope(env._flt(), _icp(20e-6), [lm.KVCO_DESIGN_HZ_PER_V])
    doc = _doc(rows)
    assert doc["verdict"] == "FAIL" and doc["status"] == "fail"


def test_model_run_doc_measurements_carry_row5_limits():
    doc = _doc(env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A)))
    limited = [m for m in doc["measurements"] if isinstance(m, dict) and m.get("limits")]
    assert limited, "no limits-bearing measurement: the grader's no_limits_checked refusal applies"
    for m in limited:
        assert set(m["limits"]) <= {"min", "max"}
    assert {"f_c_mhz", "pm_deg"} <= {m["name"] for m in limited}
    fc = {m["name"]: m for m in limited}["f_c_mhz"]
    assert fc["limits"] == {"min": 0.5, "max": 2.0} and fc["unit"] == "MHz"
    assert {m["name"]: m for m in limited}["pm_deg"]["limits"] == {"min": 45.0}


def test_no_limits_measurement_would_fail_the_limits_guard():
    doc = _doc(env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A)))
    stripped = [dict(m, limits=None) for m in doc["measurements"]]
    assert not [m for m in stripped if isinstance(m, dict) and m.get("limits")]


def test_model_run_doc_corners_carry_point_status():
    rows = env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A))
    doc = _doc(rows)
    assert len(doc["corners"]) == len(rows)
    assert all(c["status"] == "pass" for c in doc["corners"])
    assert all((c["status"] == "pass") == (not r["violations"]) for c, r in zip(doc["corners"], rows))
    assert doc["corners"][0]["f_c_hz"] == rows[0]["f_c_hz"]


def test_model_run_doc_failing_point_is_flagged_in_corners():
    rows = env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A), [3 * lm.KVCO_RANGE_HZ_PER_V[1]])
    doc = _doc(rows)
    assert doc["status"] == "fail"
    assert [c for c in doc["corners"] if c["status"] == "fail"]
    assert not [c for c in doc["corners"] if c["status"] == "pass"]


def test_model_run_doc_method_states_method_and_inputs():
    doc = _doc(env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A)))
    m = doc["method"]
    assert "Method L" in m and "spec section 3" in m and "spec section 4" in m
    assert "icp-corners-klt-report.json.gz" in m and "nominal" in m


def test_model_run_doc_worst_case_matches_binding():
    doc = _doc(env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A)))
    b = doc["binding"]
    fc = {m["name"]: m for m in doc["measurements"]}["f_c_mhz"]
    vals = {b["f_c_min"]["f_c_hz"] / 1e6, b["f_c_max"]["f_c_hz"] / 1e6}
    assert fc["worst_case"]["corner_id"] in (b["f_c_min"]["corner_id"], b["f_c_max"]["corner_id"])
    assert fc["worst_case"]["value"] in vals
    assert fc["worst_case"]["margin"] >= 0.0
    pm = {m["name"]: m for m in doc["measurements"]}["pm_deg"]
    assert pm["worst_case"]["corner_id"] == b["pm_min"]["corner_id"]
    assert abs(pm["worst_case"]["value"] - b["pm_min"]["pm_deg"]) < 1e-12


def test_model_run_doc_provenance_names_the_icp_input():
    doc = _doc(env.envelope(env._flt(), _icp(lm.ICP_DESIGN_A)))
    inp = doc["provenance"]["input"]
    assert inp["path"] == "sim/cp-dc/records/icp-corners-klt-report.json.gz"
    # `klt signoff` binds a manifest citation through provenance.input.content_hash
    # (sha256:-prefixed); a bare-hex key would make every pinned citation
    # unverifiable_provenance (#304).
    assert inp["content_hash"] == "sha256:" + "ab" * 32
    assert "sha256" not in inp or inp.get("sha256") is None


# --- The shared I_cp reader wiring and the CLI on the three inputs of #368. ---

ARCHIVE = lm.HERE.parent / "cp-dc" / "records" / "20261103-030519-221e27b-icp-corners-klt-report.json.gz"


def _icp_report_dict():
    import gzip
    return json.loads(gzip.decompress(ARCHIVE.read_bytes()))


def _cli(*args):
    return subprocess.run([sys.executable, str(lm.HERE / "envelope.py"), *args],
                          capture_output=True, text=True)


def test_load_icp_points_reads_the_archive_converted_to_amps():
    pts = env.load_icp_points(_icp_report_dict())
    assert len(pts) == 36
    assert {w for _, w, _ in pts} == {"I_up", "I_dn"}
    assert all(150e-6 < a < 250e-6 for _, _, a in pts)


def test_cli_accepts_the_original_archive(tmp_path):
    out = tmp_path / "out"
    r = _cli("--icp-report", str(ARCHIVE), "--out-dir", str(out), "--id", "t")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (out / "t-row5-envelope.md").exists()
    doc = json.loads((out / "t-row5-envelope.json").read_text())
    assert doc["verdict"] == "PASS" and len(doc["points"]) == 180


@pytest.mark.parametrize("how", [lambda d: d.__setitem__("corners", d["corners"][:1]),
                                 lambda d: d.__setitem__("corners", d["corners"][:-1] + [d["corners"][0]])],
                         ids=["incomplete", "duplicate"])
def test_cli_refuses_an_altered_grid_before_writing(tmp_path, how):
    d = _icp_report_dict()
    how(d)
    report = tmp_path / "altered.json"
    report.write_text(json.dumps(d))
    out = tmp_path / "out"
    r = _cli("--icp-report", str(report), "--out-dir", str(out), "--id", "t")
    assert r.returncode != 0, r.stdout + r.stderr
    assert "corner" in (r.stderr + r.stdout)
    assert not out.exists() or not any(out.iterdir())


# --- The Inputs row's corner count is derived from the request, never typed (#397). ---

def _narrowed_cp_request(d, tmp_path):
    """A cp request copy cut down to the grid point of the report's first corner."""
    import icp_report
    req = icp_report.load_request()
    first = d["corners"][0]
    req["corners"]["process"] = [p for p in req["corners"]["process"] if p["name"] == first["process"]]
    req["corners"]["supply_v"] = {r: [v for v in vs if v == first["supply_v"][r]]
                                  for r, vs in req["corners"]["supply_v"].items()}
    req["corners"]["temperature_c"] = [t for t in req["corners"]["temperature_c"]
                                       if t == first["temperature_c"]]
    narrowed = tmp_path / "narrowed.request.json"
    narrowed.write_text(json.dumps(req))
    return narrowed


def test_inputs_row_derives_the_corner_count_from_a_narrowed_request(tmp_path, monkeypatch):
    import icp_report
    d = _icp_report_dict()
    d["corners"] = d["corners"][:1]
    report = tmp_path / "one-corner.json"
    report.write_text(json.dumps(d))
    monkeypatch.setattr(icp_report, "REQUEST_PATH", _narrowed_cp_request(d, tmp_path))
    out = tmp_path / "out"
    assert env.main(["--icp-report", str(report), "--out-dir", str(out), "--id", "t"]) == 0
    md = (out / "t-row5-envelope.md").read_text()
    assert "the 2 currents (I_up and I_dn at each of the 1 supply sub-corners" in md
    assert "the 18 supply sub-corners" not in md


def test_inputs_row_derives_the_corner_count_from_a_widened_request(tmp_path, monkeypatch):
    import icp_report
    d = _icp_report_dict()
    req = icp_report.load_request()
    req["corners"]["temperature_c"] = req["corners"]["temperature_c"] + [85]
    widened = tmp_path / "widened.request.json"
    widened.write_text(json.dumps(req))
    d["corners"] = d["corners"] + [dict(c, temperature_c=85) for c in d["corners"]
                                   if c["temperature_c"] == -40]
    report = tmp_path / "24-corner.json"
    report.write_text(json.dumps(d))
    monkeypatch.setattr(icp_report, "REQUEST_PATH", widened)
    out = tmp_path / "out"
    assert env.main(["--icp-report", str(report), "--out-dir", str(out), "--id", "t"]) == 0
    md = (out / "t-row5-envelope.md").read_text()
    assert "the 48 currents (I_up and I_dn at each of the 24 supply sub-corners" in md
    assert "the 18 supply sub-corners" not in md


# --- The operating point is an input (#709): --params, and with none loop_model's constants. ---

FALLBACK_N_SRC = "spec section 2 row 2 fallback: a 100 MHz reference at the same 5.0 GHz output"
FALLBACK_FREF_SRC = "spec section 2 row 2 fallback"


def _params(tmp_path, name="params.json", **fields):
    """A complete parameters file at the row 2 fallback, gated at the row 5 PM >= 60 deg stretch."""
    doc = json.loads(json.dumps(lm.DEFAULT_PARAMS))
    doc.update(N={"value": 50, "source": FALLBACK_N_SRC}, f_ref_hz={"value": 100e6, "source": FALLBACK_FREF_SRC},
               pm_min_deg={"value": 60.0, "source": "spec section 2 row 5 stretch"})
    doc.update(fields)
    path = tmp_path / name
    path.write_text(json.dumps(doc))
    return str(path)


def test_envelope_takes_its_operating_point_from_op(tmp_path):
    """No op given is the default op; N = 50 at the design point is f_c 1.808 MHz, short of PM >= 60 deg."""
    flt = env._flt()
    assert env.envelope(flt, _icp(lm.ICP_DESIGN_A)) == env.envelope(flt, _icp(lm.ICP_DESIGN_A), op=lm.DEFAULT_OP)
    op = lm.OperatingPoint.from_file(_params(tmp_path))
    (r,) = env.envelope(flt, _icp(lm.ICP_DESIGN_A), [480e6], op)
    assert round(r["f_c_hz"] / 1e6, 3) == 1.808 and round(r["pm_deg"], 1) == 45.1
    assert r["violations"] == ["PM < 60 deg"]


def test_cli_takes_a_params_file_and_states_it(tmp_path):
    """A non-default run to a scratch --out-dir: the record text shows the supplied values and sources."""
    params = _params(tmp_path)
    out = tmp_path / "out"
    r = _cli("--icp-report", str(ARCHIVE), "--out-dir", str(out), "--id", "t", "--params", params)
    assert r.returncode == 1, r.stdout + r.stderr  # the committed filter was sized for N = 100: row 5 fails
    md = (out / "t-row5-envelope.md").read_text()
    doc = json.loads((out / "t-row5-envelope.json").read_text())
    assert "N = 50, f_ref = 100 MHz." in md
    assert "MHz against [0.5, 2.0]; PM minimum" in md and re.search(r"deg against >= 60\.\*\*", md), md.splitlines()[2]
    assert FALLBACK_N_SRC in md and FALLBACK_FREF_SRC in md and "PM >= 60 deg (spec section 2 row 5 stretch)" in md
    assert "(sha256 %s)" % hashlib.sha256(open(params, "rb").read()).hexdigest() in md
    assert doc["verdict"] == "FAIL" and doc["status"] == "fail"
    assert {m["name"]: m for m in doc["measurements"]}["pm_deg"]["limits"] == {"min": 60.0}
    assert {m["name"]: m for m in doc["measurements"]}["f_c_mhz"]["limits"] == {"min": 0.5, "max": 2.0}
    assert "N = 50, f_ref = 100 MHz)" in doc["method"] and FALLBACK_N_SRC in doc["method"]


def test_cli_default_record_text_is_unchanged_at_the_default_operating_point(tmp_path):
    """No --params: the Method line still reads N = 100, f_ref = 50 MHz and carries no parameters-file note."""
    out = tmp_path / "out"
    r = _cli("--icp-report", str(ARCHIVE), "--out-dir", str(out), "--id", "t")
    assert r.returncode == 0, r.stdout + r.stderr
    md = (out / "t-row5-envelope.md").read_text()
    assert "N = 100, f_ref = 50 MHz." in md and "MHz against [0.5, 2.0]; PM minimum" in md
    # the result line of the committed records, e.g. sim/loop-model/records/20261115-101634-6a08197-row5-envelope.md
    assert re.search(r"PM minimum 52\.48 deg against >= 45\.\*\*", md), md.splitlines()[2]
    assert "parameters file" not in md and "Operating point" not in md


def test_cli_refuses_an_incomplete_params_file_before_writing(tmp_path):
    params = _params(tmp_path)
    doc = json.loads(open(params).read())
    del doc["pm_min_deg"]
    bad = tmp_path / "incomplete.json"
    bad.write_text(json.dumps(doc))
    out = tmp_path / "out"
    r = _cli("--icp-report", str(ARCHIVE), "--out-dir", str(out), "--id", "t", "--params", str(bad))
    assert r.returncode != 0, r.stdout + r.stderr
    assert "pm_min_deg" in r.stderr
    assert not out.exists()


def test_cli_refuses_a_non_positive_params_value_before_writing(tmp_path):
    params = _params(tmp_path, name="zero.json", kvco_design_hz_per_v={"value": 0, "source": "x"})
    out = tmp_path / "out"
    r = _cli("--icp-report", str(ARCHIVE), "--out-dir", str(out), "--id", "t", "--params", params)
    assert r.returncode != 0, r.stdout + r.stderr
    assert "kvco_design_hz_per_v" in r.stderr
    assert not out.exists()
