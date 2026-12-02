"""The pump-noise grader, report parser and DR-007 section 3 conversion (issue #253), and the real-corner
conversion driver (issue #524).

The wrong inputs vary one thing at a time on a synthetic good corner built from the probe's
readings; the committed debug record (`records/*-debug/report.json.gz`) is the real-report fixture
for the parser, the grader and both `run-jitter.sh` outcomes. The tests' charge-balance inputs are a
hand-computed FIXTURE, labelled as one everywhere it is echoed; the real ones are #519's
`sim/pfd/records/*-pump-noise-inputs.json`, and `convert_corners.py` is what converts them.
"""
import argparse
import gzip
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import pump_noise as pn
import record_util as ru  # noqa: E402  (pump_noise's import put sim/ on sys.path: the shared klt report reader)
import convert_corners as cc

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEBUG_REPORTS = sorted(HERE.glob("records/*-debug/report.json.gz"))
FAILED_REPORTS = sorted(HERE.glob("records/*-d6a274c-stage1/report.json.gz"))   # the first stage-1 submission: 0 of 30 pass
STAGE1_RUN = HERE / "records/20261201-010459-4e2ae3d-stage1"
STAGE1_INPUTS = ROOT / "sim/pfd/records/20261201-030715-dd1c6d6-stage1-pump-noise-inputs.json"
PROBE_BOTH_10K, PROBE_BOTH_1M = 1.273e-10, 1.793e-11   # sim/noise-probe, nominal, V_ctrl 2.0 V, both asserted

FIXTURE = {"label": "FIXTURE, hand-computed for the test, not a record and not a result",
           "i_eff_a": 183e-6, "both_s": 3e-10, "up_s": 0.0, "dn_s": 1e-10, "off_s": 19.6e-9}


def _shape(white, flicker):
    """A 1/f-over-white amplitude density on the decade grid (A/sqrt(Hz))."""
    return [math.sqrt(flicker / (f / 1e4) + white * white) for f in pn.freq_grid()]


def _corner(**over):
    """A synthetic good corner: the probe's nominal readings at V_ctrl 2.0 V, 27 C."""
    spec = {"both": _shape(1.34e-11, 1.5e-20), "up": _shape(1.8e-11, 3e-20), "dn": _shape(1.44e-11, 1.9e-20),
            "off": [1.5e-16 * (f / 1e4) for f in pn.freq_grid()], "cal": [pn.cal_expected(27)] * pn.n_points()}
    c = {"corner_id": "mos_tt/VCTRL=2.000_VDD=3.300_VHI=3.300V/27C/@vctrl_2p00", "process": "mos_tt",
         "sections": ["mos_tt"], "temperature_c": 27, "supply_v": {"VDD": 3.3, "VHI": 3.3, "VCTRL": 2.0},
         "vctrl_v": 2.0, "status": "pass", "diagnostics": [], "noise_representation": None,
         "raw": {"both": -2.08e-6, "up": 1.9627e-4, "dn": -1.9835e-4, "off": -4e-15}, "spec": spec,
         "total": {s: math.sqrt(pn.band_integral(spec[s])) for s in pn.STATE_NAMES + (pn.CAL[0],)},
         "cp_sha256": "0" * 64}
    c["i_up"], c["i_dn"], c["residual"], c["i_off"] = c["raw"]["up"], -c["raw"]["dn"], c["raw"]["both"], c["raw"]["off"]
    c.update(over)
    return c


def _codes(c):
    return [code for code, _ in pn.grade_corner(c)]


# ---------------------------------------------------------------- request pieces
def test_request_pieces_name_every_state_and_every_point():
    steps = pn.analysis_steps()
    assert [s["name"] for s in steps] == ["op", "both", "up", "dn", "off", "cal"]
    assert [m["expr"] for m in steps[0]["measurements"]] == ["i(VSENSE_B)", "i(VSENSE_U)", "i(VSENSE_D)", "i(VSENSE_Z)"]
    for s, _, node, src, steering in pn.STATES:
        step = next(x for x in steps if x["name"] == s)
        assert step["analysis"] == {"kind": "noise", "args": "v(%s) %s %s" % (node, src, pn.NOISE_ARGS)}
        assert steering == {"both": ("hi", "hi"), "up": ("hi", "lo"), "dn": ("lo", "hi"), "off": ("lo", "lo")}[s]
    assert steps[-1]["analysis"]["args"].startswith("v(nrcal) ICAL")
    meas = pn.spectrum_measurements()
    names = [m["name"] for m in meas]
    assert len(names) == 5 * pn.n_points() == 155 and len(set(names)) == len(names)
    assert names[0] == "both_n00" and names[-1] == "cal_n30"
    assert all(m["expr"] == "%s.spectrum.onoise_spectrum[%d]" % (m["name"][:m["name"].index("_n")], int(m["name"][-2:])) for m in meas)
    assert pn.n_points() == 31 and pn.f_index(1e4) == 0 and pn.f_index(1e6) == 20 and pn.f_index(1e7) == 30
    assert abs(pn.freq_grid()[20] - 1e6) < 1e-3 and abs(pn.freq_grid()[-1] - 1e7) < 1e-2


def test_requests_name_library_sections_never_short_corner_names():
    """The first stage-1 submission named the short corner names (tt, ss, ...) as .lib sections and
    failed every corner on the fleet (records/20261201-005554-d6a274c-stage1.md): klt passes a bare
    process name through opaquely, so the committed requests must carry cornerMOShv.lib's own
    section names, mos_<corner>."""
    for name in ("request-stage1.json", "request-stage2.json", "request-debug.json"):
        req = json.loads((HERE / name).read_text())
        sections = ru.process_sections(req)
        assert sections and all(s.startswith("mos_") for s in sections), (name, sections)
        assert [p["name"] if isinstance(p, dict) else p for p in req["corners"]["process"]]   # non-empty axis
    stage1 = ru.process_sections(json.loads((HERE / "request-stage1.json").read_text()))
    assert stage1 == ["mos_tt", "mos_ss", "mos_ff", "mos_sf", "mos_fs"]
    assert ru.process_sections({"corners": {"process": [{"name": "SLOW", "sections": [{"lib": "x.lib", "section": "mos_ss"}]}]}}) == ["mos_ss"]


def test_negative_bodies_change_exactly_one_steering_line(tmp_path):
    import gen_requests as gr
    good = gr.render_body()
    for fault, (what, correct, wrong) in gr.NEGATIVE.items():
        d = tmp_path / fault
        gr.write_negative(fault, d)
        body = (d / "body.cir").read_text()
        req = json.loads((d / "request.json").read_text())
        assert req["netlist"] == "body.cir" and "NEGATIVE CONTROL" in req["_comment"][0] and what in req["_comment"][0]
        assert wrong in body and correct not in body
        circuit = lambda text: [l for l in text.splitlines() if l and not l.startswith("*") and not l.startswith(".include")]
        diff = [(a, b) for a, b in zip(circuit(good), circuit(body)) if a != b]
        assert diff == [(correct, wrong)]                      # the one steering line, and nothing else
        assert ".include %s" % (gr.ROOT / pn.CP_NETLIST) in body


def test_options_pin_amplitude_units_and_stage_the_models():
    o = pn.options(keep_artifacts=True)
    assert "unset sqrnoise" in o["ngspice_init"] and "set ngbehavior=hsa" in o["ngspice_init"]
    assert o["stage_model_inputs"] is True and any("psp103.osdi" in p for p in o["osdi_preload"])
    assert o["timeout_s"] * 36 + 120 <= 3600   # the serial bound of the largest stage stays under the fleet ceiling


# ---------------------------------------------------------------- grader
def test_good_corner_passes_every_check():
    assert _codes(_corner()) == []


@pytest.mark.parametrize("code", ["CALIBRATION_UNITS", "CALIBRATION_TEMPERATURE", "CALIBRATION_MISMATCH"])
def test_calibration_checks_come_before_any_spectrum_check(code):
    c = _corner()
    c["spec"]["cal"] = [v * v for v in c["spec"]["cal"]]
    c["spec"]["both"] = [None] * pn.n_points()
    assert _codes(c) == ["CALIBRATION_UNITS", "SPECTRUM_INCOMPLETE"]


def test_power_density_calibration_trips_units():
    c = _corner()
    c["spec"]["cal"] = [v * v for v in c["spec"]["cal"]]
    assert _codes(c) == ["CALIBRATION_UNITS"]


def test_sqrnoise_report_flag_trips_units():
    assert _codes(_corner(noise_representation="power")) == ["CALIBRATION_UNITS"]


def test_wrong_temperature_trips_temperature_not_units():
    assert _codes(_corner(temperature_c=-40)) == ["CALIBRATION_TEMPERATURE"]
    assert _codes(_corner(temperature_c=125)) == ["CALIBRATION_TEMPERATURE"]


def test_an_odd_calibration_trips_mismatch():
    c = _corner()
    c["spec"]["cal"][5] *= 1.01
    assert _codes(c) == ["CALIBRATION_MISMATCH"]


def test_polarity_reversed_trips_leg_up_and_residual():
    c = _corner()
    c["i_up"], c["i_dn"] = -1.9835e-4, 1.9627e-4     # the 'UP only' copy sinks: DN asserted
    assert _codes(c) == ["LEG_UP_LEVEL", "RESIDUAL_CONSISTENT"]


def test_a_leg_out_of_compliance_fails_the_leg_check_not_a_number():
    c = _corner()
    c["i_up"], c["i_dn"], c["residual"] = 60e-6, 150e-6, -90e-6
    assert _codes(c) == ["LEG_UP_LEVEL"]
    c["i_dn"], c["residual"] = 450e-6, -390e-6
    assert _codes(c) == ["LEG_UP_LEVEL", "LEG_DN_LEVEL"]


def test_dumped_both_copy_passes_dc_but_trips_both_state_live():
    """The residual of a dumped copy is as small as a balanced one's: only the spectrum sees it."""
    c = _corner()
    c["residual"] = -4e-15
    c["spec"]["both"] = list(c["spec"]["off"])
    c["total"]["both"] = c["total"]["off"]
    assert _codes(c) == ["BOTH_STATE_LIVE"]


def test_an_exactly_zero_dumped_spectrum_does_not_make_a_dead_copy_live():
    c = _corner()
    c["spec"]["off"] = [0.0] * pn.n_points()
    c["spec"]["both"] = [0.0] * pn.n_points()
    assert "BOTH_STATE_LIVE" in _codes(c)


def test_live_check_needs_a_margin_not_equality():
    c = _corner()
    c["spec"]["up"] = [5 * v for v in c["spec"]["off"]]
    c["total"]["up"] = math.sqrt(pn.band_integral(c["spec"]["up"]))
    assert _codes(c) == ["UP_STATE_LIVE"]


def test_a_non_dumped_neither_copy_trips_off_state_dumped():
    assert _codes(_corner(i_off=5e-6)) == ["OFF_STATE_DUMPED"]


def test_errored_corner_reports_corner_error_alone():
    c = _corner(status="error", diagnostics=[{"severity": "error", "code": "engine_aborted", "message": "ngspice exited with code 1"}])
    assert _codes(c) == ["CORNER_ERROR"]


def test_missing_spectrum_point_trips_incomplete():
    c = _corner()
    c["spec"]["dn"][7] = None
    assert _codes(c) == ["SPECTRUM_INCOMPLETE"]


def test_total_disagreeing_with_the_points_trips_total_inconsistent():
    c = _corner()
    c["total"]["up"] *= 2
    assert _codes(c) == ["TOTAL_INCONSISTENT"]


def test_band_integral_matches_ngspice_style_white_noise():
    white = [1e-11] * pn.n_points()
    assert abs(pn.band_integral(white) / (1e-22 * (1e7 - 1e4)) - 1) < 1e-3
    flick = [1e-10 * math.sqrt(1e4 / f) for f in pn.freq_grid()]
    assert abs(pn.band_integral(flick) / (1e-20 * 1e4 * math.log(1e7 / 1e4)) - 1) < 1e-3


# ---------------------------------------------------------------- pins
def test_pin_mismatches_are_detected():
    os = "$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/"
    env = {"models_lib_sha256": "5a1f862dc304fdfe2fb9758b15d54809a688d83c3ce981dad2e8473b3e93481a",
           "osdi_preload_runner_resolved": [{"entry": os + "psp103.osdi", "sha256": "0" * 64},
                                            {"entry": os + "psp103_nqs.osdi", "sha256": "839b164483205601c09032951f6c41d3580f15e506dc40a7202950d3afbdfc7d"}]}
    bad = ru.pin_mismatches({"environment": env})
    assert [b[0] for b in bad] == ["psp103.osdi"] and bad[0][1] == "2e4299c4683997e26469410dc1ab36b02ced924b1ac0972d6c4eae360e1fc796"
    # a library the run names without a recorded hash is not a mismatch (a local run's PDK is
    # pin-checked by scripts/lib-pdk.sh); the record states it as not recorded, never as matched
    env["osdi_preload_runner_resolved"][0]["sha256"] = None
    assert ru.pin_mismatches({"environment": env}) == []
    run = pn.parse_report({"environment": env, "corners": []})
    assert "sha256 `not recorded`" in ru.pins_line(run)


# ---------------------------------------------------------------- conversion
def _inputs(corner_id, **over):
    e = {"corner_id": corner_id, "vctrl_v": 2.0,
         "i_eff": {"value_a": FIXTURE["i_eff_a"], "source": FIXTURE["label"] + ": I_eff"},
         "durations": {"both_s": FIXTURE["both_s"], "up_s": FIXTURE["up_s"], "dn_s": FIXTURE["dn_s"], "off_s": FIXTURE["off_s"],
                       "source": FIXTURE["label"] + ": durations"}}
    e.update(over)
    return {"t_ref_s": 20e-9, "corners": [e]}


def test_conversion_matches_a_hand_computation(tmp_path):
    c = _corner()
    f = tmp_path / "inputs.json"
    f.write_text(json.dumps(_inputs(c["corner_id"])))
    doc, details = pn.noise_inputs(c, pn.load_inputs(f)[c["corner_id"]], "sim/pump-noise/records/<fixture>.md")
    # by hand, at 10 kHz: S = 1.273e-10-ish; duty both = 0.015, dn = 0.005, off = 0.98; k = (2 pi / 183e-6)^2
    i = 0
    k = (2 * math.pi / 183e-6) ** 2
    s_hand = k * (0.015 * c["spec"]["both"][i] ** 2 + 0.0 * c["spec"]["up"][i] ** 2 + 0.005 * c["spec"]["dn"][i] ** 2 + 0.98 * c["spec"]["off"][i] ** 2)
    assert details["s_phi_in_rad2_per_hz"][i] == pytest.approx(s_hand, rel=1e-12)
    assert details["l_in_per_hz"][i] == pytest.approx(s_hand / 2, rel=1e-12)
    assert details["l_in_dbc_per_hz"][i] == pytest.approx(10 * math.log10(s_hand / 2), rel=1e-12)
    table = doc["pfd_cp_x_N2"]["ssb_dbc_per_hz"]
    assert [row[0] for row in table] == pn.freq_grid() and len(table) == 31
    assert [row[1] for row in table] == details["l_in_dbc_per_hz"]
    assert list(doc) == ["pfd_cp_x_N2"]
    src = doc["pfd_cp_x_N2"]["source"]
    for needle in (pn.DR, pn.SCOPE, "sim/pump-noise/records/<fixture>.md", "simulated, not measured", FIXTURE["label"], "T_ref = 20 ns"):
        assert needle in src
    # duty weighting: only the both state carries noise, no flicker -> flat L_in, dBc = 10 log10(d S k / 2)
    spec = {s: [1e-10] * pn.n_points() if s == "both" else [0.0] * pn.n_points() for s in pn.STATE_NAMES}
    s_phi, l_in, dbc = pn.convert(spec, 200e-6, {"both": 1e-9, "up": 0.0, "dn": 0.0, "off": 19e-9}, 20e-9)
    assert dbc == [pytest.approx(10 * math.log10(0.05 * 1e-20 * (2 * math.pi / 200e-6) ** 2 / 2))] * 31
    # each duration counts once: moving the 1 ns from 'both' to 'dn' with equal spectra changes nothing
    s_phi2, _, _ = pn.convert({**spec, "dn": spec["both"]}, 200e-6, {"both": 0.0, "up": 0.0, "dn": 1e-9, "off": 19e-9}, 20e-9)
    assert s_phi2 == s_phi


def test_approximation_route_uses_design_icp_and_records_the_bound(tmp_path):
    c = _corner()
    f = tmp_path / "inputs.json"
    f.write_text(json.dumps(_inputs(c["corner_id"], i_eff={"design_icp_a": 200e-6, "error_bound_factor": 1.194, "source": FIXTURE["label"]})))
    doc, details = pn.noise_inputs(c, pn.load_inputs(f)[c["corner_id"]], "bench")
    assert details["i_eff"]["value_a"] == 200e-6 and "1.194" in doc["pfd_cp_x_N2"]["source"]


def test_inputs_vctrl_must_match_the_corner(tmp_path):
    c = _corner()
    f = tmp_path / "inputs.json"
    f.write_text(json.dumps(_inputs(c["corner_id"], vctrl_v=1.65)))
    with pytest.raises(pn.InputError, match="V_ctrl"):
        pn.noise_inputs(c, pn.load_inputs(f)[c["corner_id"]], "bench")


@pytest.mark.parametrize("mutate, message", [
    (lambda e: e["durations"].__setitem__("off_s", 10e-9), "sum"),
    (lambda e: e["durations"].__setitem__("both_s", -1.0), "non-negative"),
    (lambda e: e["durations"].pop("source"), "source"),
    (lambda e: e["i_eff"].__setitem__("value_a", 0.0), "positive"),
    (lambda e: e["i_eff"].pop("value_a"), "i_eff"),
    (lambda e: e.__setitem__("corner_id", ""), "corner_id"),
])
def test_bad_inputs_are_refused_by_name(tmp_path, mutate, message):
    doc = _inputs("x")
    mutate(doc["corners"][0])
    f = tmp_path / "inputs.json"
    f.write_text(json.dumps(doc))
    with pytest.raises(pn.InputError, match=message):
        pn.load_inputs(f)


def _report_of(c):
    """A klt-report envelope carrying the synthetic corner, as the parser reads one."""
    corner = {"corner_id": c["corner_id"], "process": c["process"], "supply_v": c["supply_v"], "temperature_c": c["temperature_c"],
              "status": c["status"], "diagnostics": c["diagnostics"],
              "measurements": [{"name": "op.i_%s" % s, "value": c["raw"][s]} for s in pn.STATE_NAMES]
              + [{"name": "%s.total" % s, "value": c["total"][s]} for s in pn.STATE_NAMES]
              + [{"name": pn.spectrum_measurement_name(s, k), "value": v} for s in pn.STATE_NAMES + (pn.CAL[0],) for k, v in enumerate(c["spec"][s])]}
    return {"schema_version": 3, "status": "pass", "corner_count": 1, "environment": {"engine_version": "47", "backend": "local",
            "netlist_closure": [{"path": pn.CP_NETLIST, "sha256": c["cp_sha256"]}]}, "corners": [corner]}


def test_parser_reads_a_report_the_way_klt_writes_it():
    c = _corner()
    run = pn.parse_report(_report_of(c), {"corners": {"process": ["mos_tt"]}})
    pc = run["corners"][0]
    assert pc["i_up"] == c["raw"]["up"] and pc["i_dn"] == -c["raw"]["dn"] and pc["residual"] == c["raw"]["both"]
    assert pc["spec"]["both"] == c["spec"]["both"] and pc["spec"]["cal"] == c["spec"]["cal"] and pc["total"]["up"] == c["total"]["up"]
    assert pc["vctrl_v"] == 2.0 and pc["sections"] == ["mos_tt"] and pc["cp_sha256"] == c["cp_sha256"] and pc["status"] == "pass"
    assert pn.grade(run) == {c["corner_id"]: []}


def _lost_shard_report(c):
    """A sharded run a Spot reclaim interrupted, as klt writes it: `remote.fleet[]` carries a null slot
    for the lost shard, and its units come back `error` with `lost_shard` and no measurements."""
    rep = _report_of(c)
    rep["status"], rep["passed"], rep["errored"] = "error", 0, 1
    rep["corners"][0]["status"] = "error"
    rep["corners"][0]["diagnostics"] = [{"severity": "error", "code": "lost_shard", "message": "batch shard lost"}]
    rep["corners"][0]["measurements"] = []
    rep["environment"]["remote"] = {
        "job_id": "klt-sim-done", "job_ids": ["klt-sim-done"], "unrun_units": 1, "resumable": True,
        "fleet": [None, {"job_id": "klt-sim-done", "state": "done", "instance_type": "c7i.4xlarge", "runner_klt_version": "0.9.0"}]}
    return rep


def test_report_with_a_lost_shard_slot_parses(tmp_path, capsys):
    """The parser reads the job ids null-safe and `grade` refuses the lost unit by name (CORNER_ERROR),
    never as a number. `grade`, `record` and `convert` all go through the parser, and the private copy
    of the reader this bench carried raised AttributeError on the null slot (issue #530) while
    sim/pfd's copy, which the fix had reached, did not: both read sim/record_util.py now."""
    c = _corner()
    run = pn.parse_report(_lost_shard_report(c))
    assert run["job_ids"] == ["klt-sim-done"] and run["runner_klt_version"] == "0.9.0" and run["instance_type"] == "c7i.4xlarge"
    [(code, message)] = pn.grade(run)[c["corner_id"]]
    assert code == "CORNER_ERROR" and "lost_shard" in message
    path = tmp_path / "report.json"
    path.write_text(json.dumps(_lost_shard_report(c)))
    assert pn.main(["grade", "--report", str(path)]) == 1
    assert "%s: FAIL CORNER_ERROR" % c["corner_id"] in capsys.readouterr().out


@pytest.mark.parametrize(
    "refusal, status, message",
    [
        ("missing", 3, "MISSING"),
        ("grader", 2, "CORNER_ERROR"),
        ("pin", 2, "PIN_MISMATCH"),
        ("vctrl", 2, "not the same operating point"),
    ],
)
def test_standalone_convert_refuses_without_writing(tmp_path, capsys, refusal, status, message):
    c = _corner()
    cid = c["corner_id"]
    report = _lost_shard_report(c) if refusal == "grader" else _report_of(c)
    if refusal == "pin":
        report["environment"]["models_lib_sha256"] = "0" * 64
    f = tmp_path / "inputs.json"
    f.write_text(
        json.dumps(
            _inputs("some-other-corner" if refusal == "missing" else cid, vctrl_v=1.65 if refusal == "vctrl" else 2.0)
        )
    )
    rep = tmp_path / "report.json.gz"
    rep.write_bytes(gzip.compress(json.dumps(report).encode()))
    out, details = tmp_path / "ni.json", tmp_path / "details.json"
    rc = pn.main(
        [
            "convert",
            "--report",
            str(rep),
            "--inputs",
            str(f),
            "--corner",
            cid,
            "--bench-source",
            "b",
            "--out",
            str(out),
            "--details",
            str(details),
        ]
    )
    err = capsys.readouterr().err
    assert rc == status and cid in err and message in err
    assert not out.exists() and not details.exists()


# ---------------------------------------------------------------- record
def test_record_provenance_fails_closed_on_a_missing_or_stale_netlist_hash(tmp_path, monkeypatch):
    """`record` of a fresh run refuses a report whose `netlist_closure` carries no sha256 for the charge
    pump, one whose sha256 is not the current file's, and a current file it cannot hash: a missing hash
    is never written as `n/a` beside a result (the guard is sim/record_util.py's, shared with sim/pfd).
    A replay claims no current file and passes."""
    files = {ru.ROOT / pn.CP_NETLIST: "b" * 64}
    monkeypatch.setattr(ru, "sha", lambda p: files.get(Path(p)))

    def provenance(mutate, replay=False):
        rep = _report_of(_corner(cp_sha256="b" * 64))
        mutate(rep)
        (tmp_path / "report.json").write_text(json.dumps(rep))
        ns = argparse.Namespace(dir=str(tmp_path), report="report.json", replay=replay, commit=None if replay else "0" * 7,
                                id="x", label="l", scope_note="s", host="h", date="d", dir_rel=None, tables="summary")
        return pn._record_provenance(ns)

    def unhashed_cp(r):
        r["environment"]["netlist_closure"] = [{"path": pn.CP_NETLIST}]

    def stale_cp(r):
        r["environment"]["netlist_closure"] = [{"path": pn.CP_NETLIST, "sha256": "c" * 64}]

    run, prov = provenance(lambda r: None)
    assert (run["cp_sha256"], prov["cp_sha256_now"]) == ("b" * 64, "b" * 64)
    for mutate in (unhashed_cp, stale_cp):
        with pytest.raises(SystemExit):
            provenance(mutate)
    files[ru.ROOT / pn.CP_NETLIST] = None                 # the current design/netlist/cp.spice is not there to hash
    with pytest.raises(SystemExit):
        provenance(lambda r: None)
    run, prov = provenance(unhashed_cp, replay=True)
    assert run["cp_sha256"] is None and prov["cp_sha256_now"] is None and prov["commit"] == "unrecorded"


# ---------------------------------------------------------------- the committed debug record
@pytest.mark.skipif(not DEBUG_REPORTS, reason="no committed debug record under records/*-debug/")
def test_committed_debug_report_parses_passes_and_matches_the_probe_order_of_magnitude():
    rep = ru.load_report(DEBUG_REPORTS[-1])
    request = json.loads((DEBUG_REPORTS[-1].parent / "request.json").read_text())
    run = pn.parse_report(rep, request)
    assert len(run["corners"]) == 1 and run["job_ids"] and run["backend"] == "batch"
    assert run["pin_mismatches"] == [] and run["cp_sha256"]
    c = run["corners"][0]
    assert c["sections"] == ["mos_tt"] and c["vctrl_v"] == 2.0 and c["temperature_c"] == 27
    assert pn.grade_corner(c) == []
    # the probe's point (sim/noise-probe, nominal, V_ctrl 2.0 V, both asserted), order of magnitude only
    assert 0.5 < c["spec"]["both"][0] / PROBE_BOTH_10K < 2 and 0.5 < c["spec"]["both"][20] / PROBE_BOTH_1M < 2
    assert c["i_up"] == pytest.approx(196.273e-6, abs=1e-9) and c["i_dn"] == pytest.approx(198.353e-6, abs=1e-9)
    summ = pn.corner_summary(c)
    assert summ["cal_max_rel_dev"] < 1e-5 and abs(summ["cal_temperature_fit_k"] - 300.15) < 0.01
    assert min(summ["live_min_ratio"].values()) > pn.LIVE_FACTOR * 10


# ---------------------------------------------------------------- both run-jitter.sh outcomes
def _has(cmd):
    return shutil.which(cmd) is not None


def _run_jitter(tmp_path, noise_inputs=None):
    env = dict(os.environ, PYTHON=sys.executable, RECORD_DIR=str(tmp_path / "rec"))
    cmd = ["bash", str(ROOT / "scripts/run-jitter.sh")]
    if noise_inputs:
        env["NOISE_INPUTS"] = str(noise_inputs)
    p = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr + p.stdout
    rec = next((tmp_path / "rec").glob("*.md"))
    return rec.read_text()


@pytest.mark.skipif(not DEBUG_REPORTS, reason="no committed debug record under records/*-debug/")
def test_run_jitter_lists_the_supplied_term_with_source_and_scope(tmp_path):
    pytest.importorskip("numpy")
    if not (_has("jq") and _has("bash")):
        pytest.skip("run-jitter.sh needs jq and bash")
    rep = DEBUG_REPORTS[-1]
    corner = pn.parse_report(ru.load_report(rep))["corners"][0]
    inputs = tmp_path / "fixture-inputs.json"
    inputs.write_text(json.dumps(_inputs(corner["corner_id"])))
    ni = tmp_path / "noise-inputs.json"
    bench = "sim/pump-noise/records/%s.md (FIXTURE conversion of the committed debug record for the test)" % rep.parent.name
    rc = pn.main(["convert", "--report", str(rep), "--inputs", str(inputs), "--corner", corner["corner_id"],
                  "--bench-source", bench, "--out", str(ni), "--details", str(tmp_path / "details.json")])
    assert rc == 0 and json.loads(ni.read_text()).keys() == {"pfd_cp_x_N2"}
    text = _run_jitter(tmp_path, ni)
    # read from the record, not inferred from the exit status: the term is listed as supplied with its
    # source and scope, and is no longer among the missing ones (the other two in-band terms still are)
    supplied = text[text.index("**In-band noise inputs supplied"):] if "**In-band noise inputs supplied" in text else ""
    assert "- `pfd_cp_x_N2`:" in supplied and pn.SCOPE in supplied and pn.DR in supplied and FIXTURE["label"] in supplied
    assert "pfd_cp_x_N2 = MISSING (no input)" not in text
    assert "no input supplied: reference_x_N2, divider_prescaler" in text


@pytest.mark.skipif(not DEBUG_REPORTS, reason="no committed debug record under records/*-debug/")
def test_run_jitter_without_input_names_the_term_missing(tmp_path):
    pytest.importorskip("numpy")
    if not (_has("jq") and _has("bash")):
        pytest.skip("run-jitter.sh needs jq and bash")
    text = _run_jitter(tmp_path)
    assert "no input supplied: reference_x_N2, pfd_cp_x_N2, divider_prescaler" in text
    assert "pfd_cp_x_N2 = MISSING (no input)" in text


# ---------------------------------------------------------------- the real-corner conversion driver (issue #524)
def test_id_set_check_names_every_difference_and_passes_one_set():
    assert cc.id_set_problems(["a", "b"], ["a", "b"], ["a", "b"]) == []
    assert cc.id_set_problems(["a", "b"], ["a"], ["a", "c"]) == [
        "in the inputs file but not the report: b", "in the report but not the inputs file: c",
        "in the report but not the bench record headings: c"]


def test_corner_ids_become_file_names_that_stay_apart():
    a = "mos_tt/VCTRL=2.000_VDD=3.300_VHI=3.300V/27C/@vctrl_2p00"
    assert cc.safe_name(a) == "mos_tt_VCTRL-2.000_VDD-3.300_VHI-3.300V_27C_vctrl_2p00"
    assert cc.safe_name("SLOW/VCTRL=1.650_VDD=2.970_VHI=2.970V/-40C/@vctrl_1p65") == "SLOW_VCTRL-1.650_VDD-2.970_VHI-2.970V_-40C_vctrl_1p65"
    ids = [a, a.replace("vctrl_2p00", "vctrl_1p65").replace("VCTRL=2.000", "VCTRL=1.650")]
    assert len({cc.safe_name(c) for c in ids}) == 2


def test_the_illustration_is_reproduced_from_dr007s_own_inputs():
    """DR-007 "Illustration": the pump alone fills the 2.0e-4 rad^2 share at t_on = 389 ps from the probe's
    1.0424e-15 A^2 with I_cp = 200 uA and N = 100 under d x S_i on DR-001's brick wall."""
    duty = {"both": cc.ILL_T_ON_S / 20e-9, "up": 0.0, "dn": 0.0, "off": 0.0}
    assert cc.brick_wall_rad2(cc.I_CP_DESIGN_A, duty, {"both": cc.ILL_PROBE_INT_A2}) == pytest.approx(cc.SHARE_PFD_CP_RAD2, rel=1e-3)
    assert abs(cc.BRICK_WALL_HZ - math.pi / 2 * 1e6) < 1e-3 and cc.N_DIV == 100


def test_band_integral_to_is_the_probe_records_method():
    """Trapezoid on linear f over the grid, log-log at the top: exact for white, and within 1 % above the
    exact K ln(B_n / f_lo) for 1/f (the convex integrand), where the exact power-law integral of
    pn.band_integral is not what the probe record did."""
    white = [1e-11] * pn.n_points()
    assert cc.band_integral_to(white, cc.BRICK_WALL_HZ) == pytest.approx(1e-22 * (cc.BRICK_WALL_HZ - 1e4), rel=1e-12)
    k = (1.27e-10) ** 2 * 1e4
    flick = [math.sqrt(k / f) for f in pn.freq_grid()]
    exact = k * math.log(cc.BRICK_WALL_HZ / 1e4)
    assert exact < cc.band_integral_to(flick, cc.BRICK_WALL_HZ) < 1.01 * exact
    assert cc.band_integral_to(flick, 1e6) == pytest.approx(sum(0.5 * (k / f0 + k / f1) * (f1 - f0) for f0, f1 in zip(pn.freq_grid()[:21], pn.freq_grid()[1:21])), rel=1e-12)


def test_two_term_form_equals_d_times_s_for_white_and_d_times_that_for_flicker():
    duty = {"both": 0.04, "up": 0.05, "dn": 0.005, "off": 0.905}
    ints = {s: 1e-15 for s in pn.STATE_NAMES}
    d_s = cc.brick_wall_rad2(183e-6, duty, ints)
    assert cc.two_term_rad2(183e-6, duty, {s: (0.0, 1e-15) for s in cc.ASSERTED}, ints) == pytest.approx(d_s, rel=1e-12)
    expected = 100 ** 2 * (2 * math.pi / 183e-6) ** 2 * (sum(duty[s] ** 2 * 1e-15 for s in cc.ASSERTED) + duty["off"] * 1e-15)
    assert cc.two_term_rad2(183e-6, duty, {s: (1e-15, 0.0) for s in cc.ASSERTED}, ints) == pytest.approx(expected, rel=1e-12)
    mixed = cc.two_term_rad2(183e-6, duty, {s: (0.8e-15, 0.2e-15) for s in cc.ASSERTED}, ints)
    assert expected < mixed < d_s


def _driver(tmp_path, inputs, run_dir, *extra):
    """convert_corners.main on one inputs/run pair into a scratch record directory: (exit code, the record directory)."""
    out = tmp_path / "records" / "id-conversion"
    rc = cc.main(["--run", "%s=%s" % (inputs, run_dir), "--out-dir", str(out), "--id", "id", "--commit", "0" * 7] + list(extra))
    return rc, out


@pytest.mark.skipif(not DEBUG_REPORTS, reason="no committed debug record under records/*-debug/")
def test_convert_corners_refuses_an_id_set_mismatch_and_writes_nothing(tmp_path, capsys):
    rep = DEBUG_REPORTS[-1]
    inputs = tmp_path / "inputs.json"
    inputs.write_text(json.dumps(_inputs("some-other-corner")))
    rc, out = _driver(tmp_path, STAGE1_INPUTS, STAGE1_RUN, "--run", f"{inputs}={rep.parent}")
    assert rc == 1 and not out.exists() and not Path(str(out) + ".md").exists()
    err = capsys.readouterr().err
    assert "corner-id set mismatch: in the inputs file but not the report: some-other-corner" in err
    assert "in the report but not the inputs file: %s" % pn.parse_report(pn.load_report(rep))["corners"][0]["corner_id"] in err


def test_convert_corners_refuses_a_stage_directory_collision_before_writing(tmp_path, capsys):
    rc, out = _driver(tmp_path, STAGE1_INPUTS, STAGE1_RUN, "--run", f"{STAGE1_INPUTS}={STAGE1_RUN}")
    assert rc == 1 and "stage1" in capsys.readouterr().err
    assert not out.exists() and not out.with_suffix(".md").exists()


@pytest.mark.parametrize(
    "refusal, message, corner_rc",
    [
        ("vctrl", "not the same operating point", 2),
        ("overflow", "conversion failed", 1),
    ],
)
def test_convert_corners_continues_in_process_after_refusal(tmp_path, monkeypatch, capsys, refusal, message, corner_rc):
    def unexpected_subprocess(*args, **kwargs):
        pytest.fail("batch conversion without jitter should run in process")

    monkeypatch.setattr(subprocess, "run", unexpected_subprocess)
    doc = json.loads(STAGE1_INPUTS.read_text())
    first = doc["corners"][0]
    if refusal == "vctrl":
        first["vctrl_v"] = 1.66
    else:
        first["i_eff"]["value_a"] = 1e-200  # The squared conversion factor exceeds float range.
    inputs = tmp_path / "mixed-inputs.json"
    inputs.write_text(json.dumps(doc))
    rc, out = _driver(tmp_path, inputs, STAGE1_RUN)
    err = capsys.readouterr().err
    cid = first["corner_id"]
    assert rc == 1 and cid in err and message in err
    stage = out / "stage1"
    assert {p.name for p in stage.iterdir()} == {
        cc.safe_name(c["corner_id"]) + suffix
        for c in doc["corners"][1:]
        for suffix in ("-noise-inputs.json", "-details.json")
    }
    record = out.with_suffix(".md").read_text()
    assert "29 of 30 corners converted" in record
    row = next(line for line in record.splitlines() if line.startswith(f"| `{cid}`"))
    assert f"exit {corner_rc}" in row


def test_convert_corners_continues_after_a_report_corner_without_a_vctrl_reading(tmp_path, capsys):
    """One corner of an otherwise passing stage-1 report has no V_ctrl reading: it is refused by name
    (exit 2, no files), and the other 29 corners are still converted."""
    run = tmp_path / "src" / STAGE1_RUN.name
    run.mkdir(parents=True)
    shutil.copy(STAGE1_RUN.with_suffix(".md"), run.with_suffix(".md"))
    rep = json.loads(gzip.decompress((STAGE1_RUN / "report.json.gz").read_bytes()))
    first = rep["corners"][0]
    del first["supply_v"]["VCTRL"]
    (run / "report.json.gz").write_bytes(gzip.compress(json.dumps(rep).encode()))
    rc, out = _driver(tmp_path, STAGE1_INPUTS, run)
    err = capsys.readouterr().err
    cid = first["corner_id"]
    assert rc == 1 and cid in err and "no V_ctrl reading" in err and "Traceback" not in err
    doc = json.loads(STAGE1_INPUTS.read_text())
    assert {p.name for p in (out / "stage1").iterdir()} == {
        cc.safe_name(c["corner_id"]) + suffix
        for c in doc["corners"][1:]
        for suffix in ("-noise-inputs.json", "-details.json")
    }
    record = out.with_suffix(".md").read_text()
    assert "29 of 30 corners converted" in record
    row = next(line for line in record.splitlines() if line.startswith(f"| `{cid}`"))
    assert "exit 2" in row


@pytest.mark.skipif(not DEBUG_REPORTS, reason="no committed debug record under records/*-debug/")
def test_convert_corners_converts_the_debug_corner_runs_jitter_and_compares(tmp_path, monkeypatch, capsys):
    """The whole route on the committed debug record: the gate, corner conversion, `run-jitter.sh` on the
    converted table, and one record that cites the jitter record and reproduces DR-007's 2.0e-4 from its
    own inputs before moving one input per line."""
    pytest.importorskip("numpy")
    if not (_has("jq") and _has("bash")):
        pytest.skip("run-jitter.sh needs jq and bash")
    monkeypatch.setenv("RECORD_DIR", str(tmp_path / "records"))
    rep = DEBUG_REPORTS[-1]
    corner = pn.parse_report(pn.load_report(rep))["corners"][0]
    inputs = tmp_path / "fixture-inputs.json"
    inputs.write_text(json.dumps(_inputs(corner["corner_id"])))
    rc, out = _driver(tmp_path, inputs, rep.parent, "--jitter-corner", corner["corner_id"], "--python", sys.executable)
    assert rc == 0, capsys.readouterr().out
    name = cc.safe_name(corner["corner_id"])
    ni, details = out / "debug" / ("%s-noise-inputs.json" % name), out / "debug" / ("%s-details.json" % name)
    assert ni.is_file() and details.is_file() and FIXTURE["label"] in json.loads(ni.read_text())["pfd_cp_x_N2"]["source"]
    text = Path(str(out) + ".md").read_text()
    assert "1 of 1 corners converted" in text and "inputs file 1 = bench record headings 1 = report corners 1, identical sets" in text
    assert "sha256 `%s`" % pn.ru.sha256_bytes(inputs.read_bytes()) in text and "`%s`" % corner["corner_id"] in text
    assert "V_ctrl is a stated parameter" in text and "not the VCO's graded lock point (gate G4" in text and "simulated, not measured" in text
    assert re.sub(r"(?i)simulated, not measured", "", text).lower().count("measured") == 0 and "extracted from #519" in text
    # line 1 of the comparison is DR-007's own figure; line 6 is the jitter record's number, read back from that record
    duty = {"both": cc.ILL_T_ON_S / 20e-9, "up": 0.0, "dn": 0.0, "off": 0.0}
    assert "| 1 | DR-007's illustration: the probe's S_both, both-on 389 ps (assumed), I_cp = 200 uA | %.4e | 1.00 |" % cc.brick_wall_rad2(cc.I_CP_DESIGN_A, duty, {"both": cc.ILL_PROBE_INT_A2}) in text
    jit_id = re.search(r"the jitter record `([^`]+)` lists it", text).group(1)
    jit_rec = tmp_path / "records" / ("%s.md" % jit_id)
    m = re.search(r"pfd_cp_x_N2 = ([-0-9.e+]+)", jit_rec.read_text()) if jit_rec.is_file() else None   # a number, never MISSING (no input)
    assert m, "the jitter record must list pfd_cp_x_N2 with a number"
    record_rad2 = float(m.group(1))
    assert "| 6 | the record's number: method L's \\|G/(1+G)\\|^2 over 10 kHz-10 MHz on line 4 | %.4e |" % record_rad2 in text
    assert "Nothing was tuned to match" in text


@pytest.mark.skipif(not FAILED_REPORTS, reason="no committed failed record under records/*-d6a274c-stage1/")
def test_convert_corners_names_a_grader_failing_corner_and_writes_nothing_for_it(tmp_path):
    """The first stage-1 submission (0 of 30 passing): the id sets agree, so the gate passes, and every
    corner is refused by `convert` (exit 2), named in the record, with no per-corner file written."""
    rep = FAILED_REPORTS[-1]
    ids = [c["corner_id"] for c in pn.parse_report(pn.load_report(rep))["corners"]]
    doc = {"t_ref_s": 20e-9, "corners": [_inputs(c, vctrl_v=1.65 if c.endswith("vctrl_1p65") else 2.0)["corners"][0] for c in ids]}
    inputs = tmp_path / "inputs.json"
    inputs.write_text(json.dumps(doc))
    rc, out = _driver(tmp_path, inputs, rep.parent)
    text = Path(str(out) + ".md").read_text()
    assert rc == 1 and "0 of %d corners converted (%d fail the grader, 0 missing" % (len(ids), len(ids)) in text
    assert text.count("FAIL: grader or pins, nothing written (exit 2)") == len(ids) == 30
    assert not list(out.rglob("*.json"))
