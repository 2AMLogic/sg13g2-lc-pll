#!/usr/bin/env python3
"""Generate the two klt sim requests for the row 11 loop-power C-grid envelope.

Run from anywhere: python3 -I sim/corner-verification/loop-power/make_requests.py
Writes request-stage1.json and request-stage2.json next to this file.
`--missing RECORD...` instead writes request-stage1-missing<i>.json for the stage-1 units absent from the given records.
Stage 1 = 5 MOS x 3 MIM x 3 HBT x 3 T = 135 points at 3.300 V.
Stage 2 = SLOW/TYP/FAST x 3 T x {2.970, 3.630} V = 18 sub-corners (DR-004 bundles).
`--row11` writes request-row11-stage{1,2}.json, the limits-bearing row 11 envelope requests (issue #39).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
import corner_set  # noqa: E402  (the spec C-grid, defined once in sim/corner_set.py)

FAMILIES = ("mos", "mim", "hbt")  # this body holds HV MOS, MIM caps and HBTs
W0, TSTOP = "40n", "120n"
MAX_UNITS = 5  # units per batch job under --batch-set (--max-units-per-job is not applied there, klayout-tools #4889)
FB_RISES = {"name": "fbr", "crossings": {"signal": "v(fb)", "level": 1.65, "edge": "rise", "from": W0, "max": 50}}


def req(stage):
    comment = [
        "Item 5 corner envelope, spec row 11 (loop power excluding the VCO core), stage %d of the spec C-grid." % stage,
        "Circuit: CML prescaler + M/A divider at N = 100 driven at 5.0 GHz (design/netlist/{prescaler,divider}.spice). PFD + CP + bias, lock detector, reference and clock buffering are NOT in this circuit.",
        "Per corner: ipavg / idavg = mean supply current of each rail over %s-%s; tfb = 3 FB periods (rise 1 to rise 4 after %s); 3 x 19.5-20.5 ns means the divider divides to 50 MHz." % (W0, TSTOP, W0),
        "Power limits are NOT set on the requests: the 20 mW budget needs PFD+CP+bias added and the owed blocks; the record grades it.",
    ]
    d = {"_comment": comment, "netlist": "loop_power_body.spice", "netlist_source": "schematic",
         "engine": "ngspice", "backend": "batch",
         "models": {"pdk": "ihp-sg13g2"},
         "analysis": {"kind": "tran", "args": "4p %s 0 4p" % TSTOP}}
    d["measurements"] = [
        {"name": "ipavg", "unit": "A", "spec_row": "11",
         "spice": ".meas tran ipavg avg i(vddp) from=%s to=%s" % (W0, TSTOP)},
        {"name": "idavg", "unit": "A", "spec_row": "11",
         "spice": ".meas tran idavg avg i(vddd) from=%s to=%s" % (W0, TSTOP)},
        {"name": "tfb", "unit": "s", "spec_row": "11", "on_unreached": "null",
         "spice": ".meas tran tfb trig v(fb) val=1.65 td=%s rise=1 targ v(fb) val=1.65 td=%s rise=4" % (W0, W0)},
        {"name": "fbmax", "unit": "V", "spice": ".meas tran fbmax max v(fb) from=%s to=%s" % (W0, TSTOP)},
        {"name": "fbmin", "unit": "V", "spice": ".meas tran fbmin min v(fb) from=%s to=%s" % (W0, TSTOP)},
        {"name": "pspp", "unit": "V", "spice": ".meas tran pspp pp v(psp) from=%s to=%s" % (W0, TSTOP)},
    ]
    if stage == 1:
        d["corners"] = {
            "process": [{"name": "mos_%s/cap_%s/hbt_%s" % (m, c, h),
                         "sections": corner_set.sections(FAMILIES, mos=m, mim=c, hbt=h)}
                        for m in corner_set.MOS for c in corner_set.MIM for h in corner_set.HBT],
            "temperature_c": list(corner_set.TEMPS),
            "params": {"vddv": [corner_set.V_STAGE1]},
        }
    else:
        d["corners"] = {
            "process": [{"name": b, "sections": corner_set.bundle_sections(b, FAMILIES)}
                        for b in corner_set.BUNDLES],
            "temperature_c": list(corner_set.TEMPS),
            "params": {"vddv": list(corner_set.V_STAGE2)},
        }
    d["options"] = {"timeout_s": 600, "keep_artifacts": True,
                    "osdi_preload": corner_set.osdi_preload()}
    return d


PFD_CP_BIAS_W = 1.71e-3  # sim/loop-power/records/20261103-065025-67d1431-dirty.md, nominal corner only
P_LIMIT_W = 20e-3  # spec row 11 target (ratified; DR-003's 30 mW fallback is proposed, not ratified)


def row11(stage):
    """Row 11 envelope requests (issue #39): stage 1 (135) or stage 2 (18) with PDK resistors loaded and the 20 mW
    limit on the simulated subtotal. spec §Corner set: the loop power bound applies at the worst grid point."""
    d = req(stage)
    # In the request, not only on the command line: a resubmission that forgets --wait-for-capacity still waits.
    d["batch"] = {"max_units_per_job": 9, "capacity_wait_s": 600}
    if stage == 1:
        for p in d["corners"]["process"]:
            p["sections"] += corner_set.sections(("res",), res="typ")
    else:
        for p in d["corners"]["process"]:
            p["sections"] += corner_set.bundle_sections(p["name"], ("res",))
    d["options"] = {"timeout_s": 2400, "keep_artifacts": True, "ngspice_init": ["set ngbehavior=hsa"],
                    "osdi_preload": corner_set.osdi_preload("r3_cmc.osdi")}
    d["measurements"][2]["limits"] = {"min": 58.5e-9, "max": 61.5e-9}
    del d["measurements"][2]["spec_row"]  # tfb is the divide validity check, not a power result
    for m in d["measurements"][:2]:
        del m["spec_row"]
    d["measurements"] += [
        {"name": "p_bench", "unit": "W",
         "spice": ".meas tran p_bench avg par('-(i(vddp)+i(vddd))*v(vddp)') from=%s to=%s" % (W0, TSTOP)},
        {"name": "p_subtotal", "unit": "W", "spec_row": "11", "limits": {"max": P_LIMIT_W},
         "spice": ".meas tran p_subtotal param='p_bench+%g'" % PFD_CP_BIAS_W},
        FB_RISES,
    ]
    d["_comment"][3] = ("p_subtotal = prescaler + divider (simulated) + %.2f mW PFD/CP/bias (one nominal-corner constant), "
                        "limit 20 mW at every point (spec §Corner set: the bound applies at the worst grid point). The lock "
                        "detector, reference and clock buffering are OWED, not zero: p_subtotal is a lower bound on row 11, so "
                        "it can show a fail and can never show a pass." % (PFD_CP_BIAS_W * 1e3))
    d["_comment"].append("RESISTOR CORNER: %s" % (
        "the 135-point grid has no resistor axis; cornerRES.lib res_typ is used at every point."
        if stage == 1 else "cornerRES.lib follows the bundle (SLOW/TYP/FAST = res_wcs/res_typ/res_bcs)."))
    return d


def nominal_startup_stage2():
    """Stage 2 (18 sub-corners) on the nominal record's start-up body (DC supplies, DC IREF, .nodeset): issue #70 artifact-vs-design question."""
    d = req(2)
    d["netlist"] = "loop_power_body_nominal_startup.spice"
    d["_comment"].append("START-UP QUESTION: same 18 stage-2 corners as request-stage2.json on loop_power_body_nominal_startup.spice, to compare divide/no-divide against the ramp body (13 of 18 did not divide).")
    return d


def returned(record):
    """(process, T) units that appear in a stage-1 record table (a row = a corner that came back)."""
    done = set()
    for line in open(record):
        c = [x.strip() for x in line.split("|")]
        if len(c) > 4 and c[1].startswith("mos_"):
            done.add((c[1], int(c[2])))
    return done


def missing_requests(records):
    """Stage-1 requests for the units absent from RECORDS. The grid is a product, so units are grouped by the
    set of missing temperatures: one request per distinct set (processes sharing it)."""
    done = set()
    for r in records:
        done |= returned(r)
    full = req(1)
    by_t = {}
    for p in full["corners"]["process"]:
        miss = tuple(t for t in full["corners"]["temperature_c"] if (p["name"], t) not in done)
        if miss:
            by_t.setdefault(miss, []).append(p)
    out = []
    i = 0
    for miss, procs in sorted(by_t.items()):
        step = max(1, MAX_UNITS // len(miss))  # each request is one batch job of <= MAX_UNITS units (shard cap applies per request)
        for k in range(0, len(procs), step):
            chunk = procs[k:k + step]
            d = json.loads(json.dumps(full))
            d["corners"]["process"], d["corners"]["temperature_c"] = chunk, list(miss)
            d["_comment"].append("MISSING-UNIT resubmission %d: %d processes x T=%s (units absent from %s)." % (
                i, len(chunk), list(miss), ", ".join(os.path.basename(r) for r in records)))
            out.append((i, d, len(chunk) * len(miss)))
            i += 1
    return out


def res_stage2(m40=False):
    """Stage 2 (18 sub-corners) with the PDK rppd/rhigh resistors loaded (issue #164): the circuit's resistors are
    PDK instances since PR #169, so each process name also selects cornerRES.lib (SLOW=res_wcs, TYP=res_typ,
    FAST=res_bcs) and the r3_cmc OSDI is preloaded. The request files written before that carried no resistor model."""
    d = req(2)
    for p in d["corners"]["process"]:
        p["sections"] += corner_set.bundle_sections(p["name"], ("res",))
    d["options"]["osdi_preload"] = corner_set.osdi_preload("r3_cmc.osdi")
    d["options"]["ngspice_init"] = ["set ngbehavior=hsa"]
    d["_comment"].append("RESISTOR LOADING (issue #164): same 18 stage-2 sub-corners as request-stage2.json, plus cornerRES.lib (SLOW/TYP/FAST = res_wcs/res_typ/res_bcs) and the r3_cmc OSDI. Stage 1 (135 points, independent MOS x MIM x HBT axes) has no resistor axis and is not re-run.")
    d["measurements"].append(FB_RISES)
    d["_comment"].append("FB EDGE SERIES (issue #97): fbr = times of every FB rising crossing of 1.65 V from 40 ns (issue #2868), so a null tfb can be read as fewer than four edges with 20 ns spacing (window ended too early), wrong spacing (wrong division) or no edge (absent division); tfb stays the graded divide check.")
    if m40:
        d["corners"]["temperature_c"] = [-40]
        d["options"]["timeout_s"] = 1800
        d["_comment"].append("-40 C only, timeout_s 1800: the first run's six -40 C units hit the 600 s unit timeout.")
    return d


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "--row11":
        for stage in (1, 2):
            with open(os.path.join(HERE, "request-row11-stage%d.json" % stage), "w") as f:
                json.dump(row11(stage), f, indent=1)
                f.write("\n")
    elif len(sys.argv) > 1 and sys.argv[1] in ("--res-stage2", "--res-stage2-m40"):
        m40 = sys.argv[1].endswith("m40")
        with open(os.path.join(HERE, "request-stage2-res%s.json" % ("-m40" if m40 else "")), "w") as f:
            json.dump(res_stage2(m40), f, indent=1)
            f.write("\n")
    elif len(sys.argv) > 1 and sys.argv[1] == "--nominal-startup-stage2":
        with open(os.path.join(HERE, "request-stage2-nominal-startup.json"), "w") as f:
            json.dump(nominal_startup_stage2(), f, indent=1)
            f.write("\n")
    elif len(sys.argv) > 1 and sys.argv[1] == "--missing":
        reqs = missing_requests(sys.argv[2:])
        for i, d, n in reqs:
            with open(os.path.join(HERE, "request-stage1-missing%d.json" % i), "w") as f:
                json.dump(d, f, indent=1)
                f.write("\n")
        print("missing units: %d of 135 (%d returned) in %d requests" % (sum(n for _, _, n in reqs), 135 - sum(n for _, _, n in reqs), len(reqs)))
    else:
        for s in (1, 2):
            with open(os.path.join(HERE, "request-stage%d.json" % s), "w") as f:
                json.dump(req(s), f, indent=1)
                f.write("\n")
