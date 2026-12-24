"""Tests for the method-L loop model, incl. the C2 = C1 negative control."""
import hashlib
import json
import math
import re

from pathlib import Path

import pytest

import loop_model as lm


def _load():
    d = json.loads(lm.FILTER_JSON.read_text())
    return {k: d[k] for k in ("r1_ohm", "c1_f", "c2_f", "r3_ohm", "c3_f")}


def test_design_point_f_c_and_pm():
    flt = _load()
    f_c = lm.unity_gain_hz(flt, lm.ICP_DESIGN_A, lm.KVCO_DESIGN_HZ_PER_V)
    assert abs(f_c - 1e6) / 1e6 < 0.01
    assert lm.phase_margin_deg(f_c, flt) >= lm.PM_MIN_DEG


def test_committed_filter_matches_sizing():
    derived, flt = lm.size_filter(), _load()
    for k, v in derived.items():
        assert abs(flt[k] - v) / v < 1e-9


def test_r1_matches_hand_check_order():
    # Hand value I_cp*R1 = 1.31 V gives 6.5 kohm; the exact-|L| solve stays within 15 %.
    assert abs(_load()["r1_ohm"] - 6.54e3) / 6.54e3 < 0.15


def test_negative_control_c2_equals_c1_fails_pm():
    flt = _load()
    flt["c2_f"] = flt["c1_f"]
    f_c = lm.unity_gain_hz(flt, lm.ICP_DESIGN_A, lm.KVCO_DESIGN_HZ_PER_V)
    pm = lm.phase_margin_deg(f_c, flt)
    assert pm < lm.PM_MIN_DEG
    assert any("PM" in v for v in lm.check_point(f_c, pm))


def test_cli_passes_and_writes_json(tmp_path):
    out = tmp_path / "r.json"
    assert lm.main(["--out", str(out)]) == 0
    res = json.loads(out.read_text())
    assert res["gate_pass"] and "method" in res
    for p in res["points"]:
        assert {"f_c_hz", "pm_deg", "jitter_rms_s"} <= p.keys()
        assert "not measured" in p["jitter_label"] and "method L" in p["jitter_label"]


def test_cli_exits_nonzero_on_perturbed_r1(tmp_path):
    flt = _load()
    flt["r1_ohm"] *= 3  # f_c ~ 3 MHz at the design point
    f = tmp_path / "f.json"
    f.write_text(json.dumps(flt))
    assert lm.main(["--filter", str(f)]) == 1


def test_corners_flagged_not_gated(tmp_path):
    out = tmp_path / "r.json"
    assert lm.main(["--out", str(out)]) == 0
    res = json.loads(out.read_text())
    assert res["flagged_outside_spec_not_gated"]
    assert all(p["icp_a"] != lm.ICP_DESIGN_A for p in res["flagged_outside_spec_not_gated"])


# --- in-band noise inputs (#247): three terms are inputs, never zero placeholders ---

FLAT = [[1e3, -143.0]]  # a one-point table is a flat floor


def _inputs(path, terms, source="test fixture, not a measurement"):
    path.write_text(json.dumps({t: {"ssb_dbc_per_hz": FLAT, "source": source} for t in terms}))
    return str(path)


def test_no_inputs_reports_three_terms_missing_not_zero(tmp_path):
    out = tmp_path / "r.json"
    assert lm.main(["--out", str(out)]) == 0
    res = json.loads(out.read_text())
    assert res["method"]["missing_terms"] == list(lm.NOISE_INPUT_TERMS)
    assert "placeholders_zero" not in res["method"]["inputs"]
    for p in res["points"]:
        by = p["sigma_phi_sq_rad2_by_term"]
        assert p["missing_terms"] == list(lm.NOISE_INPUT_TERMS)
        for t in lm.NOISE_INPUT_TERMS:
            assert by[t] is None  # JSON null, never 0.0
        assert "partial" in p["jitter_label"]
        assert all(t in p["jitter_label"] for t in lm.NOISE_INPUT_TERMS)


def test_design_point_unchanged_without_inputs():
    """Record 20261103-004402-996b7af: 0.442 ps rms, f_c 1.000 MHz, PM 54.8 deg."""
    flt = _load()
    j = lm.jitter(flt, lm.ICP_DESIGN_A, lm.KVCO_DESIGN_HZ_PER_V)
    assert round(j["jitter_rms_s"] * 1e12, 3) == 0.442
    by = j["sigma_phi_sq_rad2_by_term"]
    assert abs(by["vco_target_line"] - 1.4779191719357197e-04) < 1e-18
    assert abs(by["r1_thermal"] - 4.473491479402058e-05) < 1e-18
    f_c = lm.unity_gain_hz(flt, lm.ICP_DESIGN_A, lm.KVCO_DESIGN_HZ_PER_V)
    assert round(f_c / 1e6, 3) == 1.0
    assert round(lm.phase_margin_deg(f_c, flt), 1) == 54.8


def test_all_three_supplied_gives_five_numeric_terms(tmp_path):
    out = tmp_path / "r.json"
    ni = _inputs(tmp_path / "ni.json", lm.NOISE_INPUT_TERMS)
    assert lm.main(["--noise-inputs", ni, "--out", str(out)]) == 0
    res = json.loads(out.read_text())
    assert res["method"]["missing_terms"] == []
    for t in lm.NOISE_INPUT_TERMS:
        assert res["method"]["inputs"][t]["source"] == "test fixture, not a measurement"
        assert res["method"]["inputs"][t]["ssb_dbc_per_hz"] == FLAT
    for p in res["points"]:
        by = p["sigma_phi_sq_rad2_by_term"]
        assert len(by) == 5 and all(isinstance(v, float) for v in by.values())
        assert abs(sum(by.values()) - p["sigma_phi_rad"] ** 2) < 1e-18
        assert "partial" not in p["jitter_label"]
        assert "not measured" in p["jitter_label"]


def test_one_supplied_leaves_the_other_two_missing(tmp_path):
    out = tmp_path / "r.json"
    ni = _inputs(tmp_path / "ni.json", ["pfd_cp_x_N2"])
    assert lm.main(["--noise-inputs", ni, "--out", str(out)]) == 0
    res = json.loads(out.read_text())
    assert res["method"]["missing_terms"] == ["reference_x_N2", "divider_prescaler"]
    for p in res["points"]:
        by = p["sigma_phi_sq_rad2_by_term"]
        assert by["pfd_cp_x_N2"] > 0
        assert by["reference_x_N2"] is None and by["divider_prescaler"] is None
        assert "partial" in p["jitter_label"]
        assert "pfd_cp_x_N2" not in p["jitter_label"].split(";")[0]


def test_input_without_source_is_rejected(tmp_path, capsys):
    f = tmp_path / "ni.json"
    f.write_text(json.dumps({"pfd_cp_x_N2": {"ssb_dbc_per_hz": FLAT}}))
    assert lm.main(["--noise-inputs", str(f)]) != 0
    assert "source" in capsys.readouterr().err


def test_unknown_term_name_is_rejected(tmp_path, capsys):
    f = tmp_path / "ni.json"
    f.write_text(json.dumps({"vco_target_line": {"ssb_dbc_per_hz": FLAT, "source": "x"}}))
    assert lm.main(["--noise-inputs", str(f)]) != 0
    assert "unknown term" in capsys.readouterr().err


@pytest.mark.parametrize("doc", [
    [],                                                            # not an object
    {"pfd_cp_x_N2": {"ssb_dbc_per_hz": [], "source": "x"}},        # empty table
    {"pfd_cp_x_N2": {"ssb_dbc_per_hz": [[0, -140]], "source": "x"}},         # f <= 0
    {"pfd_cp_x_N2": {"ssb_dbc_per_hz": [[1e4, -140], [1e3, -150]], "source": "x"}},  # not increasing
    {"pfd_cp_x_N2": {"ssb_dbc_per_hz": [[1e3, "x"]], "source": "x"}},        # not numbers
    {"pfd_cp_x_N2": {"ssb_dbc_per_hz": FLAT, "source": "   "}},    # blank source
])
def test_bad_noise_input_files_are_rejected(tmp_path, doc):
    f = tmp_path / "ni.json"
    f.write_text(json.dumps(doc))
    with pytest.raises(lm.NoiseInputError):
        lm.load_noise_inputs(str(f))
    assert lm.main(["--noise-inputs", str(f)]) != 0


def test_single_point_table_is_a_flat_floor_over_the_band(tmp_path):
    """A one-point table and a two-point table at the same level must agree."""
    one = _inputs(tmp_path / "a.json", ["pfd_cp_x_N2"])
    two = tmp_path / "b.json"
    two.write_text(json.dumps({"pfd_cp_x_N2": {
        "ssb_dbc_per_hz": [[1.0, -143.0], [1e9, -143.0]], "source": "s"}}))
    flt = _load()
    ja = lm.jitter(flt, lm.ICP_DESIGN_A, lm.KVCO_DESIGN_HZ_PER_V, lm.load_noise_inputs(one))
    jb = lm.jitter(flt, lm.ICP_DESIGN_A, lm.KVCO_DESIGN_HZ_PER_V, lm.load_noise_inputs(str(two)))
    a = ja["sigma_phi_sq_rad2_by_term"]["pfd_cp_x_N2"]
    b = jb["sigma_phi_sq_rad2_by_term"]["pfd_cp_x_N2"]
    assert a > 0 and abs(a - b) / a < 1e-12


def test_supplied_term_scales_as_the_input_power(tmp_path):
    """+10 dB on the input table is x10 on that term's sigma_phi^2 (linear model)."""
    flt, lo = _load(), tmp_path / "lo.json"
    hi = tmp_path / "hi.json"
    lo.write_text(json.dumps({"reference_x_N2": {"ssb_dbc_per_hz": [[1e3, -150.0]], "source": "s"}}))
    hi.write_text(json.dumps({"reference_x_N2": {"ssb_dbc_per_hz": [[1e3, -140.0]], "source": "s"}}))
    v = [lm.jitter(flt, lm.ICP_DESIGN_A, lm.KVCO_DESIGN_HZ_PER_V,
                   lm.load_noise_inputs(str(p)))["sigma_phi_sq_rad2_by_term"]["reference_x_N2"]
         for p in (lo, hi)]
    assert abs(v[1] / v[0] - 10.0) < 1e-9


# --- the operating point is an input (#709): --params, and with none the module constants ---

def _close(a, b):
    """Structural equality, floats to 1e-12 relative: the default run's numbers are numpy's."""
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    if isinstance(a, float) and math.isfinite(a) and math.isfinite(b):
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-300)
    return a == b


def test_default_run_is_the_committed_record(tmp_path):
    """With no --params the run is the default operating point: results/loop-model.json, unchanged."""
    out = tmp_path / "r.json"
    assert lm.main(["--out", str(out)]) == 0
    fresh = json.loads(out.read_text())
    committed = json.loads((lm.HERE / "results" / "loop-model.json").read_text())
    assert fresh["method"]["inputs"] == committed["method"]["inputs"]  # constants: exact
    assert "params" not in fresh["method"] and lm.DEFAULT_OP.path is None
    assert _close(fresh, committed)
    assert (lm.N_DIV, lm.F_REF_HZ, lm.F_OUT_HZ, lm.FC_TARGET_HZ, lm.PM_MIN_DEG) == (100, 50e6, 5e9, 1e6, 45.0)
    assert lm.FC_BAND_HZ == (0.5e6, 2.0e6) and lm.KVCO_GRID == committed["method"]["inputs"]["kvco_grid_hz_per_v"]["value"]


FALLBACK_N_SRC = "spec section 2 row 2 fallback: a 100 MHz reference at the same 5.0 GHz output"
FALLBACK_FREF_SRC = "spec section 2 row 2 fallback"


def _params(tmp_path, **fields):
    """A complete parameters file at the row 2 fallback (a 100 MHz reference, N = 50, 5.0 GHz out)."""
    doc = json.loads(json.dumps(lm.DEFAULT_PARAMS))
    doc.update(N={"value": 50, "source": FALLBACK_N_SRC}, f_ref_hz={"value": 100e6, "source": FALLBACK_FREF_SRC},
               f_out_hz={"value": 5e9, "source": "spec section 2 row 1"})
    doc.update(fields)
    path = tmp_path / "params.json"
    path.write_text(json.dumps(doc))
    return str(path)


def test_params_at_the_row2_fallback_runs_and_states_its_inputs(tmp_path):
    """N = 50 at a 100 MHz reference reports f_out = 5.0 GHz. The committed filter was sized for N = 100, so
    the model completes, writes its JSON, and exits 1 from the row 5 gate on 2 design-I_cp points (#709)."""
    out = tmp_path / "r.json"
    p = _params(tmp_path)
    assert lm.main(["--params", p, "--out", str(out)]) == 1
    res = json.loads(out.read_text())
    i = res["method"]["inputs"]
    assert i["N"] == {"value": 50, "source": FALLBACK_N_SRC}
    assert i["f_ref_hz"] == {"value": 100e6, "source": FALLBACK_FREF_SRC}
    assert i["f_out_hz"] == {"value": 5e9, "source": "N * f_ref; spec section 2 row 1"}
    assert i["icp_design_a"] == lm.DEFAULT_PARAMS["icp_design_a"]  # every other field: the default's, with its source
    assert res["method"]["params"] == {"path": p, "sha256": hashlib.sha256(Path(p).read_bytes()).hexdigest()}
    assert "I_cp = 200 uA has f_c outside [0.5, 2.0] MHz or PM < 45 deg" in res["method"]["gate"]
    d = res["design_point"]
    assert round(d["f_c_hz"] / 1e6, 3) == 1.808 and round(d["pm_deg"], 1) == 45.1
    assert len(res["gate_violations"]) == 2 and not res["gate_pass"]
    assert sum(p["gated"] for p in res["points"]) == 5  # the design I_cp is on its grid: five gated Kvco points


def test_a_file_may_leave_f_out_derived(tmp_path):
    p = _params(tmp_path)
    doc = json.loads(Path(p).read_text())
    del doc["f_out_hz"]
    Path(p).write_text(json.dumps(doc))
    op = lm.OperatingPoint.from_file(p)
    assert op.f_out_hz == 5e9 and op.inputs["f_out_hz"]["source"] == "N * f_ref"


def test_params_change_the_gate_text_and_the_filter_sizing(tmp_path):
    """The PM >= 60 deg stretch of row 5: the gate string and check_point follow the file, not a constant."""
    op = lm.OperatingPoint.from_file(_params(tmp_path, pm_min_deg={"value": 60.0, "source": "spec section 2 row 5 stretch"}))
    assert lm.check_point(1e6, 50.0, op) == ["PM < 60 deg"] and lm.check_point(1e6, 50.0) == []
    assert "PM < 60 deg" in lm.method_block(op=op)["gate"]
    assert lm.size_filter(op)["r1_ohm"] < lm.size_filter()["r1_ohm"]  # N = 50 needs less R1 for the same f_c


@pytest.mark.parametrize("mutate, field", [
    (lambda d: d.pop("pm_min_deg"), "pm_min_deg"),                                   # missing
    (lambda d: d["pm_min_deg"].__setitem__("value", 0), "pm_min_deg"),                # zero
    (lambda d: d["kvco_design_hz_per_v"].__setitem__("value", -1), "kvco_design_hz_per_v"),  # negative
    (lambda d: d["f_c_target_hz"].__setitem__("value", float("inf")), "f_c_target_hz"),       # not finite
    (lambda d: d["f_c_target_hz"].__setitem__("value", float("nan")), "f_c_target_hz"),        # not finite
    (lambda d: d["N"].__setitem__("value", "50"), "N"),                               # not a number
    (lambda d: d["N"].__setitem__("value", True), "N"),                               # a bool is not a number
    (lambda d: d["N"].__setitem__("value", 50.5), "N"),                               # not an integer
    (lambda d: d["icp_grid_a"].__setitem__("value", [100e-6, 0, 400e-6]), "icp_grid_a"),   # a list element
    (lambda d: d["kvco_grid_hz_per_v"].__setitem__("value", []), "kvco_grid_hz_per_v"),  # an empty grid
    (lambda d: d["f_c_band_hz"].__setitem__("value", [2e6, 0.5e6]), "f_c_band_hz"),     # reversed
    (lambda d: d["icp_range_a"].__setitem__("value", [100e-6]), "icp_range_a"),         # not [lo, hi]
    (lambda d: d["N"].pop("source"), "N"),                                            # no source
    (lambda d: d["N"].pop("value"), "N"),                                             # no value
    (lambda d: d["N"].__setitem__("source", "  "), "N"),                              # a blank source
    (lambda d: d.__setitem__("N", 50), "N"),                                          # a bare number
    (lambda d: d.__setitem__("n_div", {"value": 50, "source": "x"}), "n_div"),         # unknown field
    (lambda d: d["icp_design_a"].__setitem__("value", 250e-6), "icp_design_a"),        # the design I_cp off its grid
    (lambda d: d["kvco_design_hz_per_v"].__setitem__("value", 500e6), "kvco_design_hz_per_v"),
    (lambda d: d["f_out_hz"].__setitem__("value", 4.5e9), "f_out_hz"),                 # not N * f_ref
], ids=lambda x: x if isinstance(x, str) else "")
def test_bad_params_file_is_refused_naming_the_field(tmp_path, capsys, mutate, field):
    doc = json.loads(json.dumps(lm.DEFAULT_PARAMS))
    mutate(doc)
    f = tmp_path / "params.json"
    f.write_text(json.dumps(doc))
    out = tmp_path / "r.json"
    with pytest.raises(lm.ParamsError):
        lm.OperatingPoint.from_file(str(f))
    assert lm.main(["--params", str(f), "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("loop_model: --params: ") and re.search("(: |')" + re.escape(field) + "(: |')", err), err
    assert not out.exists()  # refused before anything is written


@pytest.mark.parametrize("text", ["[]", "{", '{"N": 50}', ""])
def test_unreadable_or_non_object_params_file_is_refused(tmp_path, capsys, text):
    f = tmp_path / "params.json"
    f.write_text(text)
    assert lm.main(["--params", str(f)]) == 2
    assert "loop_model: --params: " in capsys.readouterr().err


def test_params_with_a_partial_noise_inputs_keeps_source_and_missing(tmp_path):
    """A supplied in-band term carries its own source; one with no input is still missing, never 0.0 (#247)."""
    out = tmp_path / "r.json"
    ni = _inputs(tmp_path / "ni.json", ["pfd_cp_x_N2"])
    assert lm.main(["--params", _params(tmp_path), "--noise-inputs", ni, "--out", str(out)]) == 1
    res = json.loads(out.read_text())
    assert res["method"]["missing_terms"] == ["reference_x_N2", "divider_prescaler"]
    t = res["method"]["inputs"]["pfd_cp_x_N2"]
    assert t["source"] == "test fixture, not a measurement" and t["ssb_dbc_per_hz"] == FLAT
    d = next(x for x in res["points"] if x["gated"] and x["kvco_hz_per_v"] == 480e6)
    assert d["sigma_phi_sq_rad2_by_term"]["pfd_cp_x_N2"] > 0
    assert d["sigma_phi_sq_rad2_by_term"]["reference_x_N2"] is None
    assert "partial" in d["jitter_label"]


def test_write_filter_with_params_needs_a_named_filter_path(tmp_path):
    """--write-filter writes to --filter: with --params it will not overwrite the committed loop-filter.json."""
    committed = lm.FILTER_JSON.read_bytes()
    p = _params(tmp_path)
    assert lm.main(["--params", p, "--write-filter"]) == 2
    assert lm.FILTER_JSON.read_bytes() == committed
    target = tmp_path / "f.json"
    assert lm.main(["--params", p, "--write-filter", "--filter", str(target)]) in (0, 1)
    assert json.loads(target.read_text())["design_point"] == {
        "n": 50, "f_ref_hz": 100e6, "f_c_hz": 1e6, "kvco_hz_per_v": 480e6, "icp_a": 200e-6}
    assert lm.FILTER_JSON.read_bytes() == committed
