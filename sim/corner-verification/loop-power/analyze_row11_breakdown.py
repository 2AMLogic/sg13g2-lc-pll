#!/usr/bin/env python3
"""Break the row 11 C-grid envelope down by block and supply, and size the gap to a limit (issue #753).

    python3 -I analyze_row11_breakdown.py --stage1 R1.json --stage2 R2.json --commit SHA --out RECORD.md

A reading of the two `klt sim` reports that make_row11_record.py grades; nothing is simulated here. It
separates the two simulated rails (prescaler, divider) from the one assumed constant (PFD/CP/bias) and
from the loads no bench measures, then restates the gap with a stated allowance for each of those. An
allowance is an upper figure to size a gap or a limit with: it is never a result, and a margin computed
with one is never a pass. The breakdown needs all 153 units to divide by 100; otherwise it is refused.
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
sys.path.insert(0, HERE)
import classify_stage2 as cs  # noqa: E402
import make_requests  # noqa: E402
import make_row11_record as m  # noqa: E402
from record_util import sha256_bytes  # noqa: E402

# The conclusions in this breakdown apply only to the two committed reports behind #751.
REPORT_SHA256 = {
    1: "50e1f8ed12970517e8724b939740187a986c527caf6ebc0a866a7f7de10a27d7",
    2: "c765d7dfced8ae6fb2e0b60f55b8ef64f37e030c22e289f954e8ae9e0e7e657d",
}

V_MAX, F_REF = 3.63, 50e6
# lock_detector's delay-window cap_cmim (45 um x 45 um at 1.5 fF/um2, design/README.md), one full charge per reference period.
LOCKDET_CEILING_MW = 1.5e-15 * 45 * 45 * V_MAX ** 2 * F_REF * 1e3
LOCKDET_MW = 2.5  # allowance: the ceiling above (2.00) plus 0.50 for the cell's other gates; not simulated
BUFFER_MW = 4.0   # allowance: DR-001's allocation for reference and clock buffering; there is no schematic
LIMITS = ((20.0, "ratified target (DR-001)"), (30.0, "proposed fallback (DR-003)"), (45.0, "proposed (DR-010)"))


def sections(name, res=True):
    """Model sections the committed row 11 requests give a process name; res=False leaves the resistor corner out."""
    for stage in (1, 2):
        for p in make_requests.row11(stage)["corners"]["process"]:
            if p["name"] == name:
                return sorted((s["lib"], s["section"]) for s in p["sections"] if res or "cornerRES" not in s["lib"])
    raise ValueError("process %s is not in the row 11 requests" % name)


def points(reports):
    """{(process, T, VDD): row} for the whole grid, each row with its allowances; an incomplete grid is an error."""
    rows, grid = m.rows_of(reports), m.expected()
    bad = [k for k in grid if k not in rows or rows[k]["sum"] is None]
    if bad:
        raise ValueError("%d of %d units are not power results (first: %s, %s C, %.2f V): an incomplete grid "
                         "has no breakdown" % ((len(bad), len(grid)) + bad[0]))
    nom = rows[m.NOMINAL]
    for r in rows.values():
        r["rails"] = r["pp"] + r["pd"]
        r["share"] = r["pd"] / r["rails"]
        # PFD/CP/bias away from nominal: the constant scaled up with the divider rail, never down.
        r["pfd"] = m.OTHER_MW * max(1.0, r["pd"] / nom["pd"])
        r["full"] = r["rails"] + r["pfd"] + LOCKDET_MW + BUFFER_MW
    return {k: rows[k] for k in grid}


def span(rs, key, scale=1.0, fmt="%.2f"):
    vals = [r[key] * scale for r in rs]
    return (fmt + "-" + fmt) % (min(vals), max(vals))


def where(r):
    return "%s, %s C, %.2f V" % (r["proc"], r["t"], r["vdd"])


def record(stage1, stage2, commit):
    reports, sources = [], []
    for stage, path in enumerate((stage1, stage2), 1):
        with open(path, "rb") as f:
            raw = f.read()
        digest = sha256_bytes(raw)
        if digest != REPORT_SHA256[stage]:
            raise ValueError(f"{path} does not match the stage {stage} report from #751 (SHA-256 mismatch)")
        reports.append(json.loads(raw))
        sources.append((os.path.basename(path), digest))

    hashes = m.netlist_hashes(reports[0])
    if hashes != m.netlist_hashes(reports[1]):
        raise ValueError("reports record different netlist closures")
    by = points(reports)
    pts = list(by.values())
    nom = by[m.NOMINAL]
    mx, mn = max(pts, key=lambda r: r["sum"]), min(pts, key=lambda r: r["sum"])
    mxp, mxd = max(pts, key=lambda r: r["pp"]), max(pts, key=lambda r: r["pd"])
    if sections(m.NOMINAL[0]) != sections("TYP"):
        raise ValueError("TYP is not the nominal model set: the supply comparison would mix model sets")
    path = [m.NOMINAL, ("TYP", m.NOMINAL[1], mx["vdd"]), (mx["proc"], m.NOMINAL[1], mx["vdd"]), (mx["proc"], mx["t"], mx["vdd"])]
    if any(k not in by for k in path) or mx["vdd"] == m.NOMINAL[2]:
        raise ValueError("no one-axis path of grid points from nominal to %s" % where(mx))
    steps = [by[k] for k in path]
    out = []
    w = out.append
    w("# Row 11 loop power by block and supply, and the gap to 20 mW, at `%s`\n" % commit)
    w("**Simulated, not measured. No new simulation: this reads the two fleet reports behind the "
      "[row 11 record](20270101-001531-f7e95a7-row11.md), which stays the graded record. Row 11 stays `fail`. "
      "The divider rail sets the maximum: %.2f of the %.2f mW simulated at %s. The simulated subtotal is "
      "%.2f-%.2f mW over 20 mW, before the loads that no bench measures.**\n"
      % (mx["pd"], mx["rails"], where(mx), mn["sum"] - 20, mx["sum"] - 20))

    w("## What is simulated, what is assumed, what is missing\n")
    w("| Term | Kind | mW | Basis |\n|---|---|---:|---|")
    w("| Prescaler rail (`VDDP`; also carries the 50 uA reference) | **simulated** at each of the %d points | %s | "
      "`ipavg` x supply, 40-120 ns mean |" % (len(pts), span(pts, "pp")))
    w("| Divider rail (`VDDD`: CML-to-CMOS converter, M and A counters, FB flop, clock buffers) | **simulated** at "
      "each of the %d points | %s | `idavg` x supply, 40-120 ns mean |" % (len(pts), span(pts, "pd")))
    w("| PFD + CP + bias | **assumption**: one constant added at every point | %.2f | simulated once, at TYP, 27 C, "
      "3.300 V, I_cp 200 uA, on a loop with a behavioural VCO and divider: 519.5 uA "
      "(`sim/loop-tran/records/20261124-180540-c7e5a6b-dirty.md`). It is not a corner value |" % m.OTHER_MW)
    w("| Lock detector | **missing**: the cell is in `pll_top`, but no record holds its supply current | not in the "
      "subtotal | - |")
    w("| Reference and clock buffering | **missing**: no schematic | not in the subtotal | - |")
    w("\nThe subtotal of the row 11 record is the first three lines. The two reference currents are ideal sources "
      "from the rail (they enter `pll_top` on `IREFPS` and `IREFCP`); their generator is outside this netlist and "
      "is not counted.\n")

    w("## Block contributions by supply\n")
    w("| Supply (V) | Points | Prescaler (mW) | Divider (mW) | Both rails (mW) | Subtotal (mW) | Divider share of both rails (%) |")
    w("|---:|---:|---|---|---|---|---|")
    for v in sorted({r["vdd"] for r in pts}):
        rs = [r for r in pts if r["vdd"] == v]
        w("| %.2f | %d | %s | %s | %s | %s | %s |" % (v, len(rs), span(rs, "pp"), span(rs, "pd"), span(rs, "rails"),
                                                   span(rs, "sum"), span(rs, "share", 100.0, "%.1f")))
    w("\nThe 3.30 V line is the 135-point model grid with resistors at res_typ; the other two are the SLOW/TYP/FAST "
      "bundles with their resistor corner, so the lines differ in model coverage as well as in supply. TYP is the "
      "nominal model set (identical sections in both requests), so it compares the three supplies like for like. "
      "The exponent n is ln(P at 3.63 V / P at 2.97 V) / ln(3.63 / 2.97):\n")
    w("| TYP, T (C) | Block | 2.97 V (mW) | 3.30 V (mW) | 3.63 V (mW) | n in P ~ V^n |\n|---:|---|---:|---:|---:|---:|")
    for t in sorted({r["t"] for r in pts}):
        lo, mid, hi = by[("TYP", t, 2.97)], by[(m.NOMINAL[0], t, 3.3)], by[("TYP", t, 3.63)]
        for key, label in (("pp", "prescaler"), ("pd", "divider")):
            w("| %s | %s | %.2f | %.2f | %.2f | %.2f |" % (t, label, lo[key], mid[key], hi[key],
                                                         math.log(hi[key] / lo[key]) / math.log(3.63 / 2.97)))
    w("\nThe prescaler rail follows the supply roughly linearly, as reference-set currents would; the divider rail "
      "rises faster than V^2, as switched CMOS with crossover current would. The reports do not split either rail "
      "further, so these causes are a reading, not a measurement.\n")

    w("## Which block and corner set the maximum\n")
    s1 = max((r for r in pts if r["vdd"] == m.NOMINAL[2]), key=lambda r: r["sum"])
    w("- **Binding point**: %s: subtotal %.2f mW = prescaler %.2f + divider %.2f + %.2f. The divider rail is %.1f %% "
      "of the two simulated rails there." % (where(mx), mx["sum"], mx["pp"], mx["pd"], m.OTHER_MW, 100 * mx["pd"] / mx["rails"]))
    w("- **Binding block**: the divider rail. Its own maximum is %.2f mW at %s; the prescaler's is %.2f mW at %s, "
      "inside its 10 mW allocation at every point." % (mxd["pd"], where(mxd), mxp["pp"], where(mxp)))
    w("- **Against the allocation**: DR-001 gives the counters and the lock detector 4 mW together. The divider rail "
      "alone is %s mW, %.1f to %.1f times that, before the lock detector."
      % (span(pts, "pd"), min(r["pd"] for r in pts) / 4, max(r["pd"] for r in pts) / 4))
    same = sections(s1["proc"], res=False) == sections(mx["proc"], res=False)
    w("- **The 3.30 V maximum** is %.2f mW at %s. Its MOS, MIM and HBT sections are %s the binding point's, so the "
      "supply sub-corners %s the model set that is worst at 3.30 V. The full 405-point cross (stage 3) has not been run."
      % (s1["sum"], where(s1), "the same as" if same else "not the same as", "do include" if same else "do not include"))

    w("\n## From the nominal subtotal to the worst\n")
    w("Three steps through simulated grid points, one axis at a time. The order of the axes is a choice; the end "
      "points are not.\n")
    w("| Step | Prescaler (mW) | Divider (mW) | Both rails (mW) |\n|---|---:|---:|---:|")
    w("| Nominal: %s | %.2f | %.2f | %.2f |" % (where(nom), nom["pp"], nom["pd"], nom["rails"]))
    labels = ("Supply %.2f to %.2f V (TYP, %s C)" % (nom["vdd"], mx["vdd"], nom["t"]),
              "Models TYP to %s (%s C, %.2f V)" % (mx["proc"], nom["t"], mx["vdd"]),
              "Temperature %s to %s C (%s, %.2f V)" % (nom["t"], mx["t"], mx["proc"], mx["vdd"]))
    for label, a, b in zip(labels, steps, steps[1:]):
        w("| %s | %+.2f | %+.2f | %+.2f |" % (label, b["pp"] - a["pp"], b["pd"] - a["pd"], b["rails"] - a["rails"]))
    w("| Worst: %s | %.2f | %.2f | %.2f |" % (where(mx), mx["pp"], mx["pd"], mx["rails"]))
    w("\nWith the %.2f mW constant on both ends the subtotals are %.2f and %.2f mW, %.2f mW apart; the constant adds "
      "nothing to the difference because it is not a corner value. Of that difference the divider rail is %.2f mW "
      "and the prescaler rail %.2f mW. Every figure is rounded on its own from the unrounded currents, so a line's "
      "rounded parts can differ from its rounded total by 0.01 mW."
      % (m.OTHER_MW, nom["sum"], mx["sum"], mx["sum"] - nom["sum"], mx["pd"] - nom["pd"], mx["pp"] - nom["pp"]))

    w("\n## Allowances for what is not simulated\n")
    w("None of these is a simulation result. Each is an upper figure, stated so that the gap and a limit can be "
      "sized for the whole row and not only for the subtotal.\n")
    w("| Load | Allowance (mW) | Basis |\n|---|---|---|")
    w("| PFD + CP + bias away from nominal | %.2f x max(1, divider rail at the point / divider rail at nominal): "
      "%.2f at nominal, %.2f at the binding point | Assumption: the same HV-MOS flavour on the same rail grows no "
      "faster than the steepest simulated rail, the divider. Scaled up only, never down. Holds for the I_cp = 200 uA "
      "setting of the cited run, not for row 6's trim range |" % (m.OTHER_MW, nom["pfd"], mx["pfd"]))
    w("| Lock detector | %.2f at every point | Arithmetic ceiling, not simulated: the cell's 45 um x 45 um delay-window "
      "MIM capacitor (3.04 pF at 1.5 fF/um2, `design/README.md`) charged through the full %.2f V once per 20 ns "
      "reference period is C x V^2 x f = %.2f mW; %.2f mW more is reserved for its XOR, window logic, pull-up and "
      "Schmitt trigger |" % (LOCKDET_MW, V_MAX, LOCKDET_CEILING_MW, LOCKDET_MW - LOCKDET_CEILING_MW))
    w("| Reference and clock buffering | %.2f at every point | DR-001's allocation, unchanged. Nothing is designed: "
      "it is the budget such a design would have to meet at its worst point. Whether it can hold a tank buffer "
      "(spec Q1) or the row 15 output driver (DR-006) is not established |" % BUFFER_MW)

    w("\n## The gap to 20 mW\n")
    w("| Point | Both rails, simulated (mW) | Subtotal (mW) | Over 20 mW | With allowances (mW) | Over 20 mW |")
    w("|---|---:|---:|---:|---:|---:|")
    for label, r in (("Nominal", nom), ("Worst", mx)):
        w("| %s: %s | %.2f | %.2f | %.2f | %.2f | %.2f |" % (label, where(r), r["rails"], r["sum"], r["sum"] - 20,
                                                           r["full"], r["full"] - 20))
    w("\nTaken from the divider rail alone, the saving needed with the allowances is %.1f %% of that rail at nominal "
      "and %.1f %% at the worst point. Counting the missing loads as zero, which the row does not allow, it is "
      "still %.1f %% at the worst point. The one reduction tried (issue #84, shared clock pair) removed 17 %% of an "
      "earlier divider at nominal only and was not run at the corners."
      % (100 * (nom["full"] - 20) / nom["pd"], 100 * (mx["full"] - 20) / mx["pd"], 100 * (mx["sum"] - 20) / mx["pd"]))

    w("\n## Candidate limits over the %d points\n" % len(pts))
    w("A negative margin is a miss. A positive margin is a projection on an incomplete subtotal or on allowances: "
      "it is not a pass.\n")
    w("| Limit (mW) | Standing | Points over, subtotal | Supplies with a point over (V) | Smallest margin, subtotal (mW) | "
      "Points over, with allowances | Smallest margin, with allowances (mW) |")
    w("|---:|---|---:|---|---:|---:|---:|")
    for limit, standing in LIMITS:
        over = [r for r in pts if r["sum"] > limit]
        w("| %g | %s | %d | %s | %+.2f | %d | %+.2f |" % (
            limit, standing, len(over), ", ".join("%.2f" % v for v in sorted({r["vdd"] for r in over})) or "none",
            limit - mx["sum"], sum(r["full"] > limit for r in pts), limit - max(r["full"] for r in pts)))

    w("\n## Provenance\n")
    for name, digest in sources:
        w("- `%s` sha256 `%s`" % (name, digest))
    w("- Netlist revision (identical in both reports): %s." % ", ".join(
        "`%s` `%s`" % (path, sha[:12]) for path, sha in hashes.items()))
    w("- Method, fleet jobs and simulator are those of the row 11 record: `klt sim` on the Spot batch fleet, "
      "transient `4p 120n 0 4p`, ideal 5.0 GHz differential drive, rail currents averaged over 40-120 ns, a unit "
      f"counted only if every FB period from 40 ns is within {100 * cs.MODULUS_TOL:g} % of 20.00 ns "
      "(N = 100, `classify_stage2.py`).")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Replay the row 11 breakdown from the two committed reports in #751.")
    ap.add_argument("--stage1", required=True)
    ap.add_argument("--stage2", required=True)
    ap.add_argument("--commit", default="unknown")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        text = record(a.stage1, a.stage2, a.commit)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))
    try:
        with open(a.out, "x", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError:
        sys.exit("%s exists: records are append-only" % a.out)
    print(a.out)


if __name__ == "__main__":
    main()
