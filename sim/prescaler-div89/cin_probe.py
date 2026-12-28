#!/usr/bin/env python3
"""Prescaler input-load probe against the spec section 1 tank-load budget (gate G1, issue #715).

    python3 cin_probe.py request [--check]    write cin_probe.request.json (or fail if it is stale)
    python3 cin_probe.py run -o DIR           refuse a netlist that is not the pinned one, then submit to the batch fleet
    python3 cin_probe.py record --report R --out-dir records --id ID --commit SHA [--control-note TEXT]

The circuit is `cin_probe.cir`. A record names the netlist it is about, so this probe is pinned to one:
`PINNED_SHA256`. A changed prescaler needs the pin moved by hand, and a new record.
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import corner_set  # noqa: E402  (the spec C-grid, defined once in sim/corner_set.py)
import ngpin  # noqa: E402
import record_util as ru  # noqa: E402

ROOT = HERE.parents[1]
NETLIST = ROOT / "design/netlist/prescaler.spice"
PINNED_SHA256 = "0df864b9aaf745fb31226e645bb1fe47f688fca037968953dbc98f7ab7f9af80"
REQUEST = HERE / "cin_probe.request.json"
FREQS = (("ac5p0", 5.0e9), ("ac5p5", 5.5e9))
SUPPLIES = (2.97, 3.3, 3.63)
CONTROL_F = 1e-15          # positive control: differential capacitor across INP/INN
CONTROL_TOL_F = 0.01e-15   # the reading must rise by CONTROL_F within this
# The DC point converges only by dynamic gmin stepping: the nominal unit takes 87 s on an idle host. One job runs its
# units serially, so UNITS_PER_JOB * UNIT_TIMEOUT_S plus boot overhead must stay under JOB_TIMEOUT_S.
UNIT_TIMEOUT_S = 600
UNITS_PER_JOB = 4
CONCURRENT_JOBS = 14
JOB_TIMEOUT_S = 3600
BUDGET_F = 2.1e-15         # spec/target-spec.md section 1; graded at 5.0 GHz, 5.5 GHz reported alongside
# Nominal (TYP, 27 C, 3.3 V) readings of earlier netlists, fF at (5.0, 5.5) GHz, with their resistor models.
EARLIER = (("`334d242e` (ideal resistors)", 1.837, 1.950),
           ("8.0 um latch variant (PDK resistors)", 1.8854, 1.9948),
           ("PDK resistors before the 8.0 um resize", 1.8878, 1.9970))


def request():
    def m(name, expr, unit):
        return {"name": name, "expr": expr, "unit": unit}

    steps = [{"name": "op", "analysis": {"kind": "op", "args": ""},
              "measurements": [m("i_vdd", "-i(vdd)", "A")]}]
    for name, f in FREQS:
        # current into INP and out of INN per 1 V differential; the spec's probe reads the INP side
        steps.append({"name": name, "analysis": {"kind": "ac", "args": "lin 1 %g %g" % (f, f)},
                      "measurements": [m("bp", "imag(-i(vip))[0]", "S"), m("gp", "real(-i(vip))[0]", "S"),
                                       m("bn", "imag(i(vin))[0]", "S"), m("gn", "real(i(vin))[0]", "S")]})
    rows = [(v, c) for v in SUPPLIES for c in (0, CONTROL_F)]
    return {
        "netlist": "cin_probe.cir",
        "engine": "ngspice",
        "models": {"pdk": "ihp-sg13g2"},
        "analysis_steps": steps,
        "corners": {
            "process": [{"name": b, "sections": corner_set.bundle_sections(b, ("hbt", "res"))} for b in corner_set.BUNDLES],
            "temperature_c": list(corner_set.TEMPS),
            "params": {"vddv": [v for v, _ in rows], "cctl": [c for _, c in rows]},
        },
        "batch": {"max_units_per_job": UNITS_PER_JOB, "max_concurrent_jobs": CONCURRENT_JOBS,
                  "job_timeout_s": JOB_TIMEOUT_S},
        "options": {"timeout_s": UNIT_TIMEOUT_S,
                    "stage_model_inputs": True, "ngspice_init": ["set ngbehavior=hsa", "set numdgt=12"],
                    "osdi_preload": ["$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/r3_cmc.osdi"]},
    }


def request_text():
    return json.dumps(request(), indent=2) + "\n"


def check_netlist(path=NETLIST):
    got = ru.sha(path)
    if got != PINNED_SHA256:
        raise SystemExit("netlist %s has sha256 %s, not the pinned %s: stopping" % (path, got, PINNED_SHA256))


def run(outdir):
    check_netlist()
    out = Path(outdir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    return subprocess.call(["klt", "sim", "--backend", "batch", "--wait-for-capacity", "600", "--format", "json",
                            "-o", str(out), "--report-out", str(out / "report.json"), REQUEST.name], cwd=HERE,
                           stdout=subprocess.DEVNULL)


def _values(corner):
    return {m["name"]: ru.num(m.get("value")) for m in corner.get("measurements") or []}


def read_corner(c):
    """One report unit: capacitance (F) and conductance (S) at each frequency from each pin, or `ok` False."""
    v = _values(c)
    r = {"process": c.get("process"), "temperature_c": c.get("temperature_c"),
         "vddv": ru.num((c.get("params") or {}).get("vddv")), "cctl": ru.num((c.get("params") or {}).get("cctl")),
         "status": c.get("status"),
         "i_vdd": v.get("op.i_vdd"),
         "diagnostics": [d.get("code") for d in c.get("diagnostics") or []]}
    ok = c.get("status") == "pass" and r["i_vdd"] is not None and r["i_vdd"] > 0
    inductive = []
    for name, f in FREQS:
        for side in "pn":
            b, g = v.get("%s.b%s" % (name, side)), v.get("%s.g%s" % (name, side))
            ok = ok and b is not None and g is not None
            if b is not None and b <= 0:
                inductive.append("%s %s pin" % (name, side))
            r[name + "_c" + side] = None if b is None else b / (2 * math.pi * f)
            r[name + "_g" + side] = g
    r["reason"] = "susceptance not positive (input not capacitive) at %s" % ", ".join(inductive) if inductive else ""
    r["ok"] = ok and not inductive
    return r


def grade(report):
    """(rows, control_rows, verdicts). A row is one (process, T, supply) corner with the graded probe (cctl = 0)
    and the control's rise; a corner that is missing or has no valid operating point is ungraded."""
    units = {}
    for c in report.get("corners") or []:
        r = read_corner(c)
        if r["vddv"] is None or r["cctl"] is None:
            continue  # a null fleet slot names no corner, so that corner stays missing
        units[(r["process"], r["temperature_c"], r["vddv"], r["cctl"] > 0)] = r
    rows = []
    for p in corner_set.BUNDLES:
        for t in corner_set.TEMPS:
            for v in SUPPLIES:
                base, ctl = units.get((p, t, v, False)), units.get((p, t, v, True))
                row = {"process": p, "temperature_c": t, "vddv": v, "ok": bool(base and base["ok"]), "unit": base,
                       "control": None}
                if row["ok"] and ctl and ctl["ok"]:
                    row["control"] = [ctl[n + "_c" + s] - base[n + "_c" + s] for n, _ in FREQS for s in "pn"]
                for n, _ in FREQS:  # graded on the larger of the two pins' readings
                    row[n] = max(base[n + "_cp"], base[n + "_cn"]) if row["ok"] else None
                rows.append(row)
    budget = {n: ru.verdict(("FAIL" if r[n] > BUDGET_F else "PASS") if r["ok"] else "INCOMPLETE" for r in rows)
              for n, _ in FREQS}
    control = ru.verdict("INCOMPLETE" if r["control"] is None
                         else ("PASS" if all(abs(d - CONTROL_F) <= CONTROL_TOL_F for d in r["control"]) else "FAIL")
                         for r in rows)
    return rows, {"budget": budget, "control": control}


def _ff(x, fmt="%.4f"):
    return "n/a" if x is None else fmt % (x * 1e15)


def _us(x):
    return "n/a" if x is None else "%.2f" % (x * 1e6)


def render(report, rec_id, commit, report_name, report_sha, request_sha, control_note=""):
    env = report.get("environment") or {}
    sha = ru.closure_sha(env, "prescaler.spice")
    if sha != PINNED_SHA256:
        raise SystemExit("report ran netlist sha256 %s, not the pinned %s: stopping" % (sha, PINNED_SHA256))
    rows, v = grade(report)
    graded = [r for r in rows if r["ok"]]
    out = ["# prescaler-div89 input load %s" % rec_id, ""]
    worst = {}
    if graded:
        for n, _ in FREQS:
            worst[n] = max(graded, key=lambda r: r[n])
    res = "%d of %d corners graded" % (len(graded), len(rows))
    for n, f in FREQS:
        if n in worst:
            w = worst[n]
            res += "; at %.1f GHz worst %s fF (%s / %g C / %.3f V): %s against %.1f fF, %d corner(s) above, %s fF left for routing" % (
                f / 1e9, _ff(w[n]), w["process"], w["temperature_c"], w["vddv"], v["budget"][n], BUDGET_F * 1e15,
                sum(r[n] > BUDGET_F for r in graded), _ff(BUDGET_F - w[n]))
    out += ["**Result (simulated, not measured; device only, no routing): %s. The spec grades 5.0 GHz: %s. Positive control: %s.**" % (
        res, v["budget"]["ac5p0"], v["control"]), ""]
    rem = env.get("remote") or {}
    out += [
        "- **Netlist**: `design/netlist/prescaler.spice` sha256 `%s` (from the report's `netlist_closure`; `cin_probe.py run` refuses any other)." % sha,
        "- **Method**: `klt sim` AC small signal about the DC operating point (`cin_probe.cir`): 1 V differential, 0.5 V per side, on INP/INN; input DC level = supply; MC low; IREF = 50 uA ideal. Y = current per 1 V differential, C = Im(Y)/(2 pi f), G = Re(Y). Both pins are read (`p`: into INP, the earlier records' definition; `n`: out of INN); C is graded on the larger. PDK rppd resistors (r3_cmc OSDI) in the HBT corner's section (SLOW = hbt_wcs + res_wcs, TYP = hbt_typ + res_typ, FAST = hbt_bcs + res_bcs).",
        "- **Corners**: SLOW/TYP/FAST x -40/27/125 C x 2.97/3.30/3.63 V (the netlist holds only HBTs and resistors, so the spec's MOS and MIM axes do not apply).",
        "- **Valid operating point**: the unit ran to `pass`, supply current positive, every reading finite and every susceptance positive. Anything else is ungraded. The prescaler is unclocked, so the state is whichever one the DC solver finds; switching and large-signal loading are not covered.",
        "- **Simulator**: %s on the Spot batch fleet (%s), %s. Job(s) %s." % (
            ngpin.engine(env.get("engine_version")), rem.get("instance_type"), ngpin.verdict(env.get("engine_version")),
            ", ".join("`%s`" % j for j in ru.job_ids(report)) or "none recorded"),
        "- **Request / report**: `cin_probe.request.json` sha256 `%s`; report [`%s`](%s) sha256 `%s`." % (request_sha, report_name, report_name, report_sha),
        "- **Commit**: `%s` of this repository." % commit,
        "- **Jitter / phase-noise numbers**: none.",
        "", "## Corners", "",
        "C in fF, G in uS (equivalent shunt conductance, differential; negative means the port returns power to the tank). I = DC supply current. Control = rise of C with a 1 fF capacitor added (min..max over both pins and frequencies).", "",
        "| process | T (C) | VDD (V) | C 5.0 p | C 5.0 n | G 5.0 p | G 5.0 n | C 5.5 p | C 5.5 n | G 5.5 p | G 5.5 n | I (mA) | control (fF) | 5.0 GHz vs 2.1 fF |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        head = "| %s | %g | %.3f " % (r["process"], r["temperature_c"], r["vddv"])
        if not r["ok"]:
            u = r["unit"]
            why = "no unit in the report" if u is None else "status %s %s" % (u["status"], u["reason"] or ",".join(filter(None, u["diagnostics"])))
            out.append(head + "|" + " n/a |" * 10 + " UNGRADED: %s |" % why)
            continue
        u = r["unit"]
        cells = []
        for n, _ in FREQS:
            cells += [_ff(u[n + "_cp"]), _ff(u[n + "_cn"]), _us(u[n + "_gp"]), _us(u[n + "_gn"])]
        ctl = "n/a" if r["control"] is None else "%s..%s" % (_ff(min(r["control"])), _ff(max(r["control"])))
        out.append(head + "| %s | %.3f | %s | %s |" % (" | ".join(cells), u["i_vdd"] * 1e3, ctl, "FAIL" if r["ac5p0"] > BUDGET_F else "pass"))
    diag = sorted({d for r in rows if r["unit"] for d in r["unit"]["diagnostics"] if d})
    out += ["", "Diagnostics on graded-probe units: %s." % (", ".join("`%s` (%d)" % (d, sum(d in r["unit"]["diagnostics"] for r in rows if r["unit"])) for d in diag) or "none")]
    nom = next((r for r in rows if (r["process"], r["temperature_c"], r["vddv"]) == ("TYP", 27, 3.3) and r["ok"]), None)
    out += ["", "## Nominal comparison (TYP, 27 C, 3.3 V, INP side)", ""]
    if nom:
        c0, c1 = nom["unit"]["ac5p0_cp"], nom["unit"]["ac5p5_cp"]
        out += ["| netlist | C 5.0 GHz (fF) | C 5.5 GHz (fF) | this run minus it (fF) |", "|---|---|---|---|",
                "| this run, `%s` | %s | %s | - |" % (sha[:8], _ff(c0), _ff(c1))]
        out += ["| %s | %.4f | %.4f | %+.4f / %+.4f |" % (name, a, b, c0 * 1e15 - a, c1 * 1e15 - b) for name, a, b in EARLIER]
        out += ["", "The 1.837 fF reading used ideal resistors and the 1.8854 fF reading used PDK resistors, so the gap between those two is partly a model change, not a circuit change (`20261110-182-cml-dff-latch-resize.md`). The earlier runs used ngspice 46."]
    else:
        out += ["The nominal corner is ungraded."]
    out += ["", "## Controls", "",
            "- **Positive**: every corner was run twice, without and with %g fF across INP/INN; the reading must rise by %g fF within +-%g fF: **%s**." % (
                CONTROL_F * 1e15, CONTROL_F * 1e15, CONTROL_TOL_F * 1e15, v["control"]),
            "- **Negative**: `cin_probe.py run` and `record` stop on a netlist whose sha256 is not the pinned one (`test_cin_probe.py`).%s" % ((" " + control_note) if control_note else "")]
    out += ["", "## Not covered", "",
            "Routing capacitance on the tank node (#41; no estimate is added here), the VCO swing and startup re-check (G2), a second tap or buffer (DR-006), large-signal loading while the divider switches, and noise."]
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("request").add_argument("--check", action="store_true")
    sub.add_parser("run").add_argument("-o", "--outdir", required=True)
    rec = sub.add_parser("record")
    for a in ("--report", "--out-dir", "--id", "--commit"):
        rec.add_argument(a, required=True)
    rec.add_argument("--control-note", default="")
    a = ap.parse_args(argv)
    if a.cmd == "request":
        docs = {REQUEST: request_text()}
        return (ru.check_generated(docs, ROOT, "python3 sim/prescaler-div89/cin_probe.py request") if a.check
                else ru.write_generated(docs, ROOT))
    if a.cmd == "run":
        return run(a.outdir)
    raw = Path(a.report).read_bytes()
    out = Path(a.out_dir)
    path, name = out / ("%s.md" % a.id), "%s-report.json.gz" % a.id
    ru.ensure_new(path, out / name)
    report = json.loads(raw)
    # render first: a report about another netlist leaves nothing behind
    text = render(report, a.id, a.commit, name, "@@GZ@@", ru.sha(REQUEST), a.control_note)
    out.mkdir(parents=True, exist_ok=True)
    ru.write_report_gz(out / name, raw)
    path.write_text(text.replace("@@GZ@@", ru.sha(out / name)))
    print("record:", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
