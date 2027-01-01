#!/usr/bin/env python3
"""Write the row 11 C-grid record from the two limits-bearing `klt sim` reports (issue #39).

    python3 -I make_row11_record.py --stage1 R1.json --stage2 R2.json --commit SHA --out RECORD.md

The reports are those of request-row11-stage{1,2}.json (make_requests.py --row11); they are the
`klt signoff` envelopes, and this record is their reading. A unit is a power result only if it
divides by 100 (classify_stage2.classify). Every other unit of the 153 (not returned, not converged,
not dividing) is listed and left out of the power range. The subtotal omits the lock detector and
reference/clock buffering, so a subtotal under the limit is never reported as a pass.
"""
import argparse
import itertools
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
sys.path.insert(0, HERE)
import classify_stage2 as cs  # noqa: E402
import make_requests  # noqa: E402
import ngpin  # noqa: E402
from record_util import load_report, request_corners  # noqa: E402

LIMIT_MW = make_requests.P_LIMIT_W * 1e3
OTHER_MW = make_requests.PFD_CP_BIAS_W * 1e3
NOMINAL = ("mos_tt/cap_typ/hbt_typ", 27, 3.3)
REQUIRED_NETLISTS = {
    "sim/corner-verification/loop-power/loop_power_body.spice",
    "design/netlist/prescaler.spice",
    "design/netlist/divider.spice",
}


def expected():
    """[(process, T, VDD)] that the two row 11 requests ask for, stage 1 first; returned or not."""
    keys = []
    for stage in (1, 2):
        blocks, temps, vddv, _ = request_corners(make_requests.row11(stage))
        keys += itertools.product([b["name"] for b in blocks], temps, vddv)
    return keys


def lost_reason(corner):
    """The report's own account of why a unit's shard returned nothing."""
    msg = next((d.get("message") or "" for d in corner.get("diagnostics", []) if d.get("code") == "lost_shard"), "")
    job = re.search(r"job (klt-sim-[0-9a-f]+)", msg)
    name = "`%s`" % job.group(1) if job else "its job"
    if "was cancelled" in msg:
        return "lost_shard: %s was cancelled" % name
    state = re.search(r"is (\w+); re-run --attach", msg)
    if "--collect-partial" in msg and state:
        return "lost_shard: %s was unfinished (%s) at partial collection" % (name, state.group(1))
    return "lost_shard: %s returned no result" % name


def provenance(report):
    """What one report says about its submit and collection. Nothing is inferred from a missing field."""
    remote = (report.get("environment") or {}).get("remote") or {}
    fleet = [f for f in remote.get("fleet") or [] if f]
    waits = [f["capacity_wait"] for f in fleet if f.get("capacity_wait")]
    if waits:
        wait = "capacity wait %s recorded on %d of %d returned jobs" % (
            ", ".join(sorted({"%g s (from %s)" % (w["requested_s"], w["source"]) for w in waits})), len(waits), len(fleet))
    else:
        wait = ("**no capacity wait is recorded**, so this report does not establish whether "
                "`--wait-for-capacity` was passed at submit")
    lost = [lost_reason(c) for c in report.get("corners", [])
            if any(d.get("code") == "lost_shard" for d in c.get("diagnostics", []))]
    if not lost:
        return wait
    partial = any("--collect-partial" in (d.get("message") or "")
                  for c in report.get("corners", []) for d in c.get("diagnostics", []))
    cancelled = sum(r.endswith("was cancelled") for r in lost)
    return "%s; %s%d units lost (%d in cancelled jobs, %d otherwise unreturned)" % (
        wait, "collected with `--attach --collect-partial`; " if partial else "", len(lost), cancelled,
        len(lost) - cancelled)


def netlist_hashes(report):
    """Read the hashes recorded by the simulator for the row 11 bench and its includes."""
    entries = (report.get("environment") or {}).get("netlist_closure")
    if not isinstance(entries, list):
        raise ValueError("expected a netlist closure listing the bench and its includes")
    hashes = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not entry["path"]:
            raise ValueError("missing file path in netlist closure")
        path = entry["path"]
        if path in hashes:
            raise ValueError(f"duplicate netlist closure entry for {path}")
        digest = entry.get("sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            raise ValueError(f"missing or invalid SHA-256 for {path}")
        hashes[path] = digest.lower()
    missing = REQUIRED_NETLISTS - hashes.keys()
    if missing:
        raise ValueError("netlist closure missing " + ", ".join(sorted(missing)))
    return hashes


def rows_of(reports):
    """{(process, T, VDD): row} over all reports; a duplicated or off-grid unit is an error."""
    rows, grid = {}, set(expected())
    for rep in reports:
        for c in rep.get("corners", []):
            r = cs.classify(c)
            key = (r["proc"], r["t"], r["vdd"])
            if key not in grid or key in rows:
                raise ValueError("unit %s is off the C-grid or duplicated" % (key,))
            if "lost_shard" in r["diagnostics"]:
                r["outcome"], r["reason"] = "not returned", lost_reason(c)
            ok = r["outcome"] == cs.DIVIDES
            r["pp"] = -r["ip"] * r["vdd"] * 1e3 if ok else None
            r["pd"] = -r["id_"] * r["vdd"] * 1e3 if ok else None
            r["sum"] = r["pp"] + r["pd"] + OTHER_MW if ok else None
            rows[key] = r
    return rows


def verdict(rows):
    """'fail' if any dividing unit's subtotal exceeds the limit, else 'not graded'. Never 'pass'."""
    return "fail" if any(r["sum"] is not None and r["sum"] > LIMIT_MW for r in rows.values()) else "not graded"


def record(reports, commit):
    stage1_hashes, stage2_hashes = map(netlist_hashes, reports)
    if stage1_hashes != stage2_hashes:
        raise ValueError("reports record different netlist closures")
    rows = rows_of(reports)
    grid = expected()
    ok = [rows[k] for k in grid if k in rows and rows[k]["sum"] is not None]
    bad = [(k, rows.get(k)) for k in grid if k not in rows or rows[k]["sum"] is None]
    engines, jobs, klts = [], [], []
    for rep in reports:
        env = rep.get("environment") or {}
        fleet = (env.get("remote") or {}).get("fleet") or []
        e = [x for x in [env.get("engine_version")] + [f.get("engine_version") for f in fleet if f] if x is not None]
        engines += e or [None]
        jobs.append(cs.jobs_of(rep))
        klts += [v for v in cs.runner_version(rep) if v not in klts]
    out = []
    w = out.append
    w("# Row 11 loop power over the C-grid at `%s`\n" % commit)
    over = sum(1 for r in ok if r["sum"] > LIMIT_MW)
    w("**Simulated, not measured. Verdict: %s. %d of 153 units are power results (they divide by 100); %d of them "
      "exceed %g mW on the simulated subtotal; %d units are not power results.**\n"
      % (verdict(rows), len(ok), over, LIMIT_MW, len(bad)))
    if ok:
        mx = max(ok, key=lambda r: r["sum"])
        mn = min(ok, key=lambda r: r["sum"])
        w("- **Binding corner** (largest subtotal): %s, %s C, %.2f V: **%.2f mW** against %g mW. Smallest: %s, %s C, "
          "%.2f V: %.2f mW." % (mx["proc"], mx["t"], mx["vdd"], mx["sum"], LIMIT_MW, mn["proc"], mn["t"], mn["vdd"], mn["sum"]))
    nom = rows.get(NOMINAL)
    w("- **Nominal** (TYP devices, 27 C, 3.300 V, resistors res_typ): %s." % (
        "%.2f mW (prescaler %.2f + divider %.2f + %.2f)" % (nom["sum"], nom["pp"], nom["pd"], OTHER_MW)
        if nom and nom["sum"] is not None else "**not a power result in these reports**. The separate nominal run on the same netlists and ramped "
        "body, `sim/loop-power/records/20261228-3c59672-ramped-nominal.md`, gives 28.45 mW; it is not part of this envelope"))
    w("- **Where the limit applies**: row 11's Condition column names the nominal rail at 27 C and its Corner set column "
      "\"nominal, then C-grid\"; spec §Corner set says power is reported per grid point and the bound applies at the worst "
      "point. The requests put the %g mW limit on every unit. The fail here rests on the grid points; "
      "the nominal line above states the nominal point. DR-003's 30 mW fallback is proposed, not ratified, and is not used." % LIMIT_MW)
    w("- **Owed, not counted as zero**: the lock detector and the reference and clock buffering are not in the bench. The "
      "PFD/CP/bias term is one nominal-corner constant (%.2f mW, `sim/loop-power/records/20261103-065025-67d1431-dirty.md`), "
      "not a corner value. The subtotal is therefore incomplete: it supports a fail, never a pass." % OTHER_MW)
    w("- **Method**: `klt sim` on the Spot batch fleet, requests `request-row11-stage{1,2}.json` (`make_requests.py --row11`), "
      "ramped body `loop_power_body.spice` (prescaler + M/A divider, N = 100, ideal 5.0 GHz differential drive), transient "
      "`4p 120n 0 4p`, currents averaged over 40-120 ns. Stage 1 = 135 points at 3.300 V with resistors at res_typ (the grid "
      "has no resistor axis); stage 2 = 18 supply sub-corners with the bundle's resistor corner. Divide check: every FB "
      "period from 40 ns within 0.25 % of 20.00 ns (`classify_stage2.py`).")
    w("- **Netlist revision** (identical in both reports): %s." % ", ".join(
        "`%s` `%s`" % (path, sha[:12]) for path, sha in stage1_hashes.items()))
    w("- **Fleet jobs**: stage 1 %s; stage 2 %s. Runner `klt` %s." % (
        ", ".join("`%s`" % j for j in jobs[0]) or "-", ", ".join("`%s`" % j for j in jobs[1]) or "-", ", ".join(klts) or "-"))
    w("- **Submit and capacity wait** (read from the reports): stage 1: %s. "
      "Stage 2: %s." % (provenance(reports[0]), provenance(reports[1])))
    w("- **Simulator**: the fleet ran %s, %s." % (
        ngpin.engine([e for e in engines if e is not None], unknown="an unstated version"),
        ngpin.verdict(engines, source="the reports' `environment.engine_version`")))
    w("\n## Units that are not power results\n")
    if not bad:
        w("None: all 153 units returned, converged and divide by 100.")
    else:
        w("| Process | T (C) | VDD (V) | Outcome | Reason |\n|---|---:|---:|---|---|")
        for k, r in bad:
            w("| %s | %s | %.2f | %s | %s |" % (k[0], k[1], k[2], r["outcome"] if r else "not returned",
                                                 r["reason"] if r else "no corner in either report"))
    w("\n## Power results\n")
    w("| Process | T (C) | VDD (V) | Prescaler (mW) | Divider (mW) | Subtotal (mW) | Against %g mW |" % LIMIT_MW)
    w("|---|---:|---:|---:|---:|---:|---|")
    for r in ok:
        w("| %s | %s | %.2f | %.2f | %.2f | %.2f | %s |" % (
            r["proc"], r["t"], r["vdd"], r["pp"], r["pd"], r["sum"], "over" if r["sum"] > LIMIT_MW else "under, not a pass"))
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage1", required=True)
    ap.add_argument("--stage2", required=True)
    ap.add_argument("--commit", default="unknown")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        text = record([load_report(a.stage1), load_report(a.stage2)], a.commit)
    except ValueError as exc:
        ap.error(str(exc))
    if os.path.exists(a.out):
        sys.exit("%s exists: records are append-only" % a.out)
    open(a.out, "w").write(text)
    print(a.out)


if __name__ == "__main__":
    main()
