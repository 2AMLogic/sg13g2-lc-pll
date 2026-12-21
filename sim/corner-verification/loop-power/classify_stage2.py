#!/usr/bin/env python3
"""Classify the stage-2 loop-power corners of a merged `klt sim` report (issue #97).

    python3 -I classify_stage2.py --report stage2-report.json[.gz] [--commit SHA] [--out RECORD.md]

The report is the merged envelope of `klt sim request-stage2-res.json --backend batch`
(make_requests.py --res-stage2): the ramped prescaler + M/A divider bench at N = 100, 5.0 GHz
input, SLOW/TYP/FAST x -40/27/125 C x 2.970/3.630 V. Each corner gets one outcome:

  divides          the engine finished, FB rose through 1.65 V at least four times after 40 ns
                   and each observed period is the 20.00 ns of N = 100 from the 5.0 GHz drive
                   (within 0.25 %; the stage-2 window itself is 19.5-20.5 ns, tfb 58.5-61.5 ns),
                   with no missing subsequent rise inside the window.
  divides_partial  the engine finished and two or three FB rises are 20.00 ns apart, but the
                   window ends before another expected rise. Not a graded divide.
  wrong_division   the engine finished and FB rises, but the spacing between consecutive rises is not
                   20.00 ns: either outside the stage-2 window, or inside it at another modulus
                   (19.80 ns is N = 99, 20.20 ns is N = 101), which the window alone cannot see.
  missing_division the engine finished and FB did not rise through 1.65 V after 40 ns, or stopped
                   rising despite enough time for another expected FB rise.
  inconclusive     the engine did not finish the transient (timeout, signal, non-zero exit, an
                   error-severity diagnostic), or the window left fewer than 20 ns after the
                   first FB rise, or the FB edge series is unavailable or incomplete.

The FB rise times come from the `fbr` crossing series the request carries; `tfb` alone cannot
separate a divider that is not dividing from one whose fourth edge falls after the window, nor
N = 99 from N = 100.
The record states the request digest, the fleet jobs, the netlist digests, and the fleet's
ngspice version against sim/pins.json (sim/ngpin.py). Results are simulations, not measurements.
Grid records accept partial coverage and require one outcome per distinct stage-2 corner.
Report overlapping retries in separate grid records.
"""
import argparse
import datetime
import gzip
import hashlib
import itertools
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
import corner_set  # noqa: E402
import ngpin  # noqa: E402  (the simulator pin check, computed once in sim/ngpin.py)

PERIOD_LO, PERIOD_HI = 19.5e-9, 20.5e-9
TFB_LO, TFB_HI = 58.5e-9, 61.5e-9
W0, TSTOP = 40e-9, 120e-9
PFD_CP_BIAS_MW = 1.71  # sim/loop-power/records/20261103-065025-67d1431-dirty.md, nominal corner only
INPUT_PERIOD, N_TARGET, MODULUS_TOL = 0.2e-9, 100, 0.0025  # 5.0 GHz ideal drive; N = 100 within 0.25 % (N +- 1 is 1 % away)
TARGET_PERIOD_HI = INPUT_PERIOD * N_TARGET * (1 + MODULUS_TOL)

DIVIDES, PARTIAL, WRONG, MISSING, INCONCLUSIVE = "divides", "divides_partial", "wrong_division", "missing_division", "inconclusive"


def read_report(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def in_window(p):
    return PERIOD_LO <= p <= PERIOD_HI


def classify(corner):
    """One `corners[]` entry of the klt report -> dict(outcome, reason, edges, periods, ...)."""
    meas = {m["name"]: m for m in corner.get("measurements", [])}

    def val(name):
        return (meas.get(name) or {}).get("value")

    m = re.search(r"vddv=([0-9.]+)", corner["corner_id"])
    row = {
        "id": corner["corner_id"], "proc": corner.get("process") or corner["corner_id"].split("/")[0],
        "t": corner.get("temperature_c"), "vdd": float(m.group(1)) if m else None,
        "ip": val("ipavg"), "id_": val("idavg"), "tfb": val("tfb"), "fbmax": val("fbmax"),
        "fbmin": val("fbmin"), "pspp": val("pspp"), "runtime_s": corner.get("runtime_s"),
        "diagnostics": [d.get("code") for d in corner.get("diagnostics", [])], "edges": None, "periods": None,
    }
    errors = [d for d in corner.get("diagnostics", []) if d.get("severity") == "error"]
    if corner.get("engine_killed_by_signal"):
        row.update(outcome=INCONCLUSIVE, reason="engine killed by %s" % corner["engine_killed_by_signal"])
        return row
    if corner.get("engine_exit_code") != 0:
        row.update(outcome=INCONCLUSIVE, reason="engine exit code %s" % corner.get("engine_exit_code"))
        return row
    if errors:
        row.update(outcome=INCONCLUSIVE, reason=", ".join(sorted({str(d.get("code")) for d in errors})))
        return row
    if row["ip"] is None or row["id_"] is None:
        row.update(outcome=INCONCLUSIVE, reason="rail currents not measured")
        return row
    series = (meas.get("fbr") or {}).get("crossings") or {}
    times = series.get("times")
    if times is None or series.get("truncated"):
        row.update(outcome=INCONCLUSIVE, reason="no complete FB edge series; tfb cannot establish N")
        return row
    edges = [t for t in times if W0 <= t <= TSTOP]
    periods = [b - a for a, b in zip(edges, edges[1:])]
    row["edges"], row["periods"] = edges, periods
    n = len(edges)
    mean = sum(periods) / len(periods) if periods else None
    row["modulus"] = None if mean is None else int(round(mean / INPUT_PERIOD))
    if n == 0:
        row.update(outcome=MISSING, reason="FB never rises through 1.65 V after 40 ns")
    elif n == 1:
        if TSTOP - edges[0] < TARGET_PERIOD_HI:
            row.update(outcome=INCONCLUSIVE, reason="one FB rise at %.1f ns, less than a period before 120 ns" % (edges[0] * 1e9))
        else:
            row.update(outcome=MISSING, reason="FB rises once at %.1f ns; no further rise despite time for another" % (edges[0] * 1e9))
    elif not all(in_window(p) for p in periods):
        row.update(outcome=WRONG, reason="FB rises %.2f ns apart, outside the stage-2 window" % (mean * 1e9))
    elif any(abs(p / INPUT_PERIOD - N_TARGET) > N_TARGET * MODULUS_TOL for p in periods):
        row.update(outcome=WRONG, reason="FB period %.2f ns divides by %d: inside the stage-2 window, not N = %d"
                   % (mean * 1e9, row["modulus"], N_TARGET))
    elif TSTOP - edges[-1] >= TARGET_PERIOD_HI:
        row.update(outcome=MISSING, reason="FB stops rising after %d rises, with time for another before 120 ns" % n)
    elif n >= 4:
        row.update(outcome=DIVIDES, reason="")
    else:
        row.update(outcome=PARTIAL, reason="%d FB rises 20 ns apart, window ends before another expected rise" % n)
    if row["outcome"] == DIVIDES and row["tfb"] is not None and not TFB_LO <= row["tfb"] <= TFB_HI:
        row["reason"] = "edge series divides but tfb is %.1f ns" % (row["tfb"] * 1e9)
    return row


def grade(rows):
    """Rail power (mW) for every corner that finished; the row 11 sum only for the corners that divide by 100."""
    for r in rows:
        has = r["outcome"] != INCONCLUSIVE and r["ip"] is not None and r["id_"] is not None
        r["pp"] = -r["ip"] * r["vdd"] * 1e3 if has else None
        r["pd"] = -r["id_"] * r["vdd"] * 1e3 if has else None
        r["sum"] = r["pp"] + r["pd"] + PFD_CP_BIAS_MW if r["outcome"] == DIVIDES else None
    return rows


def jobs_of(report):
    """Fleet job ids of a (sharded) batch report, in shard order."""
    remote = (report.get("environment") or {}).get("remote") or {}
    ids = list(remote.get("job_ids") or [])
    for f in remote.get("fleet") or []:
        if f and f.get("job_id") and f["job_id"] not in ids:
            ids.append(f["job_id"])
    if remote.get("job_id") and remote["job_id"] not in ids:
        ids.append(remote["job_id"])
    return ids


def instances_of(report):
    remote = (report.get("environment") or {}).get("remote") or {}
    types = []
    for f in [remote] + list(remote.get("fleet") or []):
        if f and f.get("instance_type") and f["instance_type"] not in types:
            types.append(f["instance_type"])
    return types


def runner_version(report):
    remote = (report.get("environment") or {}).get("remote") or {}
    vs = []
    for f in [remote] + list(remote.get("fleet") or []):
        v = (f or {}).get("runner_klt_version")
        if v and v not in vs:
            vs.append(v)
    return vs


def model_pin_check(report, pins_path=ngpin.PINS):
    """The digests the fleet report records for its model libraries and OSDI libraries, against sim/pins.json."""
    try:
        pins = json.load(open(pins_path))
        want = dict(pins["pdk"]["model_libs_sha256"])
        for key in ("psp103", "psp103_nqs", "r3_cmc"):
            want[os.path.basename(pins[key]["osdi"])] = pins[key]["osdi_sha256"]
    except (OSError, KeyError, TypeError, ValueError):
        return "the pins were not read (`sim/pins.json` unreadable here)"
    env = report.get("environment") or {}
    seen = {os.path.basename(str(e.get("name", ""))): e.get("sha256") for e in env.get("corner_section_libs") or []}
    seen.update({os.path.basename(str(e.get("entry", ""))): e.get("sha256") for e in env.get("osdi_preload_runner_resolved") or []})
    if not seen:
        return "the report records no model-library digests"
    bad = sorted(n for n, h in seen.items() if want.get(n) != h)
    if bad:
        return "**mismatch** - %s do not hash to `sim/pins.json`" % ", ".join("`%s`" % n for n in bad)
    return "the %d model and OSDI libraries the fleet loaded hash to `sim/pins.json`" % len(seen)


def mw(v):
    return "-" if v is None else "%.2f" % v


def ns(v, fmt=".1f"):
    return "-" if v is None else format(v * 1e9, fmt)


def record(report, rows, commit, request_sha256, command):
    grid = set(itertools.product(corner_set.BUNDLES, corner_set.TEMPS, corner_set.V_STAGE2))
    seen = set()
    for r in rows:
        corner = (r["proc"], r["t"], r["vdd"])
        if corner not in grid:
            raise ValueError("corner %s is outside the stage-2 C-grid" % (corner,))
        if corner in seen:
            raise ValueError("duplicate stage-2 corner %s; report overlapping retries separately" % (corner,))
        seen.add(corner)

    env = report.get("environment") or {}
    remote = env.get("remote") or {}
    engines = [env.get("engine_version")] + [f.get("engine_version") for f in (remote.get("fleet") or []) if f]
    versions = ngpin.engine([e for e in engines if e is not None], unknown="an ngspice version no report stated")
    counts = {k: sum(1 for r in rows if r["outcome"] == k) for k in (DIVIDES, PARTIAL, WRONG, MISSING, INCONCLUSIVE)}
    ok = [r for r in rows if r["outcome"] == DIVIDES]
    out = []
    w = out.append
    w("# Stage-2 C-grid division at `%s` (%s)\n" % (commit, datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")))
    w("**Simulated, not measured. %d of %d corners divide by 100 (50.00 MHz from the 5.0 GHz drive); %d divide at 50 MHz as far as "
      "the window shows but lack the fourth edge; %d converge with wrong division; %d converge without division; %d are inconclusive.**\n"
      % (counts[DIVIDES], len(grid), counts[PARTIAL], counts[WRONG], counts[MISSING], counts[INCONCLUSIVE]))
    if seen != grid:
        w("**Partial grid coverage:** %d of %d grid corners are unreported.\n" % (len(grid - seen), len(grid)))
    w("- **Method**: `klt sim` on the Spot batch fleet, request `request-stage2-res.json` (`make_requests.py --res-stage2`, SHA-256 `%s`), "
      "circuit revision `%s`. The real prescaler (`design/netlist/prescaler.spice`, `%s`) drives the real M/A divider (`design/netlist/divider.spice`, `%s`) "
      "at N = 100 from an ideal 5.0 GHz differential sine. Rails, drive common mode and the 50 µA reference ramp over 3 ns (`loop_power_body.spice`). "
      "Transient `4p 120n 0 4p`; FB rising crossings of 1.65 V after 40 ns are read from the `fbr` series. A corner divides with at least four "
      "FB rises, every observed period within 0.25 %% of 20.00 ns and no missing subsequent rise. The stage-2 `tfb` window is 58.5-61.5 ns; a period inside the broader stage-2 period "
      "window at another modulus (19.8 ns is N = 99) is recorded as wrong division. Supply currents are averaged over 40-120 ns; power = V_dd x |I|."
      % (request_sha256, commit, _closure(report, "prescaler.spice"), _closure(report, "divider.spice")))
    w("- **Fleet jobs**: %s. Instance type(s): %s. Runner `klt` %s, client `klt` %s.\n"
      % (", ".join("`%s`" % j for j in jobs_of(report)) or "-", ", ".join(instances_of(report)) or "-",
         ", ".join(runner_version(report)) or "-",
         remote.get("client_klt_version") or (report.get("provenance") or {}).get("klt_version") or "-"))
    w("- **Simulator**: the fleet ran %s, %s. %s.\n"
      % (versions, ngpin.verdict([e for e in engines if e is not None], source="the report's `environment.engine_version`"),
         model_pin_check(report)))
    if ok:
        mx = max(ok, key=lambda r: r["sum"])
        mn = min(ok, key=lambda r: r["sum"])
        w("- **Power over the %d dividing corners** (prescaler + divider + the %.2f mW nominal PFD/CP/bias constant): %.2f to %.2f mW "
          "against the 20 mW nominal target of row 11 (largest: %s %s °C %.2f V). Row 11's target applies at nominal conditions; the other "
          "corners are the envelope, not a pass or fail. The lock detector, reference and clock buffering are not in this bench.\n"
          % (len(ok), PFD_CP_BIAS_MW, mn["sum"], mx["sum"], mx["proc"], mx["t"], mx["vdd"]))
    w("| Process | T (°C) | VDD (V) | Outcome | N | FB rises after 40 ns (ns) | Periods (ns) | tfb (ns) | Prescaler (mW) | Divider (mW) | Runtime (s) | Note |")
    w("|---|---:|---:|---|---:|---|---|---:|---:|---:|---:|---|")
    for r in rows:
        edges = "-" if r["edges"] is None else ", ".join(ns(e) for e in r["edges"]) or "none"
        periods = "-" if r["periods"] is None else ", ".join(ns(p, ".3f") for p in r["periods"]) or "-"
        w("| %s | %s | %.2f | %s | %s | %s | %s | %s | %s | %s | %s | %s |"
          % (r["proc"], r["t"], r["vdd"], r["outcome"], "-" if r.get("modulus") is None else r["modulus"], edges, periods,
             ns(r["tfb"], ".3f"), mw(r["pp"]), mw(r["pd"]),
             "-" if r["runtime_s"] is None else "%.0f" % r["runtime_s"], r["reason"]))
    w("\nCommand: `%s`\n" % command)
    return "\n".join(out) + "\n"


def _closure(report, name):
    for e in (report.get("environment") or {}).get("netlist_closure") or []:
        if os.path.basename(str(e.get("path", ""))) == name:
            return str(e.get("sha256", "?"))[:12]
    return "not in closure"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", required=True)
    ap.add_argument("--commit", default="unknown")
    ap.add_argument("--request", help="the request JSON the report was run from (for its SHA-256)")
    ap.add_argument("--command", default="", help="the klt sim invocation, recorded verbatim")
    ap.add_argument("--out", help="write the record here (refuses to overwrite)")
    ap.add_argument("--json", action="store_true", help="print the graded rows as JSON instead of the record")
    a = ap.parse_args()
    report = read_report(a.report)
    rows = sorted((classify(c) for c in report["corners"]), key=lambda r: (r["proc"], r["t"], r["vdd"]))
    grade(rows)
    if a.json:
        print(json.dumps(rows, indent=1))
        return
    sha = hashlib.sha256(open(a.request, "rb").read()).hexdigest() if a.request else "not given"
    try:
        text = record(report, rows, a.commit, sha, a.command)
    except ValueError as exc:
        ap.error(str(exc))
    if a.out:
        if os.path.exists(a.out):
            sys.exit("%s exists: records are append-only" % a.out)
        open(a.out, "w").write(text)
        print(a.out)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
