#!/usr/bin/env python3
"""Render the PFD charge-vs-delay corner body and write its `klt sim` requests (issue #519).

    python3 -I sim/pfd/gen_pfd_corner_request.py                 # write pfd_balance.cir and request-{debug,stage1,stage2}.json
    python3 -I sim/pfd/gen_pfd_corner_request.py --check         # exit 1 if any of the four differs from what would be written today
    python3 -I sim/pfd/gen_pfd_corner_request.py schedule        # print the phase schedule (k phi_ps t_ref_ps t_fb_ps), one line per cycle

The body is `sim/pfd/pfd_sweep.spice.tmpl` -- the ONE deck the nominal `scripts/run-pfd-sweep.sh`
runs -- read as a circuit body: the cards before its `.control` block, the `.lib` card left to
`klt sim` (it writes one per process corner) and the FB PWL written out in place of the
template's `.include @@FB_FILE@@` (`corners.supply_waveforms` rescales only a top-level source).
Nothing about the circuit is decided here: the pinned PFD, `design/cp.sch`'s netlist, the
ideal 3.3 V rail, the 50 MHz REF, the CP output held at V_ctrl and the solver options are the
template's, so the corner run and the nominal run simulate the same deck.

What the corner request adds is the phase schedule (the one `scripts/run-pfd-sweep.sh` always ran,
now defined here and printed by `schedule` for that script too) turned into measurements: one
`.meas tran q<k> AVG i(VO)` per swept cycle over that cycle's charge window (Q_k = AVG x window;
the same trapezoid-on-the-solver's-points estimator the nominal script's awk applies), and two
`crossings` series, v(up) and v(dn) at VDD/2, from which `sim/pfd/pfd_balance.py` reads the UP and
DN pulse edges of every cycle. `sim/pfd/pfd_balance.py` grades and records the run.

Corner grid from `sim/corner_set.py`: the PFD and the pump hold HV MOS only, so the MIM and HBT
axes of the 135-point grid do not touch this deck (stage 1 = MOS {tt, ss, ff, sf, fs} x T {-40, 27,
125} C at 3.300 V, 15 points; stage 2 = SLOW / TYP / FAST x T x supply {2.970, 3.630} V, 18
sub-corners), and V_ctrl is a `corners.variants` axis over 1.65 V and 2.0 V, the list
`sim/pump-noise` ran so every corner here has a spectra record to convert. REF and FB are
rescaled with the rail (`corners.supply_waveforms`): a clock buffer on VDD drives the PFD.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import corner_set  # noqa: E402

ROOT = HERE.parents[1]
TEMPLATE = HERE / "pfd_sweep.spice.tmpl"
BODY = HERE / "pfd_balance.cir"
STAGES = {"request-stage1.json": 1, "request-stage2.json": 2, "request-debug.json": "debug"}
# The two netlists, as the committed body (next to this generator) includes them: scripts/fetch-pll.sh's
# sha256-verified PFD and design/netlist.sh's cp, both relative to sim/pfd/.
PFD_NETLIST = "../../.fetched/sg13g2-pll/design/netlist/pfd.spice"
CP_NETLIST = "../../design/netlist/cp.spice"

# ---- the deck, as the template writes it (scripts/run-pfd-sweep.sh keeps its own copy of none of this).
T_PS = 20000                      # T_ref = 20 ns (50 MHz), spec row 2
WARMUP = 4                        # cycles at +1 ns before the swept ones (excluded)
EDGE_PS = 100                     # REF / FB rise and fall time
FB_HIGH_PS = 5000                 # FB high time after its rising edge
LEVEL_V = 3.3                     # REF / FB logic high at the nominal rail; rescaled with VDD per corner
TMAX_PS = 25                      # tran max step: the nominal record's `.tran 25p TSTOP 0 25p`
VCTRL_LIST_V = (1.65, 2.0)        # row 7's lower compliance edge, and the probe's point (sim/pump-noise)
VARIANT = {1.65: "vctrl_1p65", 2.0: "vctrl_2p00"}
ICP_NOM_UA = 200                  # spec row 6 typical, for the record's comparison line

# ---- fleet sizing (sim.md "Three budgets, and the fleet's whole-job ceiling").
# One corner is one transient of the nominal sweep (433 s on a shared host with 2 threads, record
# 20261124-174920): 1500 s per unit leaves 3x over the slowest corner; 16 units per job run
# concurrently on the fleet's 16-vCPU instances, so a job's wall is about one unit's, and the
# stated job bound 3400 s stays under the 3600 s ceiling. At most 4 jobs (64 vCPU) in flight.
TIMEOUT_S = 1500
UNITS_PER_JOB = 16
CONCURRENT_JOBS = 4
JOB_TIMEOUT_S = 3400
CAPACITY_WAIT_S = 600


def phase_schedule():
    """[(k, phi_ps, t_ref_ps, t_fb_ps)] for every cycle of the one transient, the schedule the
    nominal sweep always ran: 4 warm-up cycles at +1 ns, then phi from -10 ns to +10 ns in 250 ps
    steps to -3 ns, 50 ps to -1 ns, 10 ps across zero, 50 ps to 3 ns and 250 ps to 10 ns."""
    phis = [1000] * WARMUP
    phis += list(range(-10000, -3000 + 1, 250))
    phis += list(range(-2950, -1000 + 1, 50))
    phis += list(range(-990, 990 + 1, 10))
    phis += list(range(1000, 3000 + 1, 50))
    phis += list(range(3250, 10000 + 1, 250))
    return [(k, phi, 20000 + k * T_PS, 20000 + k * T_PS + phi) for k, phi in enumerate(phis)]


def window_start_ps(sched):
    """{k: window start in ps}: cycle k's charge window is [first input edge of k - 1 ns, the same
    for k + 1); it holds every pulse of cycle k and none of cycle k - 1."""
    return {k: min(t_ref, t_fb) - 1000 for k, _, t_ref, t_fb in sched}


def window_end_ps(sched):
    """{k: window end in ps}: the next cycle's start, or one T_ref after its own for the last."""
    w = window_start_ps(sched)
    last = sched[-1][0]
    return {k: (w[k + 1] if k < last else w[k] + T_PS) for k in w}


def tstop_ps(sched):
    """The transient's end: one T_ref before the first cycle, every cycle, one T_ref after the last."""
    return 20000 + len(sched) * T_PS + 20000


def render_fb(sched):
    """The FB source: a PWL whose rising edge in cycle k is delayed by phi_k relative to REF's."""
    lines = ["VFB fb 0 PWL(0 0"]
    for _, _, _, t_fb in sched:
        lines.append("+ %dp 0 %dp %g %dp %g %dp 0" % (t_fb, t_fb + EDGE_PS, LEVEL_V, t_fb + FB_HIGH_PS, LEVEL_V, t_fb + FB_HIGH_PS + EDGE_PS))
    lines.append("+)")
    return "\n".join(lines) + "\n"


def render_body(pfd_netlist=PFD_NETLIST, cp_netlist=CP_NETLIST, sched=None):
    """The circuit body: the template's cards before `.control`, with its placeholders substituted.
    The FB PWL replaces the template's `.include @@FB_FILE@@` line. The `.lib` card is dropped
    (klt sim writes one per corner) and `temp` leaves the `.option` card (klt sim writes `.temp`
    per corner)."""
    fb = render_fb(sched or phase_schedule())
    cards = []
    for line in TEMPLATE.read_text().splitlines():
        s = line.strip()
        if s.lower().startswith(".control"):
            break
        if s.lower().startswith(".lib"):
            continue
        if s.lower().startswith(".option"):
            line = " ".join(tok for tok in line.split() if not tok.lower().startswith("temp="))
        cards.append(line)
    text = "\n".join(cards) + "\n"
    for ph, val in (("@@PFD_NETLIST@@", pfd_netlist), ("@@CP_NETLIST@@", cp_netlist)):
        if text.count(ph) != 1:
            raise SystemExit("%s: expected exactly one %s before its .control block, found %d" % (TEMPLATE.name, ph, text.count(ph)))
        text = text.replace(ph, val)
    if text.count(".include @@FB_FILE@@") != 1:
        raise SystemExit("%s: expected exactly one '.include @@FB_FILE@@' before its .control block" % TEMPLATE.name)
    text = text.replace(".include @@FB_FILE@@", fb.rstrip("\n"))
    if any("@@" in l for l in text.splitlines() if not l.lstrip().startswith("*")):
        raise SystemExit("%s: a placeholder survives in the body: %s" % (TEMPLATE.name, next(l for l in text.splitlines() if "@@" in l and not l.lstrip().startswith("*"))))
    return text


# ---------------------------------------------------------------------------------------------- request
def crossings(name, signal, w0_ps, tstop):
    """One `crossings` series: every VDD/2 crossing of the PFD output `signal` from the first swept
    cycle's window to the end of the transient (the warm-up cycles' pulses end before w0)."""
    return {"name": name, "crossings": {"signal": signal, "level": {"frac_of": "VDD", "fraction": 0.5},
                                        "edge": "either", "from": "%dp" % w0_ps, "to": "%dp" % tstop, "max": 4000}}


def measurements(sched=None):
    """Per-cycle charge (`.meas AVG i(VO)` over the cycle's window, in A; Q = AVG x window) for every
    swept cycle, then the UP and DN crossing series."""
    sched = sched or phase_schedule()
    w0, w1 = window_start_ps(sched), window_end_ps(sched)
    meas = [{"name": "q%d" % k, "spice": ".meas tran q%d AVG i(VO) FROM=%dp TO=%dp" % (k, w0[k], w1[k]), "unit": "A"}
            for k, _, _, _ in sched[WARMUP:]]
    meas.append(crossings("x_up", "v(up)", w0[WARMUP], tstop_ps(sched)))
    meas.append(crossings("x_dn", "v(dn)", w0[WARMUP], tstop_ps(sched)))
    return meas


def supply(stage):
    rails = [corner_set.V_STAGE1] if stage == 1 else list(corner_set.V_STAGE2)
    return {"VDD": rails, "VREF": rails, "VFB": rails}


def corners(stage):
    """The corner grid of a stage (1, 2 or 'debug'), from corner_set.py."""
    if stage == "debug":
        cs = {"process": ["mos_tt"], "supply_v": supply(1), "temperature_c": [27],
              "variants": [{"name": VARIANT[2.0], "sources": {"VO": 2.0}}]}
    else:
        cs = {"supply_v": supply(stage), "temperature_c": list(corner_set.TEMPS),
              "variants": [{"name": VARIANT[v], "sources": {"VO": v}} for v in VCTRL_LIST_V]}
        if stage == 1:
            # the .lib section names (mos_tt, ...), not the short corner names corner_set.MOS carries
            cs["process"] = [corner_set.section("mos", m) for m in corner_set.MOS]
        else:
            cs["process"] = [{"name": b, "sections": [corner_set.section("mos", corner_set.BUNDLE[b]["mos"])]}
                             for b in corner_set.BUNDLES]
    cs["supply_waveforms"] = ["VREF", "VFB"]
    return cs


def unit_count(cs):
    return len(cs["process"]) * len(cs["supply_v"]["VDD"]) * len(cs["variants"]) * len(cs["temperature_c"])


def options(keep_artifacts):
    return {
        "timeout_s": TIMEOUT_S, "keep_artifacts": keep_artifacts, "stage_model_inputs": True,
        "ngspice_init": ["set ngbehavior=hsa", "set measureprec=12", "set numdgt=10"],
        "osdi_preload": ["$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/psp103.osdi",
                         "$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/psp103_nqs.osdi"],
    }


def request(stage):
    cs = corners(stage)
    sched = phase_schedule()
    req = {
        "_comment": [
            "PFD charge-vs-delay bench per C-grid corner (issue #519): the inputs of the DR-007 section 3 method-N conversion, per corner and V_ctrl.",
            "One transient of sim/pfd/pfd_sweep.spice.tmpl (the nominal scripts/run-pfd-sweep.sh deck, rendered as a circuit body in pfd_balance.cir with the FB schedule in fb.inc): the pinned sg13g2-pll PFD driving design/cp.spice held at V_ctrl, phase stepped across 341 cycles in the one deck. One .meas AVG i(VO) per swept cycle over its charge window (Q_k = AVG x window) and two crossings series (v(up), v(dn) at VDD/2) come home in the report; sim/pfd/pfd_balance.py grades the corner (tau_0 bracketed, I_eff = central difference of Q across tau_0, the UP-only / DN-only / both-on / both-dumped durations at the bracketing cycles) and writes the record.",
            "REF and FB logic levels are rescaled with VDD (corners.supply_waveforms). Simulated, not measured; V_ctrl is a stated parameter, not the VCO's lock point (gate G4 open), so no number is a C-grid grade.",
        ],
        "netlist": BODY.name,
        "engine": "ngspice",
        "models": {"pdk": "ihp-sg13g2", "lib": corner_set.lib_path("mos")},
        "analysis": {"kind": "tran", "args": "25p %dp 0 25p" % tstop_ps(sched)},
        "measurements": measurements(sched),
        "corners": cs,
        "options": options(stage == "debug"),
        "backend": "batch",
        "batch": {"max_units_per_job": UNITS_PER_JOB, "max_concurrent_jobs": CONCURRENT_JOBS,
                  "job_timeout_s": JOB_TIMEOUT_S, "capacity_wait_s": CAPACITY_WAIT_S},
    }
    n = unit_count(cs)
    v = ", ".join("%g" % x for x in VCTRL_LIST_V)
    if stage == 1:
        req["_comment"].append("Stage 1 of the spec C-grid: MOS {tt,ss,ff,sf,fs} x T {-40,27,125} C at 3.300 V, each at V_ctrl {%s} V = %d corners (the HBT and MIM axes do not touch this netlist). Submitted with klt sim --backend batch --wait-for-capacity 600." % (v, n))
    elif stage == 2:
        req["_comment"].append("Stage 2 of the spec C-grid: SLOW/TYP/FAST (mos_ss/mos_tt/mos_ff here) x T {-40,27,125} C x supply {2.970,3.630} V (VDD; REF and FB levels follow), each at V_ctrl {%s} V = %d sub-corners. Submitted with klt sim --backend batch --wait-for-capacity 600." % (v, n))
    else:
        req["_comment"].append("Debug corner: mos_tt, 27 C, 3.300 V, V_ctrl = 2.0 V (the committed nominal sweep's point) = %d corner, its deck and ngspice log kept. Run before the C-grid submissions." % n)
    return req


def documents():
    """Every generated file as {path: text}."""
    docs = {BODY: render_body()}
    for name, stage in STAGES.items():
        docs[HERE / name] = json.dumps(request(stage), indent=1) + "\n"
    return docs


def write_all(docs):
    for path, text in docs.items():
        path.write_text(text)
        print("wrote %s" % path.relative_to(ROOT))
    return 0


def check_all(docs):
    bad = 0
    for path, text in docs.items():
        cur = path.read_text() if path.is_file() else None
        if cur == text:
            print("ok   %s is current" % path.relative_to(ROOT))
        else:
            bad += 1
            print("STALE %s: regenerate with python3 -I sim/pfd/gen_pfd_corner_request.py" % path.relative_to(ROOT))
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="compare the generated files with the ones on disk; write nothing")
    ap.add_argument("what", nargs="?", choices=["schedule"], help="'schedule': print the phase schedule and exit")
    a = ap.parse_args(argv)
    if a.what == "schedule":
        for k, phi, t_ref, t_fb in phase_schedule():
            print("%d %d %d %d" % (k, phi, t_ref, t_fb))
        return 0
    docs = documents()
    return check_all(docs) if a.check else write_all(docs)


if __name__ == "__main__":
    sys.exit(main())
