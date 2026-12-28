#!/usr/bin/env python3
"""Issue #97: read the modulus-control path probe reports written by make_mc_path_probe_97.py.

    python3 -I analyze_mc_path_probe_97.py --report <dir>/*/report.json ...

Per corner and MC rise (v(mc) through 1.65 V, from 40 ns): the lead of the MC rise over the associated prescaler
output rise (psx, v(psp) - v(psn) through 0), the delays from the MC rise to the mc_conv pair output
(mcpr: v(mcp) - v(mcn) through 0), the follower output (mclr: v(mcl) - v(mclb)) and the prescaler's
modulus input (mr: v(m) - v(mb)), and the prescaler output period that starts at that rise, with the
swallow read from it (1.8 ns is a swallowed divide-by-9 period, 1.6 ns divide-by-8). Prints one Markdown
table. The association window includes an output rise up to 0.3 ns before MC, so a late MC can have a
negative lead. The period must span adjacent rises, and each path assertion must be a rise within that
cycle. Incomplete or inconsistent evidence fails the command. The crossing series come from the klt
report; the 2 ps waveforms are not needed.
"""
import argparse
import glob
import math
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze_modulus_probe_97 import P8, P9, PERIOD_TOL, read_report  # noqa: E402


def series(corner, name):
    """Keep the reported order and polarity so a missing edge cannot shift an assertion."""
    for measurement in corner.get("measurements", []):
        if measurement["name"] != name:
            continue
        crossings = measurement.get("crossings") or {}
        times = crossings.get("times") or []
        edges = crossings.get("edges") or []
        if crossings.get("truncated") or not times or len(times) != len(edges):
            raise ValueError("incomplete %s crossings" % name)
        if (any(not isinstance(t, (int, float)) or not math.isfinite(t) for t in times)
                or any(a >= b for a, b in zip(times, times[1:]))
                or any(edge not in ("rise", "fall") for edge in edges)):
            raise ValueError("invalid %s crossings" % name)
        return list(zip(times, edges))
    raise ValueError("missing %s crossings" % name)


def row(corner):
    output = series(corner, "psx")
    rises = [t for t, edge in output if edge == "rise"]
    path = {name: series(corner, name) for name in ("mcpr", "mclr", "mr")}
    rows = []
    for mc, edge in series(corner, "mcr"):
        if edge != "rise":
            raise ValueError("expected MC rise")
        # A late MC can arrive just after the output rise that starts its period.
        start = next((t for t in rises if t >= mc - 0.3e-9), None)
        if start is None:
            raise ValueError("missing prescaler output rise near MC")
        end = next((t for t in rises if t > start), None)
        if end is None:
            raise ValueError("incomplete prescaler output period")
        period = end - start
        if [edge for t, edge in output if start < t < end] != ["fall"]:
            raise ValueError("expected one output fall between adjacent rises")
        if min(abs(period - P8), abs(period - P9)) > PERIOD_TOL:
            raise ValueError("invalid prescaler period %.3f ns" % (period * 1e9))

        delays = {}
        previous = mc
        for name, crossings in path.items():
            time, polarity = next(((t, edge) for t, edge in crossings if mc < t < end), (None, None))
            if polarity != "rise" or time <= previous:
                raise ValueError("expected %s rise in order before the next output rise" % name)
            previous = time
            delays[name] = time - mc
        rows.append({"mc": mc, "next": start, "lead": start - mc, "period": period,
                     "swallow": abs(period - P9) <= PERIOD_TOL, **delays})
    return rows


def fmt(x, scale=1e9, nd=3, sign=False):
    return ("%+.*f" if sign else "%.*f") % (nd, x * scale)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", nargs="+", required=True, help="klt report files or globs")
    a = ap.parse_args()
    results = []
    for pattern in a.report:
        paths = sorted(glob.glob(pattern))
        if not paths:
            ap.error("no report matches %s" % pattern)
        for path in paths:
            try:
                corners = read_report(path).get("corners")
                if not corners:
                    raise ValueError("no corners")
                for corner in corners:
                    label = corner["corner_id"].replace("/novdd", "").replace("params:", "")
                    results.extend((label, r) for r in row(corner))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError) as error:
                ap.error("%s: %s" % (path, error))

    print("| corner | MC rise (ns) | lead over selected output rise (ns) | MC -> MCP/MCN (ns) | MC -> MCL (ns) | MC -> M (ns) | period after that rise (ns) | swallowed |")
    print("|---|---:|---:|---:|---:|---:|---:|---|")
    for label, r in results:
        print("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            label, fmt(r["mc"]), fmt(r["lead"], sign=True), fmt(r["mcpr"]), fmt(r["mclr"]),
            fmt(r["mr"]), fmt(r["period"], nd=2), "yes" if r["swallow"] else "no"))


if __name__ == "__main__":
    main()
