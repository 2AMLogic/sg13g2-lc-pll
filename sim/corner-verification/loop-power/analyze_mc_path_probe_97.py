#!/usr/bin/env python3
"""Issue #97: read the modulus-control path probe reports written by make_mc_path_probe_97.py.

    python3 -I analyze_mc_path_probe_97.py --report <dir>/*/report.json ... [--commit SHA]

Per corner and MC rise (v(mc) through 1.65 V, from 40 ns): the lead of the MC rise over the next prescaler
output rise (psx, v(psp) - v(psn) through 0), the delays from the MC rise to the mc_conv pair output
(mcpr: v(mcp) - v(mcn) through 0), the follower output (mclr: v(mcl) - v(mclb)) and the prescaler's
modulus input (mr: v(m) - v(mb)), and the prescaler output period that starts at that next rise, with the
swallow read from it (1.8 ns is a swallowed divide-by-9 period, 1.6 ns divide-by-8). Prints one Markdown
table. The crossing series come from the klt report; the 2 ps waveforms are not needed.
"""
import argparse
import glob
import gzip
import json
import os


def read_report(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def series(corner, name, edge=None):
    """Crossing times (s) of one crossing-series measurement; with edge, only those crossings ('rise' / 'fall')."""
    for m in corner.get("measurements", []):
        if m["name"] == name:
            c = m.get("crossings") or {}
            ts, es = c.get("times") or [], c.get("edges") or []
            return sorted(t for t, e in zip(ts, es) if isinstance(t, (int, float)) and (edge is None or e == edge))
    return []


def first_after(xs, t):
    for x in xs:
        if x > t:
            return x
    return None


def row(corner):
    psx_r = series(corner, "psx", "rise")
    mcr = sorted(x for x in series(corner, "mcr"))
    out = []
    for tm in mcr:
        tn = first_after(psx_r, tm - 0.3e-9)
        if tn is None:
            continue
        tn2 = first_after(psx_r, tn + 1e-9)
        per = (tn2 - tn) if tn2 else None
        d = {}
        for n in ("mcpr", "mclr", "mr"):
            x = first_after(sorted(series(corner, n)), tm)
            d[n] = (x - tm) if x else None
        out.append({"mc": tm, "next": tn, "lead": tn - tm, "period": per,
                    "swallow": (None if per is None else abs(per - 1.8e-9) < 0.1e-9), **d})
    return out


def fmt(x, scale=1e9, nd=3, sign=False):
    if x is None:
        return "-"
    return ("%+.*f" if sign else "%.*f") % (nd, x * scale)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", nargs="+", required=True, help="klt report files or globs")
    a = ap.parse_args()
    paths = []
    for g in a.report:
        paths += sorted(glob.glob(g)) or [g]
    print("| corner | MC rise (ns) | lead over next output rise (ns) | MC -> MCP/MCN (ns) | MC -> MCL (ns) | MC -> M (ns) | period after that rise (ns) | swallowed |")
    print("|---|---:|---:|---:|---:|---:|---:|---|")
    for p in paths:
        if not os.path.exists(p):
            continue
        for c in read_report(p).get("corners", []):
            for r in row(c):
                print("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
                    c["corner_id"].replace("/novdd", "").replace("params:", ""), fmt(r["mc"]), fmt(r["lead"], sign=True),
                    fmt(r["mcpr"]), fmt(r["mclr"]), fmt(r["mr"]), fmt(r["period"], nd=2),
                    "-" if r["swallow"] is None else ("yes" if r["swallow"] else "no")))


if __name__ == "__main__":
    main()
