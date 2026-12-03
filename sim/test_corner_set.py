"""PDK-free checks for `sim/corner_set.py`'s shared PSP103 `osdi_preload` constant and helper
(issue #559), and that all six PSP103 request generators route through it."""
import importlib.util
import json
import sys
from pathlib import Path

import corner_set

ROOT = Path(__file__).resolve().parents[1]
OSDI = "$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/"
PSP103_BOTH = [OSDI + "psp103.osdi", OSDI + "psp103_nqs.osdi"]
SIX_GENERATORS = (
    "sim/corner-verification/cp-dc/make_requests.py",
    "sim/corner-verification/loop-power/make_requests.py",
    "sim/cp-mc/make_request.py",
    "sim/pfd/gen_pfd_corner_request.py",
    "sim/pump-noise/pump_noise.py",
    "scripts/ld_tool.py",
)


def _load(rel_path, mod_name):
    path = ROOT / rel_path
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    saved = sys.path.copy()
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path[:] = saved
    return mod


def test_osdi_psp103_constant_is_immutable_pair():
    assert corner_set.OSDI_DIR == OSDI
    assert isinstance(corner_set.OSDI_PSP103, tuple)
    assert corner_set.OSDI_PSP103 == tuple(PSP103_BOTH)


def test_osdi_preload_returns_fresh_list_and_resolves_extras():
    a = corner_set.osdi_preload()
    assert isinstance(a, list) and a == PSP103_BOTH
    a.append("mutated.osdi")
    assert corner_set.osdi_preload() == PSP103_BOTH
    assert corner_set.OSDI_PSP103 == tuple(PSP103_BOTH)

    with_r3 = corner_set.osdi_preload("r3_cmc.osdi")
    assert with_r3 == PSP103_BOTH + [OSDI + "r3_cmc.osdi"]
    # A full path (contains "/") is preserved verbatim without doubling OSDI_DIR.
    assert corner_set.osdi_preload(OSDI + "r3_cmc.osdi") == with_r3


def test_six_generators_do_not_hand_type_psp103_literals():
    for rel in SIX_GENERATORS:
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "psp103.osdi" not in src, f"{rel} still hand-types psp103.osdi"
        assert "psp103_nqs.osdi" not in src, f"{rel} still hand-types psp103_nqs.osdi"


def test_six_generators_emit_expected_osdi_preload(tmp_path):
    cp_dc = _load("sim/corner-verification/cp-dc/make_requests.py", "_test_cp_dc_req")
    assert cp_dc.req(1)["options"]["osdi_preload"] == PSP103_BOTH
    assert cp_dc.req(2)["options"]["osdi_preload"] == PSP103_BOTH

    lp = _load("sim/corner-verification/loop-power/make_requests.py", "_test_lp_req")
    assert lp.req(1)["options"]["osdi_preload"] == PSP103_BOTH
    assert lp.res_stage2()["options"]["osdi_preload"] == PSP103_BOTH + [OSDI + "r3_cmc.osdi"]
    assert lp.req(2)["options"]["osdi_preload"] == PSP103_BOTH

    cp_mc = _load("sim/cp-mc/make_request.py", "_test_cp_mc_req")
    flt = json.loads((ROOT / "sim/loop-model/loop-filter.json").read_text())
    mc_req, _ = cp_mc.build_request(flt, n=2, seed=1, probe=True)
    assert mc_req["options"]["osdi_preload"] == PSP103_BOTH

    pfd = _load("sim/pfd/gen_pfd_corner_request.py", "_test_pfd_req")
    assert pfd.options(False)["osdi_preload"] == PSP103_BOTH

    pn = _load("sim/pump-noise/pump_noise.py", "_test_pn_req")
    assert pn.options(False)["osdi_preload"] == PSP103_BOTH

    ld = _load("scripts/ld_tool.py", "_test_ld_req")
    out = tmp_path / "ld.json"
    ld.cmd_request(type("A", (), {"stage": 1, "body": "b.cir", "out": str(out)})())
    assert json.loads(out.read_text())["options"]["osdi_preload"] == PSP103_BOTH + [OSDI + "r3_cmc.osdi"]
