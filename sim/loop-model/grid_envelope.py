#!/usr/bin/env python3
"""Spec row 5 over the whole C-grid with the loop filter varied per corner (method L, issue #39).

Pure-Python model run (no ngspice). Inputs, all `klt sim` reports:
  I_cp    sim/corner-verification/cp-dc request-stage{1,2}.json: I_up and I_dn at V_out = 1.65 V
  filter  sim/corner-verification/loop-filter request-filter.json: R1, R3, C1, C2, C3 per res x cap corner x T

    grid_envelope.py --icp-stage1 R1 --icp-stage2 R2 --filter R3 --out-dir sim/loop-model/records --id ID

Grid: the 135 stage-1 points (MOS x MIM x HBT x T at 3.300 V), each at resistor corners typ, bcs and wcs
(the 135-point grid has no resistor axis), plus the 18 stage-2 supply sub-corners with the DR-004 bundle's
resistor and MIM corner. Every point runs I_up and I_dn as separate I_cp values over the spec section 3
Kvco grid. Neither the charge pump nor the filter holds an HBT, so the HBT axis repeats values.

Writes <ID>-row5-grid-inputs.json (every number the model read, with the reports' digests),
<ID>-row5-grid-envelope.json (`klt signoff` model-run envelope) and the .md record. Exit 1 on any
violation. A missing corner or value in any input report is a refusal: nothing is written.
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import envelope as env
import loop_model as lm

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
import corner_set  # noqa: E402
import ngpin  # noqa: E402
from record_util import load_report  # noqa: E402

RES = ("typ", "bcs", "wcs")
OMEGA = 2 * math.pi * 1e6


class InputError(ValueError):
    pass


def values(report, names):
    """{corner_id: {name: value}}; refuses a duplicated corner or a missing value."""
    out = {}
    for c in report["corners"]:
        cid = c["corner_id"]
        got = {m["name"]: m.get("value") for m in c.get("measurements", [])}
        missing = [n for n in names if not isinstance(got.get(n), (int, float))]
        if missing or cid in out:
            raise InputError("%s: %s" % (cid, "duplicated" if cid in out else "no value for %s" % missing))
        out[cid] = {n: float(got[n]) for n in names}
    return out


def filter_values(report):
    """{(res, mim, T): loop_model filter dict} from the element-current report (v(o) = i(source), Y = -i)."""
    names = ["%s_%s" % (e, p) for e in ("r1", "r3", "c1", "c2", "c3") for p in ("re", "im")]
    out = {}
    for cid, v in values(report, names).items():
        parts = cid.split("/")
        res, mim, t = parts[0][len("res_"):], parts[1][len("cap_"):], int(parts[-1].rstrip("C"))
        flt = {}
        for e in ("r1", "r3"):
            y = complex(-v[e + "_re"], -v[e + "_im"])
            flt[e + "_ohm"] = 1.0 / y.real
        for e in ("c1", "c2", "c3"):
            flt[e + "_f"] = -v[e + "_im"] / OMEGA
        if not all(x > 0 for x in flt.values()):
            raise InputError("%s: non-positive element value %r" % (cid, flt))
        out[(res, mim, t)] = flt
    want = {(r, m, t) for r in RES for m in corner_set.MIM for t in corner_set.TEMPS}
    if set(out) != want:
        raise InputError("filter report does not cover the res x cap x T grid")
    return out


def grid(icp1, icp2, flts):
    """[(corner_id, I_up, I_dn, filter key)] for stage 1 x RES plus stage 2. `icp*` = values() of the CP reports."""
    pts = []
    for m in corner_set.MOS:
        for c in corner_set.MIM:
            for h in corner_set.HBT:
                for t in corner_set.TEMPS:
                    i = icp1["mos_%s/novdd/%dC" % (m, t)]
                    for r in RES:
                        pts.append(("mos_%s/cap_%s/hbt_%s/%dC/3.300V/res_%s" % (m, c, h, t, r),
                                    i["iup_165"], i["idn_165"], (r, c, t)))
    for b in corner_set.BUNDLES:
        k = corner_set.BUNDLE[b]
        for v in corner_set.V_STAGE2:
            for t in corner_set.TEMPS:
                i = icp2["mos_%s/VDD=%.3f_VHI=%.3fV/%dC" % (k["mos"], v, v, t)]
                pts.append(("%s/%dC/%.3fV" % (b, t, v), i["iup_165"], i["idn_165"], (k["res"], k["mim"], t)))
    return pts


def evaluate(pts, flts, op):
    rows = []
    for cid, iup, idn, key in pts:
        flt = flts[key]
        for which, icp in (("I_up", iup), ("I_dn", idn)):
            for kvco in op.kvco_grid:
                f_c = lm.unity_gain_hz(flt, icp, kvco, op)
                pm = lm.phase_margin_deg(f_c, flt)
                v = lm.check_point(f_c, pm, op)
                rows.append({"corner_id": cid, "icp_source": which, "icp_a": icp, "kvco_hz_per_v": kvco,
                             "f_c_hz": f_c, "pm_deg": pm, "violations": v, "status": "fail" if v else "pass"})
    return rows


def _rel(p):
    try:
        return p.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for f in ("icp-stage1", "icp-stage2", "filter", "out-dir", "id"):
        ap.add_argument("--" + f, required=True)
    ap.add_argument("--commit", default="unknown")
    a = ap.parse_args(argv)
    paths = {"icp_stage1": Path(a.icp_stage1), "icp_stage2": Path(a.icp_stage2), "filter": Path(a.filter)}
    reports = {k: load_report(p) for k, p in paths.items()}
    op = lm.DEFAULT_OP
    try:
        icp1 = values(reports["icp_stage1"], ["iup_165", "idn_165"])
        icp2 = values(reports["icp_stage2"], ["iup_165", "idn_165"])
        flts = filter_values(reports["filter"])
        pts = grid(icp1, icp2, flts)
    except (InputError, KeyError) as exc:
        sys.exit("grid_envelope: unusable input: %s" % exc)
    rows = evaluate(pts, flts, op)
    b = env.binding(rows)
    bad = [r for r in rows if r["violations"]]
    verdict = "FAIL" if bad else "PASS"
    engines = [r.get("environment", {}).get("engine_version") for r in reports.values()]
    jobs = {}
    for k, r in reports.items():
        remote = r.get("environment", {}).get("remote") or {}
        jobs[k] = remote.get("job_ids") or [j for j in [remote.get("job_id")] if j]
    out = Path(a.out_dir)
    base = "%s-row5-grid" % a.id
    inp, js, md = (out / (base + s) for s in ("-inputs.json", "-envelope.json", "-envelope.md"))
    if any(p.exists() for p in (inp, js, md)):
        sys.exit("records are append-only: %s exists" % md)
    out.mkdir(parents=True, exist_ok=True)
    inp.write_text(json.dumps({
        "reports": {k: {"path": _rel(p), "sha256": _sha(p), "fleet_jobs": jobs[k],
                        "engine_version": reports[k].get("environment", {}).get("engine_version")}
                    for k, p in paths.items()},
        "icp_stage1_a": icp1, "icp_stage2_a": icp2,
        "filter": {"res_%s/cap_%s/%dC" % k: v for k, v in sorted(flts.items())}}, indent=1) + "\n")
    method = ("Method L: the linear phase-domain model of spec section 4 (sim/loop-model/loop_model.py: "
              "L(s) = I_cp Kvco Z(s) / (N s), type-II third order; f_c by bisection on |L| = 1, PM from the factor "
              "phases; N = %d, f_ref = %g MHz). Varied: I_cp (I_up and I_dn, simulated at V_out = 1.65 V, per MOS x T "
              "and supply), R1/R3/C1/C2/C3 (simulated at 1 MHz, 1.65 V bias, per res x cap x T), Kvco over the spec "
              "section 3 grid %s MHz/V. Not varied: local Kvco from the VCO's f(Vctrl) (G4, open), I_cp and filter "
              "bias against V_out, sampling, CP nonlinearity and coupling."
              % (op.n_div, op.f_ref_hz / 1e6, env._mhz(op.kvco_grid)))
    lo, hi = op.f_c_band_hz
    fc_ok = all(lo <= r["f_c_hz"] <= hi for r in rows)
    pm_ok = all(r["pm_deg"] >= op.pm_min_deg for r in rows)
    doc = {
        "schema_version": env.MODEL_RUN_SCHEMA_VERSION, "kind": "model-run",
        "status": "pass" if verdict == "PASS" else "fail", "method": method,
        "measurements": [
            {"name": "f_c_mhz", "unit": "MHz", "limits": {"min": lo / 1e6, "max": hi / 1e6},
             "status": "pass" if fc_ok else "fail", "worst_case": env._fc_worst_case(b, op)},
            {"name": "pm_deg", "unit": "deg", "limits": {"min": op.pm_min_deg}, "status": "pass" if pm_ok else "fail",
             "worst_case": {"corner_id": b["pm_min"]["corner_id"], "value": b["pm_min"]["pm_deg"],
                            "margin": b["pm_min"]["pm_deg"] - op.pm_min_deg}}],
        "corners": rows,
        "provenance": {"input": {"path": _rel(inp), "content_hash": "sha256:" + _sha(inp)}},
        "verdict": verdict, "binding": b,
    }
    js.write_text(json.dumps(doc, separators=(",", ":")) + "\n")
    icps = [r["icp_a"] * 1e6 for r in rows]
    span = {k: (min(f[k] for f in flts.values()), max(f[k] for f in flts.values()))
            for k in ("r1_ohm", "r3_ohm", "c1_f", "c2_f", "c3_f")}
    L = ["# row 5 C-grid envelope %s" % a.id, "",
         "**Simulated, method L, not measured. Spec row 5 %s: %d of %d points violate. f_c %.3f to %.3f MHz against "
         "[%g, %g]; minimum PM %.2f deg against >= %g.**" % (
             verdict, len(bad), len(rows), b["f_c_min"]["f_c_hz"] / 1e6, b["f_c_max"]["f_c_hz"] / 1e6, lo / 1e6, hi / 1e6,
             b["pm_min"]["pm_deg"], op.pm_min_deg), "",
         "- **Method**: %s No jitter, spur or noise number is produced, so there is no run length, window or estimator to state." % method,
         "- **Varied axes**: the 135 stage-1 points at 3.300 V, each at resistor corner typ, bcs and wcs (405), and the 18 "
         "stage-2 supply sub-corners with the bundle's resistor and MIM corner; 423 corners x I_up/I_dn x %d Kvco = %d points. "
         "The HBT axis changes nothing here (no HBT in the charge pump or filter)." % (len(op.kvco_grid), len(rows)),
         "- **Inputs**: I_cp %.2f to %.2f uA; R1 %.0f-%.0f ohm, C1 %.1f-%.1f pF, C2 %.2f-%.2f pF, R3 %.0f-%.0f ohm, "
         "C3 %.2f-%.2f pF. Every value and report digest is in [`%s`](%s)." % (
             min(icps), max(icps), *span["r1_ohm"], *(x * 1e12 for x in span["c1_f"]), *(x * 1e12 for x in span["c2_f"]),
             *span["r3_ohm"], *(x * 1e12 for x in span["c3_f"]), inp.name, inp.name),
         "- **Fleet jobs**: %s." % "; ".join("%s %s" % (k, ", ".join("`%s`" % j for j in v) or "-") for k, v in jobs.items()),
         "- **Simulator** (for the inputs): %s, %s." % (
             ngpin.engine(engines), ngpin.verdict(engines, source="the reports' `environment.engine_version`")),
         "- **Commit**: `%s`" % a.commit,
         "- **Envelope** (`klt signoff` model-run): [`%s`](%s)" % (js.name, js.name), "",
         "| bound | corner | I_cp | Kvco (MHz/V) | I_cp (uA) | f_c (MHz) | PM (deg) |", "|---|---|---|---|---|---|---|"]
    for label, key in (("f_c minimum", "f_c_min"), ("f_c maximum", "f_c_max"), ("PM minimum", "pm_min")):
        r = b[key]
        L.append("| %s | %s | %s | %.0f | %.2f | %.3f | %.2f |" % (
            label, r["corner_id"], r["icp_source"], r["kvco_hz_per_v"] / 1e6, r["icp_a"] * 1e6, r["f_c_hz"] / 1e6, r["pm_deg"]))
    if bad:
        L += ["", "First violations: %s" % "; ".join("%s %s Kvco %.0f: %s" % (
            r["corner_id"], r["icp_source"], r["kvco_hz_per_v"] / 1e6, ", ".join(r["violations"])) for r in bad[:10])]
    md.write_text("\n".join(L) + "\n")
    print("%s: %s" % (md, verdict))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
