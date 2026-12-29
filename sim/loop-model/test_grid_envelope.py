"""Row 5 C-grid envelope: grid coverage, refusal of incomplete inputs, and a negative control."""
import pytest

import envelope as env
import grid_envelope as ge
import loop_model as lm

NOM = {k: v for k, v in env._flt().items()}
ICP = {"iup_165": 200e-6, "idn_165": 200e-6}


def _inputs():
    cs = ge.corner_set
    icp1 = {"mos_%s/novdd/%dC" % (m, t): ICP for m in cs.MOS for t in cs.TEMPS}
    icp2 = {"mos_%s/VDD=%.3f_VHI=%.3fV/%dC" % (m, v, v, t): ICP
            for m in ("ss", "tt", "ff") for v in cs.V_STAGE2 for t in cs.TEMPS}
    flts = {(r, m, t): NOM for r in ge.RES for m in cs.MIM for t in cs.TEMPS}
    return icp1, icp2, flts


def test_grid_is_135_by_three_res_plus_18():
    pts = ge.grid(*_inputs())
    assert len(pts) == 135 * 3 + 18 == len({p[0] for p in pts})


def test_missing_icp_corner_is_refused():
    icp1, icp2, flts = _inputs()
    icp1.pop("mos_tt/novdd/27C")
    with pytest.raises(KeyError):
        ge.grid(icp1, icp2, flts)


def test_missing_value_is_refused():
    report = {"corners": [{"corner_id": "x", "measurements": [{"name": "iup_165", "value": None}]}]}
    with pytest.raises(ge.InputError):
        ge.values(report, ["iup_165"])


def test_negative_control_a_bad_filter_corner_fails():
    icp1, icp2, flts = _inputs()
    flts[("wcs", "wcs", 125)] = dict(NOM, r1_ohm=NOM["r1_ohm"] * 5)
    rows = ge.evaluate(ge.grid(icp1, icp2, flts), flts, lm.DEFAULT_OP)
    bad = {r["corner_id"] for r in rows if r["status"] == "fail"}
    assert bad and all("125C" in c for c in bad)
