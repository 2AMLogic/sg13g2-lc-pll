#!/usr/bin/env python3
"""Render the pump-noise circuit body and write its `klt sim` requests (DR-007 section 3, issue #253).

    python3 -I sim/pump-noise/gen_requests.py                  # write pump_noise.cir, request-stage1.json, request-stage2.json, request-debug.json
    python3 -I sim/pump-noise/gen_requests.py --check          # exit 1 if any of the four differs from what would be written today
    python3 -I sim/pump-noise/gen_requests.py --negative polarity|dumped --out-dir DIR
                                                              # DIR/body.cir: a deliberately wrong body, and DIR/request.json: the debug
                                                              # request pointed at it (the negative control of scripts/test-pump-noise-negative.sh)

The circuit body is `pump_noise.spice.tmpl` with its two stated parameters substituted. The
analysis steps, the measurements and the options come from `pump_noise.py`, the one definition the
report parser also reads; only the corner grid is decided here, from `sim/corner_set.py`: the
pump holds HV MOS alone, so the MIM and HBT axes of the 135-point grid do not touch it (15 distinct
stage-1 points, the 18 stage-2 supply sub-corners), and V_ctrl is a `corners.variants` axis over
1.65 V (row 7's lower compliance edge) and 2.0 V (the probe's point). The corner count of each
stage is computed from the axes, never typed: stage 1 = 5 x 2 x 3, stage 2 = 3 x 2 x 2 x 3.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
try:
    import corner_set
    import pump_noise as pn
finally:
    sys.path.pop(0)
    sys.path.pop(0)

ROOT = HERE.parents[1]
TEMPLATE = HERE / "pump_noise.spice.tmpl"
BODY = HERE / "pump_noise.cir"
STAGES = {"request-stage1.json": 1, "request-stage2.json": 2, "request-debug.json": "debug"}
CP_INCLUDE = ".include ../../design/netlist/cp.spice"

# The negative controls' faults: (what is wrong, the correct line, the wrong line it becomes).
NEGATIVE = {
    "polarity": ("the copy labelled 'UP only' has DN asserted (UP/DN polarity reversed)",
                 "XCP_U hi lo irefu voutu vdd 0 cp", "XCP_U lo hi irefu voutu vdd 0 cp"),
    "dumped": ("both legs dumped in the copy labelled 'both asserted'",
               "XCP_B hi hi irefb voutb vdd 0 cp", "XCP_B lo lo irefb voutb vdd 0 cp"),
}


def variants():
    return [{"name": pn.VARIANT[v], "sources": {"VCTRL": v}} for v in pn.VCTRL_LIST_V]


def supply(stage):
    rails = [corner_set.V_STAGE1] if stage == 1 else list(corner_set.V_STAGE2)
    return {"VDD": rails, "VHI": rails}


def corners(stage):
    """The corner grid of a stage (1, 2 or 'debug'), from corner_set.py."""
    if stage == "debug":
        return {"process": ["mos_tt"], "supply_v": supply(1), "temperature_c": [27],
                "variants": [{"name": pn.VARIANT[2.0], "sources": {"VCTRL": 2.0}}]}
    cs = {"supply_v": supply(stage), "temperature_c": list(corner_set.TEMPS), "variants": variants()}
    if stage == 1:
        # the .lib section names (mos_tt, ...), not the short corner names corner_set.MOS carries
        cs["process"] = [corner_set.section("mos", m) for m in corner_set.MOS]
    else:
        cs["process"] = [{"name": b, "sections": [corner_set.section("mos", corner_set.BUNDLE[b]["mos"])]}
                         for b in corner_set.BUNDLES]

    return cs


def unit_count(cs):
    n = len(cs["process"]) * len(cs["supply_v"]["VDD"]) * len(cs["temperature_c"])
    if "variants" in cs:
        n *= len(cs["variants"])
    return n


def render_body(vctrl=pn.VCTRL_NOMINAL_V, iref=pn.IREF_SPICE):
    """The circuit body: the template with its two stated parameters substituted (IREF once per copy)."""
    text = TEMPLATE.read_text()
    for ph, val, n in (("@@VCTRL@@", "%g" % vctrl, 1), ("@@IREF@@", iref, len(pn.STATES))):
        if text.count(ph) != n:
            raise SystemExit("%s: expected %d %s placeholder(s), found %d" % (TEMPLATE.name, n, ph, text.count(ph)))
        text = text.replace(ph, val)
    return text


def request(stage):
    cs = corners(stage)
    keep = stage == "debug"
    req = {
        "_comment": [
            "DR-007 section 3 method-N charge-pump noise bench (issue #253). Charge pump only: PFD edge jitter is method T, the divider/prescaler method T-div (#88).",
            "One deck per corner holds four copies of cp (both asserted, UP only, DN only, neither), each output held at V_ctrl through a 0 V sense and a 1 V/A CCVS, plus a 1 kohm units calibration. analysis_steps: op, then one .noise per state and for the calibration, 10 kHz-10 MHz at 10 points per decade.",
            "Circuit body pump_noise.cir is rendered from pump_noise.spice.tmpl by this generator; grade and convert with pump_noise.py. Simulated, not measured; not a C-grid grade until gate G4 closes (V_ctrl is a stated parameter, not the VCO's lock point).",
        ],
        "netlist": BODY.name,
        "engine": "ngspice",
        "models": {"pdk": "ihp-sg13g2", "lib": corner_set.lib_path("mos")},
        "analysis_steps": pn.analysis_steps(),
        "measurements": pn.spectrum_measurements(),
        "corners": cs,
        "options": pn.options(keep_artifacts=keep),
    }
    n = unit_count(cs)
    v = ", ".join("%g" % x for x in pn.VCTRL_LIST_V)
    if stage == 1:
        req["_comment"].append("Stage 1 of the spec C-grid: MOS {tt,ss,ff,sf,fs} x T {-40,27,125} C at 3.300 V, each at V_ctrl {%s} V = %d corners (the HBT and MIM axes do not touch this netlist)." % (v, n))
        req["backend"] = "batch"
    elif stage == 2:
        req["_comment"].append("Stage 2 of the spec C-grid: SLOW/TYP/FAST (mos_ss/mos_tt/mos_ff here) x T {-40,27,125} C x supply {2.970,3.630} V (VDD and VHI move as one rail), each at V_ctrl {%s} V = %d sub-corners." % (v, n))
        req["backend"] = "batch"
        req["_comment"].append("Row 7's upper edge (V_hi,req) is not graded: gate G4. The V_ctrl values are stated parameters, not lock points.")
    else:
        req["_comment"].append("Debug corner: mos_tt, 27 C, 3.300 V, V_ctrl = 2.0 V (the probe's point, sim/noise-probe) = %d corner. Run before any C-grid submission; the backend is chosen on the command line." % n)
    return req


STAGES = {"request-stage1.json": 1, "request-stage2.json": 2, "request-debug.json": "debug"}


def documents():
    """Every generated file as {path: text}."""
    docs = {BODY: render_body()}
    for name, stage in STAGES.items():
        docs[HERE / name] = json.dumps(request(stage), indent=1) + "\n"
    return docs


def write_all(docs):
    for path, text in docs.items():
        path.write_text(text)
        print("wrote %s" % path.relative_to(ROOT))


def check_all(docs):
    bad = 0
    for path, text in docs.items():
        cur = path.read_text() if path.is_file() else None
        if cur == text:
            print("ok   %s is current" % path.relative_to(ROOT))
        else:
            bad += 1
            print("STALE %s: regenerate with python3 -I sim/pump-noise/gen_requests.py" % path.relative_to(ROOT))
    return 1 if bad else 0


def write_negative(kind, out_dir):
    what, good, bad = NEGATIVE[kind]
    text = render_body()
    if text.count(good) != 1:
        raise SystemExit("the template no longer carries exactly one '%s' line" % good)
    text = text.replace(good, bad).replace(CP_INCLUDE, ".include %s" % (ROOT / pn.CP_NETLIST))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "body.cir").write_text(text)
    req = request("debug")
    req["netlist"] = "body.cir"
    req["_comment"].insert(0, "NEGATIVE CONTROL, not a result: %s. Expected to fail the grader by a named check (scripts/test-pump-noise-negative.sh)." % what)
    (out_dir / "request.json").write_text(json.dumps(req, indent=1) + "\n")
    print("negative control '%s': %s -> %s" % (kind, what, out_dir))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="compare the generated files with the ones on disk; write nothing")
    ap.add_argument("--negative", choices=sorted(NEGATIVE), help="write a deliberately wrong body and the debug request pointed at it")
    ap.add_argument("--out-dir", help="where --negative writes (default: a scratch dir under the system temp dir)")
    a = ap.parse_args(argv)
    if a.negative:
        out = Path(a.out_dir) if a.out_dir else None
        if out is None:
            import tempfile
            out = Path(tempfile.mkdtemp(prefix="pump-noise-negative-"))
        write_negative(a.negative, out)
        return 0
    docs = documents()
    return check_all(docs) if a.check else (write_all(docs) or 0)


if __name__ == "__main__":
    sys.exit(main())
