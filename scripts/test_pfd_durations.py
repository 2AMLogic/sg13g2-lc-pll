#!/usr/bin/env python3
"""Grader tests for the PFD charge-vs-delay bench (issue #519), PDK-free and stdlib-only: the
duration extraction on synthetic waveforms, the charge-balance readings against DR-007 section
3's illustration, the grader's named checks on deliberately broken corners, and the whole chain
(report -> grade -> inputs file -> `pump_noise.load_inputs` / `convert`) on a synthetic report.

    python3 -m pytest -q scripts/test_pfd_durations.py
"""
import argparse
import copy
import json
import math
import random
import re
import sys
from functools import partial
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sim"))
sys.path.insert(0, str(ROOT / "sim" / "pump-noise"))
sys.path.insert(0, str(ROOT / "sim" / "pfd"))
import gen_pfd_corner_request as gen  # noqa: E402
import gen_requests as gr  # noqa: E402  (the pump-noise request generator: the other bench on the same corner grid)
import pfd_balance as pb  # noqa: E402
import pump_noise as pn  # noqa: E402
import corner_set as cs  # noqa: E402  (the corner grid both benches sweep)
import record_util as ru  # noqa: E402  (the klt report reader and record plumbing both benches share)

T_REF = pb.T_REF_S
SCHED = gen.phase_schedule()
W0, W1 = gen.window_start_ps(SCHED), gen.window_end_ps(SCHED)


# ---------------------------------------------------------------------------------------------- synthetic PFD
def pfd_pulses(t_ref_ps, t_fb_ps, d_up=430.0, d_dn=440.0, t_reset=750.0, asym=10.0):
    """(up_rise, up_fall, dn_rise, dn_fall) in ps for one cycle of a tri-state PFD: the earlier input
    asserts its output first, the later input's edge resets both a reset delay later, and DN falls
    `asym` ps after UP (the nominal corner reads 10.9 ps)."""
    last = max(t_ref_ps, t_fb_ps)
    return (t_ref_ps + d_up, last + t_reset, t_fb_ps + d_dn, last + t_reset + asym)


def pulse_turns(edges_ps, edge_ps=100.0, vdd=3.3):
    """Sorted (t_ps, v) ramp vertices for `edge_ps` linear edges centred on each (rise, fall) pair."""
    turns = []
    for r, f in edges_ps:
        turns += [(r - edge_ps / 2, 0.0), (r + edge_ps / 2, vdd), (f - edge_ps / 2, vdd), (f + edge_ps / 2, 0.0)]
    turns.sort()
    return turns


def waveform_vertices(edges_ps, edge_ps=100.0, t_start_ps=0.0, t_end_ps=7.0e6, vdd=3.3):
    """(t, v) at the sorted pulse ramp vertices plus window-padding endpoints, for bulk fixtures that
    need the exact crossings without dense uniform sampling."""
    turns = pulse_turns(edges_ps, edge_ps=edge_ps, vdd=vdd)
    assert not turns or (t_start_ps <= turns[0][0] and turns[-1][0] <= t_end_ps)
    pts = [(t_start_ps, 0.0)] + turns + [(t_end_ps, 0.0)]
    return [tp * 1e-12 for tp, _ in pts], [vp for _, vp in pts]


def sample_waveform(edges_ps, step_ps=5.0, edge_ps=100.0, t_start_ps=0.0, t_end_ps=7.0e6, vdd=3.3):
    """(t, v) of a pulse train with `edge_ps` linear edges centred on the given [rise, fall] pairs
    (so the VDD/2 crossing is exactly at the nominal edge), sampled every step_ps: the edge finder
    interpolates between samples, as it does on ngspice's own non-uniform points."""
    pts = [(0.0, 0.0)] + pulse_turns(edges_ps, edge_ps=edge_ps, vdd=vdd) + [(t_end_ps, 0.0)]
    t, v = [], []
    j = 0
    for i in range(int(t_start_ps / step_ps), int(t_end_ps / step_ps) + 1):
        ti = i * step_ps
        while j + 1 < len(pts) - 1 and pts[j + 1][0] <= ti:
            j += 1
        (t0, v0), (t1, v1) = pts[j], pts[j + 1]
        t.append(ti * 1e-12)
        v.append(v0 if t1 <= t0 else v0 + (v1 - v0) * (ti - t0) / (t1 - t0))
    return t, v


def synthetic_corner(phi_ps, q_c=None, glitch_at=None, vdd=3.3, sampled=True):
    """A parsed-corner row for one cycle: the pulse edges from a synthetic PFD and the four
    durations, with Q from a model Q(phi) = I_eff x (phi - tau_0) when q_c is not given.
    Uses 5 ps uniform sampling by default; bulk fixtures pass `sampled=False` to pass the exact
    ramp vertices to `crossings_from_samples`."""
    k = WARMUP_K + [r[1] for r in SCHED[gen.WARMUP:]].index(phi_ps)
    _, _, t_ref, t_fb = SCHED[k]
    up_r, up_f, dn_r, dn_f = pfd_pulses(t_ref, t_fb)
    edges = [(up_r, up_f)]
    if glitch_at == phi_ps:
        edges.append((t_ref + 1800.0, t_ref + 1850.0))  # a second UP pulse in the same cycle, after the first
    waveform = sample_waveform if sampled else waveform_vertices
    t, v = waveform(edges, t_start_ps=W0[k] - 2000, t_end_ps=W1[k] + 2000, vdd=vdd)
    t2, v2 = waveform([(dn_r, dn_f)], t_start_ps=W0[k] - 2000, t_end_ps=W1[k] + 2000, vdd=vdd)
    xu = pb.crossings_from_samples(t, v, vdd / 2)
    xd = pb.crossings_from_samples(t2, v2, vdd / 2)
    a, b = W0[k] * 1e-12, W1[k] * 1e-12
    up_iv, up_bad = pb.pulse_intervals(xu[0], xu[1], a, b)
    dn_iv, dn_bad = pb.pulse_intervals(xd[0], xd[1], a, b)
    return {"k": k, "phi_ps": phi_ps, "t_ref_s": t_ref * 1e-12, "t_fb_s": t_fb * 1e-12, "window_s": (a, b),
            "avg_a": None, "q_c": q_c, "up_iv": up_iv, "dn_iv": dn_iv, "bad_edges": up_bad + dn_bad,
            "dur": pb.state_durations(up_iv, dn_iv), "x": (xu, xd)}


WARMUP_K = SCHED[gen.WARMUP][0]
TAU0, I_EFF = 945.0, 183e-6


def model_q(phi_ps):
    return I_EFF * (phi_ps - TAU0) * 1e-12


def synthetic_rows(glitch_at=None, q_fn=model_q):
    rows = []
    for k, phi, t_ref, t_fb in SCHED[gen.WARMUP:]:
        rows.append(synthetic_corner(phi, q_c=(None if q_fn is None else q_fn(phi)), glitch_at=glitch_at, sampled=False))
    return rows


def synthetic_corner_dict(rows, status="pass", vctrl=2.0, vdd=3.3):
    x_up = {"status": "pass", "truncated": False, "level": vdd / 2, "times": [], "edges": []}
    x_dn = {"status": "pass", "truncated": False, "level": vdd / 2, "times": [], "edges": []}
    for r in rows:
        for dst, src in ((x_up, r["x"][0]), (x_dn, r["x"][1])):
            dst["times"] += [tt for tt in src[0] if r["window_s"][0] <= tt < r["window_s"][1]]
            dst["edges"] += [e for tt, e in zip(src[0], src[1]) if r["window_s"][0] <= tt < r["window_s"][1]]
    return {"corner_id": "mos_tt/VDD=%s_VFB=%s_VO=%s_VREF=%sV/27C/@vctrl_2p00" % (("%.3f" % vdd), ("%.3f" % vdd), ("%.3f" % vctrl), ("%.3f" % vdd)),
            "process": "mos_tt", "sections": ["mos_tt"], "temperature_c": 27.0,
            "supply_v": {"VDD": vdd, "VFB": vdd, "VO": vctrl, "VREF": vdd}, "vctrl_v": vctrl, "variant": "vctrl_2p00",
            "status": status, "runtime_s": 148.0, "diagnostics": [], "x": {"x_up": x_up, "x_dn": x_dn}, "rows": rows}


# ---------------------------------------------------------------------------------------------- durations on a synthetic waveform
@pytest.mark.parametrize("phi", [-2000.0, -100.0, 0.0, 100.0, 940.0, 950.0, 2000.0])
def test_durations_from_synthetic_waveform(phi):
    """The four durations of one cycle, read from sampled UP and DN waveforms, equal the pulse
    edges the waveform was built from (to the 5 ps sample grid's interpolation error) and make
    one T_ref: UP-only grows with phi > 0, DN-only with phi < 0, both-on is the reset overlap."""
    r = synthetic_corner(phi)
    _, _, t_ref, t_fb = SCHED[r["k"]]
    up_r, up_f, dn_r, dn_f = pfd_pulses(t_ref, t_fb)
    d = r["dur"]
    both = min(up_f, dn_f) - max(up_r, dn_r)
    up_only = (up_f - up_r) - both
    dn_only = (dn_f - dn_r) - both
    assert r["bad_edges"] == 0 and len(r["up_iv"]) == 1 and len(r["dn_iv"]) == 1
    for got, want in ((d["both_s"], both), (d["up_s"], up_only), (d["dn_s"], dn_only)):
        assert got * 1e12 == pytest.approx(want, abs=1.0)
    assert d["off_s"] == pytest.approx(T_REF - (both + up_only + dn_only) * 1e-12, abs=1e-15)
    assert sum(d.values()) == pytest.approx(T_REF, rel=1e-9)
    if phi > 0:
        assert d["up_s"] > d["dn_s"]
    elif phi < 0:
        assert d["dn_s"] > d["up_s"]
    else:
        assert d["up_s"] * 1e12 == pytest.approx(10.0, abs=1.0) and d["dn_s"] * 1e12 == pytest.approx(10.0, abs=1.0)


def test_glitched_pulse_is_counted_not_averaged():
    """A second UP pulse in a cycle is reported as two intervals, never merged into one width."""
    r = synthetic_corner(940.0, glitch_at=940.0)
    assert len(r["up_iv"]) == 2 and len(r["dn_iv"]) == 1


def test_bulk_synthetic_rows_use_pulse_vertices_and_match_sampled_crossings(monkeypatch):
    """Bulk grader fixtures feed the ramp vertices and window endpoints to `crossings_from_samples`
    instead of a 5 ps grid, return fresh rows per caller, and match the 5 ps sampled crossings."""
    real_crossings = pb.crossings_from_samples
    sample_counts = []

    def counted_crossings(t, y, level):
        sample_counts.append(len(t))
        return real_crossings(t, y, level)

    monkeypatch.setattr(pb, "crossings_from_samples", counted_crossings)
    rows = synthetic_rows()
    assert len(sample_counts) == 2 * len(SCHED[gen.WARMUP:])
    assert sum(sample_counts) == 6 * 2 * len(SCHED[gen.WARMUP:])

    # Focused single-cycle calls retain dense 5 ps sampling.
    sample_counts.clear()
    sampled_940 = synthetic_corner(940.0)
    assert len(sample_counts) == 2 and all(n > 1000 for n in sample_counts)
    assert len(sampled_940["up_iv"]) == 1 and len(sampled_940["dn_iv"]) == 1

    # Fresh rows per caller so mutations in one grader test never leak to the next.
    fresh = synthetic_rows()
    rows[0]["q_c"] = None
    assert fresh[0]["q_c"] is not None

    # Representative clean and glitched phases match the 5 ps sampled crossings.
    by_phi = {r["phi_ps"]: r for r in fresh}
    for phi in (-2000.0, -100.0, 0.0, 100.0, 940.0, 950.0, 2000.0):
        ref = synthetic_corner(phi)
        got = by_phi[phi]
        for (gt, ge), (rt, re_) in zip(got["x"], ref["x"]):
            assert ge == re_
            assert len(gt) == len(rt)
            assert all(abs(a - b) < 1e-21 for a, b in zip(gt, rt))
        for key in ("up_iv", "dn_iv"):
            assert len(got[key]) == len(ref[key])
            assert all(abs(a - b) < 1e-21 for gp, rp in zip(got[key], ref[key]) for a, b in zip(gp, rp))
        assert got["bad_edges"] == ref["bad_edges"]

    for glitch_phi in (940.0, 950.0):
        ref = synthetic_corner(glitch_phi, glitch_at=glitch_phi)
        got = {r["phi_ps"]: r for r in synthetic_rows(glitch_at=glitch_phi)}[glitch_phi]
        for (gt, ge), (rt, re_) in zip(got["x"], ref["x"]):
            assert ge == re_
            assert len(gt) == len(rt)
            assert all(abs(a - b) < 1e-21 for a, b in zip(gt, rt))
        assert len(got["up_iv"]) == 2 and len(got["dn_iv"]) == 1


def test_crossing_edge_finder_convention():
    """klt sim's crossing convention: y0 < level <= y1 rises, y0 > level >= y1 falls, linear between
    the samples; a sample exactly on the level counts once."""
    t = [0.0, 1e-9, 2e-9, 3e-9, 4e-9]
    y = [0.0, 0.0, 3.3, 3.3, 0.0]
    times, edges = pb.crossings_from_samples(t, y, 1.65)
    assert edges == ["rise", "fall"]
    assert times[0] == pytest.approx(1.5e-9) and times[1] == pytest.approx(3.5e-9)
    assert pb.crossings_from_samples([0.0, 1e-9], [1.65, 3.3], 1.65)[1] == []          # starts on the level: no crossing


def test_pulse_windows_match_full_scan_across_the_schedule():
    windows = [(W0[k] * 1e-12, W1[k] * 1e-12) for k, *_ in SCHED[gen.WARMUP :]]
    times, edges = [], []
    for a, b in windows:
        # Two pulses, including one of zero width, plus leading and trailing unpaired edges.
        mid = (a + b) / 2
        times.extend([a, a, a, mid, (mid + b) / 2, (mid + b) / 2])
        edges.extend(["fall", "rise", "fall", "rise", "fall", "rise"])
    times.append(windows[-1][1])
    edges.append("fall")
    read = pb._pulse_window_reader(times, edges)
    for a, b in windows:
        assert read(a, b) == pb.pulse_intervals(times, edges, a, b)


@pytest.mark.parametrize(
    "times, edges",
    [
        ([3, 1, 2, 0], ["rise", "rise", "fall", "fall"]),
        ([0, 1, math.nan, 2], ["rise", "rise", "fall", "fall"]),
        ([-math.inf, 1, 2, math.inf], ["fall", "rise", "fall", "rise"]),
        ([0, 1, 2, math.nan], ["rise", "rise", "fall"]),
        ([0, 1], ["rise", "fall", "rise"]),
        ([], ["rise"]),
    ],
)
def test_pulse_windows_preserve_pair_order_and_zip_length(times, edges):
    read = pb._pulse_window_reader(times, edges)
    for a, b in [(-1, 1), (1, 3), (-math.inf, math.inf)]:
        assert read(a, b) == pb.pulse_intervals(times, edges, a, b)


@pytest.mark.parametrize(
    "record",
    [
        "20261201-030332-dd1c6d6-debug",
        "20261201-030715-dd1c6d6-stage1",
        "20261201-034004-13c0aaa-stage2",
    ],
)
def test_recorded_pulse_windows_match_full_scan(record, monkeypatch):
    directory = ROOT / "sim/pfd/records" / record
    report = ru.load_report(directory / "report.json.gz")
    request = ru.load_report(directory / "request.json")
    full_scan = pb.pulse_intervals
    visits = 0

    def counted(times, edges, a, b):
        nonlocal visits
        visits += min(len(times), len(edges))
        return full_scan(times, edges, a, b)

    monkeypatch.setattr(pb, "pulse_intervals", counted)
    run = pb.parse_report(report, request)
    total_edges = sum(len(x["edges"]) for c in run["corners"] for x in c["x"].values())
    assert 0 < visits <= total_edges

    monkeypatch.setattr(
        pb,
        "_pulse_window_reader",
        lambda times, edges: partial(full_scan, times, edges),
    )
    reference = pb.parse_report(report, request)
    assert run == reference
    assert pb.grade(run) == pb.grade(reference)


# ---------------------------------------------------------------------------------------------- the nominal reader's window integral (issue #573)
def full_scan_charge(t, i, wa, wb):
    """(charge, pairs kept) of `nominal`'s per-window integral before #573, kept as the oracle: every pair of
    the trace is examined and the ones with both samples in [wa, wb) are summed in time order."""
    q, kept = 0.0, 0
    for j in range(1, len(t)):
        if t[j - 1] >= wa and t[j] < wb:
            q += 0.5 * (i[j - 1] + i[j]) * (t[j] - t[j - 1])
            kept += 1
    return q, kept


class Counted(list):
    """A list that counts the items read from it."""
    def __init__(self, items):
        super().__init__(items)
        self.reads = 0

    def __getitem__(self, idx):
        self.reads += 1
        return list.__getitem__(self, idx)


def test_window_charge_keeps_the_full_scan_s_window_rule():
    """`window_charge` integrates the pairs the full scan did under the window rule [wa, wb): a sample
    exactly at wa starts an eligible pair, one exactly at wb ends none, a pair straddling either edge is
    out, a window with fewer than two samples integrates to 0, and a repeated time point is a zero-width
    pair like any other."""
    t = [0.0, 1.0, 2.0, 3.0, 4.0]
    i = [0.0, 1.0, 2.0, 3.0, 4.0]                                   # pair j is worth j - 0.5
    for wa, wb, want, kept in ((1.0, 3.0, 1.5, 1),                  # (1, 2) alone: (2, 3) ends on wb
                               (0.0, 5.0, 8.0, 4),                  # every pair
                               (0.5, 2.5, 1.5, 1),                  # (0, 1) straddles wa
                               (1.5, 3.5, 2.5, 1),                  # both edges straddled
                               (2.0, 3.0, 0.0, 0),                  # one sample inside: no pair
                               (2.0, 2.0, 0.0, 0), (4.0, 9.0, 0.0, 0), (-5.0, 0.0, 0.0, 0)):   # empty, past the end, before the start
        assert full_scan_charge(t, i, wa, wb) == (want, kept), (wa, wb)
        assert pb.window_charge(t, i, wa, wb) == want, (wa, wb)
    t = [0.0, 1.0, 1.0, 2.0, 3.0, 3.0, 3.0, 4.0]                    # repeated time points, as ngspice writes them
    i = [0.0, 1.0, 4.0, 2.0, 3.0, 5.0, 6.0, 4.0]
    for wa in (-1.0, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5):
        for wb in (wa, wa + 0.25, wa + 0.5, wa + 1.0, wa + 1.5, wa + 2.0, wa + 3.0, 8.0):
            assert pb.window_charge(t, i, wa, wb) == full_scan_charge(t, i, wa, wb)[0], (wa, wb)


def test_window_charge_is_the_full_scan_over_the_whole_schedule():
    """The 337 charge windows over a synthetic trace of the nominal sweep's span (jittered steps, every
    window's start on a sample, some twice, pairs straddling its start and its end): the bounded loop
    returns the full scan's charge bit for bit, and reads the current twice per kept pair and nowhere
    else, where the full scan walked the whole trace once per window (#573)."""
    step_ps, rng = 1000.0, random.Random(573)
    pts = [j * step_ps + rng.uniform(-0.4 * step_ps, 0.4 * step_ps) for j in range(int(gen.tstop_ps(SCHED) / step_ps) + 1)]
    for k in range(gen.WARMUP, len(SCHED)):
        pts += [W0[k], W0[k], W0[k] - 7.0, W1[k] - 13.0]           # on the start, again, straddling the start, straddling the end
    t = sorted(p * 1e-12 for p in pts)
    i = [2e-4 + 1e-4 * math.sin(1e7 * tt) + 5e-5 * math.cos(3e7 * tt) for tt in t]
    for k, phi, _, _ in SCHED[gen.WARMUP:]:
        wa, wb = W0[k] * 1e-12, W1[k] * 1e-12
        want, kept = full_scan_charge(t, i, wa, wb)
        cur = Counted(i)
        got = pb.window_charge(t, cur, wa, wb)
        assert got == want != 0.0 and kept > 0, phi
        assert cur.reads == 2 * kept, phi


# ---------------------------------------------------------------------------------------------- charge balance
def test_charge_balance_is_dr007_illustration():
    """DR-007 section 3's illustration: 940 ps -> -0.0478 uA, 950 ps -> +0.0437 uA averaged over the
    20 ns period give I_eff = 183 uA and tau_0 near 945 ps; the durations at tau_0 are the
    bracket's linear interpolation."""
    rows = synthetic_rows()
    bal = pb.charge_balance(rows)
    assert (bal["lo"]["phi_ps"], bal["hi"]["phi_ps"]) == (940, 950)
    assert bal["i_eff_a"] * 1e6 == pytest.approx(183.0, abs=0.05)
    assert bal["tau0_ps"] == pytest.approx(945.0, abs=0.01)
    f = bal["frac"]
    for key in pn.DURATIONS:
        assert bal["dur"][key] == pytest.approx(bal["lo"]["dur"][key] + f * (bal["hi"]["dur"][key] - bal["lo"]["dur"][key]))
    assert sum(bal["dur"].values()) == pytest.approx(T_REF, rel=1e-9)
    assert 0.0 < f < 1.0


def test_charge_balance_uses_the_first_sign_change():
    """tau_0 is the FIRST negative-to-positive sign change in increasing phi (the nominal record's
    phi0), not a later one."""
    rows = synthetic_rows()
    for r in rows:                      # a second crossing far above tau_0
        if r["phi_ps"] >= 5000:
            r["q_c"] = -abs(r["q_c"]) if r["phi_ps"] < 7000 else abs(r["q_c"])
    bal = pb.charge_balance(rows)
    assert bal["tau0_ps"] == pytest.approx(945.0, abs=0.01)


def test_no_sign_change_gives_no_balance():
    assert pb.charge_balance(synthetic_rows(q_fn=lambda p: -abs(model_q(p)) - 1e-15)) is None
    assert pb.charge_balance(synthetic_rows(q_fn=None)) is None


# ---------------------------------------------------------------------------------------------- grader
def codes(fails):
    return [code for code, _ in fails]


def test_grader_passes_a_clean_corner_and_sets_its_balance():
    c = synthetic_corner_dict(synthetic_rows())
    assert pb.grade_corner(c) == []
    assert c["balance"]["i_eff_a"] * 1e6 == pytest.approx(183.0, abs=0.05)


def test_grader_refuses_a_corner_klt_did_not_run():
    c = synthetic_corner_dict(synthetic_rows(), status="error")
    c["diagnostics"] = [{"severity": "error", "code": "engine_aborted", "message": "x"}]
    assert codes(pb.grade_corner(c)) == ["CORNER_ERROR"]


def test_grader_named_checks():
    rows = synthetic_rows(); rows[100]["q_c"] = None
    assert "CURVE_INCOMPLETE" in codes(pb.grade_corner(synthetic_corner_dict(rows)))
    rows = synthetic_rows(q_fn=lambda p: -abs(model_q(p)) - 1e-15)
    got = codes(pb.grade_corner(synthetic_corner_dict(rows)))
    assert "TAU0_NOT_FOUND" in got and "Q_NOT_POSITIVE_ABOVE" in got
    rows = synthetic_rows(q_fn=lambda p: abs(model_q(p)) + 1e-15)
    got = codes(pb.grade_corner(synthetic_corner_dict(rows)))
    assert "TAU0_NOT_FOUND" in got and "Q_NOT_NEGATIVE_BELOW" in got
    rows = synthetic_rows(glitch_at=950.0)
    assert "PULSE_SHAPE" in codes(pb.grade_corner(synthetic_corner_dict(rows)))
    rows = synthetic_rows(q_fn=lambda p: 1e-3 * (p - 945.0) * 1e-12)     # 1000 uA per ps: 5.5x I_cp... far outside
    assert "I_EFF_RANGE" in codes(pb.grade_corner(synthetic_corner_dict(rows)))
    rows = synthetic_rows()
    for r in rows:                     # a 3 fC downward step 20 ps above tau_0: not single-valued there
        if 960 <= r["phi_ps"] <= 1000:
            r["q_c"] -= 3e-15
    assert "Q_NONMONOTONE_NEAR_TAU0" in codes(pb.grade_corner(synthetic_corner_dict(rows)))
    c = synthetic_corner_dict(synthetic_rows())
    c["x"]["x_up"]["truncated"] = True
    assert "CROSSINGS_TRUNCATED" in codes(pb.grade_corner(c))


# ---------------------------------------------------------------------------------------------- the whole chain on a synthetic report
def synthetic_report(corners):
    return {"schema_version": 3, "status": "pass", "corner_count": len(corners), "corners": corners,
            "environment": {"engine": "ngspice", "engine_version": "47", "engine_host": "worker", "backend": "batch",
                            "netlist_sha256": "x" * 64, "netlist_closure": [
                                {"path": ".fetched/sg13g2-pll/design/netlist/pfd.spice", "sha256": "a" * 64}, {"path": "design/netlist/cp.spice", "sha256": "b" * 64}],
                            "remote": {"job_id": "klt-sim-synthetic", "runner_klt_version": "0.9.0", "instance_type": "c7i.4xlarge"}},
            "provenance": {"klt_version": "0.9.3"}}


def klt_corner(c_dict):
    """A klt-shaped corner (what the report carries) from a parsed synthetic one."""
    meas = [{"name": "q%d" % r["k"], "value": r["q_c"] / (r["window_s"][1] - r["window_s"][0]) if r["q_c"] is not None else None, "unit": "A", "status": "pass"}
            for r in c_dict["rows"]]
    for name in ("x_up", "x_dn"):
        x = c_dict["x"][name]
        meas.append({"name": name, "value": len(x["times"]), "status": "pass",
                     "crossings": {"times": x["times"], "edges": x["edges"], "truncated": False, "level": x["level"]}})
    return {"corner_id": c_dict["corner_id"], "process": c_dict["process"], "supply_v": c_dict["supply_v"], "temperature_c": c_dict["temperature_c"],
            "variant": c_dict["variant"], "status": c_dict["status"], "runtime_s": 148.0, "measurements": meas, "diagnostics": []}


def test_report_to_inputs_file_chain(tmp_path):
    """A synthetic klt report through the parser and grader to the inputs file `pump_noise.py
    convert` reads: every corner passes, the file loads with pump_noise.load_inputs, every entry's
    durations make one T_ref at the corner's V_ctrl, and convert produces finite numbers."""
    corners = []
    for vctrl, vname, sec, temp in ((2.0, "vctrl_2p00", "mos_tt", 27), (1.65, "vctrl_1p65", "mos_ss", -40)):
        d = synthetic_corner_dict(synthetic_rows(), vctrl=vctrl)
        d["variant"] = vname; d["process"] = sec; d["sections"] = [sec]; d["temperature_c"] = temp
        d["corner_id"] = "%s/VDD=3.300_VFB=3.300_VO=%.3f_VREF=3.300V/%dC/@%s" % (sec, vctrl, temp, vname)
        corners.append(klt_corner(d))
    rep = synthetic_report(corners)
    run = pb.parse_report(rep)
    verdicts = pb.grade(run)
    assert all(not v for v in verdicts.values()), verdicts
    assert [c["balance"]["tau0_ps"] for c in run["corners"]] == [pytest.approx(945.0, abs=0.01)] * 2
    # the netlist closure reaches the run and every corner: both blocks' sha256, never None (rendered `n/a`)
    assert (run["pfd_sha256"], run["cp_sha256"]) == ("a" * 64, "b" * 64)
    assert all((c["pfd_sha256"], c["cp_sha256"]) == ("a" * 64, "b" * 64) for c in run["corners"])
    # the pump-noise side: the same two points, spelled with its VHI source
    pn_rep = {"corners": [{"corner_id": "%s/VCTRL=%.3f_VDD=3.300_VHI=3.300V/%dC/@%s" % (sec, vctrl, temp, vname), "process": sec,
                           "temperature_c": temp, "supply_v": {"VDD": 3.3, "VHI": 3.3, "VCTRL": vctrl}, "variant": vname}
                          for vctrl, vname, sec, temp in ((2.0, "vctrl_2p00", "mos_tt", 27), (1.65, "vctrl_1p65", "mos_ss", -40))]}
    pn_run = pn.parse_report(pn_rep)
    doc, missing = pb.inputs_document(run, verdicts, pn_run, "sim/pfd/records/synthetic.md")
    assert missing == [] and len(doc["corners"]) == 2
    path = tmp_path / "inputs.json"
    path.write_text(json.dumps(doc))
    loaded = pn.load_inputs(path)
    assert set(loaded) == {c["corner_id"] for c in pn_rep["corners"]}
    for cid, inp in loaded.items():
        assert abs(sum(inp["durations"][k] for k in pn.DURATIONS) - inp["t_ref_s"]) < 1e-3 * inp["t_ref_s"]
        assert inp["i_eff"]["mode"] == "bench_extracted" and inp["i_eff"]["value_a"] * 1e6 == pytest.approx(183.0, abs=0.05)
        spec = {s: [1e-11] * pn.n_points() for s in pn.STATE_NAMES}
        by_state = {s: inp["durations"][k] for s, k in zip(pn.STATE_NAMES, pn.DURATIONS)}   # noise_inputs' own mapping
        s_phi, l_in, dbc = pn.convert(spec, inp["i_eff"]["value_a"], by_state, inp["t_ref_s"])
        assert all(math.isfinite(v) and v > 0 for v in s_phi)
    # a pump-noise corner with no passing PFD corner is missing, never 0
    pn_rep["corners"].append({"corner_id": "mos_ff/VCTRL=2.000_VDD=3.300_VHI=3.300V/125C/@vctrl_2p00", "process": "mos_ff", "temperature_c": 125,
                              "supply_v": {"VDD": 3.3, "VHI": 3.3, "VCTRL": 2.0}, "variant": "vctrl_2p00"})
    doc, missing = pb.inputs_document(run, verdicts, pn.parse_report(pn_rep), "x")
    assert missing == ["mos_ff/VCTRL=2.000_VDD=3.300_VHI=3.300V/125C/@vctrl_2p00"] and len(doc["corners"]) == 2
    # a corner that fails the grader is never written as an input
    bad = copy.deepcopy(run)
    for r in bad["corners"][0]["rows"]:
        r["q_c"] = None
    doc, missing = pb.inputs_document(bad, pb.grade(bad), pn.parse_report(pn_rep), "x")
    assert len(doc["corners"]) == 1 and len(missing) == 2


def test_report_with_a_lost_shard_slot_parses():
    """A sharded run a Spot reclaim interrupted: `remote.fleet[]` carries a null slot for the lost
    shard, its units come back `lost_shard`, and the run is resumable. The parser reads the job ids
    null-safe and the grader refuses the lost units by name (CORNER_ERROR), never as numbers."""
    rep = synthetic_report([klt_corner(synthetic_corner_dict(synthetic_rows()))])
    rep["status"], rep["passed"], rep["errored"] = "error", 0, 1
    rep["corners"][0]["status"] = "error"
    rep["corners"][0]["diagnostics"] = [{"severity": "error", "code": "lost_shard", "message": "batch shard lost"}]
    rep["corners"][0]["measurements"] = []
    rem = rep["environment"]["remote"]
    rem["job_id"] = "klt-sim-done"
    rem["fleet"] = [None, {"job_id": "klt-sim-done", "state": "done", "instance_type": "c7i.4xlarge", "runner_klt_version": "0.9.0"}]
    rem["job_ids"] = ["klt-sim-done"]
    rem["unrun_units"], rem["resumable"] = 1, True
    run = pb.parse_report(rep)
    assert run["job_ids"] == ["klt-sim-done"] and run["runner_klt_version"] == "0.9.0" and run["instance_type"] == "c7i.4xlarge"
    [(code, message)] = list(pb.grade(run).values())[0]
    assert code == "CORNER_ERROR" and "lost_shard" in message
    assert pb.charge_balance(run["corners"][0]["rows"]) is None


def test_record_writes_the_ten_fields_per_corner(tmp_path):
    rep = synthetic_report([klt_corner(synthetic_corner_dict(synthetic_rows()))])
    run = pb.parse_report(rep)                     # the chain cmd_record runs: parse, grade (sets each balance), render
    verdicts = pb.grade(run)
    assert verdicts == {run["corners"][0]["corner_id"]: []}
    prov = {"id": "x", "label": "synthetic", "scope_note": "fixture", "commit": "0" * 7, "replay": True, "host": "h", "date": "d",
            "tables": "full", "pfd_commit": "e71ff61", "request": "r", "request_sha256": "1", "body": "b", "body_sha256": "2",
            "template_sha256": "3", "generator_sha256": "4", "report": "p", "pfd_sha256_now": None, "cp_sha256_now": None}
    md = pb.record_markdown(run, prov, verdicts)
    for n in range(1, 11):
        assert ("%d. " % n) in md
    assert "simulated, not measured" in md and "tau_0 = 945.00 ps" in md and "I_eff = 183.00 uA" in md
    assert re.sub(r"(?i)simulated, not measured", "", md).lower().count("measured") == 0 and "extracted from the simulation" in md
    assert "Nominal comparison" in md and "within tolerance" in md
    # DR-007 section 5 field 1 names both blocks' sha256 from the closure, in the header and in every corner block
    assert "sha256 `n/a`" not in md
    assert "charge pump `design/netlist/cp.spice` `%s` (current file `n/a`)" % ("b" * 64) in md      # replayed: no current file claimed
    assert "1. Blocks: PFD `pfd.spice` sha256 `%s`; charge pump `cp.spice` sha256 `%s` (see the run header)." % ("a" * 64, "b" * 64) in md


def test_record_provenance_fails_closed_on_a_missing_or_stale_netlist_hash(tmp_path, monkeypatch):
    """`record` of a fresh run refuses a report whose `netlist_closure` carries no sha256 for the charge
    pump or the PFD, one whose sha256 is not the current file's, and a current file it cannot hash: a
    missing hash is never written as `n/a` beside a result (the stale-netlist guard used to be skipped
    silently whenever the hash was None)."""
    files = {pb.ROOT / pb.CP_NETLIST: "b" * 64, pb.ROOT / pb.PFD_NETLIST: "a" * 64}
    monkeypatch.setattr(ru, "sha", lambda p: files.get(Path(p)))     # the current-file hashes `record` compares are sim/record_util.py's

    def provenance(mutate):
        rep = synthetic_report([klt_corner(synthetic_corner_dict(synthetic_rows()))])
        mutate(rep)
        (tmp_path / "report.json").write_text(json.dumps(rep))
        (tmp_path / "request.json").write_text("{}")
        ns = argparse.Namespace(dir=str(tmp_path), report="report.json", replay=False, commit="0" * 7, id="x", label="l",
                                scope_note="s", host="h", date="d", dir_rel=None, tables="summary")
        return pb._record_provenance(ns)

    def closure(r):
        return r["environment"]["netlist_closure"]

    def drop_cp(r):
        closure(r).pop(1)

    def unhashed_cp(r):
        closure(r)[1] = {"path": "design/netlist/cp.spice"}

    def stale_cp(r):
        closure(r)[1] = {"path": "design/netlist/cp.spice", "sha256": "c" * 64}

    def stale_pfd(r):
        closure(r)[0] = {"path": "design/netlist/pfd.spice", "sha256": "c" * 64}

    run, prov = provenance(lambda r: None)
    assert (run["pfd_sha256"], run["cp_sha256"], prov["pfd_sha256_now"], prov["cp_sha256_now"]) == ("a" * 64, "b" * 64, "a" * 64, "b" * 64)
    for mutate in (drop_cp, unhashed_cp, stale_cp, stale_pfd):
        with pytest.raises(SystemExit):
            provenance(mutate)
    files[pb.ROOT / pb.CP_NETLIST] = None                 # the current design/netlist/cp.spice is not there to hash
    with pytest.raises(SystemExit):
        provenance(lambda r: None)


WRDATA_LAYOUTS = {"pairs": lambda j, t, cur, up, dn: (t[j], cur[j], t[j], up[j], t[j], dn[j]),    # ngspice's default: one (t, y) pair per vector
                  "singlescale": lambda j, t, cur, up, dn: (t[j], cur[j], up[j], dn[j])}        # `set wr_singlescale`: one time column


def write_wrdata(path, layout, t, cur, up, dn):
    """A wrdata file of one of the two layouts, at full precision so the reader sees the samples it was built from."""
    row = WRDATA_LAYOUTS[layout]
    path.write_text("".join(" ".join("%.17g" % v for v in row(j, t, cur, up, dn)) + "\n" for j in range(len(t))))


def bracket_waveform(step_ps=20.0):
    """(k_lo, k_hi, t, up, dn): the UP and DN waveforms of the two bracketing cycles 940 / 950 ps, sampled every
    step_ps from 2 ns before the first window to 2 ns after the second."""
    k_lo = WARMUP_K + [r[1] for r in SCHED[gen.WARMUP:]].index(940.0)
    k_hi = k_lo + 1
    assert SCHED[k_hi][1] == 950.0
    edges = {"up": [], "dn": []}
    for k in (k_lo, k_hi):
        _, _, t_ref, t_fb = SCHED[k]
        edges["up"].append(pfd_pulses(t_ref, t_fb)[:2])
        edges["dn"].append(pfd_pulses(t_ref, t_fb)[2:])
    start, end = W0[k_lo] - 2000, W1[k_hi] + 2000
    t, up = sample_waveform(edges["up"], step_ps=step_ps, t_start_ps=start, t_end_ps=end)
    _, dn = sample_waveform(edges["dn"], step_ps=step_ps, t_start_ps=start, t_end_ps=end)
    return k_lo, k_hi, t, up, dn


def nominal_args(data, curve, out):
    return argparse.Namespace(data=str(data), curve=str(curve), level_v=None, vctrl_v=2.0, vdd_v=3.3, out=str(out))


def curve_text(phis):
    """The script's curve.txt (phi_ps Q_fC Iavg_uA) for the swept phases in `phis`."""
    return "".join("%d %.10g %.6g\n" % (phi, q * 1e15, q / T_REF * 1e6) for _, phi, _, _ in SCHED[gen.WARMUP:] if phi in phis for q in (model_q(phi),))


def test_nominal_reads_the_wrdata_pairs_per_vector(tmp_path):
    """`nominal` (the local script's readings) reads ngspice's default wrdata layout, one (t, y) pair per
    saved vector without `set wr_singlescale`: (t, i(VO), t, v(up), t, v(dn)) — and still the single-time
    layout `set wr_singlescale` writes, (t, i(VO), v(up), v(dn)). Read as four columns, the default file's
    time axis became v(up): never above VDD/2, so every nominal sweep failed CROSSINGS_MISSING."""
    _, _, t, up, dn = bracket_waveform()
    t[1] = t[0]  # Equal timestamps before either pulse are valid in both wrdata layouts.
    curve = tmp_path / "curve.txt"
    curve.write_text(curve_text([r[1] for r in SCHED[gen.WARMUP:]]))
    want = pb.charge_balance(synthetic_rows())["dur"]
    for layout in WRDATA_LAYOUTS:
        data, out = tmp_path / ("pfd-%s.data" % layout), tmp_path / ("balance-%s.json" % layout)
        write_wrdata(data, layout, t, [2e-4] * len(t), up, dn)
        assert pb.cmd_nominal(nominal_args(data, curve, out)) == 0, layout
        doc = json.loads(out.read_text())
        assert doc["grader"] == [] and doc["balance"]["tau0_ps"] == pytest.approx(945.0, abs=0.01), layout
        for key in pn.DURATIONS:
            assert doc["balance"]["dur"][key] == pytest.approx(want[key], abs=2e-12), (layout, key)   # the UP and DN columns, not the time axis


def test_nominal_trapezoid_is_the_full_scan_and_backs_a_phase_the_curve_lacks(tmp_path):
    """The trapezoid `nominal` keeps beside each bracket charge is the full scan's on the same trace (#573),
    from both wrdata layouts and from a 20 ps grid that lands on every window edge and a 30 ps one that
    straddles the first two; the curve's charge is used for a phase the curve has and the trapezoid for
    one it has not."""
    all_phis = [r[1] for r in SCHED[gen.WARMUP:]]
    curves = {"full": curve_text(all_phis), "no-brackets": curve_text([p for p in all_phis if p not in (940.0, 950.0)])}
    for step_ps, on_sample in ((20.0, (True, True, True)), (30.0, (False, False, True))):
        k_lo, k_hi, t, up, dn = bracket_waveform(step_ps)
        assert tuple(x * 1e-12 in t for x in (W0[k_lo], W1[k_lo], W1[k_hi])) == on_sample, step_ps     # W1[k_lo] is W0[k_hi]
        # the pump current: model Q(phi_k) spread over cycle k's window, so each window's trapezoid reads Q(phi_k)
        # to the grid's edge error (0.3 % at most)
        cur = [next((model_q(SCHED[k][1]) / ((W1[k] - W0[k]) * 1e-12) for k in (k_lo, k_hi) if W0[k] * 1e-12 <= tt < W1[k] * 1e-12), 0.0) for tt in t]
        oracle = {tag: full_scan_charge(t, cur, W0[k] * 1e-12, W1[k] * 1e-12)[0] for tag, k in (("lo", k_lo), ("hi", k_hi))}
        for layout in WRDATA_LAYOUTS:
            data = tmp_path / ("pfd-%d-%s.data" % (step_ps, layout))
            write_wrdata(data, layout, t, cur, up, dn)
            for name, text in curves.items():
                tag = (step_ps, layout, name)
                curve, out = tmp_path / ("curve-%d-%s-%s.txt" % tag), tmp_path / ("balance-%d-%s-%s.json" % tag)
                curve.write_text(text)
                assert pb.cmd_nominal(nominal_args(data, curve, out)) == 0, tag
                doc = json.loads(out.read_text())
                assert doc["grader"] == [] and doc["balance"]["tau0_ps"] == pytest.approx(945.0, abs=0.05), tag
                for side, phi in (("lo", 940.0), ("hi", 950.0)):
                    assert doc["bracket"][side]["phi_ps"] == phi and doc["bracket"][side]["q_trapezoid_c"] == oracle[side], tag + (side,)
                qs = [doc["bracket"][side]["q_c"] for side in ("lo", "hi")]
                if name == "full":
                    assert qs == [pytest.approx(model_q(phi), rel=1e-9) for phi in (940.0, 950.0)] and qs != list(oracle.values()), tag
                else:
                    assert qs == list(oracle.values()), tag


def test_nominal_refuses_a_time_column_that_goes_backwards(tmp_path):
    """The charge windows are located on the time column by bisection, which needs it in time order: a
    wrdata file whose time goes backwards is refused by name (#573), never integrated as if it were sorted."""
    data, curve, out = tmp_path / "pfd.data", tmp_path / "curve.txt", tmp_path / "balance.json"
    data.write_text("0.0 0.0 0.0 0.0 0.0 0.0\n1e-9 1e-4 1e-9 1.0 1e-9 0.0\n0.5e-9 1e-4 0.5e-9 1.0 0.5e-9 0.0\n")
    curve.write_text("")
    with pytest.raises(SystemExit) as e:
        pb.cmd_nominal(nominal_args(data, curve, out))
    assert "time" in str(e.value) and not out.exists()


@pytest.mark.parametrize("layout", WRDATA_LAYOUTS)
def test_nominal_refuses_a_nan_timestamp_before_writing_the_report(tmp_path, layout):
    k_lo, _, t, up, dn = bracket_waveform()
    first_inside = next(j for j, ts in enumerate(t) if ts > W0[k_lo] * 1e-12)
    t[first_inside] = math.nan
    data, curve, out = tmp_path / "pfd.data", tmp_path / "curve.txt", tmp_path / "balance.json"
    write_wrdata(data, layout, t, [2e-4] * len(t), up, dn)
    curve.write_text(curve_text([r[1] for r in SCHED[gen.WARMUP:]]))

    with pytest.raises(SystemExit, match="time column"):
        pb.cmd_nominal(nominal_args(data, curve, out))
    assert not out.exists()


# ---------------------------------------------------------------------------------------------- the generator and the deck
def test_schedule_is_the_nominal_sweeps():
    """341 cycles: 4 warm-up at +1 ns, then -10 ns to +10 ns in 250 / 50 / 10 / 50 / 250 ps steps,
    phi increasing, every FB edge 20 ns after the previous cycle's REF edge plus phi."""
    assert len(SCHED) == 341 and [s[1] for s in SCHED[:4]] == [1000] * 4
    phis = [s[1] for s in SCHED[4:]]
    assert phis == sorted(phis) and phis[0] == -10000 and phis[-1] == 10000
    steps = sorted(set(b - a for a, b in zip(phis, phis[1:])))
    assert steps == [10, 50, 250]                    # 10 across zero, 50 to 3 ns, 250 beyond
    for k, phi, t_ref, t_fb in SCHED:
        assert t_ref == 20000 + k * 20000 and t_fb == t_ref + phi
    assert gen.tstop_ps(SCHED) == 6860000           # the nominal record's `.tran 25p 6860000p 0 25p`


def test_measurements_follow_the_windows():
    """One q<k> per swept cycle over [first edge - 1 ns, next cycle's), and the crossings window
    starts after the warm-up pulses."""
    meas = gen.measurements()
    assert len(meas) == 337 + 2 and [m["name"] for m in meas[:337]] == ["q%d" % k for k in range(4, 341)]
    assert meas[0]["spice"] == ".meas tran q4 AVG i(VO) FROM=89000p TO=109250p"
    assert meas[-1]["crossings"]["from"] == "89000p" and meas[-1]["crossings"]["to"] == "6860000p"
    assert meas[-1]["crossings"]["level"] == {"frac_of": "VDD", "fraction": 0.5}


def test_body_is_the_template_read_as_a_circuit_body():
    body = gen.render_body()
    lines = [l for l in body.splitlines() if not l.lstrip().startswith("*")]
    assert not any(l.lower().startswith((".control", ".end", ".lib", ".tran", "save", "wrdata")) for l in lines)
    assert body.count("VFB fb 0 PWL(0 0") == 1 and sum(1 for l in body.splitlines() if l.startswith("+ ")) == 341
    assert ".include ../../.fetched/sg13g2-pll/design/netlist/pfd.spice" in body
    assert ".include ../../design/netlist/cp.spice" in body
    assert "XPFD ref fb up dn vdd 0 pfd" in body and "XCP up dn iref vo vdd 0 cp" in body
    assert ".option scale=1" in body and "temp" not in body
    tmpl = (ROOT / "sim" / "pfd" / "pfd_sweep.spice.tmpl").read_text()
    assert "save i(VO) v(up) v(dn)" in tmpl and "wrdata @@DATA_OUT@@ i(VO) v(up) v(dn)" in tmpl


def test_requests_are_what_the_generator_writes():
    """The committed body and requests are current (the --check CI runs), sized as documented."""
    docs = gen.documents()
    for path, text in docs.items():
        assert path.read_text() == text, "%s is stale: regenerate" % path
    for name, stage in cs.STAGES.items():
        req = json.loads(docs[ROOT / "sim" / "pfd" / name])
        corners = req["corners"]
        assert cs.unit_count(corners) == {"request-debug.json": 1, "request-stage1.json": 30, "request-stage2.json": 36}[name]
        assert req["analysis"] == {"kind": "tran", "args": "25p 6860000p 0 25p"} and req["backend"] == "batch"
        assert corners["supply_waveforms"] == ["VREF", "VFB"] and "VHI" not in corners["supply_v"]
        assert req["batch"]["capacity_wait_s"] == 600 and req["options"]["timeout_s"] >= 3 * 150
        assert req["batch"]["job_timeout_s"] <= 3600
        # the .lib section names (mos_<corner>), never the short corner names the first pump-noise submission
        # named: klt passes a bare process name through opaquely, and every corner fails at the `.lib` card
        sections = ru.process_sections(req)
        assert sections == {"request-debug.json": ["mos_tt"], "request-stage1.json": ["mos_tt", "mos_ss", "mos_ff", "mos_sf", "mos_fs"],
                            "request-stage2.json": ["mos_ss", "mos_tt", "mos_ff"]}[name]
        if stage != "debug":
            assert [v["name"] for v in corners["variants"]] == ["vctrl_1p65", "vctrl_2p00"]
            assert [v["sources"]["VO"] for v in corners["variants"]] == [1.65, 2.0]
            assert corners["temperature_c"] == [-40, 27, 125]
        if stage == 2:
            assert [p["name"] for p in corners["process"]] == ["SLOW", "TYP", "FAST"] and corners["supply_v"]["VDD"] == [2.97, 3.63]


def test_both_benches_sweep_one_mos_vctrl_grid():
    """`inputs` pairs every PFD corner with its pump-noise corner on (process, temperature, VDD, V_ctrl)
    because the two benches sweep the identical grid, sim/corner_set.py's: the same process axis,
    temperatures, VDD rail and V_ctrl variants, the benches naming only their own rails (the PFD deck's
    REF and FB follow VDD, the pump-noise deck has a VHI source) and the source that holds the pump at
    V_ctrl (VO, VCTRL). The corner count comes from the axes, never typed."""
    for stage in (1, 2, "debug"):
        pfd, pn_ = gen.request(stage)["corners"], gr.request(stage)["corners"]
        assert pfd == cs.mos_vctrl_corners(stage, rails=("VDD", "VREF", "VFB"), vctrl_source="VO", supply_waveforms=("VREF", "VFB"))
        assert pn_ == cs.mos_vctrl_corners(stage, rails=("VDD", "VHI"), vctrl_source="VCTRL")
        assert pfd["process"] == pn_["process"] and pfd["temperature_c"] == pn_["temperature_c"]
        assert pfd["supply_v"]["VDD"] == pn_["supply_v"]["VDD"]
        assert [v["name"] for v in pfd["variants"]] == [v["name"] for v in pn_["variants"]]
        assert [list(v["sources"].values()) for v in pfd["variants"]] == [list(v["sources"].values()) for v in pn_["variants"]]
        assert {list(v["sources"])[0] for v in pfd["variants"]} == {"VO"} and {list(v["sources"])[0] for v in pn_["variants"]} == {"VCTRL"}
        assert list(pfd["supply_v"]) == ["VDD", "VREF", "VFB"] and list(pn_["supply_v"]) == ["VDD", "VHI"]
        assert pfd["supply_waveforms"] == ["VREF", "VFB"] and "supply_waveforms" not in pn_
    for stage, n in ((1, 30), (2, 36), ("debug", 1)):
        assert cs.unit_count(cs.mos_vctrl_corners(stage, rails=("VDD",), vctrl_source="VO")) == n
    assert cs.unit_count({"process": ["mos_tt"], "supply_v": {"VDD": [3.3]}, "temperature_c": [27]}) == 1   # no variants axis: counted once
    assert cs.VCTRL_LIST_V == (1.65, 2.0) and cs.VARIANT == {1.65: "vctrl_1p65", 2.0: "vctrl_2p00"}
    assert cs.STAGES == {"request-stage1.json": 1, "request-stage2.json": 2, "request-debug.json": "debug"}


def test_nominal_takes_no_sched_flag():
    """`nominal --sched` was registered as unused (the schedule is the generator's) and no caller passed
    it; argparse refuses it now."""
    with pytest.raises(SystemExit):
        pb.main(["nominal", "--data", "d", "--curve", "c", "--sched", "s", "--vctrl-v", "2.0", "--out", "o"])
