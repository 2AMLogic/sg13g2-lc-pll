#!/usr/bin/env python3
"""Render the dated sim/cp-mc record (markdown, stdout) from the klt sim reports and klt yield JSON (stdlib only)."""
import argparse, json, re, collections, os, sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import ngpin  # noqa: E402  (the simulator pin check, computed once in sim/ngpin.py)

def ci(m, k="empirical"):
    y = m["yield"][k]; c = y["confidence_interval"]
    return "%.4f [%.4f, %.4f]" % (y["estimate"], c["low"], c["high"])

def maxima(d):
    return ", ".join("%g %s" % (x, u) for x, u in sorted({(m["limits"]["max"], m.get("unit", "")) for m in d.values()}))

def render(nom, yt_doc, yf_doc, *, run_id, commit, pdk_tag, host, klt, n, n_control, seed):
    """The record as markdown: `nom` is the `klt sim` report, `yt_doc` / `yf_doc` the `klt yield` reports against the
    target and the fallback limits, and the keyword arguments the run's metadata."""
    yt = {m["name"]: m for m in yt_doc["measurements"]}
    yf = {m["name"]: m for m in yf_doc["measurements"]}
    env = nom["environment"]

    # per originating corner: sample count, max value, and count over the target limit
    percorner = collections.defaultdict(lambda: collections.defaultdict(list))
    for c in nom["corners"]:
        cid = re.sub(r"/mc\d+$", "", c["corner_id"])
        for m in c["measurements"]:
            if m["name"] in yt and m.get("value") is not None:
                percorner[m["name"]][cid].append(m["value"])
    names = sorted(yt, key=lambda s: (s[:2] != "mm", s))
    ncorner = len(percorner[names[0]])
    bad = [name for name in names if yt[name]["status"] != "pass"]
    out = []
    out.append("# cp-mc run %s\n" % run_id)
    out.append("**Result (simulated, not measured; Monte Carlo of per-instance device mismatch only).** Pooled over the %d-corner grid at %d samples per corner, `klt yield` status against the row-7 / row-9 **target** limits is `%s`; per-measurement numbers are in the tables. **Spec row 7 is NOT closed:** V_hi,req is unresolved (gate G4), so the upper compliance edge is not pinned; the V_out points below are probes, not the requirement. **Spec row 9 is NOT closed:** only the CP-mismatch to reference-ripple contribution is covered here, not the locked-loop spur (method T).\n"
               % (ncorner, n, "fail" if bad else "pass"))
    out.append("- **Method**: `klt sim` Monte Carlo (`vary: mismatch`, seed %d, n = %d per corner, %d corners), `ngspice` `op` steps on ONE instance of `cp` (design/netlist/cp.spice, drift-checked against design/cp.sch), per sample UP-on/DN-off then DN-on/UP-off at each V_out, so I_up and I_dn share one mismatch draw. mismatch %% = |I_up - I_dn| / 200 uA x 100 (static DC; no switching, charge sharing or pulse-width effect). Ripple vr = 2 |I_up - I_dn| (t_rst/T_ref = 0.1, a stated DR-001 allowance, not derived) |Z_filter(50 MHz)| (83.10 ohm from sim/loop-model/loop-filter.json, unloaded R3-C3 pole included): first-harmonic ripple from the mismatch only. Spur in dBc is not computed here." % (seed, n, ncorner))
    out.append("- **Estimator**: `klt yield` (%s), Clopper-Pearson empirical yield, 95 %% confidence; limits `sim/cp-mc/limits-target.json` (maximum recorded per measurement: %s) and `limits-fallback.json` (%s). `target_yield` 0.9973 (3 sigma) is **this campaign's choice; the ratified spec states no yield target.**" % (klt, maxima(yt), maxima(yf)))
    out.append("- **Pooling caveat**: the estimate pools all %d corners with equal weight, a worst-case envelope and not one distribution (klt yield warns of this); the per-corner table gives the worst single corner." % ncorner)
    out.append("- **Corners**: MOS {tt,ss,ff,sf,fs} x T {-40,27,125} C at 3.300 V (15) + {SLOW=ss, TYP=tt, FAST=ff} x {2.970, 3.630} V x T (18) = 33; every point uses the `mos_*_mismatch` section of cornerMOShv.lib. The CP has no MIM or HBT, so those stage-1 axes do not apply. Stage 3 (405-point cross) not run.")
    out.append("- **Negative control**: same grid and seed, n = %d per corner, up-leg mirror+cascode widened 3.8u->4.6u (about +20 %% I_up; the skew of scripts/test-cp-dc-negative.sh); `klt yield-samples` derives the control from the two unedited reports." % n_control)
    out.append("- **Backend**: batch fleet. sharded into batch jobs of at most 696 units (job ids in the `klt sim` stderr files beside this record; the fleet launched them over several `--resume` passes because of capacity limits); engine %s on `%s`, %s (`scripts/lib-pdk.sh` applies the same check to the local binary). A 2-sample batch probe reproduced the local values bit for bit." % (ngpin.engine(env.get("engine_version")), env.get("engine_host"), ngpin.verdict(env.get("engine_version"))))
    out.append("- **PDK**: IHP-Open-PDK %s, libraries staged to the worker (`options.stage_model_inputs`); psp103.osdi from the pinned PDK. Note sim/pins.json hashes cornerMOShv.lib but not its `sg13g2_moshv_*mismatch.lib` includes; the staged-input sha256s are in the nominal report's `environment.staged_model_inputs`." % pdk_tag)
    out.append("- **Commit**: `%s` (the tree was uncommitted when this ran: the bench files were new); **Host**: %s; run id %s\n" % (commit, host, run_id))
    out.append("## Pooled yield, target limits (spec rows 7 and 9; per-measurement maximum as recorded in the target yield report)\n")
    out.append("| measurement | n | mean | sigma | max | yield (empirical, 95 % CI) | yield, fallback limit | sample size | negative control |")
    out.append("|---|---|---|---|---|---|---|---|---|")
    for name in names:
        m = yt[name]; d = m["distribution"]; nc = m.get("negative_control") or {}
        out.append("| %s (%s) | %d | %.4g | %.3g | %.4g | %s | %s | %s | %s |" % (name, m.get("unit", ""), m["n"], d["mean"], d["stddev"], d["max"], ci(m), ci(yf[name]), m["sample_size"]["verdict"], nc.get("verdict")))
    out.append("\n## Worst single corner (per originating corner, %d samples each)\n" % n)
    out.append("| measurement | limit | worst corner by max | max there | corners with any sample over limit | worst failure count |")
    out.append("|---|---|---|---|---|---|")
    for name in names:
        lim = yt[name]["limits"]["max"]; pc = percorner[name]
        wc = max(pc, key=lambda c: max(pc[c]))
        over = {c: sum(v > lim for v in vs) for c, vs in pc.items()}
        anyover = [c for c, k in over.items() if k]
        out.append("| %s | %g | %s | %.4g | %d of %d | %d of %d |" % (name, lim, wc, max(pc[wc]), len(anyover), len(pc), max(over.values()), n))
    out.append("\n## Warnings from klt yield (target limits)\n")
    out.extend("- " + w for w in yt_doc.get("warnings", []) if "declares no spec limits" not in w)
    out.append("\nFiles beside this record: the two requests, `-yield-target.json`, `-yield-fallback.json`, `-yield-target.txt`, and the `klt sim` stderr of each job.")
    return "\n".join(out) + "\n"

def main(argv=None):
    ap = argparse.ArgumentParser()
    for a in ("nominal", "yield_target", "yield_fallback"):
        ap.add_argument(a)
    for a in ("id", "commit", "pdk_tag", "host", "klt"):
        ap.add_argument("--" + a.replace("_", "-"), required=True)
    for a in ("n", "n_control", "seed"):
        ap.add_argument("--" + a.replace("_", "-"), required=True, type=int)
    a = ap.parse_args(argv)
    docs = []
    for p in (a.nominal, a.yield_target, a.yield_fallback):
        with open(p) as fh:
            docs.append(json.load(fh))
    sys.stdout.write(render(*docs, run_id=a.id, commit=a.commit, pdk_tag=a.pdk_tag, host=a.host, klt=a.klt,
                            n=a.n, n_control=a.n_control, seed=a.seed))

if __name__ == "__main__":
    main()
