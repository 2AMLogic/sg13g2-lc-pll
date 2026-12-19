"""Check the `klt sim` Monte Carlo request that `make_request.py` assembles for the charge-pump mismatch campaign
(#513): the corner grids (33 full, 9 attribution, 1 probe), the per-V_out `op` steps, the mismatch and ripple
measurements, the deck options and the filter impedance the ripple is scaled by. `build_request()` is pure, so
these need only the standard library and pytest: no PDK, no fleet, no files written."""

import json
from pathlib import Path

import pytest

import make_request

ROOT = Path(__file__).resolve().parents[2]
FLT = json.loads((ROOT / "sim/loop-model/loop-filter.json").read_text())
OSDI = "$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/"
VOUTS = (1.65, 2.00, 2.25, 2.45)


def test_full_grid_is_the_33_corner_c_grid():
    req, _ = make_request.build_request(FLT, n=200, seed=20261103)
    units = req["corners"]["units"]
    assert len(units) == 33
    assert units[0] == {"process": "mos_tt_mismatch", "temperature_c": -40, "supply_v": {"vdd": 3.3}}
    assert all(u["supply_v"] == {"vdd": 3.3} for u in units[:15])
    assert len({u["process"] for u in units[:15]}) == 5
    assert {u["process"] for u in units[15:]} == {"mos_ss_mismatch", "mos_tt_mismatch", "mos_ff_mismatch"}
    assert {u["supply_v"]["vdd"] for u in units[15:]} == {2.97, 3.63}
    assert len({json.dumps(u, sort_keys=True) for u in units}) == 33


def test_attr_grid_is_9_units_at_3_3_v():
    req, _ = make_request.build_request(FLT, n=20, seed=3, grid="attr")
    units = req["corners"]["units"]
    assert len(units) == 9
    assert {u["process"] for u in units} == {"mos_tt_mismatch", "mos_ss_mismatch", "mos_ff_mismatch"}
    assert {u["temperature_c"] for u in units} == {-40, 27, 125}
    assert all(u["supply_v"] == {"vdd": 3.3} for u in units)


def test_probe_is_one_nominal_corner():
    req, _ = make_request.build_request(FLT, n=2, seed=7, probe=True)
    assert req["corners"]["units"] == [{"process": "mos_tt_mismatch", "temperature_c": 27, "supply_v": {"vdd": 3.3}}]


def test_monte_carlo_block_and_analysis_steps():
    req, _ = make_request.build_request(FLT, n=200, seed=20261103)
    assert req["monte_carlo"] == {"n": 200, "seed": 20261103, "vary": "mismatch", "quantiles": [1, 50, 99], "k_sigma": 3}
    steps = req["analysis_steps"]
    assert [(s["alter"]["VSU"], s["alter"]["VSD"], s["alter"]["VO"]) for s in steps] == [
        (su, sd, v) for v in VOUTS for su, sd in ((1, 0), (0, 1))]
    assert [s["name"] for s in steps] == [n + "_v%03d" % round(v * 100) for v in VOUTS for n in ("up", "dn")]
    assert all(s["analysis"] == {"kind": "op", "args": ""} for s in steps)
    assert all(s["measurements"] == [{"name": "cur", "expr": "i(VO)", "unit": "A"}] for s in steps)


def test_measurements_are_mismatch_and_ripple_per_vout():
    req, zf = make_request.build_request(FLT, n=200, seed=20261103)
    meas = {m["name"]: m for m in req["measurements"]}
    assert list(meas) == ["%s_v%03d_%s" % (k, round(v * 100), u) for v in VOUTS for k, u in (("mm", "pct"), ("vr", "mv"))]
    for v in VOUTS:
        t = "v%03d" % round(v * 100)
        d = "abs(up_%s.cur + dn_%s.cur)" % (t, t)
        assert meas["mm_%s_pct" % t] == {"name": "mm_%s_pct" % t, "expr": "100*%s/0.0002" % d, "unit": "%", "limits": {"max": 2.0}}
        assert meas["vr_%s_mv" % t] == {"name": "vr_%s_mv" % t, "expr": "1e3*2*%s*0.1*%.9g" % (d, zf), "unit": "mV", "limits": {"max": 0.52}}


def test_z_mag_is_the_recorded_filter_impedance_at_f_ref():
    req, zf = make_request.build_request(FLT, n=200, seed=20261103)
    assert zf == pytest.approx(83.1029, abs=5e-5)
    assert "(83.1029 ohm from sim/loop-model/loop-filter.json)" in req["description"]
    assert make_request.z_mag(FLT, 25e6) > zf > make_request.z_mag(FLT, 100e6)


def test_options_preload_both_osdi_models_and_pin_one_thread():
    req, _ = make_request.build_request(FLT, n=200, seed=20261103)
    options = req["options"]
    assert options["osdi_preload"] == [OSDI + "psp103.osdi", OSDI + "psp103_nqs.osdi"]
    assert options["stage_model_inputs"] is True
    assert options["threads_per_worker"] == 1
    assert options["timeout_s"] == 5
    assert options["ngspice_init"] == ["set ngbehavior=hsa", "set num_threads=1"]
    assert (req["netlist"], req["engine"], req["backend"]) == ("cp_mc.spice", "ngspice", "batch")
    assert req["models"]["pdk"] == "ihp-sg13g2"
    assert "cornerMOShv.lib" in req["models"]["lib"]


def test_label_prefixes_the_description():
    req, _ = make_request.build_request(FLT, n=2, seed=7, probe=True, label="probe-x")
    assert req["description"].startswith("probe-x sg13g2-lc-pll charge-pump up/down mismatch Monte Carlo.")
    req, _ = make_request.build_request(FLT, n=2, seed=7)
    assert req["description"].lstrip().startswith("sg13g2-lc-pll charge-pump up/down mismatch Monte Carlo.")
