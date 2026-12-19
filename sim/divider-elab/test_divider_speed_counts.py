"""Negative controls for scripts/divider_speed_counts.py (issue #236).

The CLI tests run the grader over synthetic `wrdata` files built to the layout each deck writes.
The direct tests compare its window counts to the original linear scans. The point of the COUNT cases is
that the relaxed-clock count check can now FAIL: before #236 the 100 MHz count was printed by a
separate script whose exit status the bench ignored, so a divider that counted 99 produced a
record that looked the same apart from one table cell.

The start-up controls (issue #643) pin the per-deck window policy: RAMPED sets aside the FIRST full window
whatever its N, needs two graded windows behind it, and never applies to a deck the runner did not declare
ramped; the REACHED controls pin the transient-completion check the runner makes before it grades anything.
"""
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import divider_speed_counts as grader

DT = 0.05e-9          # sample step of the synthetic data
TCK = 10e-9           # 100 MHz clock, as divider_tran drives it
HI, LO = 3.3, 0.0


def _levels(edges, start=LO):
    """A sampler for a square wave: `edges` is [(time, level), ...], ascending."""
    def at(t):
        v = start
        for x, level in edges:
            if t < x:
                break
            v = level
        return v
    return at


def _ck_edges(n_rise, drop=()):
    """Rising edges at 1.0 ns + k x TCK (falling half a period later); `drop` omits whole cycles."""
    out = []
    for k in range(n_rise):
        if k in drop:
            continue
        out += [(1.0e-9 + k * TCK, HI), (1.0e-9 + k * TCK + TCK / 2, LO)]
    return out


def _fb_edges(m, windows):
    """FB rises just before each window's first CK rise, so the window holds exactly m CK rises."""
    out = []
    for j in range(windows + 1):
        out += [(0.5e-9 + j * m * TCK, HI), (0.5e-9 + j * m * TCK + TCK / 2, LO)]
    return out


def _mc_edges(m, a, windows):
    """MC high over the first `a` CK edges of each window, as sampled 0.3 ns before the edge."""
    out = []
    if a <= 0:
        return out
    for j in range(windows + 1):
        k0 = j * m
        out += [(0.6e-9 + k0 * TCK, HI), (0.8e-9 + (k0 + a - 1) * TCK, LO)]
    return out


def _write(path, signals, stop):
    """One wrdata file: a (t, v) pair per signal, in the order the deck's `wrdata` card lists them."""
    n = int(round(stop / DT)) + 1
    with open(path, "w") as fh:
        for i in range(n):
            t = i * DT
            fh.write(" ".join(f"{t:.12e} {s(t):.6f}" for s in signals) + "\n")


def _count_file(path, codes, windows=3, drop=()):
    """The divider_tran layout: v(xd100.ck) v(mc100) v(fb100) v(mc90) v(fb90) -- one shared CK."""
    m_max = max(m for m, _ in codes)
    stop = (windows + 1) * m_max * TCK + TCK
    ck = _levels(_ck_edges(int(stop / TCK) + 2, drop=drop))
    sig = [ck]
    for m, a in codes:
        sig += [_levels(_mc_edges(m, a, windows)), _levels(_fb_edges(m, windows))]
    _write(path, sig, stop)
    return path


def _speed_file(path, cases, windows=3):
    """The divider_speed layout: ck mc fb per case, cases numbered within their own file."""
    m_max = max(m for m, _ in cases)
    stop = (windows + 1) * m_max * TCK + TCK
    sig = []
    for m, a in cases:
        sig += [_levels(_ck_edges(int(stop / TCK) + 2)), _levels(_mc_edges(m, a, windows)),
                _levels(_fb_edges(m, windows))]
    _write(path, sig, stop)
    return path


def _wave(plan):
    """(ck, mc, fb) of one case whose full window j holds plan[j] = (CK rises, MC-high CK rises); window 0 opens at 0.5 ns."""
    starts = [sum(c for c, _ in plan[:j]) for j in range(len(plan))]
    ck = _levels(_ck_edges(starts[-1] + plan[-1][0] + 2))
    mc = _levels([e for s, (_, hi) in zip(starts, plan) if hi > 0
                  for e in ((0.6e-9 + s * TCK, HI), (0.8e-9 + (s + hi - 1) * TCK, LO))])
    edges = [0.5e-9 + s * TCK for s in starts + [starts[-1] + plan[-1][0]]]
    fb = _levels([e for x in edges for e in ((x, HI), (x + TCK / 2, LO))])
    return ck, mc, fb


def _plan_file(path, plans, shared_ck=False, stop=None):
    """A wrdata file with one case per plan: the speed layout (ck mc fb per case), or the divider_tran layout when
    shared_ck. Returns (path, last sample time)."""
    sig = []
    if shared_ck:
        sig.append(_wave(plans[0])[0])
        sig += [s for p in plans for s in _wave(p)[1:]]
    else:
        sig += [s for p in plans for s in _wave(p)]
    if stop is None:
        stop = (max(sum(c for c, _ in p) for p in plans) + 2) * TCK
    _write(path, sig, stop)
    return path, stop


def _run(*args):
    p = subprocess.run(
        [sys.executable, "-I", grader.__file__, *map(str, args)], capture_output=True, text=True, check=False
    )
    return p.returncode, p.stdout


def _rows(out):
    return [l.split() for l in out.strip().splitlines()]


def _linear_before(t, v, tt):
    for i, sample in enumerate(t):
        if sample >= tt:
            return v[max(0, i - 1)]
    return v[-1]


def _linear_windows(t, ck, mc, fb):
    clocks = grader.rises(t, ck)
    out = []
    for a, b in pairwise(fb):
        edges = [x for x in clocks if a <= x < b]
        high = sum(_linear_before(t, mc, x - grader.LEAD) > grader.TH for x in edges)
        out.append((a, b, len(edges), high, 8 * len(edges) + high))
    return out


def test_before_uses_sample_strictly_before_lookup():
    times = [1, 2, 2, 4]
    values = [10, 20, 30, 40]
    assert [grader.before(times, values, tt) for tt in (0, 1, 2, 3, 4, 5)] == [10, 10, 10, 30, 30, 40]


@pytest.mark.parametrize("times", [[0, 3, 1, 4], [0, float("nan"), 2, 4], [0, 1, 2, 4]])
def test_before_matches_linear_scan(times):
    values = [10, 20, 30, 40]
    for tt in (1, 2, 3, float("nan"), float("inf"), -float("inf")):
        assert grader.before(times, values, tt) == _linear_before(times, values, tt)


def test_windows_half_open_with_duplicate_crossings():
    times = [0, 1, 2, 2, 2, 2, 3, 4]
    ck = [LO, HI] * 4  # crossings at 0.5, 2, 2 and 3.5
    mc = [HI, LO] * 4
    fb = [0.5, 2, 2, 3.5, 4]
    windows = grader.windows(times, ck, mc, fb)
    assert windows == _linear_windows(times, ck, mc, fb)
    assert [(clocks, high) for _, _, clocks, high, _ in windows] == [(1, 1), (0, 0), (2, 0), (1, 1)]


@pytest.mark.parametrize(
    ("times", "ck", "fb"),
    [
        ([0, 5, 1, 2, 4, 6], [LO, HI] * 3, [0, 2, 4, 6]),  # unordered samples and crossings
        ([0, float("nan"), 2, 3, 4, 5], [LO, HI] * 3, [0, 2, 4, 6]),
        (range(6), [LO, HI, -float("inf"), HI, LO, HI], [0, 2, 4, 6]),  # NaN crossing on an ordered axis
        (range(6), [LO, HI] * 3, [0, 4, 2, float("nan"), 6]),
    ],
)
def test_windows_linear_fallback(times, ck, fb):
    mc = [HI, LO] * 3
    assert grader.windows(times, ck, mc, fb) == _linear_windows(times, ck, mc, fb)


# --------------------------------------------------------------------------- COUNT mode

def test_count_expected_n_passes(tmp_path):
    rc, out = _run(_count_file(tmp_path / "div.data", ((12, 4), (11, 2))), "COUNT")
    rows = _rows(out)
    assert rc == 0, out
    # one row per full window, per code, with the expected N in the last column
    assert [r[0] for r in rows] == ["N100"] * 3 + ["N90"] * 3
    assert all(r[2:] == [str(m), str(a), str(8 * m + a), str(8 * m + a)]
               for r, (m, a) in zip(rows, [(12, 4)] * 3 + [(11, 2)] * 3)), out


def test_count_dropped_clock_fails(tmp_path):
    """The control the bench was missing: one CK cycle gone from the second N100 window.

    Cycle 17 is not one of the MC-high (swallowed) clocks, so the window loses a clock and keeps
    its 4 MC-high ones: N = 8 x 11 + 4 = 92 instead of 100. The grader must exit nonzero -- while
    still printing the table, so the record keeps the evidence.
    """
    data = _count_file(tmp_path / "div.data", ((12, 4), (11, 2)), drop={17})
    rc, out = _run(data, "COUNT")
    assert rc == 1, out
    ns = [r[4] for r in _rows(out) if r[0] == "N100"]
    assert ns == ["100", "92", "100"], out
    # the N90 lane shares the clock, so it sees the same missing cycle in one window
    assert any(r[4] != "90" for r in _rows(out) if r[0] == "N90"), out


def test_count_wrong_mc_high_fails(tmp_path):
    """A swallow-count error (A = 3 instead of 4) is a wrong N, not a wrong window."""
    rc, out = _run(_count_file(tmp_path / "div.data", ((12, 3), (11, 2))), "COUNT")
    assert rc == 1, out
    assert all(r[4] == "99" and r[5] == "100" for r in _rows(out) if r[0] == "N100"), out


def test_count_no_toggle_fails(tmp_path):
    """FB stuck low: fewer than 3 rising edges, so there is nothing to grade and nothing passes."""
    stop = 200e-9
    sig = [_levels(_ck_edges(22)), _levels([]), _levels([]), _levels([]), _levels([])]
    _write(tmp_path / "div.data", sig, stop)
    rc, out = _run(tmp_path / "div.data", "COUNT")
    assert rc == 1, out
    assert [r[0:3] for r in _rows(out)] == [["N100", "0", "no-toggle"], ["N90", "0", "no-toggle"]], out


# --------------------------------------------------------------------------- speed modes (regression)

def test_speed_mode_still_grades_its_two_files(tmp_path):
    real = _speed_file(tmp_path / "speed.data", ((12, 4), (12, 4)))
    ctrl = _speed_file(tmp_path / "speedC.data", ((12, 4), (12, 4)))
    rc, out = _run(real, ctrl)
    assert rc == 0, out
    assert [r[0] for r in _rows(out)] == ["real-625", "real-687.5", "ideal-clk-625", "ideal-clk-687.5"]
    assert all(r[4] == "100" and r[5] == "100" for r in _rows(out)), out


def test_speed_mode_wrong_n_fails(tmp_path):
    real = _speed_file(tmp_path / "speed.data", ((12, 4), (12, 0)))   # second case swallows nothing
    ctrl = _speed_file(tmp_path / "speedC.data", ((12, 4), (12, 4)))
    rc, out = _run(real, ctrl)
    assert rc == 1, out
    assert _rows(out)[1][4:6] == ["96", "100"], out
    assert _rows(out)[1][6:8] == ["graded", "0.475"], out


def test_a_code_mode_grades_four_cases(tmp_path):
    data = _speed_file(tmp_path / "speedA.data", ((12, 0), (12, 0), (12, 7), (12, 7)))
    rc, out = _run(data, "A")
    assert rc == 0, out
    assert [r[4] for r in _rows(out)] == ["96", "96", "103", "103"], out


def test_bad_usage_exits_nonzero(tmp_path):
    rc, _ = _run(_count_file(tmp_path / "div.data", ((12, 4), (11, 2))))
    assert rc != 0


# --------------------------------------------------------------------------- start-up policy (issue #643)
# window 0 of a ramp-started real chain: 15 CK rises and 4 MC-high, N = 124 where 100 is programmed.

RAMPED_N100 = ((15, 4), (12, 4), (12, 4), (12, 4))
SETTLED_N100 = ((12, 4),) * 4


def test_ramped_startup_window_is_reported_not_graded(tmp_path):
    """RAMPED: the first full window is start-up whatever its N, and the two graded windows behind it divide to 100."""
    real = _plan_file(tmp_path / "speed.data", (RAMPED_N100, RAMPED_N100))[0]
    ctrl = _plan_file(tmp_path / "speedC.data", (SETTLED_N100, SETTLED_N100))[0]
    rc, out = _run(real, ctrl, "RAMPED")
    rows = _rows(out)
    assert rc == 0, out
    assert [r[0] for r in rows] == ["real-625", "real-687.5", "ideal-clk-625", "ideal-clk-687.5"]
    # FB rises, CK, MC-high, N, want, then the start-up window's own N
    assert [r[1:7] for r in rows[:2]] == [["5", "12", "4", "100", "100", "124"]] * 2, out
    # the last column is the first FB edge: every synthetic edge sits 0.5 ns in, sampled onto the 50 ps grid
    assert [r[7] for r in rows] == ["0.475"] * 4, out
    # RAMPED names the real-chain deck only: the ideal-clock control is graded on every full window
    assert [r[1:7] for r in rows[2:]] == [["5", "12", "4", "100", "100", "graded"]] * 2, out


def test_settled_start_with_wrong_first_full_window_fails(tmp_path):
    """The same data under the settled rule: window 0 is graded and its N = 124 fails the case."""
    real = _plan_file(tmp_path / "speed.data", (RAMPED_N100, RAMPED_N100))[0]
    ctrl = _plan_file(tmp_path / "speedC.data", (SETTLED_N100, SETTLED_N100))[0]
    rc, out = _run(real, ctrl)
    assert rc == 1, out
    assert [r[4:7] for r in _rows(out)[:2]] == [["inconsistent", "100", "graded"]] * 2, out


def test_ramped_later_wrong_window_fails(tmp_path):
    """The exemption is the first window's position, never its N: one wrong window behind it still fails."""
    plan = ((15, 4), (12, 4), (12, 3), (12, 4))
    real = _plan_file(tmp_path / "speed.data", (plan, plan))[0]
    ctrl = _plan_file(tmp_path / "speedC.data", (SETTLED_N100, SETTLED_N100))[0]
    rc, out = _run(real, ctrl, "RAMPED")
    assert rc == 1, out
    assert [r[4] for r in _rows(out)[:2]] == ["inconsistent", "inconsistent"], out


def test_ramped_needs_two_graded_windows(tmp_path):
    """Four FB edges are the floor under RAMPED: three leave one graded window, which is not enough however right it is."""
    ctrl = _plan_file(tmp_path / "speedC.data", (SETTLED_N100, SETTLED_N100))[0]
    for window_count in (1, 2):
        real = _plan_file(tmp_path / "speed.data", (RAMPED_N100[:window_count],) * 2)[0]
        rc, out = _run(real, ctrl, "RAMPED")
        assert rc == 1, out
        assert _rows(out)[:2] == [
            [name, str(window_count + 1), "insufficient-windows", "-", "-", "100", "124", "0.475"]
            for name in ("real-625", "real-687.5")
        ], out
    real = _plan_file(tmp_path / "speed.data", (RAMPED_N100[:3],) * 2)[0]   # 4 edges: one start-up window, two graded
    rc, out = _run(real, ctrl, "RAMPED")
    assert rc == 0, out
    assert [r[1] for r in _rows(out)[:2]] == ["4", "4"], out


def test_a_code_ramped_mode(tmp_path):
    """The A-code deck under RAMPED: the start-up N is reported per case and the graded windows give 96 / 103."""
    a0 = ((15, 0), (12, 0), (12, 0), (12, 0))
    a7 = ((15, 7), (12, 7), (12, 7), (12, 7))
    data = _plan_file(tmp_path / "speedA.data", (a0, a0, a7, a7))[0]
    rc, out = _run(data, "A", "RAMPED")
    assert rc == 0, out
    assert [r[4:7] for r in _rows(out)] == [["96", "96", "120"]] * 2 + [["103", "103", "127"]] * 2, out
    rc, out = _run(data, "A")
    assert rc == 1, out


def test_count_ramped_tags_the_startup_window(tmp_path):
    """COUNT keeps its per-window table; under RAMPED the first line of each code is tagged start-up and not graded."""
    plans = (RAMPED_N100, ((14, 2), (11, 2), (11, 2), (11, 2)))
    data = _plan_file(tmp_path / "div.data", plans, shared_ck=True)[0]
    rc, out = _run(data, "COUNT", "RAMPED")
    rows = _rows(out)
    assert rc == 0, out
    assert [r[0] for r in rows] == ["N100"] * 4 + ["N90"] * 4
    assert rows[0][4:] == ["124", "100", "start-up,", "not", "graded"], out
    assert rows[4][4:] == ["114", "90", "start-up,", "not", "graded"], out
    assert [r[4:6] for r in rows[1:4] + rows[5:]] == [["100", "100"]] * 3 + [["90", "90"]] * 3, out
    assert all(len(r) == 6 for r in rows[1:4] + rows[5:]), out
    rc, out = _run(data, "COUNT")
    assert rc == 1, out


def test_count_wrong_first_full_window_fails(tmp_path):
    """A settled-start deck is graded on its first full window too: one CK cycle lost there fails."""
    data = _count_file(tmp_path / "div.data", ((12, 4), (11, 2)), drop={5})
    rc, out = _run(data, "COUNT")
    assert rc == 1, out
    assert [r[4] for r in _rows(out) if r[0] == "N100"] == ["92", "100", "100"], out


# --------------------------------------------------------------------------- transient completion (issue #643)

@pytest.mark.parametrize(("text", "seconds"), [("33n", 33e-9), ("640n", 640e-9), ("1.5u", 1.5e-6), ("150e-9", 150e-9), ("100p", 1e-10)])
def test_parse_time(text, seconds):
    assert grader.parse_time(text) == pytest.approx(seconds)


@pytest.mark.parametrize("text", ["soon", "3 x", "", "33ns"])
def test_parse_time_rejects(text):
    with pytest.raises(ValueError):
        grader.parse_time(text)


def _verdict(out):
    return out.strip().rsplit(", ", 1)[-1]


def test_reached_requires_the_endpoint(tmp_path):
    """REACHED passes only a transient that ran to STOP; data that stopped early is INCOMPLETE."""
    path, stop = tmp_path / "elab.data", 33e-9
    signals = [_levels([])] * 10  # CK and MC for each of the five ties
    _write(path, signals, stop)
    rc, out = _run(path, "REACHED", repr(stop), 10)
    assert (rc, _verdict(out)) == (0, "all values finite: reached"), out
    assert f"last time {stop:.6e} s of {stop:.6e} s" in out
    rc, out = _run(path, "REACHED", f"{stop * 1e9:.9f}n", 10)
    assert rc == 0, out
    early, early_stop = tmp_path / "early.data", stop / 2
    _write(early, signals, early_stop)
    rc, out = _run(early, "REACHED", repr(stop), 10)
    assert (rc, _verdict(out)) == (1, "all values finite: INCOMPLETE"), out
    assert f"last time {early_stop:.6e} s" in out


def test_reached_refuses_non_finite_data(tmp_path):
    """A transient that reached its stop with a NaN in it did not elaborate anything."""
    path, stop = _plan_file(tmp_path / "elab.data", (SETTLED_N100,))
    lines = path.read_text().splitlines()
    cells = lines[len(lines) // 2].split()
    cells[1] = "nan"
    lines[len(lines) // 2] = " ".join(cells)
    path.write_text("\n".join(lines) + "\n")
    rc, out = _run(path, "REACHED", repr(stop), 3)
    assert (rc, _verdict(out)) == (1, "non-finite value: INCOMPLETE"), out


@pytest.mark.parametrize(
    "widths", [(20, 20, 19), (20, 20, 18), (18, 18, 18), (20, 18, 20), (1, 1, 1)],
    ids=["missing-final-voltage", "missing-final-pair", "missing-channel", "short-interior-row", "timestamps-only"],
)
def test_reached_requires_all_ten_elaboration_signals(tmp_path, widths):
    path = tmp_path / "elab.data"
    with path.open("w") as output:
        for time, width in zip(("0", "16e-9", "33e-9"), widths):
            cells = [time, "1.2"] * 10
            print(*cells[:width], file=output)
    rc, out = _run(path, "REACHED", "33n", 10)
    assert rc == 1 and "INCOMPLETE" in out, out


def test_reached_checks_each_signal_at_the_endpoint(tmp_path):
    path = tmp_path / "elab.data"
    path.write_text("0 0 0 0\n33e-9 1.2 30e-9 2.1\n")
    rc, out = _run(path, "REACHED", "33n", 2)
    assert rc == 1 and "INCOMPLETE" in out, out


def test_reached_rejects_a_bad_stop_or_signal_count(tmp_path):
    path, stop = _plan_file(tmp_path / "elab.data", (SETTLED_N100,))
    for args in (("soon", 3), ("inf", 3), (), (repr(stop),), (repr(stop), "33n"), (repr(stop), 0)):
        rc, _ = _run(path, "REACHED", *args)
        assert rc != 0, args
