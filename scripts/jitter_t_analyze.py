#!/usr/bin/env python3
"""Estimator for the method T cost bench (sim/jitter, gate G6): TIE of the divided-down FB clock.

Usage: jitter_t_analyze.py [--stop-us US] DATA T_REF_S SETTLE_S WINDOW_S [WINDOW_S ...]
DATA columns (ngspice wrdata, wr_singlescale): time v(fb). Prints one JSON object. Standard library only.

Estimator (each is written into the record next to the numbers):
  edges      rising crossings of 1.65 V of v(fb), linear interpolation between samples.
  TIE        per window of length W (non-overlapping, starting at SETTLE_S): edge times t_k against the edge
             index k, least-squares line removed (static phase offset and mean period absorbed), residual in s.
  sigma_W    rms of that residual in one window. Over K = floor((t_end - SETTLE_S)/W) windows (a quotient within
             1e-6 below an integer counts as that integer: decimal stop times are inexact in binary) report the mean of
             sigma_W, the standard deviation across windows, and the relative standard error of the mean
             (std/mean/sqrt(K)): the Welch-style variance of spec section 4, per W. K < 2 gives no variance.
With --stop-us (a ladder rung), require the requested stop and at least one complete window. Each
complete window must have at least ten rising edges and no gap longer than two reference periods,
including at its boundaries. This allows for the stand-in's frequency excursion during acquisition.
Not a phase-noise or jitter RESULT: the noise level is a placeholder, see the record.
"""
import argparse
from bisect import bisect_left
import json
import math

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("path")
parser.add_argument("t_ref", type=float)
parser.add_argument("settle", type=float)
parser.add_argument("windows", type=float, nargs="+")
parser.add_argument("--stop-us", type=float, help="validate a ladder rung with this stop time in µs")
args = parser.parse_args()


def fail(reason):
    print(json.dumps({"error": reason}))
    raise SystemExit(2)


if not all(math.isfinite(x) and x > 0 for x in [args.t_ref, *args.windows]):
    fail("reference period and window lengths must be finite and positive")
if not math.isfinite(args.settle) or args.settle < 0:
    fail("settle time must be finite and nonnegative")
edges = []
samples = 0
last_t, last_v = None, None
with open(args.path) as fh:
    for line in fh:
        p = line.split()
        if not p:
            continue
        try:
            sample_t, voltage = map(float, p[:2])
        except ValueError:
            fail("malformed waveform sample")
        if not (math.isfinite(sample_t) and math.isfinite(voltage)):
            fail("non-finite waveform sample")
        if last_t is not None:
            if sample_t < last_t:
                fail("waveform time runs backwards")
            if last_v < 1.65 <= voltage:
                edges.append(last_t + (1.65 - last_v) / (voltage - last_v) * (sample_t - last_t))
        last_t, last_v = sample_t, voltage
        samples += 1
if samples < 100:
    fail(f"short waveform ({samples} samples)")
if args.stop_us is not None and not math.isclose(last_t, args.stop_us * 1e-6, rel_tol=1e-12):
    fail(f"waveform ends at {last_t * 1e6:g} us, expected {args.stop_us:g} us")

out = {"samples": samples, "t_end_s": last_t, "fb_edges": len(edges), "windows": []}
for w in args.windows:
    n_win = max(0, math.floor((last_t - args.settle) / w + 1e-6))
    sig = []
    for k in range(n_win):
        a, b = args.settle + k * w, args.settle + (k + 1) * w
        e = edges[bisect_left(edges, a):bisect_left(edges, b)]
        if len(e) < 10 or any(y - x > 2 * args.t_ref for x, y in zip([a, *e], [*e, b])):
            if args.stop_us is not None:
                fail(f"insufficient feedback between {a * 1e6:g} and {b * 1e6:g} us")
            continue
        idx = list(range(len(e)))
        mi, me = sum(idx) / len(e), sum(e) / len(e)
        sxx = sum((i - mi) ** 2 for i in idx)
        slope = sum((i - mi) * (x - me) for i, x in zip(idx, e)) / sxx
        res = [x - (me + slope * (i - mi)) for i, x in zip(idx, e)]
        sig.append(math.sqrt(sum(r * r for r in res) / (len(res) - 2)))
    row = {"window_s": w, "windows_available": n_win, "windows_used": len(sig)}
    if sig:
        m = sum(sig) / len(sig)
        row["sigma_mean_s"] = m
        if len(sig) >= 2:
            sd = math.sqrt(sum((x - m) ** 2 for x in sig) / (len(sig) - 1))
            row["sigma_std_s"] = sd
            if m > 0:
                row["rel_std_err"] = sd / m / math.sqrt(len(sig))
    out["windows"].append(row)
if args.stop_us is not None and not any(row["windows_used"] for row in out["windows"]):
    fail("no complete post-settle estimation window")
print(json.dumps(out))
