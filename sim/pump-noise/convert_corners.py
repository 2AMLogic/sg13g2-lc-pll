#!/usr/bin/env python3
"""The real-corner DR-007 section 3 conversion (issue #524): #519's charge-balance inputs files
through #253's bench records, every corner, then one append-only record. Stdlib only; run it
with `python3 -I` through `scripts/run-pump-noise.sh convert`, which stamps the record's id:

    scripts/run-pump-noise.sh convert <inputs.json>=<run dir> [<inputs.json>=<run dir> ...] [--jitter-corner <id>]

The corner-id set check is a gate before anything is written: the inputs file's corner_ids, the
bench record's `###` headings and the report's corner ids must be one set. A mismatch is reported
by name and nothing is written -- a bench corner silently left missing, or an inputs entry with no
spectrum behind it, is what the gate exists to catch. Each corner then goes through
`pump_noise.py convert` as is: exit 0 writes `<stage>/<corner>-noise-inputs.json` and
`<corner>-details.json`; exit 2 (grader, pins) or 3 (no inputs) is named in the record and nothing
is written for it. With `--jitter-corner` the driver runs `scripts/run-jitter.sh` on that corner's
noise-inputs (the `NOISE_INPUTS` route; the jitter record is that script's own, untouched) and the
conversion record cites it and compares its number with DR-007's illustration, one input per line,
on the illustration's own brick-wall basis. Nothing here is tuned to match.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
ROOT = SIM.parent
sys.path.insert(0, str(HERE))
import pump_noise as pn  # noqa: E402  (the converter this driver loops over; it puts sim/ on sys.path for record_util itself)

# ---- DR-007's illustration and allocation as DR-007 states them (spec/decision-records/DR-007-reference-noise-and-method-n.md).
SHARE_PFD_CP_RAD2 = 2.0e-4               # section 2: the PFD/CP share of the in-band 5e-4 rad^2, output-referred
N_DIV = 100                              # spec row 3
I_CP_DESIGN_A = 200e-6                   # spec row 6 typical: the illustration's I_cp, and the method-L model's loop-gain current
BRICK_WALL_HZ = (math.pi / 2.0) * 1e6    # DR-001's equivalent brick-wall noise bandwidth at f_c = 1 MHz, 1.5708 MHz
ILL_T_ON_S = 389e-12                     # the t_on at which the pump alone fills the share under d x S_i (DR-007 "Illustration")
ILL_PROBE_INT_A2 = 1.0424e-15            # the probe's integral of S_i df from 10 kHz to the brick wall (sim/noise-probe/records/20261113-174218-8211fdd.md)
JITTER_WITHOUT_INBAND_PS = 0.442         # sim/jitter/records/20261113-171141-30dba38.md: the two computed terms alone, no in-band input (the floor before this conversion)
ASSERTED = ("both", "up", "dn")          # the states whose spectrum is K/f + W shaped; the dumped state's is not
CONVERTER = HERE / "pump_noise.py"
JITTER = ROOT / "scripts/run-jitter.sh"
VERDICT = {0: "exit 0", 2: "FAIL: grader or pins, nothing written (exit 2)", 3: "MISSING: no inputs, nothing written (exit 3)"}


# ---------------------------------------------------------------------------------------------- the id-set gate
def record_headings(record_md):
    """The corner ids a bench record names: its `### <corner_id>` headings, in order."""
    return re.findall(r"^### (.+)$", Path(record_md).read_text(), re.M)


def id_set_problems(inputs_ids, heading_ids, report_ids):
    """Every way the three corner-id sets differ, by name; empty when they are one set."""
    out = []
    for a_label, a, b_label, b in (("inputs file", inputs_ids, "report", report_ids),
                                   ("report", report_ids, "inputs file", inputs_ids),
                                   ("bench record headings", heading_ids, "report", report_ids),
                                   ("report", report_ids, "bench record headings", heading_ids)):
        for cid in [c for c in a if c not in set(b)]:
            out.append("in the %s but not the %s: %s" % (a_label, b_label, cid))
    return out


def safe_name(corner_id):
    """A corner id as a file name: `@` and `/` to `_`, `=` to `-`."""
    return corner_id.replace("@", "").replace("/", "_").replace("=", "-")


# ---------------------------------------------------------------------------------------------- DR-007's illustration basis
def band_integral_to(spec, f_hi):
    """Integral of S df in A^2 from the grid's first point to f_hi, S an amplitude density on the decade
    grid: trapezoid on linear f, log-log interpolation where f_hi falls between two points -- the probe
    record's method, so the comparison sits on DR-007's illustration basis rather than beside it."""
    f = pn.freq_grid()
    pts = [(fi, si * si) for fi, si in zip(f, spec) if si is not None]

    def at(x, f0, s0, f1, s1):                      # S^2 at x on the log-log line through the two points
        if s0 > 0 and s1 > 0:
            return s0 * (x / f0) ** (math.log(s1 / s0) / math.log(f1 / f0))
        return s0 + (s1 - s0) * (x - f0) / (f1 - f0)

    total = 0.0
    for (f0, s0), (f1, s1) in zip(pts, pts[1:]):
        if f1 <= f_hi:
            total += 0.5 * (s0 + s1) * (f1 - f0)
        elif f0 < f_hi:
            total += 0.5 * (s0 + at(f_hi, f0, s0, f1, s1)) * (f_hi - f0)
            break
        else:
            break
    return total


def brick_wall_rad2(i_a, duty, integrals_a2):
    """DR-007's illustration arithmetic: with |G/(1+G)|^2 = 1 below B_n and 0 above, the model's
    2 N^2 integral L_in |G/(1+G)|^2 df with L_in = S_phi,in / 2 collapses to
    sigma_out^2 = N^2 (2 pi / I)^2 x sum_s d_s x integral of S_s df to B_n."""
    return N_DIV ** 2 * (2.0 * math.pi / i_a) ** 2 * sum(duty[s] * integrals_a2.get(s, 0.0) for s in pn.STATE_NAMES)


def flicker_white_fit(spec):
    """(K, W) of S^2 ~ K/f + W over the 31 points: unweighted least squares of S^2 on 1/f."""
    xs, ys = [1.0 / fi for fi in pn.freq_grid()], [si * si for si in spec]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    return k, my - k * mx


def _fit_parts(fit):
    """(flicker, white) integrals of a K/f + W spectrum from 10 kHz to the brick wall."""
    k, w = fit
    return k * math.log(BRICK_WALL_HZ / pn.F_LO_HZ), w * (BRICK_WALL_HZ - pn.F_LO_HZ)


def two_term_rad2(i_a, duty, parts, integrals_a2):
    """DR-007 Limits' two-term gating form on the illustration basis: per fitted asserted state the flicker
    part gated by d^2 and the white part by d (parts is {state: (flicker, white)}); every other state keeps
    d x S. Equals brick_wall_rad2 for a pure white spectrum and the flicker part of d x (that) for pure flicker."""
    gated = sum(duty[s] ** 2 * parts[s][0] + duty[s] * parts[s][1] for s in ASSERTED if s in parts)
    gated += sum(duty[s] * integrals_a2.get(s, 0.0) for s in pn.STATE_NAMES if s not in parts or s not in ASSERTED)
    return N_DIV ** 2 * (2.0 * math.pi / i_a) ** 2 * gated


def compare_illustration(corner, inp, record_rad2):
    """The lines that move one input at a time from DR-007's illustration to the record's number, all on
    the illustration's basis (brick wall, N = 100): the probe's and the bench's S_both, the assumed
    on-time and #519's durations, I_cp and I_eff, then the two-term gating form and the record's own
    method-L weighting, each against the I_eff line. record_rad2 is the jitter record's number."""
    spec, t_ref = corner["spec"], inp["t_ref_s"]
    duty = {s: inp["durations"][k] / t_ref for s, k in zip(pn.STATE_NAMES, pn.DURATIONS)}
    ill_duty = {"both": ILL_T_ON_S / t_ref, "up": 0.0, "dn": 0.0, "off": 0.0}
    to_bn = {s: band_integral_to(spec[s], BRICK_WALL_HZ) for s in pn.STATE_NAMES}
    fits = {s: flicker_white_fit(spec[s]) for s in ASSERTED}
    i_eff = inp["i_eff"]["value_a"]
    l = [brick_wall_rad2(I_CP_DESIGN_A, ill_duty, {"both": ILL_PROBE_INT_A2}),
         brick_wall_rad2(I_CP_DESIGN_A, ill_duty, {"both": to_bn["both"]}),
         brick_wall_rad2(I_CP_DESIGN_A, duty, to_bn),
         brick_wall_rad2(i_eff, duty, to_bn)]
    parts = {s: _fit_parts(fits[s]) for s in ASSERTED}
    fit_to_bn = {s: sum(parts[s]) if s in ASSERTED else to_bn[s] for s in pn.STATE_NAMES}
    two_term = two_term_rad2(i_eff, duty, parts, to_bn)
    what = ["DR-007's illustration: the probe's S_both, both-on 389 ps (assumed), I_cp = 200 uA",
            "the bench's S_both at this corner, same 389 ps, I_cp",
            "#519's durations, four states, I_cp",
            "#519's I_eff = %.2f uA" % (i_eff * 1e6),
            "the two-term gating form on line 4 (flicker by d^2, white by d)",
            "the record's number: method L's \\|G/(1+G)\\|^2 over 10 kHz-10 MHz on line 4"]
    factor = ["-", "x%.3f from line 1 (spectra)" % (l[1] / l[0]), "x%.3f from line 2 (on-time)" % (l[2] / l[1]), "x%.3f from line 3 (I_eff)" % (l[3] / l[2]),
              "x%.3f of line 4 (gating model)" % (two_term / brick_wall_rad2(i_eff, duty, fit_to_bn)), "x%.3f of line 4 (loop weighting)" % (record_rad2 / l[3])]
    sig = l + [two_term, record_rad2]
    return {"lines": [{"what": w, "sigma2": s, "factor": f} for w, s, f in zip(what, sig, factor)],
            "probe_int": ILL_PROBE_INT_A2, "bench_int": to_bn["both"], "to_bn": to_bn, "fits": fits, "duty": duty, "ill_duty": ill_duty, "t_ref": t_ref,
            "l3_fit": brick_wall_rad2(i_eff, duty, fit_to_bn), "i_eff": i_eff, "shares": {s: duty[s] * to_bn[s] for s in pn.STATE_NAMES},
            "two_term_on_record": record_rad2 * two_term / l[3]}


# ---------------------------------------------------------------------------------------------- the jitter record
def run_jitter(noise_inputs, python):
    """`scripts/run-jitter.sh` on NOISE_INPUTS: (return code, the record it names, its output). The
    jitter record is that script's own, under RECORD_DIR (default sim/jitter/records)."""
    env = dict(os.environ, PYTHON=python, NOISE_INPUTS=str(noise_inputs))
    p = subprocess.run(["bash", str(JITTER)], env=env, capture_output=True, text=True, cwd=str(ROOT))
    rec = next((l.split("record: ", 1)[1].strip() for l in p.stdout.splitlines() if l.startswith("record: ")), None)
    return p.returncode, (ROOT / rec if rec else None), p.stdout + p.stderr


def jitter_record_numbers(record_md):
    """(jitter ps rms, per-term sigma_phi^2 by name) read from a run-jitter.sh record's own result and
    per-term lines: from the record, never re-derived here. A missing term reads None."""
    text = Path(record_md).read_text()
    m = re.search(r"\*\*Result \([^)]*\): ([0-9.]+) ps rms", text)
    line = next((l for l in text.splitlines() if l.startswith("Per-term sigma_phi^2")), "")
    terms = {k: (None if v.startswith("MISSING") else float(v)) for k, v in re.findall(r"(\w+) = (MISSING \(no input\)|[-0-9.eE+]+)", line)}
    return (float(m.group(1)) if m else None), terms


# ---------------------------------------------------------------------------------------------- record
def _sha(path):
    return pn.ru.sha256_bytes(Path(path).read_bytes())


def _rel(path):
    """A path as the record writes it: relative to the repository root, or absolute when it lies outside it."""
    try:
        return str(Path(path).resolve().relative_to(ROOT))
    except ValueError:
        return str(Path(path).resolve())


def _g(x, fmt="%.4g"):
    return "n/a" if x is None else fmt % x


METHOD = """## Method (DR-007 section 3 conversion; DR-007 section 5's fields as they apply to this record)

- **Block and netlist (field 1)**: the charge pump alone, `design/netlist/cp.spice`, as the bench records above simulated it (its sha256 per bench record). This record adds no simulation: it converts the bench's graded spectra.
- **Corner (field 2)**: per row below: HV MOS corner of `cornerMOShv.lib`, temperature and supply as the bench record's corner; V_ctrl is a **stated parameter** (1.65 V or 2.0 V), not the VCO's graded lock point (gate G4 open).
- **Operating point (field 3)**: as the bench record states per corner (outputs held at V_ctrl, IREF = 20 uA; I_up, I_dn and the residual read in the same deck).
- **Analysis (field 4), quantity and units (field 5)**: ngspice `.noise`, 10 kHz to 10 MHz, 10 points per decade, i_n at VOUT in A/sqrt(Hz), calibrated against sqrt(4kTR) in every run -- all as the bench records state. `pump_noise.py convert` refuses a corner that fails the grader or whose report shows a pin mismatch; nothing is written for it.
- **Conversion (field 6)**: `S_phi,in(f) = [d_both S_both + d_up S_up + d_dn S_dn + d_off S_off] x (2 pi / I_eff)^2`, `L_in = S_phi,in / 2`, dBc/Hz = 10 log10 L_in. Per corner, I_eff = dQ/dtau at tau_0 **extracted** from #519's simulated charge-vs-delay bench (the inputs file carries the bracket, tau_0 and the source record per corner; the (I_cp/I_eff)^2 bound DR-007 allows for the design-I_cp approximation is listed beside each I_eff), and the four durations at charge balance from the same record. T_ref = 20 ns; each duration counts once. d x S_i is DR-007 section 3's form: a first-order estimate whose **flicker part is an upper bound** (DR-007 Limits); the two-term form is given in the comparison below.
- **Source of the durations (field 7)**: #519's stage records (`sim/pfd/records/<date>-<sha>-stage{1,2}.md`): UP and DN edges at VDD/2 in the two bracketing cycles, interpolated at tau_0; named per corner in the inputs file and carried in every converted term's `source`.
- **Excluded (field 8)**: the PFD's own edge jitter (method T on the PFD), the loop filter (the method-L model applies the shaping; R1 thermal noise is its own term), the divider/prescaler (method T-div, #88). A `pfd_cp_x_N2` from this conversion is a **floor** and says so in its `source`.
- **Simulator and pins (field 9)**: as the bench records state (ngspice-47 on the Spot batch fleet; `sim/pins.json` matched). **Field 10**: every number here is **simulated, not measured**.
- **Method L (the one jitter record)**: `scripts/run-jitter.sh` with `NOISE_INPUTS` set to one corner's converted table: the linear phase-domain model at the design point (Kvco 480 MHz/V, I_cp 200 uA, N = 100), integrating L(f) over 10 kHz-10 MHz on a log grid, 30 points per decade, trapezoid on log f; sigma_phi^2 = 2 integral L df. Its loop gain is the **design** I_cp = 200 uA, not the corner's I_eff: DR-007 section 3 sets the model's I_cp to I_eff at a *graded* corner, and nothing here is a grade. That record is the script's own and lists the term with its `source`.
"""


def _comparison(cmp, jit):
    """The comparison section: the line table, then each factor read off it. Every verdict in the prose
    (reproduced or not, which input dominates, above or below the share) is read from the lines."""
    L, duty, ill, sh, t_ref = cmp["lines"], cmp["duty"], cmp["ill_duty"], cmp["shares"], cmp["t_ref"]
    share = lambda s: "%.2f" % (s / SHARE_PFD_CP_RAD2)   # noqa: E731
    pct = lambda x: "%.0f %%" % (100.0 * x)               # noqa: E731
    tot = sum(sh.values())
    parts = {s: _fit_parts(cmp["fits"][s]) for s in ASSERTED}
    chain = {"on-time": L[2]["sigma2"] / L[1]["sigma2"], "I_eff": L[3]["sigma2"] / L[2]["sigma2"], "loop weighting": L[5]["sigma2"] / L[3]["sigma2"]}
    dom = max(chain, key=chain.get)
    rec, two, spec_ratio = L[5]["sigma2"], cmp["two_term_on_record"], L[1]["sigma2"] / L[0]["sigma2"]
    out = ["## Comparison with DR-007's illustration (`%s`; arithmetic on the records above: not a result, not a grade)" % cmp["corner_id"], "",
           "DR-007's illustration (not a grade, not a method-N number) assumes equal UP/DN pulses, only the both-on state contributing, the probe's S_both, I_cp = 200 uA, N = 100 and DR-001's brick-wall B_n = (pi/2) x 1 MHz = 1.5708 MHz. Under d x S_i the pump alone fills the joint PFD/CP share of 2.0e-4 rad^2 at t_on = 389 ps; under DR-007 Limits' two-term form (flicker gated by d^2, white by d) at about 1.23 ns (#524 cites \"about 1.2 to 1.5 ns\"). Line 1 reproduces the first figure from DR-007's own stated inputs; each following line moves one input from the illustration to the record; lines 5 and 6 both stand on line 4:", "",
           "| line | inputs | sigma^2 (rad^2) | x the 2.0e-4 share | factor |", "|---|---|---|---|---|"]
    for n, l in enumerate(L):
        out.append("| %d | %s | %.4e | %s | %s |" % (n + 1, l["what"], l["sigma2"], share(l["sigma2"]), l["factor"]))
    out += ["",
            "**%s** Line 2 / line 1 = x%.3f: the bench's S_both integral to the brick wall, %s A^2, against the probe's %s A^2 at the same operating point, so the spectra %s." % (
                "The illustration is not reproduced: the record's number is x%s the 2.0e-4 joint PFD/CP share." % share(rec)
                if abs(rec / SHARE_PFD_CP_RAD2 - 1.0) > 0.1 else "The illustration is reproduced to within 10 %%: the record's number is x%s the share." % share(rec),
                spec_ratio, "%.5e" % cmp["bench_int"], "%.5e" % cmp["probe_int"],
                "agree, and none of the difference is theirs" if abs(spec_ratio - 1.0) < 0.02 else "differ, and this factor is theirs"),
            "",
            "- **On-time (line 3 / line 2 = x%.3f%s).** #519 reads this corner's charge-balanced waveform at both-on / UP-only / DN-only / dumped = %s ps per T_ref = %g ns: %s ns in a net-current state against the illustration's assumed %s ps of equal-pulse overlap. On line 4 the UP-only interval, a state the illustration did not include, carries %s (both-on %s, DN-only %s, dumped %s)." % (
                chain["on-time"], ", the dominant input" if dom == "on-time" else "",
                " / ".join("%.0f" % (duty[s] * t_ref * 1e12) for s in pn.STATE_NAMES), t_ref * 1e9, "%.2f" % (sum(duty[s] for s in ASSERTED) * t_ref * 1e9),
                "%.0f" % (ill["both"] * t_ref * 1e12), pct(sh["up"] / tot), pct(sh["both"] / tot), pct(sh["dn"] / tot),
                pct(sh["off"] / tot) if sh["off"] / tot >= 0.005 else "below 0.5 %"),
            "- **I_eff against the design I_cp (line 4 / line 3 = x%.4g%s).** I_eff = %.2f uA extracted from #519's simulated bench against I_cp = 200 uA: (I_cp/I_eff)^2 = %.4g, the bound DR-007 section 3 names for standing the design current in for I_eff (DR-007 quotes 1.194 from its own nominal bracket)." % (
                chain["I_eff"], ", the dominant input" if dom == "I_eff" else "", cmp["i_eff"] * 1e6, (I_CP_DESIGN_A / cmp["i_eff"]) ** 2),
            "- **Loop weighting (line 6 / line 4 = x%.3f%s).** Method L's |G/(1+G)|^2 over 10 kHz-10 MHz against the brick wall, for this flicker-shaped table (DR-007 section 2 gives B_eff / B_n = 2.3513 / 1.5708 = 1.50 for a flat input)." % (
                chain["loop weighting"], ", the dominant input" if dom == "loop weighting" else ""),
            "- **Gating model (line 5 / line 4 = x%.3f).** Lines 1-4 and 6 use d x S_i, DR-007 section 3's formula, which Limits calls an upper bound in its flicker part: an unweighted K/f + W fit per asserted state is %s flicker to B_n and reproduces line 4 to %.1f %%. Under the two-term form the brick-wall number would be %.3e rad^2, and with line 6's loop weighting about %s rad^2 = x%s the joint share: %s it." % (
                L[4]["sigma2"] / cmp["l3_fit"], " / ".join("%s %s" % (s, pct(parts[s][0] / sum(parts[s]))) for s in ASSERTED), 100 * cmp["l3_fit"] / L[3]["sigma2"],
                L[4]["sigma2"], "%.3e" % two, share(two), "still above" if two > SHARE_PFD_CP_RAD2 else "below"),
            "",
            "**The record's number is line 6: `pfd_cp_x_N2` = %.4e rad^2 at the design point = x%s the 2.0e-4 joint PFD/CP share**, before the PFD's own edge jitter (method T, no bench), the reference and the divider/prescaler are counted. The jitter record `%s` lists the term with its `source` as a floor: %s ps rms partial, against %s ps in the committed record with the term missing (`sim/jitter/records/20261113-171141-30dba38.md`). Row 8 is not graded; V_ctrl is a stated parameter (gate G4 open). Nothing was tuned to match: every line is computed at run time from the records named in the header." % (
                rec, share(rec), jit["record_id"], _g(jit["ps"], "%.3f"), JITTER_WITHOUT_INBAND_PS),
            ""]
    return out


def record_markdown(a, runs, rows, cmp, jit):
    """The conversion record: header, the gate, the method, one row per corner, the comparison."""
    n, n_ok = len(rows), sum(1 for r in rows if r["rc"] == 0)
    n_fail, n_missing = sum(1 for r in rows if r["rc"] == 2), sum(1 for r in rows if r["rc"] == 3)
    head = "**Result (method N, DR-007 section 3, charge pump only; PFD edge jitter excluded; simulated, not measured; no spec row graded): %d of %d corners converted%s.**" % (
        n_ok, n, "" if n_ok == n else " (%d fail the grader, %d missing; named in the table)" % (n_fail, n_missing))
    if cmp:
        rec = cmp["lines"][5]["sigma2"]
        head += " At `%s` (V_ctrl %s V) the term is **%s rad^2 at the design point by method L = x%.3g DR-007's 2.0e-4 rad^2 joint PFD/CP share**; the jitter record `%s` lists it with its source as a floor (%s ps rms partial). Row 8 is not graded." % (
            cmp["corner_id"], _g(cmp["vctrl_v"], "%.2f"), "%.4e" % rec, rec / SHARE_PFD_CP_RAD2, jit["record_id"], _g(jit["ps"], "%.3f"))
    elif a.jitter_corner:
        head += " No jitter record: `%s` was not converted, or `run-jitter.sh` failed (see the run's output)." % a.jitter_corner
    else:
        head += " No jitter record was requested (`--jitter-corner` unset)."
    L = ["# pump-noise conversion run %s: DR-007 section 3 over #519's inputs, every corner" % a.id, "", head, "",
         "- **V_ctrl is a stated parameter (1.65 V and 2.0 V per corner), not the VCO's graded lock point (gate G4, `sg13g2-vco`, open): until G4 closes no number here is a C-grid grade.** The lock V_ctrl is per corner and comes from the VCO's f(V_ctrl) grid; every converted term's `source` names the V_ctrl it used.",
         "- **Inputs files (#519, PR #529)**: " + "; ".join("`%s` sha256 `%s` (%d corner%s)" % (r["inputs_rel"], r["inputs_sha256"], len(r["inputs_ids"]), "" if len(r["inputs_ids"]) == 1 else "s") for r in runs)
         + ". Each corner's `i_eff` (dQ/dtau at tau_0, with its source record) and `durations` carry their source; %s uses the design-I_cp approximation." % ("no corner" if all(r["approx"] == 0 for r in runs) else "%d corners" % sum(r["approx"] for r in runs)),
         "- **Bench records (#253, PR #523)**: " + "; ".join("%s: `%s` sha256 `%s`, report `%s` sha256 `%s`, batch job %s, grader %d of %d pass, pin mismatches %d" % (
             r["label"], r["record_rel"], r["record_sha256"], r["report_rel"], r["report_sha256"], ", ".join("`%s`" % j for j in r["job_ids"]) or "none recorded",
             r["n_pass"], len(r["report_ids"]), len(r["pin_mismatches"])) for r in runs) + ". The `d6a274c` stage-1 record (0 of 30 passing) is not used.",
         "- **Corner-id set check (the gate, run before anything was written)**: " + "; ".join("%s: inputs file %d = bench record headings %d = report corners %d, %s" % (
             r["label"], len(r["inputs_ids"]), len(r["heading_ids"]), len(r["report_ids"]), "identical sets" if not r["problems"] else "DIFFER") for r in runs)
         + ". Every bench corner has inputs and every inputs entry has a bench corner: nothing is left silently missing.",
         "- **Commit**: `%s` of this repository. Run on %s at %s." % (a.commit, a.host, a.date),
         "", METHOD, "## Corners", "",
         "| corner | V_ctrl (V) | I_eff (uA) | (I_cp/I_eff)^2 | tau_0 (ps) | both / up / dn / off (ps) | L_in at 10 kHz / 1 MHz / 10 MHz (dBc/Hz) | `convert` |",
         "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        d = r["details"]
        if d:
            du = d["durations_s"]
            L.append("| `%s` | %s | %.2f | %.3f | %s | %s | %s | exit 0 |" % (
                r["corner_id"], _g(r["vctrl_v"], "%.2f"), d["i_eff"]["value_a"] * 1e6, (I_CP_DESIGN_A / d["i_eff"]["value_a"]) ** 2, _g(d["i_eff"].get("tau0_ps"), "%.1f"),
                " / ".join("%.1f" % (du[k] * 1e12) for k in pn.DURATIONS), " / ".join("%.2f" % d["l_in_dbc_per_hz"][i] for i in (0, pn.f_index(1e6), pn.n_points() - 1))))
        else:
            L.append("| `%s` | %s | n/a | n/a | n/a | n/a | n/a | %s |" % (r["corner_id"], _g(r["vctrl_v"], "%.2f"), VERDICT.get(r["rc"], "exit %d" % r["rc"])))
    L.append("")
    if cmp:
        L += _comparison(cmp, jit)
    L += ["## Limits, repeated", "",
          "First-order estimate whose flicker part is an upper bound (DR-007 Limits); `.noise` about the operating point ignores the switching transients at the window's edges; one small-signal operating point per state, not a cyclostationary analysis; the PFD's own edge jitter, the reference and the divider/prescaler are not in the number; V_ctrl is a stated parameter, not a lock point (gate G4 open); the method-L loop gain is the design I_cp, not the corner's I_eff. Simulated, not measured.", ""]
    return "\n".join(L).rstrip("\n") + "\n"


# ---------------------------------------------------------------------------------------------- driver
def _convert(corner_id, run, out_dir):
    """`pump_noise.py convert` for one corner, as the CLI: its exit code is the verdict (0 written, 2 grader or pins, 3 no inputs)."""
    name = safe_name(corner_id)
    ni, details = out_dir / ("%s-noise-inputs.json" % name), out_dir / ("%s-details.json" % name)
    p = subprocess.run([sys.executable, "-I", str(CONVERTER), "convert", "--report", str(run["report"]), "--inputs", str(run["inputs"]),
                        "--corner", corner_id, "--bench-source", run["record_rel"], "--out", str(ni), "--details", str(details)],
                       capture_output=True, text=True)
    sys.stdout.write(p.stdout)
    sys.stderr.write(p.stderr)
    return p.returncode, ni, details


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", action="append", required=True, metavar="INPUTS=RUN_DIR",
                    help="an inputs file and the bench run directory it belongs to (its report.json.gz and the <dir>.md record); repeatable")
    ap.add_argument("--out-dir", required=True, help="records/<id>-conversion; created here once the gate passes")
    ap.add_argument("--id", required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--host", default="an unrecorded host")
    ap.add_argument("--date", default="an unrecorded time")
    ap.add_argument("--jitter-corner", help="also run scripts/run-jitter.sh on this corner's noise-inputs and compare with DR-007's illustration")
    ap.add_argument("--python", default=sys.executable, help="the interpreter handed to run-jitter.sh as PYTHON (needs numpy)")
    a = ap.parse_args(argv)
    out_dir = Path(a.out_dir)

    # The gate: read every inputs file, bench record and report, and refuse before creating anything.
    runs, refused = [], False
    for spec in a.run:
        inputs, run_dir = [Path(x).resolve() for x in spec.split("=", 1)]
        record, report = run_dir.with_suffix(".md"), run_dir / "report.json.gz"
        missing = [str(p) for p in (inputs, record, report) if not p.is_file()]
        if missing:
            print("convert-corners: not a file: %s (in %s)" % (", ".join(missing), spec), file=sys.stderr)
            return 1
        try:
            inp = pn.load_inputs(inputs)
            run = pn.parse_report(pn.load_report(report))
        except pn.InputError as exc:
            print("convert-corners: %s" % exc, file=sys.stderr)
            return 1
        inputs_ids, heading_ids, report_ids = list(inp), record_headings(record), [c["corner_id"] for c in run["corners"]]
        problems = id_set_problems(inputs_ids, heading_ids, report_ids)
        if len(set(safe_name(c) for c in report_ids)) != len(report_ids):
            problems.append("two report corners map to one file name")
        verdicts = pn.grade(run)
        label = run_dir.name.rsplit("-", 1)[-1]
        print("convert-corners: %s: inputs file %d, bench record headings %d, report corners %d; grader %d pass, %d fail; pin mismatches %d%s" % (
            label, len(inputs_ids), len(heading_ids), len(report_ids), len(verdicts) - sum(1 for v in verdicts.values() if v), sum(1 for v in verdicts.values() if v),
            len(run["pin_mismatches"]), "" if not problems else "; REFUSED, nothing written"))
        for pr in problems:
            print("convert-corners: corner-id set mismatch: %s" % pr, file=sys.stderr)
        refused = refused or bool(problems)
        runs.append({"label": label, "inputs": inputs, "inputs_rel": _rel(inputs), "inputs_sha256": _sha(inputs), "inputs_ids": inputs_ids,
                     "heading_ids": heading_ids, "report_ids": report_ids, "problems": problems, "record": record, "record_rel": _rel(record),
                     "record_sha256": _sha(record), "report": report, "report_rel": _rel(report), "report_sha256": _sha(report),
                     "job_ids": run["job_ids"], "pin_mismatches": run["pin_mismatches"], "n_pass": len(verdicts) - sum(1 for v in verdicts.values() if v),
                     "approx": sum(1 for c in inp.values() if c["i_eff"]["mode"] == "design_icp_approx"), "inp": inp, "run": run})
    if refused:
        return 1

    # Every set agrees: the record directory is created here and nowhere earlier.
    pn.ru.ensure_new(out_dir, Path(str(out_dir) + ".md"))
    out_dir.mkdir(parents=True)
    rows, cmp, jit, jit_ctx = [], None, {"record_id": None, "ps": None, "terms": {}}, None
    for r in runs:
        stage_dir = out_dir / r["label"]
        stage_dir.mkdir()
        for c in r["run"]["corners"]:
            rc, ni, details = _convert(c["corner_id"], r, stage_dir)
            rows.append({"corner_id": c["corner_id"], "rc": rc, "vctrl_v": c["vctrl_v"], "noise_inputs": ni, "details": json.loads(details.read_text()) if rc == 0 else None})
            if c["corner_id"] == a.jitter_corner:
                jit_ctx = (rows[-1], c, r["inp"][c["corner_id"]])
    if a.jitter_corner and not jit_ctx:
        print("convert-corners: --jitter-corner %s is in none of the reports converted here" % a.jitter_corner, file=sys.stderr)
    elif jit_ctx and jit_ctx[0]["rc"] != 0:
        print("convert-corners: --jitter-corner %s was not converted (%s): no jitter record" % (a.jitter_corner, VERDICT.get(jit_ctx[0]["rc"])), file=sys.stderr)
    elif jit_ctx:
        rc, rec, log = run_jitter(jit_ctx[0]["noise_inputs"], a.python)
        sys.stdout.write(log)
        if rc == 0 and rec is not None:
            jit["ps"], jit["terms"] = jitter_record_numbers(rec)
            jit["record_id"] = rec.stem
            if jit["terms"].get(pn.TERM) is None:
                print("convert-corners: the jitter record %s does not list %s" % (rec, pn.TERM), file=sys.stderr)
            else:
                cmp = compare_illustration(jit_ctx[1], jit_ctx[2], jit["terms"][pn.TERM])
                cmp["corner_id"], cmp["vctrl_v"] = a.jitter_corner, jit_ctx[0]["vctrl_v"]
        else:
            print("convert-corners: run-jitter.sh exit %d; no jitter record" % rc, file=sys.stderr)
    record = Path(str(out_dir) + ".md")
    record.write_text(record_markdown(a, runs, rows, cmp, jit))
    print("record: %s" % _rel(record))
    n_ok = sum(1 for x in rows if x["rc"] == 0)
    print("convert-corners: %d corners, %d converted, %d not written; jitter record %s" % (len(rows), n_ok, len(rows) - n_ok, jit["record_id"] or "none"))
    return 0 if n_ok == len(rows) and (not a.jitter_corner or cmp is not None) else 1


if __name__ == "__main__":
    sys.exit(main())
