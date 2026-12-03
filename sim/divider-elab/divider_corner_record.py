#!/usr/bin/env python3
"""Grade a `klt sim` report of divider_corner_{speed,count}.request.json and write the record.

Per run: windows are the intervals between consecutive rising FB edges (>= 4 edges needed; the first full window is the start-up window and is reported but not graded); clocks are rising CK edges in a
window, MC-high clocks are those where MC was high 0.3 ns before the edge (state from the MC rise/fall crossings);
N = 8 x clocks + MC-high (prescaler P = 8/9). The run passes if every window after the first gives the expected N = 8 M + A
(M, A decoded from the tie voltages in the run's params). A run that did not converge, whose crossing lists were truncated,
or that has fewer than 4 FB edges is never a pass: verdict FAIL if any converged run gives a wrong N, else INCOMPLETE
if any is not graded or the report has no corners, else PASS. The same rule combines the part verdicts into the headline.

    divider_corner_record.py --part NAME REPORT REQUEST [--part ...] --out-dir DIR --id ID [--commit SHA]

Each --part carries the request file alongside its report because the record cites that
file's sha256 for the requested setup.
"""
import argparse
import json
import sys
from bisect import bisect_left, bisect_right
from math import inf, isfinite
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import record_util as ru  # noqa: E402  (verdict, append-only archive helpers, sim/record_util.py)

LEAD = 0.3e-9


def _code(p):
    bit = lambda k, n: sum((1 << i) for i in range(n) if float(p[f"{k}{i}v"]) > 1.65)
    return bit("m", 4), bit("a", 3)


def _meas(c, name):
    for m in c["measurements"]:
        if m["name"] == name:
            return m.get("crossings") or {}
    return {}


def _ordered(times):
    """True when a crossing series is finite and non-decreasing, so bisection can bound a window in it."""
    previous = -inf
    for t in times:
        if not isfinite(t) or t < previous:
            return False
        previous = t
    return True


def _mc_state_lookup(rise, fall):
    """Prepare repeated MC-state lookups on one corner: the (rise, fall) schedule is merged and sorted here, once,
    and every finite query bisects it. Because (x, 0) sorts before (x, 1), the last event at or before t is the rise
    when both switch at the same instant, exactly as the linear walk has it; a non-finite event time or query keeps that walk."""
    ev = sorted([(x, 1) for x in rise] + [(x, 0) for x in fall])
    init = 1 if (ev and ev[0][1] == 0) else 0   # first event a fall: MC started high

    def walk(t):
        state = init
        for x, s in ev:
            if x > t:
                break
            state = s
        return state

    if not all(isfinite(x) for x, _ in ev):
        return walk
    times = [x for x, _ in ev]

    def state_at(t):
        if not isfinite(t):
            return walk(t)
        i = bisect_right(times, t)
        return ev[i - 1][1] if i > 0 else init

    return state_at


def mc_high_at(rise, fall, t):
    return _mc_state_lookup(rise, fall)(t)


def grade_run(c):
    p = c.get("params") or {}
    m, a = _code(p)
    want = 8 * m + a
    row = {"corner": f"{c['process']}/{c['temperature_c']}C", "fin_mhz": float(p["fin"]) / 1e6, "m": m, "a": a, "want": want,
           "fb_edges": None, "first_n": None, "ck": None, "mc_hi": None, "n": None, "status": "not-graded", "why": ""}
    cr = {k: _meas(c, k) for k in ("ck_rise", "fb_rise", "mc_rise", "mc_fall")}
    if c["status"] not in ("pass", "fail") or any(not v for v in cr.values()):
        row["why"] = "did not converge" if c["status"] not in ("pass", "fail") else "no crossing data"
        return row
    if any(v.get("truncated") for v in cr.values()):
        row["why"] = "crossing list truncated"
        return row
    fb, ck = cr["fb_rise"]["times"], cr["ck_rise"]["times"]
    row["fb_edges"] = len(fb)
    if len(fb) < 4:
        row["why"] = "no toggle (fewer than 4 FB edges)"
        return row
    mc_high = _mc_state_lookup(cr["mc_rise"]["times"], cr["mc_fall"]["times"])
    ck_ordered = _ordered(ck)
    ns = []
    for x, y in zip(fb, fb[1:]):
        if ck_ordered and isfinite(x) and isfinite(y):
            lo = bisect_left(ck, x)
            e = ck[lo:bisect_left(ck, y, lo)]
        else:
            e = [t for t in ck if x <= t < y]
        hi = sum(1 for t in e if mc_high(t - LEAD))
        ns.append((8 * len(e) + hi, len(e), hi))
    row["first_n"] = ns[0][0]   # start-up window: the counter state at t = 0 is arbitrary (DC operating point); reported, not graded
    ns = ns[1:]
    row["ck"], row["mc_hi"] = ns[-1][1], ns[-1][2]
    row["n"] = ns[-1][0] if len({n for n, _, _ in ns}) == 1 else None
    row["status"] = "pass" if row["n"] == want else "FAIL"
    row["why"] = "" if row["n"] is not None else "window N inconsistent: " + ",".join(str(n) for n, _, _ in ns)
    return row


def _verdict(states):
    """One verdict rule for both levels (a row's status, a part's verdict): an ungraded row counts as INCOMPLETE."""
    return ru.verdict(states, ungraded=("INCOMPLETE", "not-graded"))


def grade(report):
    rows = [grade_run(c) for c in report["corners"]]
    return {"rows": rows, "verdict": _verdict([r["status"] for r in rows])}


def render(parts, rec_id, commit):
    out = [f"# divider corner check {rec_id}", ""]
    allrows = [r for _, g, _, _ in parts for r in g["rows"]]
    verdict = _verdict([g["verdict"] for _, g, _, _ in parts])
    out += [f"**Result (simulated, not measured): **{verdict}**: {sum(r['status']=='pass' for r in allrows)} of {len(allrows)} runs divide to the expected N; "
            f"{sum(r['status']=='FAIL' for r in allrows)} wrong, {sum(r['status']=='not-graded' for r in allrows)} not graded.**", ""]
    out += ["- **Scope**: the real divider chain (`cml2cmos` + counters, 3-bit `acounter`, `design/netlist/divider.spice`), 3.3 V. Each part below names its request and sha256 for the requested setup; that part's table is the observed coverage. Not covered: supply other than 3.3 V, the real prescaler driving the converter (ideal 0.4 Vpp sine at 3.18 V common mode instead), layout, noise, Monte Carlo, N codes other than those listed.",
            "- **Method**: `klt sim` corner requests (`gen_corner_requests.py`), batch fleet; tran with crossing measurements of `xd.ck`, `fb` and `mc` at 1.65 V; N = 8 x clocks + MC-high clocks per FB window (MC sampled 0.3 ns before each CK edge), required equal to 8 M + A on every window after the first (the first full window is start-up, shown but not graded; VDD, IREF and the input common mode ramp from 0 V over 3 ns and the sine starts at the end of the ramp), >= 4 FB edges.",
            f"- **Commit**: `{commit}` of this repository", ""]
    for name, g, rep, req in parts:
        env, rem = rep["environment"], rep["environment"].get("remote", {})
        out += [f"## {name}", "", f"Request `{req.name}` sha256 `{ru.sha256_bytes(req.read_bytes())}`; `ngspice-{env.get('engine_version')}`, job `{rem.get('job_id')}`, {rem.get('instance_type')}, {rem.get('lifecycle')}; verdict **{g['verdict']}**.", "",
                "| corner | fin (MHz) | M | A | FB edges | first window N (start-up, not graded) | CK/window | MC-high | N | expected N | result |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in g["rows"]:
            out.append("| %s | %g | %d | %d | %s | %s | %s | %s | %s | %d | %s%s |" % (r["corner"], r["fin_mhz"], r["m"], r["a"], r["fb_edges"], r["first_n"], r["ck"], r["mc_hi"],
                       r["n"], r["want"], r["status"], (": " + r["why"]) if r["why"] else ""))
        out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--part", action="append", nargs=3, metavar=("NAME", "REPORT", "REQUEST"), required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--commit", default="unknown")
    a = ap.parse_args(argv)
    rec = Path(a.out_dir) / f"{a.id}-corners.md"
    gzs = [Path(a.out_dir) / f"{a.id}-{name}-klt-report.json.gz" for name, _, _ in a.part]
    ru.ensure_new(rec, *gzs)
    raws = [Path(rep).read_bytes() for _, rep, _ in a.part]
    parts = []
    for (name, _, req), raw in zip(a.part, raws):
        r = json.loads(raw)
        parts.append((name, grade(r), r, Path(req)))
    Path(a.out_dir).mkdir(parents=True, exist_ok=True)
    for gz, raw in zip(gzs, raws):
        ru.write_report_gz(gz, raw)
    rec.write_text(render(parts, a.id, a.commit))
    print(rec, [g["verdict"] for _, g, _, _ in parts])
    return 0


if __name__ == "__main__":
    sys.exit(main())
