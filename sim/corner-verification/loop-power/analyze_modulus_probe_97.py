#!/usr/bin/env python3
"""Issue #97: read the prescaler / modulus-control probe report and write its record.

    python3 -I analyze_modulus_probe_97.py --report probe-report.json --commit SHA --out RECORD.md [--waves OUT.json.gz]

Per corner (request-modulus-probe-97.json, make_modulus_probe_97.py) the report carries the crossing
series of FB, MC, the divider clock CKL, the main-counter terminal count TC and the prescaler's
differential output (psp - psn). Every prescaler output period is one input-period count long: 1.6 ns
is a divide-by-8 period, 1.8 ns a swallowed divide-by-9 period, so the periods between two MC rises
(one FB period) sum to N x 0.2 ns and the swallowed count reads directly. The skew that matters is
from the prescaler output edge that starts the first period MC should swallow to the MC rise: when
MC rises after that edge the prescaler divides that period by 8 and the FB period loses one input
period (N = 99 instead of 100).

With --waves, one FB period of the probed state nodes is cut from each corner's waveform (every
4th sample, 16 ps) and written gzipped beside the record as the failing-node waveform evidence.
Every corner must have readable waveform evidence. An incomplete or inconsistent MC/FB cycle
also stops record generation before any output is written.
"""
import argparse
import datetime
import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
import ngpin  # noqa: E402

INPUT_PERIOD, P8, P9 = 0.2e-9, 1.6e-9, 1.8e-9
SWALLOW_MIN = 1.7e-9  # a period at least this long is a divide-by-9 period
PERIOD_TOL = 0.05e-9  # distinguish 8- and 9-input-period intervals despite crossing jitter
FB_TOL = INPUT_PERIOD / 2
# XA's MC port is wired to the top-level mc net; ngspice exports it as v(mc).
WAVE_SIGNALS = ["v(fb)", "v(mc)", "v(xdiv.ck)", "v(xdiv.ckl)", "v(xdiv.tc)", "v(xdiv.xa.s2)",
                "v(xdiv.xa.s3)", "v(xdiv.xa.s4)", "v(xdiv.xa.s5)", "v(xdiv.xa.s6)", "v(xdiv.xm.q0)", "v(xdiv.xm.u0)"]
DECIMATE = 4


def read_report(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def series(meas, name, edge=None):
    cr = (meas.get(name) or {}).get("crossings") or {}
    times, edges = list(cr.get("times") or []), list(cr.get("edges") or [])
    if cr.get("truncated"):
        raise ValueError("%s crossing series is truncated" % name)
    if edge:
        if len(edges) != len(times):
            raise ValueError("%s crossing times and polarities differ in length" % name)
        return [t for t, e in zip(times, edges) if e == edge]
    return times


def prev_edge(edges, t):
    """The latest edge in `edges` that comes before `t`, or None."""
    c = [e for e in edges if e < t]
    return c[-1] if c else None


def next_edge(edges, t):
    c = [e for e in edges if e >= t]
    return c[0] if c else None


def s3(v):
    return "-" if v is None else "%.3f" % v


def cycles(corner):
    m = {x["name"]: x for x in corner["measurements"]}
    fb, mcr, mcf, tc, ckl = (series(m, n) for n in ("fbr", "mcr", "mcf", "tcr", "ckr"))
    edges = series(m, "psx", "rise")
    out = []
    if len(mcr) < 2:
        raise ValueError("fewer than two MC rises; no complete cycle")
    for i, (a, b) in enumerate(zip(mcr, mcr[1:])):
        # Use the prescaler period containing each MC boundary. The ending
        # edge is also the start of the next cycle's first period.
        start, end = prev_edge(edges, a), prev_edge(edges, b)
        if start is None and i == 0:
            continue  # the first MC rise can come before the first prescaler edge after 40 ns: not a readable cycle
        if start is None or end is None:
            raise ValueError("missing prescaler edge at MC cycle boundary %.3f ns" % (a * 1e9))
        starts = [e for e in edges if start <= e <= end]
        periods = [y - x for x, y in zip(starts, starts[1:])]
        if len(periods) != 12:
            raise ValueError("MC cycle at %.3f ns: observed %d prescaler periods, expected 12"
                             % (a * 1e9, len(periods)))
        if any(min(abs(p - P8), abs(p - P9)) > PERIOD_TOL for p in periods):
            raise ValueError("MC cycle at %.3f ns: unexpected prescaler period" % (a * 1e9))
        swallowed = sum(1 for p in periods if p >= SWALLOW_MIN)
        n = 8 * len(periods) + swallowed
        if abs(sum(periods) - n * INPUT_PERIOD) >= FB_TOL:
            raise ValueError("MC cycle at %.3f ns: prescaler duration inconsistent with counted modulus" % (a * 1e9))
        fb_a = min(fb, key=lambda e: abs(e - a), default=None)
        fb_b = min(fb, key=lambda e: abs(e - b), default=None)
        if (fb_a is None or fb_b is None or abs(fb_a - a) > P9 or abs(fb_b - b) > P9
                or len([e for e in fb if fb_a < e <= fb_b]) != 1
                or abs((fb_b - fb_a) - sum(periods)) > FB_TOL):
            raise ValueError("MC cycle at %.3f ns: FB interval inconsistent with prescaler periods" % (a * 1e9))
        fall = next_edge(mcf, a)
        terminal = prev_edge(tc, a)
        ck = prev_edge(ckl, a)
        ps = prev_edge(edges, ck) if ck is not None else None
        nxt = next_edge(edges, a)
        if fall is None or fall >= b or terminal is None or ck is None or ps is None or nxt is None:
            raise ValueError("MC cycle at %.3f ns: missing timing edges" % (a * 1e9))
        out.append({
            "fb_rise_ns": fb_a * 1e9, "fb_period_ns": (fb_b - fb_a) * 1e9,
            "tc_rise_ns": terminal * 1e9, "mc_rise_ns": a * 1e9, "mc_fall_ns": fall * 1e9,
            "mc_high_ns": (fall - a) * 1e9,
            "tc_to_mc_ns": (a - terminal) * 1e9,
            "periods_ns": [round(p * 1e9, 3) for p in periods], "swallowed": swallowed,
            "n": n,
            "ps_to_ckl_ns": (ck - ps) * 1e9,
            "ckl_to_mc_ns": (a - ck) * 1e9,
            "mc_to_next_ps_ns": (nxt - a) * 1e9,
        })
    if not out:
        raise ValueError("no complete MC cycle after skipping the leading partial interval")
    return m, out


def wave_excerpt(path, cyc):
    with open(path) as f:
        w = json.load(f)
    names = [v["name"].lower() for v in w["variables"]]
    missing = [s for s in WAVE_SIGNALS if s not in names]
    if missing:
        raise ValueError("waveform missing signals: %s" % ", ".join(missing))
    idx = [names.index(s) for s in WAVE_SIGNALS]
    lo, hi = cyc["mc_rise_ns"] * 1e-9 - 2e-9, cyc["mc_rise_ns"] * 1e-9 + 22e-9
    pts = [[p[i] for i in idx] for p in w["points"] if lo <= p[0] <= hi][::DECIMATE]
    if not pts or w["points"][0][0] > lo or w["points"][-1][0] < hi:
        raise ValueError("waveform does not cover the requested excerpt")
    return {"signals": [w["variables"][i]["name"] for i in idx], "decimate": DECIMATE, "tstep_s": 4e-12,
            "window_ns": [lo * 1e9, hi * 1e9], "points": pts}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", required=True)
    ap.add_argument("--commit", default="unknown")
    ap.add_argument("--request", help="the probe request JSON (for its SHA-256)")
    ap.add_argument("--command", default="")
    ap.add_argument("--out", help="record path (refuses to overwrite)")
    ap.add_argument("--waves", help="gzipped JSON of one FB period of the state nodes per corner")
    a = ap.parse_args()
    for path in (a.out, a.waves):
        if path and os.path.exists(path):
            ap.error("%s exists: records are append-only" % path)
    import hashlib
    rep = read_report(a.report)
    env = rep.get("environment") or {}
    remote = env.get("remote") or {}
    jobs = list(remote.get("job_ids") or [])
    sha = hashlib.sha256(open(a.request, "rb").read()).hexdigest() if a.request else "not given"
    rows, waves = [], {}
    wave_errors = []
    for c in rep["corners"]:
        try:
            _, cyc = cycles(c)
        except ValueError as exc:
            ap.error("%s: %s" % (c["corner_id"], exc))
        proc, t = c["corner_id"].split("/")[0], c.get("temperature_c")
        vdd = float(c["params"]["vddv"])
        for y in cyc:
            y.update(proc=proc, t=t, vdd=vdd)
            rows.append(y)
        if a.waves:
            path = (c.get("artifacts") or {}).get("waveform")
            if not path:
                wave_errors.append("%s: no waveform artifact path" % c["corner_id"])
                continue
            try:
                waves["%s_%sC_%sV" % (proc, t, vdd)] = wave_excerpt(path, cyc[min(1, len(cyc) - 1)])
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                wave_errors.append("%s: %s: %s" % (c["corner_id"], path, exc))
    if a.waves and (wave_errors or not waves):
        ap.error("waveform evidence unavailable: %s" % ("; ".join(wave_errors) or "no corners"))
    rows.sort(key=lambda r: (r["proc"], r["t"], r["vdd"], r["mc_rise_ns"]))
    lines = []
    w = lines.append
    w("# Modulus-control probe at selected stage-2 corners (%s)\n" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S"))
    by = {}
    for r in rows:
        by.setdefault((r["proc"], r["t"], r["vdd"]), []).append(r)
    w("**Simulated, not measured. %s**\n" % "; ".join(
        "%s %s °C %.2f V: %d FB periods, N = %s, %s swallowed divide-by-9 prescaler periods each; prescaler output edge to CKL %.3f ns, "
        "CKL to MC %.3f ns, MC rise to the next prescaler output edge %+.3f ns" % (
            k[0], k[1], k[2], len(v), "/".join(sorted({str(x["n"]) for x in v})),
            "/".join(sorted({str(x["swallowed"]) for x in v})),
            sum(x["ps_to_ckl_ns"] for x in v) / len(v), sum(x["ckl_to_mc_ns"] for x in v) / len(v),
            sum(x["mc_to_next_ps_ns"] for x in v) / len(v))
        for k, v in by.items()))
    w("- **Method**: `klt sim` on the Spot batch fleet, request `request-modulus-probe-97.json` (`make_modulus_probe_97.py`, SHA-256 `%s`), circuit "
      "revision `%s`, the stage-2 bench unchanged (ramped rails, drive and reference, `tran 4p 120n 0 4p`, ideal 5.0 GHz drive, N programmed 100 = 8 x 12 + 4). "
      "Crossing series after 40 ns: FB, MC, CKL, TC at 1.65 V and the prescaler's differential output at 0 V. A prescaler output period of 1.6 ns "
      "is a divide-by-8 period and 1.8 ns a swallowed divide-by-9 period. N is the sum of the 12 observed prescaler periods between MC cycle "
      "boundaries divided by the 0.2 ns input period, checked against the corresponding FB interval. Fleet jobs %s, instance type %s, runner `klt` %s." % (
          sha, a.commit, ", ".join("`%s`" % j for j in jobs) or "-",
          ", ".join(sorted({f.get("instance_type") for f in (remote.get("fleet") or []) if f and f.get("instance_type")})) or "-",
          ", ".join(sorted({f.get("runner_klt_version") for f in (remote.get("fleet") or []) if f and f.get("runner_klt_version")})) or "-"))
    w("- **Simulator**: the fleet ran %s, %s.\n" % (
        ngpin.engine([env.get("engine_version")]), ngpin.verdict([env.get("engine_version")], source="the report's `environment.engine_version`")))
    w("| Process | T (°C) | VDD (V) | MC rise (ns) | MC high (ns) | TC rise to MC rise (ns) | 12 prescaler output periods from the one containing the MC rise (ns) | Swallowed | N | Prescaler output edge to CKL (ns) | CKL to MC (ns) | MC rise to the next prescaler output edge (ns) |")
    w("|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|")
    for r in rows:
        w("| %s | %s | %.2f | %.3f | %.3f | %.3f | %s | %d | %d | %s | %s | %s |" % (
            r["proc"], r["t"], r["vdd"], r["mc_rise_ns"], r["mc_high_ns"], r["tc_to_mc_ns"],
            ", ".join("%.1f" % p for p in r["periods_ns"]), r["swallowed"], r["n"],
            s3(r["ps_to_ckl_ns"]), s3(r["ckl_to_mc_ns"]), s3(r["mc_to_next_ps_ns"])))
    w("\nCommand: `%s`\n" % a.command)
    text = "\n".join(lines) + "\n"
    if a.out:
        if os.path.exists(a.out):
            sys.exit("%s exists: records are append-only" % a.out)
        open(a.out, "w").write(text)
        print(a.out)
    else:
        print(text, end="")
    if a.waves:
        if os.path.exists(a.waves):
            sys.exit("%s exists: records are append-only" % a.waves)
        with gzip.open(a.waves, "wt") as f:
            json.dump(waves, f)
        print(a.waves)


if __name__ == "__main__":
    main()
