#!/usr/bin/env python3
"""The PFD charge-vs-delay bench per corner (issue #519): the report parser, the grader, the record
writer and the charge-balance inputs file of the DR-007 section 3 conversion. Stdlib only; run it
with `python3 -I`.

The deck is `sim/pfd/pfd_sweep.spice.tmpl`'s (the pinned `sg13g2-pll` PFD driving `design/cp.spice`
held at V_ctrl, REF a 50 MHz clock, FB delayed by phi_k in cycle k), run once per corner through
`klt sim` from the request `sim/pfd/gen_pfd_corner_request.py` writes. Every swept cycle comes home
as one `.meas AVG i(VO)` over its charge window (Q_k = AVG x window) and the UP and DN outputs as
two VDD/2 crossing series. Per corner this tool reads, next to each other and in the record:

    tau_0     the charge-balance offset: the REF-FB delay at which the pump's charge per reference
              cycle is zero, i.e. the first sign change of Q(phi) in increasing phi, interpolated
              linearly between the two swept points that bracket it (the nominal script's phi0)
    I_eff     dQ/dtau at tau_0 by the central difference DR-007 section 3 defines:
              (Q_hi - Q_lo) / (phi_hi - phi_lo) over the bracket, in A
    durations the UP-only, DN-only, both-on (overlap) and both-dumped intervals of the two
              bracketing cycles from their pulse edges at VDD/2, each counts once and together
              one T_ref, and their linear interpolation to tau_0

    python3 -I sim/pfd/pfd_balance.py grade   --report REPORT.json[.gz] [--request REQUEST.json]
    python3 -I sim/pfd/pfd_balance.py record  --dir RUN_DIR --id ID --stage debug|1|2 --commit C --out RECORD.md
    python3 -I sim/pfd/pfd_balance.py inputs  --report REPORT.json[.gz] --pump-noise-report REPORT.json[.gz] --out INPUTS.json
    python3 -I sim/pfd/pfd_balance.py nominal --data pfd.data --curve curve.txt --sched sched.txt --out BALANCE.json
"""
import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
ROOT = SIM.parent
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(SIM / "pump-noise"))
sys.path.insert(0, str(HERE))
import ngpin  # noqa: E402  (the simulator pin check, computed from the report and sim/pins.json)
import record_util as ru  # noqa: E402  (append-only guard, deterministic report archive)
import pump_noise as pn  # noqa: E402  (the shared klt report provenance readers: load_report, job_ids, pins)
import gen_pfd_corner_request as gen  # noqa: E402  (the one schedule, its windows and the request)

T_REF_S = gen.T_PS * 1e-12
WARMUP = gen.WARMUP
DURATIONS = ("both_s", "up_s", "dn_s", "off_s")    # sim/pump-noise's inputs-file keys
DURATION_SUM_REL_TOL = 1e-3                         # the tolerance pump_noise.load_inputs applies
ICP_NOM_A = gen.ICP_NOM_UA * 1e-6
I_EFF_MIN_A, I_EFF_MAX_A = 0.2 * ICP_NOM_A, 2.0 * ICP_NOM_A   # a slope outside 0.2-2 x I_cp,nom is not a detector gain
MONO_TOL_C = 0.5e-15                                # the nominal script's monotonicity tolerance, 0.5 fC
MONO_SPAN_PS = 100                                  # ... checked over +-100 ps around tau_0, the bracket's neighbourhood: the nominal script's
                                                    # whole-curve check is a separate grade, and near aligned edges (|phi| < 250 ps) its solver
                                                    # noise reaches -2.3 fC per step at -40 C, 700 ps or more from every tau_0 read
PFD_NETLIST = ".fetched/sg13g2-pll/design/netlist/pfd.spice"
CP_NETLIST = "design/netlist/cp.spice"                  # repo-relative, as `netlist_closure` records it (gen's is deck-relative)
DR = "DR-007 section 3"
# DR-007 section 3's illustration, from the committed nominal sweep sim/pfd/records/20261124-174920-c7e5a6b-dirty.md:
ILLUSTRATION = {"i_eff_ua": 183.0, "tau0_ps": 945.0, "bracket_ps": (940, 950), "q0_fc": -162.5, "slope_ua": 190.1}
COMMIT_TOL = {"tau0_ps": 10.0, "i_eff_rel": 0.05}   # the debug-corner comparison tolerance (one phase step; 5 %)


# ---------------------------------------------------------------------------------------------- crossings
def crossings_from_samples(t, y, level):
    """([times], ['rise'|'fall']) of a sampled waveform at LEVEL, by the edge finder `klt sim`'s
    `crossings` uses: linear interpolation between the two bracketing samples; a rising crossing
    is y0 < level <= y1, a falling one y0 > level >= y1, so a sample exactly on the level counts
    once and a signal that starts above the level has no crossing at t = 0."""
    times, edges = [], []
    for i in range(1, len(t)):
        y0, y1 = y[i - 1], y[i]
        if y0 < level <= y1 or y0 > level >= y1:
            times.append(t[i - 1] + (level - y0) * (t[i] - t[i - 1]) / (y1 - y0))
            edges.append("rise" if y1 > y0 else "fall")
    return times, edges


def pulse_intervals(times, edges, w0, w1):
    """The on-intervals [(rise, fall)] of one signal inside the window [w0, w1), in time order,
    and the number of edges that do not pair (a second rise before the fall, a fall without a
    rise): a pulse train with none has exactly one interval per pulse."""
    iv, bad, start = [], 0, None
    for t, e in zip(times, edges):
        if not (w0 <= t < w1):
            continue
        if e == "rise":
            if start is None:
                start = t
            else:
                bad += 1
        elif start is not None:
            iv.append((start, t))
            start = None
        else:
            bad += 1
    if start is not None:
        bad += 1
    return iv, bad


def _union_len(iv):
    total, cur0, cur1 = 0.0, None, None
    for a, b in sorted(iv):
        if cur0 is None:
            cur0, cur1 = a, b
        elif a > cur1:
            total += cur1 - cur0
            cur0, cur1 = a, b
        else:
            cur1 = max(cur1, b)
    return total + (0.0 if cur0 is None else cur1 - cur0)


def _overlap_len(a, b):
    """Total length of the intersection of two unions of intervals."""
    total = 0.0
    for a0, a1 in a:
        for b0, b1 in b:
            total += max(0.0, min(a1, b1) - max(a0, b0))
    return total


def state_durations(up_iv, dn_iv, t_ref=T_REF_S):
    """{both_s, up_s, dn_s, off_s}: the both-on overlap, the UP-only and DN-only intervals and
    the rest of the reference period (both tails dumped). Each counts once; the sum is t_ref."""
    both = _overlap_len(up_iv, dn_iv)
    up = _union_len(up_iv)
    dn = _union_len(dn_iv)
    return {"both_s": both, "up_s": up - both, "dn_s": dn - both, "off_s": t_ref - (up + dn - both)}


# ---------------------------------------------------------------------------------------------- parser
def _num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _supply(corner, name):
    for k, v in (corner.get("supply_v") or {}).items():
        if str(k).lower() == name.lower():
            return _num(v)
    return None


def _closure_sha(env, suffix):
    for e in env.get("netlist_closure") or []:
        if str(e.get("path") or "").endswith(suffix) and e.get("sha256"):
            return e["sha256"]
    return None


def parse_corner(c, sched):
    """One report corner as the grader and the record see it: the per-cycle charge, the UP and DN
    pulse edges per cycle and the four durations, per swept cycle. Missing readings are None."""
    m = {x["name"]: x for x in c.get("measurements") or []}
    w0 = gen.window_start_ps(sched)
    w1 = gen.window_end_ps(sched)
    x = {}
    for name in ("x_up", "x_dn"):
        e = m.get(name) or {}
        x[name] = {"status": e.get("status"), "truncated": bool((e.get("crossings") or {}).get("truncated")),
                   "level": _num((e.get("crossings") or {}).get("level")),
                   "times": [v for v in (e.get("crossings") or {}).get("times") or [] if isinstance(v, (int, float)) and not isinstance(v, bool)],
                   "edges": list((e.get("crossings") or {}).get("edges") or [])}
    rows = []
    for k, phi, t_ref, t_fb in sched[WARMUP:]:
        a, b = w0[k] * 1e-12, w1[k] * 1e-12
        avg = _num((m.get("q%d" % k) or {}).get("value"))
        up_iv, up_bad = pulse_intervals(x["x_up"]["times"], x["x_up"]["edges"], a, b)
        dn_iv, dn_bad = pulse_intervals(x["x_dn"]["times"], x["x_dn"]["edges"], a, b)
        rows.append({"k": k, "phi_ps": phi, "t_ref_s": t_ref * 1e-12, "t_fb_s": t_fb * 1e-12,
                     "window_s": (a, b), "avg_a": avg, "q_c": None if avg is None else avg * (b - a),
                     "up_iv": up_iv, "dn_iv": dn_iv, "bad_edges": up_bad + dn_bad,
                     "dur": state_durations(up_iv, dn_iv)})
    return {
        "corner_id": c.get("corner_id", "?"), "process": c.get("process"), "sections": [],
        "temperature_c": _num(c.get("temperature_c")), "supply_v": dict(c.get("supply_v") or {}),
        "vctrl_v": _supply(c, "VO"), "variant": c.get("variant"), "status": c.get("status"),
        "runtime_s": _num(c.get("runtime_s")),
        "diagnostics": [{"severity": d.get("severity"), "code": d.get("code"), "message": d.get("message")}
                        for d in c.get("diagnostics") or [] if isinstance(d, dict)],
        "x": x, "rows": rows,
    }


def _fleet(rem):
    """`environment.remote.fleet[]` without its null slots (a shard the fleet never launched, or
    lost, is a null entry at its own index; klt sim.md 'Fleet sharding')."""
    return [f for f in (rem.get("fleet") or []) if isinstance(f, dict)]


def job_ids(rep):
    """The fleet job ids a report records, null-safe: `remote.job_id`, or every launched shard's."""
    rem = (rep.get("environment") or {}).get("remote") or {}
    if not isinstance(rem, dict):
        return []
    ids = [f.get("job_id") for f in _fleet(rem) if f.get("job_id")]
    ids += [rem.get("job_id")] if rem.get("job_id") else []
    return list(dict.fromkeys(ids))


def parse_report(rep, request=None):
    """The run-level provenance of a report and its corners, parsed."""
    env = rep.get("environment") or {}
    prov = rep.get("provenance") or {}
    rem = env.get("remote") or {}
    if not isinstance(rem, dict):
        rem = {}
    fleet = _fleet(rem)
    backend = env.get("backend")
    if isinstance(backend, dict):
        backend = backend.get("resolved")
    sched = gen.phase_schedule()
    run = {
        "schema_version": rep.get("schema_version"), "status": rep.get("status"), "corner_count": rep.get("corner_count"),
        "job_ids": job_ids(rep), "backend": backend or ("batch" if rem else None),
        "engine_version": env.get("engine_version"), "engine_host": env.get("engine_host"),
        "runner_klt_version": rem.get("runner_klt_version") or next((f.get("runner_klt_version") for f in fleet if f.get("runner_klt_version")), None),
        "client_klt_version": rem.get("client_klt_version") or prov.get("klt_version"),
        "instance_type": rem.get("instance_type") or ", ".join(str(f.get("instance_type")) for f in fleet if f.get("instance_type")) or None,
        "netlist_sha256": env.get("netlist_sha256"), "pfd_sha256": _closure_sha(env, PFD_NETLIST),
        "cp_sha256": _closure_sha(env, CP_NETLIST), "models_lib_sha256": env.get("models_lib_sha256"),
        "pins_used": pn.pins_used(rep), "pin_mismatches": pn.pin_mismatches(rep),
    }
    secs = pn.sections_map(request)
    run["corners"] = []
    for c in rep.get("corners") or []:
        pc = parse_corner(c, sched)
        pc["sections"] = pn._sections(secs, pc["process"])
        pc["pfd_sha256"], pc["cp_sha256"] = run["pfd_sha256"], run["cp_sha256"]
        run["corners"].append(pc)
    return run


# ---------------------------------------------------------------------------------------------- derived numbers
def charge_balance(rows):
    """The balance point of one corner's swept curve (rows in schedule order, phi increasing):
    the bracketing cycles, tau_0, I_eff and the durations at tau_0, or None when Q has no sign
    change. tau_0 is the first sign change of Q interpolated linearly (the nominal script's phi0);
    I_eff is the central difference of Q across that bracket (DR-007 section 3); the durations at
    tau_0 are the linear interpolation of the two bracketing cycles' durations to tau_0."""
    for i in range(1, len(rows)):
        lo, hi = rows[i - 1], rows[i]
        if lo["q_c"] is None or hi["q_c"] is None:
            continue
        if lo["q_c"] < 0.0 <= hi["q_c"]:
            dphi = hi["phi_ps"] - lo["phi_ps"]
            f = (0.0 - lo["q_c"]) / (hi["q_c"] - lo["q_c"])
            tau0 = lo["phi_ps"] + f * dphi
            dur = {key: lo["dur"][key] + f * (hi["dur"][key] - lo["dur"][key]) for key in DURATIONS}
            return {"lo": lo, "hi": hi, "frac": f, "tau0_ps": tau0, "i_eff_a": (hi["q_c"] - lo["q_c"]) / (dphi * 1e-12), "dur": dur}
    return None


def linear_region(rows, lo_ps=3000, hi_ps=8000):
    """The nominal record's 'Linear region' line: least squares of Q over phi 3 to 8 ns."""
    pts = [(r["phi_ps"], r["q_c"]) for r in rows if r["q_c"] is not None and lo_ps <= r["phi_ps"] <= hi_ps]
    n = len(pts)
    if n < 2:
        return None
    sx = sum(p for p, _ in pts); sy = sum(q for _, q in pts)
    sxx = sum(p * p for p, _ in pts); sxy = sum(p * q for p, q in pts)
    slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    return {"slope_a": slope / 1e-12, "intercept_c": (sy - slope * sx) / n, "n": n}


def monotone_near(rows, bal):
    """Worst step of Q between consecutive swept points within +-MONO_SPAN_PS of tau_0 (C); None
    without a balance. Around the bracket every corner reads about +1.8 fC per 10 ps (its I_eff);
    the aligned-edge region near phi = 0 is outside the window."""
    if bal is None:
        return None
    pts = [r["q_c"] for r in rows if r["q_c"] is not None and abs(r["phi_ps"] - bal["tau0_ps"]) <= MONO_SPAN_PS]
    steps = [b - a for a, b in zip(pts, pts[1:])]
    return min(steps) if steps else None


# ---------------------------------------------------------------------------------------------- grader
def grade_corner(c):
    """The named checks a corner fails, as (code, message) pairs; empty means the corner is a result."""
    if c["status"] != "pass":
        diags = "; ".join("%s %s" % (d["code"], (d["message"] or "").splitlines()[0][:160]) for d in c["diagnostics"] if d["code"]) or "no diagnostics"
        return [("CORNER_ERROR", "klt reports status %s: %s" % (c["status"], diags))]
    fails = []
    rows = c["rows"]
    missing = [r["k"] for r in rows if r["q_c"] is None]
    if missing:
        fails.append(("CURVE_INCOMPLETE", "the per-cycle charge is missing for %d of %d swept cycles (first cycle %d)" % (len(missing), len(rows), missing[0])))
    for name, sig in (("x_up", "UP"), ("x_dn", "DN")):
        x = c["x"][name]
        if x["status"] != "pass" or not x["times"]:
            fails.append(("CROSSINGS_MISSING", "the %s output's crossing series is missing (status %s)" % (sig, x["status"])))
        elif x["truncated"]:
            fails.append(("CROSSINGS_TRUNCATED", "the %s output's crossing series hit its cap: later cycles have no edges" % sig))
    if c["vctrl_v"] is None:
        fails.append(("VCTRL_MISSING", "the corner reports no V_ctrl (VO)"))
    qs = [r["q_c"] for r in rows if r["q_c"] is not None]
    if len(qs) == len(rows):
        if qs[0] >= 0:
            fails.append(("Q_NOT_NEGATIVE_BELOW", "Q at the first swept point (phi = %d ps) is %+.4g fC: the sweep does not start below the balance point" % (rows[0]["phi_ps"], qs[0] * 1e15)))
        if qs[-1] <= 0:
            fails.append(("Q_NOT_POSITIVE_ABOVE", "Q at the last swept point (phi = %d ps) is %+.4g fC: the sweep does not end above the balance point" % (rows[-1]["phi_ps"], qs[-1] * 1e15)))
    bal = charge_balance(rows)
    if bal is None:
        fails.append(("TAU0_NOT_FOUND", "Q has no sign change from negative to positive over the swept phi: no charge-balance offset in this sweep"))
        return fails
    c["balance"] = bal
    if not I_EFF_MIN_A <= bal["i_eff_a"] <= I_EFF_MAX_A:
        fails.append(("I_EFF_RANGE", "I_eff = %+.4g uA by the central difference over the bracket %d..%d ps, outside %g to %g uA (0.2 to 2 x I_cp,nom): the local slope is not a detector gain" % (bal["i_eff_a"] * 1e6, bal["lo"]["phi_ps"], bal["hi"]["phi_ps"], I_EFF_MIN_A * 1e6, I_EFF_MAX_A * 1e6)))
    worst = monotone_near(rows, bal)
    if worst is not None and worst < -MONO_TOL_C:
        fails.append(("Q_NONMONOTONE_NEAR_TAU0", "Q decreases by up to %.4g fC between consecutive swept points within +-%d ps of tau_0 (tolerance %.4g fC): the curve is not single-valued across the balance point" % (-worst * 1e15, MONO_SPAN_PS, MONO_TOL_C * 1e15)))
    for cyc, tag in ((bal["lo"], "below"), (bal["hi"], "above")):
        if len(cyc["up_iv"]) != 1 or len(cyc["dn_iv"]) != 1 or cyc["bad_edges"]:
            fails.append(("PULSE_SHAPE", "the bracketing cycle %d ps (%s tau_0) has %d UP and %d DN pulse(s) and %d unpaired edge(s) at VDD/2: one pulse each is needed to read the state durations"
                          % (cyc["phi_ps"], tag, len(cyc["up_iv"]), len(cyc["dn_iv"]), cyc["bad_edges"])))
        elif _overlap_len(cyc["up_iv"], cyc["dn_iv"]) <= 0:
            fails.append(("PULSE_SHAPE", "the bracketing cycle %d ps (%s tau_0) has UP and DN pulses that never overlap: not the reset-overlap state of a tri-state PFD" % (cyc["phi_ps"], tag)))
    for tag, dur in ((bal["lo"]["phi_ps"], bal["lo"]["dur"]), (bal["hi"]["phi_ps"], bal["hi"]["dur"]), ("tau_0", bal["dur"])):
        if any(v < 0 for v in dur.values()) or abs(sum(dur.values()) - T_REF_S) > DURATION_SUM_REL_TOL * T_REF_S:
            fails.append(("DURATIONS_INCONSISTENT", "the four durations at %s ps sum to %.6g s or one is negative (T_ref = %.6g s)" % (tag, sum(dur.values()), T_REF_S)))
    return fails


def grade(run):
    """{corner_id: [(code, message), ...]} for every corner of a parsed run."""
    return {c["corner_id"]: grade_corner(c) for c in run["corners"]}


# ---------------------------------------------------------------------------------------------- record
def _sha(path):
    p = Path(path)
    return ru.sha256_bytes(p.read_bytes()) if p.is_file() else None


def _g(x, fmt="%.6g"):
    return "n/a" if x is None else fmt % x


def _fc(x):
    return "n/a" if x is None else "%+.4f" % (x * 1e15)


def _ps(x):
    return "n/a" if x is None else "%.2f" % (x * 1e12)


def _ua(x):
    return "n/a" if x is None else "%.2f" % (x * 1e6)


def _v(x):
    t = ("%.3f" % x).rstrip("0")
    return t + "0" if t.endswith(".") else t


def _rel_edges(cyc):
    """The UP and DN pulse edges of one cycle relative to its first input edge (ps)."""
    base = min(cyc["t_ref_s"], cyc["t_fb_s"])
    out = []
    if cyc["up_iv"]:
        out.append("UP rises %s ps, falls %s ps" % (_ps(cyc["up_iv"][0][0] - base), _ps(cyc["up_iv"][0][1] - base)))
    if cyc["dn_iv"]:
        out.append("DN rises %s ps, falls %s ps" % (_ps(cyc["dn_iv"][0][0] - base), _ps(cyc["dn_iv"][0][1] - base)))
    return "; ".join(out) or "no pulses"


def _dur_cell(dur):
    return "both %s, UP-only %s, DN-only %s, dumped %s ps (fractions of T_ref %s / %s / %s / %s)" % (
        _ps(dur["both_s"]), _ps(dur["up_s"]), _ps(dur["dn_s"]), _ps(dur["off_s"]),
        "%.5f" % (dur["both_s"] / T_REF_S), "%.5f" % (dur["up_s"] / T_REF_S), "%.5f" % (dur["dn_s"] / T_REF_S), "%.5f" % (dur["off_s"] / T_REF_S))


METHOD = """## Method (stated next to every number below; DR-007 section 3 inputs, fields per DR-007 section 5)

- **Block and netlists (field 1)**: the pinned `sg13g2-pll` PFD driving this repository's charge pump, both unmodified: `design/netlist/pfd.spice` of `2AMLogic/sg13g2-pll` (fetched mode, sha256-verified by `scripts/fetch-pll.sh`) and `design/netlist/cp.spice` (checked against `design/cp.sch` by `design/netlist.sh --check` before a fresh run). Hashes per run in the header, as the report's `netlist_closure` records them.
- **Corner (field 2)**: HV MOS corner of `cornerMOShv.lib` (both blocks hold HV MOS only, so the MIM and HBT axes of the grid do not touch this deck), temperature, and supply VDD; the REF and FB logic levels follow VDD.
- **Operating point (field 3)**: REF a 50 MHz clock (T_ref = 20 ns, 100 ps edges), FB the same clock delayed by phi_k in cycle k; the pump's output held at V_ctrl by an ideal source, IREF = 20 uA. The inputs asserted are the PFD's own UP and DN, read at VDD/2.
- **Analysis (field 4)**: one ngspice transient per corner, `.tran 25p 6860000p 0 25p` (the nominal sweep's), the phase stepped inside the deck: 10 ps for |phi| <= 1 ns, 50 ps to 3 ns, 250 ps to 10 ns, 337 swept cycles after 4 warm-up cycles.
- **Quantity and units (field 5)**: the per-cycle charge Q_k = `.meas tran q<k> AVG i(VO) FROM TO` x the cycle's window (A x s = C; i(VO) is the current the pump sources into the hold source, UP positive; AVG is ngspice's integral over its own time points divided by the window, the trapezoid the nominal script's awk applies), and the UP and DN edge times from `crossings` (seconds, linearly interpolated between the two bracketing samples at VDD/2).
- **tau_0**: the first sign change of Q(phi) in increasing phi, interpolated linearly between the two bracketing swept points (the nominal record's `phi0`). In lock the loop sits here, not at zero delay.
- **I_eff (field 6)**: dQ/dtau at tau_0 by the central difference DR-007 section 3 defines, (Q_hi - Q_lo) / (phi_hi - phi_lo) over the bracket, in A; it is not the design I_cp nor a leg's DC current. The record states the bracket's points and charges next to it.
- **Durations and their source (field 7)**: at VDD/2, in each bracketing cycle, the UP pulse is [UP rise, UP fall] and the DN pulse [DN rise, DN fall]; both-on is their overlap, UP-only and DN-only the rest of each pulse, and both-dumped the rest of T_ref. Each counts once and the four make one T_ref. **The durations at tau_0 are the linear interpolation of the two bracketing cycles' durations to tau_0** (for a tri-state PFD they are affine in phi on either side of zero, so over a 10 ps bracket this is exact to the edge rates); the values extracted from the simulation at both brackets are printed beside them.
- **Grader**: `sim/pfd/pfd_balance.py`; the tripped check is named. A corner is a result only if klt ran it to `pass`, every cycle's charge and both crossing series came home, Q starts negative and ends positive, has a sign change with a local slope in 0.2-2 x I_cp,nom and no downward step of more than 0.5 fC between consecutive swept points within +-100 ps of tau_0, and each bracketing cycle holds exactly one UP and one DN pulse that overlap.
- **Excluded (field 8)**: the PFD's own edge jitter (method T on the PFD), the loop filter, the divider/prescaler (method T-div, #88), and any noise number: this bench produces the conversion's inputs, not `pfd_cp_x_N2`.
- **Simulator and pins (field 9)**: stated per run in the header. **Field 10**: every number here is **simulated, not measured**.
- **Not a grade**: V_ctrl is a stated parameter per corner, not the VCO's graded lock point (gate G4 open); until G4 closes no number here is a C-grid grade, and no spec row is graded.
"""


def _corner_block(c, fails, tables):
    t = c["temperature_c"]
    sup = ", ".join("%s = %.3f V" % (k, v) for k, v in sorted(c["supply_v"].items()) if str(k).lower() != "vo")
    vstr = _g(c["vctrl_v"], "%.3f")
    L = ["### %s" % c["corner_id"], ""]
    verdict = "PASS" if not fails else "FAIL: " + ", ".join(code for code, _ in fails)
    L.append("**Grader: %s.** Simulated, not measured; not a C-grid grade until gate G4 closes. ngspice runtime %s s." % (verdict, _g(c["runtime_s"], "%.0f")))
    L.append("")
    for code, msg in fails:
        L.append("- **%s**: %s" % (code, msg))
    bal = c.get("balance")
    L.append("1. Blocks: PFD `pfd.spice` sha256 `%s`; charge pump `cp.spice` sha256 `%s` (see the run header)." % (_g(c.get("pfd_sha256"), "%s"), _g(c.get("cp_sha256"), "%s")))
    L.append("2. Corner: %s; %s C; %s." % (" / ".join(c["sections"]) or _g(c["process"], "%s"), _g(t, "%g"), (sup + " (REF and FB logic levels = VDD)") if sup else "supply unrecorded"))
    L.append("3. Operating point: REF 50 MHz, FB delayed by phi_k; pump output held at V_ctrl = %s V, IREF = 20 uA; UP and DN read at VDD/2 = %s V." % (vstr, _g(c["x"]["x_up"]["level"], "%.4g")))
    L.append("4. Analysis: one transient `.tran 25p 6860000p 0 25p`, 337 swept cycles; 5. Q_k from `.meas AVG i(VO)` x window (C), edges from `crossings` (s).")
    if bal is None:
        L.append("6. I_eff: none: Q has no sign change over the sweep. 7. Durations: none.")
    else:
        lo, hi = bal["lo"], bal["hi"]
        lr = linear_region(c["rows"])
        L.append("6. **I_eff = %s uA** = dQ/dtau at tau_0 by the central difference over the bracket: Q(%d ps) = %s fC, Q(%d ps) = %s fC, (%s - %s) fC / %d ps. Linear region 3-8 ns (least squares, %s points): slope %s uA, intercept %s fC; Q at phi = 0: %s fC."
                 % (_ua(bal["i_eff_a"]), lo["phi_ps"], _fc(lo["q_c"]), hi["phi_ps"], _fc(hi["q_c"]), _fc(hi["q_c"]), _fc(lo["q_c"]), hi["phi_ps"] - lo["phi_ps"],
                    _g(None if lr is None else lr["n"], "%d"), _ua(None if lr is None else lr["slope_a"]), _fc(None if lr is None else lr["intercept_c"]),
                    _fc(next((r["q_c"] for r in c["rows"] if r["phi_ps"] == 0), None))))
        L.append("7. **tau_0 = %s ps** (first sign change of Q, interpolated between phi = %d and %d ps; fraction %s of the bracket). **Durations at tau_0: %s** (linear interpolation of the brackets)." % (
            "%.2f" % bal["tau0_ps"], lo["phi_ps"], hi["phi_ps"], "%.3f" % bal["frac"], _dur_cell(bal["dur"])))
        L.append("   - Bracket below, phi = %d ps (%s): %s." % (lo["phi_ps"], _rel_edges(lo), _dur_cell(lo["dur"])))
        L.append("   - Bracket above, phi = %d ps (%s): %s." % (hi["phi_ps"], _rel_edges(hi), _dur_cell(hi["dur"])))
    L.append("8. Excluded: the PFD's edge-jitter term (method T), the loop filter, the divider/prescaler (method T-div, #88), any noise number.")
    L.append("9. Simulator, job and pins: see the run header. 10. Simulated, not measured.")
    if bal is not None:
        near = [r for r in c["rows"] if r["q_c"] is not None and abs(r["phi_ps"] - bal["tau0_ps"]) <= 100]
        if tables == "full":
            L += ["", "| phi (ps) | Q (fC) | averaged I (uA) | UP rise / fall (ps, from first edge) | DN rise / fall (ps) | both / UP-only / DN-only / dumped (ps) |", "|---|---|---|---|---|---|"]
            for r in c["rows"]:
                if r["q_c"] is None:
                    L.append("| %d | n/a | n/a | %s | %s | %s |" % (r["phi_ps"], "-", "-", "-"))
                    continue
                base = min(r["t_ref_s"], r["t_fb_s"])
                L.append("| %d | %s | %s | %s | %s | %s / %s / %s / %s |" % (
                    r["phi_ps"], _fc(r["q_c"]), _ua(r["q_c"] / T_REF_S),
                    "/".join(_ps(e - base) for e in (r["up_iv"][0] if r["up_iv"] else ())), "/".join(_ps(e - base) for e in (r["dn_iv"][0] if r["dn_iv"] else ())),
                    _ps(r["dur"]["both_s"]), _ps(r["dur"]["up_s"]), _ps(r["dur"]["dn_s"]), _ps(r["dur"]["off_s"])))
        elif near:
            L += ["", "Q and durations within +-100 ps of tau_0 (the whole curve is the archived report's `q<k>` measurements):", "",
                  "| phi (ps) | Q (fC) | averaged I (uA) | both / UP-only / DN-only / dumped (ps) |", "|---|---|---|---|"]
            for r in near:
                L.append("| %d | %s | %s | %s / %s / %s / %s |" % (r["phi_ps"], _fc(r["q_c"]), _ua(r["q_c"] / T_REF_S),
                          _ps(r["dur"]["both_s"]), _ps(r["dur"]["up_s"]), _ps(r["dur"]["dn_s"]), _ps(r["dur"]["off_s"])))
    L.append("")
    return L


def _pins_line(run):
    used = list(dict.fromkeys(run["pins_used"]))
    bad = run["pin_mismatches"]
    if not used:
        return "The report records no hash of the model library or OSDI binaries it loaded: **the pins are unchecked for this run**."
    text = "Loaded, as recorded in the report: " + ", ".join("`%s` sha256 `%s`" % (n, h or "not recorded") for n, h in used) + "."
    return text + (" **MISMATCH against `sim/pins.json`: %s.**" % "; ".join("%s pinned %s, ran %s" % b for b in bad) if bad
                   else " Each is the hash `sim/pins.json` pins.")


def nominal_comparison(c):
    """The debug corner against DR-007's illustration (I_eff ~ 183 uA, tau_0 ~ 945 ps) and the
    committed nominal sweep: the differences, stated, or None when the corner has no balance."""
    bal = c.get("balance")
    if bal is None:
        return None
    d_tau = bal["tau0_ps"] - ILLUSTRATION["tau0_ps"]
    d_i = bal["i_eff_a"] * 1e6 / ILLUSTRATION["i_eff_ua"] - 1.0
    ok = abs(d_tau) <= COMMIT_TOL["tau0_ps"] and abs(d_i) <= COMMIT_TOL["i_eff_rel"]
    return ("**Nominal comparison (this corner against DR-007 section 3's illustration and the committed nominal sweep `sim/pfd/records/20261124-174920-c7e5a6b-dirty.md`)**: "
            "tau_0 %s ps here against 945 ps (difference %+.2f ps); I_eff %s uA here against 183 uA (bracket 940 / 950 ps: -0.0478 / +0.0437 uA; difference %+.2f %%); "
            "the same sweep's linear-region slope 190.1 uA and Q(0) -162.5 fC are repeated in the corner block. Tolerance: one phase step (10 ps) on tau_0 and 5 %% on I_eff: **%s**."
            % ("%.2f" % bal["tau0_ps"], d_tau, _ua(bal["i_eff_a"]), d_i * 100, "within tolerance" if ok else "OUTSIDE tolerance"))


def record_markdown(run, prov, verdicts):
    n = len(run["corners"])
    n_pass = sum(1 for v in verdicts.values() if not v)
    jobs = ", ".join("`%s`" % j for j in run["job_ids"]) or "none recorded"
    pins_bad = " **The run did not load the pinned PDK files (see PDK / OSDI pins): not a result.**" % () if run["pin_mismatches"] else ""
    eng = ngpin.engine(run["engine_version"]) if run["engine_version"] else "not reported"
    pin = ngpin.verdict(run["engine_version"]) if run["engine_version"] else "pin not checked: no `engine_version` in the report"
    head = [
        "# pfd-balance run %s: %s" % (prov["id"], prov["label"]),
        "",
        "**Result (DR-007 section 3 conversion inputs: tau_0, I_eff, the UP/DN state durations; simulated, not measured; no spec row graded): %d of %d corners pass the grader%s. Batch job%s %s.** %s%s" % (
            n_pass, n, "" if n_pass == n else " (%d fail: %s)" % (n - n_pass, ", ".join(sorted(cid for cid, v in verdicts.items() if v)) or "none"),
            "s" if len(run["job_ids"]) > 1 else "", jobs, prov["scope_note"], pins_bad),
        "",
        "- **V_ctrl is a stated parameter, not the VCO's graded lock point (gate G4, `sg13g2-vco`, open): until G4 closes no number here is a C-grid grade.** V_ctrl list run: %s." % (", ".join(_v(v) + " V" for v in sorted({c["vctrl_v"] for c in run["corners"] if c["vctrl_v"] is not None})) or "unrecorded"),
        "- **Request**: `%s` sha256 `%s`; circuit body `%s` sha256 `%s`, rendered from `sim/pfd/pfd_sweep.spice.tmpl` sha256 `%s` by `sim/pfd/gen_pfd_corner_request.py` sha256 `%s`; `klt sim` report `%s`." % (
            prov["request"], prov["request_sha256"], prov["body"], prov["body_sha256"], prov["template_sha256"], prov["generator_sha256"], prov["report"]),
        "- **Netlists** (sha256 as the report's `netlist_closure` records them): PFD `.fetched/sg13g2-pll/design/netlist/pfd.spice` `%s` (`2AMLogic/sg13g2-pll@%s`, fetched mode, sha256-verified by `scripts/fetch-pll.sh`; current file `%s`); charge pump `design/netlist/cp.spice` `%s` (current file `%s`)." % (
            _g(run["pfd_sha256"], "%s"), prov["pfd_commit"], _g(prov.get("pfd_sha256_now"), "%s"), _g(run["cp_sha256"], "%s"), _g(prov.get("cp_sha256_now"), "%s")),
        "- **Simulator (DR-007 section 5 field 9)**: %s on the %s, `engine_host` %s, instances %s; pin check: %s. klt %s (client), runner klt %s." % (
            eng, run["backend"] or "backend not recorded", _g(run["engine_host"], "%s"), _g(run["instance_type"], "%s"), pin,
            _g(run["client_klt_version"], "%s"), _g(run["runner_klt_version"], "%s")),
        "- **PDK / OSDI pins (what the run loaded, against `sim/pins.json`)**: %s" % _pins_line(run),
        "- **Commit**: `%s` of this repository%s. Run on %s at %s." % (prov["commit"], " (replayed from the saved report; not recorded there)" if prov.get("replay") else "", prov["host"], prov["date"]),
        "- **klt status**: %s, %s corner(s) reported. One `.meas AVG i(VO)` per swept cycle and two `crossings` series per corner; the per-corner ngspice time is in each block." % (_g(run["status"], "%s"), _g(run["corner_count"], "%s")),
        "",
    ]
    if prov["tables"] == "full" and run["corners"]:
        cmp_ = nominal_comparison(run["corners"][0])
        if cmp_:
            head.append(cmp_)
            head.append("")
    head += [METHOD, "## Corners", ""]
    body = []
    for c in run["corners"]:
        body += _corner_block(c, verdicts[c["corner_id"]], prov["tables"])
        body += ["---", ""]
    return "\n".join(head + body[:-2]).rstrip("\n") + "\n"


def _record_provenance(a):
    d = Path(a.dir).resolve()
    request = json.loads((d / "request.json").read_text()) if (d / "request.json").is_file() else None
    run = parse_report(pn.load_report(d / a.report), request)
    replay = bool(a.replay)
    pins = json.loads((SIM / "pins.json").read_text())
    if replay:
        commit = a.commit or "unrecorded"
        pfd_now = cp_now = None
        pfd_commit = "unrecorded"
    else:
        commit = a.commit
        pfd_now = _sha(ROOT / PFD_NETLIST)
        cp_now = _sha(ROOT / CP_NETLIST)
        pfd_commit = next((i["commit"] for i in json.loads((ROOT / "reuse.lock.json").read_text())["imports"] if i.get("from") == "2AMLogic/sg13g2-pll"), "unrecorded")
        if run["cp_sha256"] is None or cp_now is None or cp_now != run["cp_sha256"]:
            raise SystemExit("the report's cp.spice sha256 %s is not the committed design/netlist/cp.spice (%s): not a result about this netlist" % (run["cp_sha256"], cp_now))
        if run["pfd_sha256"] is None or pfd_now is None or pfd_now != run["pfd_sha256"]:
            raise SystemExit("the report's pfd.spice sha256 %s is not the fetched design/netlist/pfd.spice (%s): not a result about the pinned PFD" % (run["pfd_sha256"], pfd_now))
    prov = {
        "id": a.id, "label": a.label, "scope_note": a.scope_note, "commit": commit, "replay": replay,
        "host": a.host, "date": a.date, "tables": a.tables, "pfd_sha256_now": pfd_now, "cp_sha256_now": cp_now, "pfd_commit": pfd_commit,
        "request": "%s/%s" % (a.dir_rel, "request.json"), "request_sha256": _sha(d / "request.json"),
        "body": "%s/%s" % (a.dir_rel, "body.cir"), "body_sha256": _sha(d / "body.cir"),
        "template_sha256": _sha(HERE / "pfd_sweep.spice.tmpl"), "generator_sha256": _sha(HERE / "gen_pfd_corner_request.py"),
        "report": "%s/%s" % (a.dir_rel, a.report),
    }
    return run, prov


# ---------------------------------------------------------------------------------------------- commands
def cmd_grade(a):
    request = json.loads(Path(a.request).read_text()) if a.request else None
    run = parse_report(pn.load_report(a.report), request)
    verdicts = grade(run)
    for c in run["corners"]:
        v = verdicts[c["corner_id"]]
        bal = c.get("balance")
        print("%s: %s%s" % (c["corner_id"], "PASS" if not v else "FAIL " + " ".join(code for code, _ in v),
                           "" if bal is None else "  tau_0 %.2f ps, I_eff %.2f uA" % (bal["tau0_ps"], bal["i_eff_a"] * 1e6)))
    n_fail = sum(1 for v in verdicts.values() if v)
    print("pfd-balance: %d corners, %d pass, %d fail; jobs %s; pin mismatches %d" % (len(run["corners"]), len(run["corners"]) - n_fail, n_fail, ", ".join(run["job_ids"]) or "none", len(run["pin_mismatches"])))
    if a.json:
        Path(a.json).write_text(json.dumps({"run": run, "verdicts": verdicts}, indent=1, default=str) + "\n")
    return 1 if n_fail or run["pin_mismatches"] or not run["corners"] else 0


def cmd_record(a):
    run, prov = _record_provenance(a)
    verdicts = grade(run)
    out = Path(a.out)
    ru.ensure_new(out)
    out.write_text(record_markdown(run, prov, verdicts))
    print("record: %s" % out)
    for c in run["corners"]:
        v = verdicts[c["corner_id"]]
        print("  %s: %s" % (c["corner_id"], "PASS" if not v else "FAIL " + " ".join(code for code, _ in v)))
    n_fail = sum(1 for v in verdicts.values() if v)
    if run["pin_mismatches"]:
        print("pfd-balance: pin mismatch: %s" % "; ".join("%s pinned %s, ran %s" % b for b in run["pin_mismatches"]))
    return 1 if n_fail or run["pin_mismatches"] else 0


def _match_key(c):
    """(process lower, temperature C, VDD V, V_ctrl V): the point a pump-noise corner and a PFD
    corner share; the two benches spell their corner_ids differently (the pump-noise deck has a
    VHI source for its ideal UP/DN levels, this deck has none), so they are matched on the point."""
    return (str(c.get("process")).lower(), c.get("temperature_c"), _supply(c, "VDD"), c.get("vctrl_v"))


def inputs_document(run, verdicts, pn_run, source_record):
    """The charge-balance inputs file of `pump_noise.py convert` (its `load_inputs` shape), keyed by
    the pump-noise report's corner_ids: one entry per pump-noise corner that has a passing PFD
    corner at the same point; the corners left out are returned as 'missing', never 0."""
    by_key = {}
    for c in run["corners"]:
        if not verdicts[c["corner_id"]]:
            by_key.setdefault(_match_key(c), c)
    entries, missing = [], []
    for pc in pn_run["corners"]:
        c = by_key.get(_match_key(pc))
        if c is None:
            missing.append(pc["corner_id"])
            continue
        bal = c["balance"]
        src = ("%s; corner %s of that record: %s, %s C, VDD %s V, V_ctrl %s V; I_eff = dQ/dtau at tau_0 by the central "
               "difference over the bracket phi = %d / %d ps (Q = %s / %s fC), tau_0 = %.2f ps; simulated, not measured; "
               "not the VCO's lock point (gate G4 open)" % (
                   source_record, c["corner_id"], " / ".join(c["sections"]) or c["process"], _g(c["temperature_c"], "%g"),
                   _g(_supply(c, "VDD"), "%.3f"), _g(c["vctrl_v"], "%.3f"), bal["lo"]["phi_ps"], bal["hi"]["phi_ps"],
                   _fc(bal["lo"]["q_c"]), _fc(bal["hi"]["q_c"]), bal["tau0_ps"]))
        dsrc = ("%s; corner %s of that record: UP and DN pulse edges at VDD/2 in the two bracketing cycles (phi = %d / %d ps), "
                "both-on their overlap, UP-only and DN-only the rest of each pulse, both-dumped the rest of T_ref; at tau_0 the "
                "linear interpolation of the two brackets (UP-DN overlap %.2f ps at tau_0 = %.2f ps); simulated, not measured"
                % (source_record, c["corner_id"], bal["lo"]["phi_ps"], bal["hi"]["phi_ps"], bal["dur"]["both_s"] * 1e12, bal["tau0_ps"]))
        entries.append({"corner_id": pc["corner_id"], "vctrl_v": c["vctrl_v"],
                        "i_eff": {"value_a": bal["i_eff_a"], "tau0_ps": round(bal["tau0_ps"], 3), "source": src},
                        "durations": dict({k: bal["dur"][k] for k in DURATIONS}, source=dsrc)})
    return {"t_ref_s": T_REF_S, "corners": entries}, missing


def cmd_inputs(a):
    run = parse_report(pn.load_report(a.report))
    pn_run = pn.parse_report(pn.load_report(a.pump_noise_report))
    verdicts = grade(run)
    doc, missing = inputs_document(run, verdicts, pn_run, a.source_record)
    if a.out:
        Path(a.out).write_text(json.dumps(doc, indent=1) + "\n")
    print("pfd-balance inputs: %d corner(s) with I_eff and durations -> %s; %d missing" % (len(doc["corners"]), a.out or "(not written)", len(missing)))
    for cid in missing:
        print("  MISSING %s: no passing PFD charge-balance corner at this point (never 0)" % cid, file=sys.stderr)
    if missing and not a.out:
        pass
    return 3 if missing else 0


def cmd_nominal(a):
    """The nominal local run (scripts/run-pfd-sweep.sh): the same readings from the wrdata file and
    the script's own curve, written as JSON for the record's lines. ngspice's default `wrdata`
    (no `set wr_singlescale`) writes one (time, value) pair per saved vector, (t, i(VO), t, v(up),
    t, v(dn)); with `set wr_singlescale` it writes one time column, (t, i(VO), v(up), v(dn)): both
    are read."""
    sched = gen.phase_schedule()
    w0, w1 = gen.window_start_ps(sched), gen.window_end_ps(sched)
    curve = {}
    for line in Path(a.curve).read_text().splitlines():
        p = line.split()
        if len(p) >= 2:
            curve[int(p[0])] = float(p[1]) * 1e-15      # fC -> C, the awk's trapezoid on the same points
    t, i, up, dn = [], [], [], []
    for line in Path(a.data).read_text().splitlines():
        p = line.split()
        if len(p) >= 6:                                 # (t, i(VO), t, v(up), t, v(dn)): the default, one pair per vector
            t.append(float(p[0])); i.append(float(p[1])); up.append(float(p[3])); dn.append(float(p[5]))
        elif len(p) == 4:                               # (t, i(VO), v(up), v(dn)): `set wr_singlescale`
            t.append(float(p[0])); i.append(float(p[1])); up.append(float(p[2])); dn.append(float(p[3]))
    if len(t) < 2:
        raise SystemExit("%s: no waveform columns (expected (t, i(VO), t, v(up), t, v(dn)) or (t, i(VO), v(up), v(dn)))" % a.data)
    level = a.level_v if a.level_v is not None else a.vdd_v / 2.0
    xu = crossings_from_samples(t, up, level)
    xd = crossings_from_samples(t, dn, level)
    rows = []
    for k, phi, t_ref, t_fb in sched[WARMUP:]:
        wa, wb = w0[k] * 1e-12, w1[k] * 1e-12
        q_trap = 0.0
        for j in range(1, len(t)):
            if t[j - 1] >= wa and t[j] < wb:
                q_trap += 0.5 * (i[j - 1] + i[j]) * (t[j] - t[j - 1])
        up_iv, up_bad = pulse_intervals(xu[0], xu[1], wa, wb)
        dn_iv, dn_bad = pulse_intervals(xd[0], xd[1], wa, wb)
        rows.append({"k": k, "phi_ps": phi, "t_ref_s": t_ref * 1e-12, "t_fb_s": t_fb * 1e-12, "window_s": (wa, wb),
                     "q_c": curve.get(phi) if phi in curve else q_trap, "q_trapezoid_c": q_trap,
                     "up_iv": up_iv, "dn_iv": dn_iv, "bad_edges": up_bad + dn_bad, "dur": state_durations(up_iv, dn_iv)})
    corner = {"corner_id": "nominal", "process": "mos_tt", "sections": ["mos_tt"], "temperature_c": 27.0,
              "supply_v": {"VDD": a.vdd_v}, "vctrl_v": a.vctrl_v, "variant": None, "status": "pass", "runtime_s": None,
              "diagnostics": [], "x": {"x_up": {"status": "pass", "truncated": False, "level": level, "times": xu[0], "edges": xu[1]},
                                       "x_dn": {"status": "pass", "truncated": False, "level": level, "times": xd[0], "edges": xd[1]}},
              "rows": rows}
    fails = grade_corner(corner)
    doc = {"corner": {k: v for k, v in corner.items() if k not in ("rows", "x")},
           "grader": ["%s: %s" % f for f in fails], "balance": None, "linear_region": linear_region(rows),
           "bracket": None, "rows_near_tau0": []}
    bal = corner.get("balance")
    if bal:
        doc["balance"] = {"tau0_ps": bal["tau0_ps"], "i_eff_a": bal["i_eff_a"], "frac": bal["frac"], "dur": bal["dur"]}
        doc["bracket"] = {"lo": {"phi_ps": bal["lo"]["phi_ps"], "q_c": bal["lo"]["q_c"], "dur": bal["lo"]["dur"], "q_trapezoid_c": bal["lo"]["q_trapezoid_c"]},
                          "hi": {"phi_ps": bal["hi"]["phi_ps"], "q_c": bal["hi"]["q_c"], "dur": bal["hi"]["dur"], "q_trapezoid_c": bal["hi"]["q_trapezoid_c"]}}
        doc["rows_near_tau0"] = [{"phi_ps": r["phi_ps"], "q_c": r["q_c"], "dur": r["dur"]} for r in rows if abs(r["phi_ps"] - bal["tau0_ps"]) <= 100]
    Path(a.out).write_text(json.dumps(doc, indent=1) + "\n")
    print("pfd-balance nominal: %s; %s" % (a.out, "; ".join(doc["grader"]) or "PASS"))
    return 1 if fails else 0


LABELS = {"debug": ("debug corner (nominal, V_ctrl = 2.0 V)", "One corner through `klt sim`: the committed debug run that precedes the C-grid submissions; its deck and ngspice log are kept under the run directory."),
          "1": ("C-grid stage 1", "Stage 1 = MOS {tt, ss, ff, sf, fs} x T {-40, 27, 125} C at 3.300 V, each at V_ctrl {1.65, 2.0} V: both blocks hold HV MOS only, so the MIM and HBT axes of the 135-point grid do not touch them. Submitted with `klt sim --backend batch --wait-for-capacity 600`; nothing ran locally."),
          "2": ("C-grid stage 2", "Stage 2 = SLOW / TYP / FAST (mos_ss / mos_tt / mos_ff for this netlist) x T {-40, 27, 125} C x supply {2.970, 3.630} V (VDD; REF and FB levels follow), each at V_ctrl {1.65, 2.0} V. Submitted with `klt sim --backend batch --wait-for-capacity 600`; nothing ran locally.")}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grade", help="grade every corner of a klt report; exit 1 if any fails")
    g.add_argument("--report", required=True)
    g.add_argument("--request", help="the request the report came from (resolves each corner's model sections)")
    g.add_argument("--json", help="also write the parsed run and verdicts here")
    g.set_defaults(fn=cmd_grade)
    r = sub.add_parser("record", help="grade a run directory and write its append-only record (.md)")
    r.add_argument("--dir", required=True, help="the run directory holding request.json, body.cir and the report")
    r.add_argument("--report", default="report.json.gz")
    r.add_argument("--id", required=True)
    r.add_argument("--stage", required=True, choices=sorted(LABELS))
    r.add_argument("--commit", help="COMMIT or COMMIT-dirty (required unless --replay)")
    r.add_argument("--host", default="an unrecorded host")
    r.add_argument("--date", default="an unrecorded time")
    r.add_argument("--dir-rel", help="the run directory as written into the record (default: as given)")
    r.add_argument("--tables", choices=("summary", "full"), default="summary")
    r.add_argument("--replay", action="store_true", help="rebuild from the saved request and report alone")
    r.add_argument("--out", required=True)
    r.set_defaults(fn=cmd_record)
    i = sub.add_parser("inputs", help="the charge-balance inputs file for pump_noise.py convert, keyed by a pump-noise report's corner_ids")
    i.add_argument("--report", required=True)
    i.add_argument("--pump-noise-report", required=True)
    i.add_argument("--source-record", required=True, help="names this bench's record (path under sim/pfd/records/)")
    i.add_argument("--out")
    i.set_defaults(fn=cmd_inputs)
    n = sub.add_parser("nominal", help="the nominal local run's readings from its wrdata file and curve")
    n.add_argument("--data", required=True, help="the deck's wrdata file: (t, i(VO), t, v(up), t, v(dn)) as ngspice writes it by default, or (t, i(VO), v(up), v(dn)) with wr_singlescale")
    n.add_argument("--curve", required=True, help="the script's curve.txt: phi_ps Q_fC Iavg_uA")
    n.add_argument("--sched", help="unused: the schedule is gen_pfd_corner_request.py's (kept for the caller's symmetry)")
    n.add_argument("--vctrl-v", type=float, required=True)
    n.add_argument("--vdd-v", type=float, default=3.3)
    n.add_argument("--level-v", type=float, help="the crossing level (default VDD/2)")
    n.add_argument("--out", required=True)
    n.set_defaults(fn=cmd_nominal)
    a = ap.parse_args(argv)
    if a.fn is cmd_record:
        if a.stage not in LABELS:
            ap.error("unknown stage")
        a.label, a.scope_note = LABELS[a.stage]
        a.dir_rel = a.dir_rel or a.dir
        if not a.replay and not a.commit:
            ap.error("--commit is required unless --replay")
    try:
        return a.fn(a)
    except pn.InputError as exc:
        print("pfd-balance: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
