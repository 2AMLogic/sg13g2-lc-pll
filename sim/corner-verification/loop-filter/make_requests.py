#!/usr/bin/env python3
"""Generate the klt sim request that reads the loop-filter R and C per corner (issue #39, row 5).

Run: python3 -I sim/corner-verification/loop-filter/make_requests.py
Writes request-filter.json: cornerRES {typ, bcs, wcs} x cornerCAP {typ, bcs, wcs} x T {-40, 27, 125} = 27 units.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
import corner_set  # noqa: E402

ELEMENTS = ("r1", "r3", "c1", "c2", "c3")


def request():
    meas = []
    for name in ELEMENTS:
        for part, fn in (("re", "vr"), ("im", "vi")):
            meas.append({"name": "%s_%s" % (name, part), "unit": "A",
                         "spice": ".meas ac %s_%s find %s(o_%s) at=1meg" % (name, part, fn, name)})
    return {
        "_comment": ["Item 5 row 5 input: loop-filter element currents at 1 V AC, 1 MHz, per res x cap corner and temperature. "
                     "R = 1/Re(Y), C = Im(Y)/(2 pi 1 MHz) with Y = -I(source). Observations, no limits."],
        "netlist": "filter_body.spice", "netlist_source": "schematic", "engine": "ngspice", "backend": "batch",
        "models": {"pdk": "ihp-sg13g2"},
        "analysis": {"kind": "ac", "args": "dec 10 100k 10meg"},
        "measurements": meas,
        "corners": {"process": [{"name": "res_%s/cap_%s" % (r, c), "sections": corner_set.sections(("res", "mim"), res=r, mim=c)}
                                for r in ("typ", "bcs", "wcs") for c in corner_set.MIM],
                    "temperature_c": list(corner_set.TEMPS)},
        "options": {"timeout_s": 120, "keep_artifacts": True, "ngspice_init": ["set ngbehavior=hsa"],
                    "osdi_preload": [corner_set.OSDI_DIR + "r3_cmc.osdi"]},
    }


if __name__ == "__main__":
    with open(os.path.join(HERE, "request-filter.json"), "w") as f:
        json.dump(request(), f, indent=1)
        f.write("\n")
