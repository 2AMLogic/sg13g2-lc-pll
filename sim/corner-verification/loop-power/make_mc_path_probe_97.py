#!/usr/bin/env python3
"""Issue #97: modulus-control path probe at chosen stage-2 corners, with the nodes inside the prescaler's
`mc_conv` and the converter, to time MC pin -> `bm` -> MCP/MCN -> MCL -> M against the prescaler's swallow
decision.

    python3 -I make_mc_path_probe_97.py --corner SLOW:125:3.63 [--corner ...] [--out request-mc-path-probe-97-<tag>.json]

Builds the stage-2 bench with make_requests.res_stage2() and writes one request per corner (the
per-corner default names the file request-mc-path-probe-97-<PROC>-<T>-<VDD>.json): the same ramped bench and
rail measurements, with crossing series on FB, MC, the divider clock (CK, CKL), TC, the prescaler's
differential output, the `mc_conv` input node `bm` and pair outputs, the `cml_ef` output MCL, the two AND
gates G and M inside the prescaler, the /2/3 output C1 and S1, and a 2 ps waveform of those nodes over 58 ns
(enough for the MC rise that precedes the first swallowed prescaler period of the 50 MHz cycle that starts
after 40 ns). The analyzer is analyze_mc_path_probe_97.py.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from make_requests import res_stage2  # noqa: E402

SERIES = [
    ("fbr", "v(fb)", 1.65, "rise"),
    ("mcr", "v(mc)", 1.65, "rise"),
    ("mcf", "v(mc)", 1.65, "fall"),
    ("ckr", "v(xdiv.ckl)", 1.65, "rise"),
    ("ckr0", "v(xdiv.ck)", 1.65, "rise"),
    ("tcr", "v(xdiv.tc)", 1.65, "rise"),
    ("psx", "v(psp) - v(psn)", 0.0, "either"),
    ("bmr", "v(xps.x89.xmc.bm)", 1.65, "rise"),
    ("mcpr", "v(xps.x89.mcp) - v(xps.x89.mcn)", 0.0, "either"),
    ("mclr", "v(xps.x89.mcl) - v(xps.x89.mclb)", 0.0, "either"),
    ("gr", "v(xps.x89.g) - v(xps.x89.gb)", 0.0, "either"),
    ("mr", "v(xps.x89.m) - v(xps.x89.mb)", 0.0, "either"),
    ("c1r", "v(xps.x89.c1) - v(xps.x89.c1b)", 0.0, "either"),
    ("s1r", "v(xps.x89.s1) - v(xps.x89.s1b)", 0.0, "either"),
    ("ckpr", "v(xps.x89.xc23.ckp) - v(xps.x89.xc23.ckn)", 0.0, "either"),
]
STATE = [
    "v(fb)", "v(mc)", "v(psp)", "v(psn)", "v(inp)", "v(inn)",
    "v(xdiv.ck)", "v(xdiv.ckb)", "v(xdiv.ckl)", "v(xdiv.tc)", "v(xdiv.tcn)",
    "v(xdiv.xcv.cmo)", "v(xdiv.xcv.xin)", "v(xdiv.xcv.gp)", "v(xdiv.xcv.gn)", "v(xdiv.xcv.tail)", "v(xdiv.xcv.d1)", "v(xdiv.xcv.vb)",
    "v(xdiv.tci)", "v(xdiv.tcni)", "v(xdiv.xm.tc_q)", "v(xdiv.xm.tcn_q)", "v(xdiv.xm.dt)", "v(xdiv.xm.dtn)",
    "v(xdiv.xa.d1n)", "v(xdiv.xa.l1a)", "v(xdiv.xa.l1b)",
    "v(xps.x89.xmc.bm)", "v(xps.x89.xmc.vr)", "v(xps.x89.xmc.t)", "v(xps.x89.xmc.teT)",
    "v(xps.x89.mcp)", "v(xps.x89.mcn)", "v(xps.x89.mcl)", "v(xps.x89.mclb)",
    "v(xps.x89.g)", "v(xps.x89.gb)", "v(xps.x89.m)", "v(xps.x89.mb)", "v(xps.x89.s1l)", "v(xps.x89.s1lb)",
    "v(xps.x89.xc23.ckp)", "v(xps.x89.xc23.ckn)", "v(xps.x89.xc23.q1)", "v(xps.x89.xc23.q1b)",
    "v(xps.x89.xc23.q2)", "v(xps.x89.xc23.q2b)", "v(xps.x89.xc23.d1)", "v(xps.x89.xc23.d1b)",
    "v(xps.x89.xc23.d2)", "v(xps.x89.xc23.d2b)", "v(xps.x89.c1)", "v(xps.x89.c1b)", "v(xps.x89.s1)", "v(xps.x89.s1b)",
]
TSTOP = "58n"


def probe(corner, tstop=TSTOP):
    proc, t, v = corner
    d = res_stage2()
    procs = {p["name"]: p for p in d["corners"]["process"]}
    if proc not in procs:
        raise SystemExit("unknown process %s" % proc)
    d["corners"] = {"process": [procs[proc]], "temperature_c": [t], "params": {"vddv": [v]}}
    d["_comment"] = d["_comment"][:4] + [
        "Issue #97 modulus-control path probe: %s %s C %s V. Same bench, ramp and rail measurements as the stage-2 grid; "
        "adds crossing series on the prescaler's mc_conv input (bm), pair and follower outputs, the AND gates G and M, the "
        "/2/3 output and the 5 GHz clock, and a 2 ps waveform over %s, to time the MC pin against the prescaler's swallow "
        "decision (analyze_mc_path_probe_97.py). tfb is not expected to be reached in this window." % (proc, t, v, tstop)]
    d["measurements"] = [m for m in d["measurements"] if m["name"] != "fbr"] + [
        {"name": n, "crossings": {"signal": s, "level": lv, "edge": e, "from": "40n", "max": 400}} for n, s, lv, e in SERIES]
    d["analysis"] = {"kind": "tran", "args": "2p %s 0 2p" % tstop}
    d["options"]["waveforms"] = True
    d["options"]["save_vectors"] = list(STATE)
    d["options"]["timeout_s"] = 2400
    return d


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--corner", action="append", required=True, help="PROC:T:VDD, e.g. SLOW:125:3.63 (repeatable)")
    ap.add_argument("--out", help="request file (default: request-mc-path-probe-97-<PROC>-<T>-<VDD>.json beside this script; "
                                  "one file per --corner)")
    ap.add_argument("--tstop", default=TSTOP)
    a = ap.parse_args()
    if a.out and len(a.corner) > 1:
        raise SystemExit("--out takes one --corner")
    for c in a.corner:
        proc, t, v = c.split(":")
        out = a.out or os.path.join(HERE, "request-mc-path-probe-97-%s-%s-%s.json" % (proc, t, v))
        request = probe((proc, int(t), float(v)), a.tstop)
        text = json.dumps(request, indent=1) + "\n"
        with open(out, "w") as f:
            f.write(text)
        print(os.path.relpath(out, HERE))
