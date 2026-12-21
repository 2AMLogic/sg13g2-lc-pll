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
WAVE_SIGNALS = ["v(fb)", "v(mc)", "v(xdiv.ck)", "v(xdiv.ckl)", "v(xdiv.tc)", "v(xdiv.xa.mc)", "v(xdiv.xa.s2)",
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
    if edge and len(edges) == len(times):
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
    for k in range(len(mcr) - 1):
        a = mcr[k]
        before = [e for e in edges if e < a]
        starts = (before[-1:] + [e for e in edges if e >= a])[:13]
        periods = [y - x for x, y in zip(starts, starts[1:])]
        if len(periods) < 12 or not before:
            continue
        ck = prev_edge(ckl, a)
        ps = prev_edge(edges, ck) if ck is not None else None
        nxt = next_edge(edges, a)
        out.append({
            "fb_rise_ns": fb[k] * 1e9 if k < len(fb) else None, "fb_period_ns": (fb[k + 1] - fb[k]) * 1e9 if k + 1 < len(fb) else None,
            "tc_rise_ns": tc[k] * 1e9 if k < len(tc) else None, "mc_rise_ns": a * 1e9, "mc_fall_ns": mcf[k] * 1e9 if k < len(mcf) else None,
            "mc_high_ns": (mcf[k] - a) * 1e9 if k < len(mcf) else None,
            "tc_to_mc_ns": (a - tc[k]) * 1e9 if k < len(tc) else None,
            "periods_ns": [round(p * 1e9, 3) for p in periods], "swallowed": sum(1 for p in periods if p >= SWALLOW_MIN),
            "n": int(round(sum(periods) / INPUT_PERIOD)),
            "ps_to_ckl_ns": None if ck is None or ps is None else (ck - ps) * 1e9,
            "ckl_to_mc_ns": None if ck is None else (a - ck) * 1e9,
            "mc_to_next_ps_ns": None if nxt is None else (nxt - a) * 1e9,
        })
    return m, out


def wave_excerpt(path, cyc):
    w = json.load(open(path))
    names = [v["name"].lower() for v in w["variables"]]
    idx = [names.index(s) for s in WAVE_SIGNALS if s in names]
    lo, hi = cyc["mc_rise_ns"] * 1e-9 - 2e-9, cyc["mc_rise_ns"] * 1e-9 + 22e-9
    pts = [[p[i] for i in idx] for p in w["points"] if lo <= p[0] <= hi][::DECIMATE]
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
    import hashlib
    rep = read_report(a.report)
    env = rep.get("environment") or {}
    remote = env.get("remote") or {}
    jobs = list(remote.get("job_ids") or [])
    sha = hashlib.sha256(open(a.request, "rb").read()).hexdigest() if a.request else "not given"
    rows, waves = [], {}
    for c in rep["corners"]:
        m, cyc = cycles(c)
        proc, t = c["corner_id"].split("/")[0], c.get("temperature_c")
        vdd = float(c["params"]["vddv"])
        for y in cyc:
            y.update(proc=proc, t=t, vdd=vdd)
            rows.append(y)
        raw = c.get("artifacts") or {}
        if a.waves and raw.get("waveform") and os.path.exists(raw["waveform"]) and cyc:
            waves["%s_%sC_%sV" % (proc, t, vdd)] = wave_excerpt(raw["waveform"], cyc[1])
    rows.sort(key=lambda r: (r["proc"], r["t"], r["vdd"], r["mc_rise_ns"]))
    lines = []
    w = lines.append
    w("# Modulus-control probe at the stage-2 corners that divide by 99 (%s)\n" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S"))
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
      "is a divide-by-8 period and 1.8 ns a swallowed divide-by-9 period, so N is the period count between consecutive MC rises divided by the 0.2 ns "
      "input period. Fleet jobs %s, instance type %s, runner `klt` %s." % (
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
