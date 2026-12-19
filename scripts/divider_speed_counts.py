#!/usr/bin/env python3
"""Count N per FB window for the local divider decks and grade it against the expected N.

usage: divider_speed_counts.py REAL CTRL [RAMPED]     (speed decks: real-625 / real-687.5 from the divider_speed wrdata file REAL,
       ideal-clk-625 / ideal-clk-687.5 from the divider_speedC wrdata file CTRL; each file is (t, v) pairs for ck mc fb x 2
       cases and has its own adaptive time axis. RAMPED applies to REAL only: the ideal-clock control keeps its settled start)
       divider_speed_counts.py DATA A [RAMPED]        (A-code deck divider_speedA: ck mc fb x 4 cases in one file)
       divider_speed_counts.py DATA COUNT [RAMPED]    (relaxed-clock count deck divider_tran, issue #236: one SHARED ck column, then
       mc fb for N = 100 and N = 90, so the column map is per case and not 3 x case)
       divider_speed_counts.py DATA REACHED STOP SIGNALS   (require SIGNALS finite time/voltage pairs in every wrdata row
       and a final sample at STOP, an ngspice time such as 33n, for each signal)

N = 8 x clocks + mc_high (prescaler P = 8/9, issue #158) over an FB window, where a window is the interval between
consecutive rising FB edges, clocks are the rising CK edges in it, and mc_high counts those clocks where MC was high
0.3 ns before the edge.

Window rule. Every case needs at least two graded full windows, and each of them must give the expected N. Which windows
are graded follows from how the deck starts, which the runner states with RAMPED; it never follows from the N a window shows.

  settled (no RAMPED: divider_tran, divider_speedC): the deck solves a DC operating point from final-value sources, FB sits
  at a logic level and its first rising edge is a counter reload, so every full window is graded; at least 3 rising FB edges
  (2 full windows) are required.
  RAMPED (divider_speed, divider_speedA; issue #643): the deck ramps VDD, IREF, the input common mode and the logic-high tie
  from 0 V over 3 ns and starts the sine at the end of the ramp, as `sim/divider-elab/divider_corner.cir` does. FB crosses
  1.65 V while the rails rise and the counters then start from the state the ramp leaves them in, so the first full window is
  start-up: it is reported with its N and not graded. At least 4 rising FB edges are required, which leaves at least two
  graded windows. `sim/divider-elab/divider_corner_record.py` grades the `klt sim` corner runs of the same circuit under this
  same rule. divider_speed solved a DC operating point before issue #643 and did not get a settled state from it: the
  AC-coupled converter's output latch sat at its metastable level (CK = 1.53 V) and FB rose 0.79 ns into the transient,
  before any reload, so its first window was start-up without the rule knowing.

Speed modes print one line per case, over the LAST graded full window:
  CASE FB_RISES CK_PER_WINDOW MC_HIGH N WANT FIRST FB0   (N is "inconsistent" when the graded windows disagree; FIRST is the N of the
        first full window when that window is start-up, else "graded"; FB0 is the first rising FB edge in ns, the start-up the
        record shows next to the window counts)
COUNT mode prints one line per full window, so the record keeps its per-window table:
  CASE FBWINDOW_NS CK_PER_WINDOW MC_HIGH N WANT [start-up, not graded]
A case with too few FB rises fails. If a ramped case has a full start-up window, it reports
"CASE FB_RISES insufficient-windows - - WANT FIRST FB0". Otherwise it reports "CASE FB_RISES no-toggle - - WANT".

Exit 0 only if every case divides to its expected N on every graded full window; exit 1 otherwise (the output is still
printed, for the record). Expected N: at M = 12, 100 at A = 4, 96 at A = 0, 103 at A = 7; 90 at M = 11, A = 2.
"""
import math
import re
import sys
from bisect import bisect_left
from itertools import pairwise
from pathlib import Path

TH = 1.65        # CMOS logic threshold at VDD = 3.3 V, the same threshold the corner crossings use
LEAD = 0.3e-9    # MC is sampled this far before each CK edge
MIN_FB = 3       # settled start: at least 2 full windows, all graded
MIN_FB_RAMPED = 4  # ramped start: the first full window is start-up, so 4 edges leave 2 graded windows

# a case is (name, expected N = 8 M + A, (ck, mc, fb) signal indices within its own data file)
SPEED = (("real-625", 100), ("real-687.5", 100))
CTRL = (("ideal-clk-625", 100), ("ideal-clk-687.5", 100))
ACODE = (("real-A0-625", 96), ("real-A0-687.5", 96), ("real-A7-625", 103), ("real-A7-687.5", 103))
# divider_tran writes v(xd100.ck) v(mc100) v(fb100) v(mc90) v(fb90): one clock, shared by both codes
COUNT = (("N100", 100, (0, 1, 2)), ("N90", 90, (0, 3, 4)))


def lanes(cases):   # the speed decks: ck mc fb per case, cases numbered within their own file
    return tuple((name, want, (3 * k, 3 * k + 1, 3 * k + 2)) for k, (name, want) in enumerate(cases))


def load(path):
    with open(path) as source:
        rows = [list(map(float, line.split())) for line in source if line.strip()]
    if not rows:
        sys.exit(f"divider_speed_counts: empty data {path}")
    return rows


def col(rows, s):                   # wrdata layout: a (t, v) pair per signal, all on one time axis per file
    return [r[2 * s + 1] for r in rows]


def rises(t, v, th=TH):
    return [t[i-1] + (th - v[i-1]) / (v[i] - v[i-1]) * (t[i] - t[i-1]) for i in range(1, len(v)) if v[i-1] < th <= v[i]]


def _ordered(times):
    previous = -math.inf
    for timestamp in times:
        if not math.isfinite(timestamp) or timestamp < previous:
            return False
        previous = timestamp
    return True


def before(t, v, tt, *, ordered=None):
    """Sample strictly before tt, clamping to the endpoints. windows() checks ordering once."""
    if ordered is None:
        ordered = _ordered(t)
    if ordered and math.isfinite(tt):
        i = bisect_left(t, tt)
        return v[-1] if i == len(t) else v[max(i - 1, 0)]
    for i in range(len(t)):
        if t[i] >= tt:
            return v[max(i - 1, 0)]
    return v[-1]


def windows(t, ck, mc, fb):  # (a, b, clocks, mc_high, N) per full FB window
    c = rises(t, ck)
    # Interpolation can produce a non-finite crossing even on an ordered time axis.
    ordered = _ordered(t) and _ordered(c) and _ordered(fb)
    out = []
    for a, b in pairwise(fb):
        if ordered:
            start = bisect_left(c, a)
            edges = c[start : bisect_left(c, b, start)]
        else:
            edges = [x for x in c if a <= x < b]
        hi = sum(1 for x in edges if before(t, mc, x - LEAD, ordered=ordered) > TH)
        out.append((a, b, len(edges), hi, 8 * len(edges) + hi))
    return out


def parse_time(text):
    """An ngspice time such as 33n, 1.5u or 150e-9, in seconds."""
    try:
        return float(text)
    except ValueError:
        pass
    m = re.fullmatch(r"([0-9]*\.?[0-9]+)([fpnumkgt]|meg)", text.strip().lower())
    scale = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "meg": 1e6, "g": 1e9, "t": 1e12}
    if not m or m.group(2) not in scale:
        raise ValueError(f"not a time: {text}")
    return float(m.group(1)) * scale[m.group(2)]


def reached(path, stop, signals):
    """Require complete, finite wrdata rows and an endpoint sample for every expected signal."""
    rows = load(path)
    for number, row in enumerate(rows, 1):
        if len(row) != 2 * signals:
            print(f"{Path(path).name}: row {number} has {len(row)} fields, expected {2 * signals} "
                  f"for {signals} time/voltage pairs: INCOMPLETE")
            return 1
    finite = all(math.isfinite(x) for r in rows for x in r)
    # Report the signal furthest from STOP if the endpoint timestamps disagree.
    last = max(rows[-1][::2], key=lambda t: abs(t - stop))
    done = finite and abs(last - stop) <= 1e-6 * stop
    state = "all values finite" if finite else "non-finite value"
    print(f"{Path(path).name}: {len(rows)} rows, {signals} signals, last time {last:.6e} s of {stop:.6e} s, {state}: "
          f"{'reached' if done else 'INCOMPLETE'}")
    return 0 if done else 1


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    ramped = "RAMPED" in argv[2:]
    argv = [a for a in argv if a != "RAMPED"]
    if len(argv) < 2:
        return __doc__
    data, mode, *rest = argv
    if mode == "REACHED":
        if len(rest) != 2:
            return __doc__
        try:
            stop = parse_time(rest[0])
            signals = int(rest[1])
        except ValueError:
            return __doc__
        if not math.isfinite(stop) or stop <= 0 or signals <= 0:
            return __doc__
        return reached(data, stop, signals)
    per_window = mode == "COUNT"
    if per_window:
        groups = ((data, COUNT, ramped),)
    elif mode == "A":
        groups = ((data, lanes(ACODE), ramped),)
    else:
        groups = ((data, lanes(SPEED), ramped), (mode, lanes(CTRL), False))

    ok = True
    for path, cases, is_ramped in groups:
        rows = load(path)
        t = [r[0] for r in rows]
        for name, want, (ick, imc, ifb) in cases:
            f = rises(t, col(rows, ifb))
            w = windows(t, col(rows, ick), col(rows, imc), f)
            if len(f) < (MIN_FB_RAMPED if is_ramped else MIN_FB):
                if is_ramped and w:
                    print(f"{name} {len(f)} insufficient-windows - - {want} {w[0][4]} {f[0] * 1e9:.3f}")
                else:
                    print(f"{name} {len(f)} no-toggle - - {want}")
                ok = False
                continue
            graded = w[1:] if is_ramped else w
            ok &= all(n == want for *_, n in graded)
            if per_window:
                for j, (a, b, clocks, hi, n) in enumerate(w):
                    tag = " start-up, not graded" if is_ramped and j == 0 else ""
                    print(f"{name} {a * 1e9:.0f}-{b * 1e9:.0f} {clocks} {hi} {n} {want}{tag}")
            else:
                n = graded[-1][4] if len({x[4] for x in graded}) == 1 else None
                first = str(w[0][4]) if is_ramped else "graded"
                print(f"{name} {len(f)} {graded[-1][2]} {graded[-1][3]} {n if n is not None else 'inconsistent'} {want} {first} "
                      f"{f[0] * 1e9:.3f}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
