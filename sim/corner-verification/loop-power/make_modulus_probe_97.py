#!/usr/bin/env python3
"""Issue #97: prescaler/modulus-control probe at chosen stage-2 corners, derived from the grid request.

    python3 -I make_modulus_probe_97.py --corner SLOW:125:3.63 [--corner SLOW:27:3.63 ...] [--out request-modulus-probe-97-<tag>.json]

Reads request-stage2-res.json (make_requests.py --res-stage2) and writes request-modulus-probe-97.json:
the same ramped bench, transient and rail measurements, with the FB edge series plus crossing series on
the modulus control (mc), the divider clock (xdiv.ckl), the main-counter terminal count (xdiv.tc) and the
prescaler's differential output (psp - psn), and a waveform of the counter state nodes, so a wrong divide
ratio can be read as the number of swallowed (divide-by-9) prescaler periods per FB period and the
modulus-control edge times against the clock that launches them. One corner per --corner, as PROC:T:VDD.
Selected tuples must form a complete Cartesian grid; use separate requests for other selections.
"""
import argparse
import itertools
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.join(HERE, "request-stage2-res.json")
OUT = os.path.join(HERE, "request-modulus-probe-97.json")

SERIES = [
    ("fbr", "v(fb)", 1.65, "rise"),
    ("mcf", "v(mc)", 1.65, "fall"),
    ("mcr", "v(mc)", 1.65, "rise"),
    ("ckr", "v(xdiv.ckl)", 1.65, "rise"),
    ("tcr", "v(xdiv.tc)", 1.65, "rise"),
    ("psx", "v(psp) - v(psn)", 0.0, "either"),
]
# Retain the redundant XA MC save request to reproduce the archived fleet request.
# ngspice exports that net as v(mc), which is the signal the analyzer uses.
STATE = ["v(fb)", "v(mc)", "v(psp)", "v(psn)", "v(inp)", "v(inn)", "v(xdiv.ck)", "v(xdiv.ckl)", "v(xdiv.tc)", "v(xdiv.tcn)",
         "v(xdiv.xa.mc)", "v(xdiv.xa.s2)", "v(xdiv.xa.s3)", "v(xdiv.xa.s4)", "v(xdiv.xa.s5)", "v(xdiv.xa.s6)",
         "v(xdiv.xm.q0)", "v(xdiv.xm.q1)", "v(xdiv.xm.q0_b)", "v(xdiv.xm.q0n_q)", "v(xdiv.xm.u0)", "v(xdiv.xm.u1)",
         "v(xdiv.xm.u2)", "v(xdiv.xm.tc_q)", "v(xdiv.xm.tcn_q)", "v(xdiv.xm.dq1)", "v(xdiv.xm.dq0)", "v(xdiv.xm.du0)",
         "v(xdiv.xm.du1)", "v(xdiv.xm.du2)", "v(xdiv.xm.dt)"]


def probe(corners):
    d = json.load(open(BASE))
    procs = {p["name"]: p for p in d["corners"]["process"]}
    d["corners"] = {"process": [], "temperature_c": [], "params": {"vddv": []}}
    for proc, t, v in corners:
        if proc not in procs:
            raise SystemExit("unknown process %s" % proc)
        if procs[proc] not in d["corners"]["process"]:
            d["corners"]["process"].append(procs[proc])
        if t not in d["corners"]["temperature_c"]:
            d["corners"]["temperature_c"].append(t)
        if v not in d["corners"]["params"]["vddv"]:
            d["corners"]["params"]["vddv"].append(v)
    grid = set(itertools.product(
        (p["name"] for p in d["corners"]["process"]),
        d["corners"]["temperature_c"],
        d["corners"]["params"]["vddv"],
    ))
    if grid != set(corners):
        raise SystemExit("requested corners do not form a complete Cartesian grid; generate separate requests")
    d["_comment"] = d["_comment"][:4] + [
        "Issue #97 modulus-control probe: %s. Same bench, ramp, transient and rail measurements as the stage-2 grid; "
        "adds crossing series on mc, xdiv.ckl, xdiv.tc and psp - psn and a waveform of the counter state, to read the "
        "swallowed (divide-by-9) prescaler periods per FB period and the mc edge times against the divider clock."
        % ", ".join("%s %s C %s V" % c for c in corners)]
    d["measurements"] = [m for m in d["measurements"] if m["name"] != "fbr"] + [
        {"name": n, "crossings": {"signal": s, "level": lv, "edge": e, "from": "40n", "max": 400}} for n, s, lv, e in SERIES]
    d["options"]["waveforms"] = True
    d["options"]["save_vectors"] = STATE
    return d


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--corner", action="append", required=True, help="PROC:T:VDD, e.g. SLOW:125:3.63 (repeatable)")
    ap.add_argument("--out", default=OUT, help="request file to write (default request-modulus-probe-97.json)")
    a = ap.parse_args()
    corners = [(c.split(":")[0], int(c.split(":")[1]), float(c.split(":")[2])) for c in a.corner]
    request = probe(corners)
    with open(a.out, "w") as f:
        json.dump(request, f, indent=1)
        f.write("\n")
    print(OUT)
