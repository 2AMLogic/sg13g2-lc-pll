"""Netlist-derived logic checks of the M/A counter state sequence (issues #278, #521).

Builds the zero-delay model of `mcounter` + `acounter` from the committed
`design/netlist/divider.spice` (`counter_state_model.py`, no PDK, no simulator) and checks,
for the spec row 3 window N = 90-110 at `N = 8*M + A` and all programmable M in 2-15:

  - the combinational decode `DT` asserts only at `(u2, u1, u0, q0) = (0, 0, 1, 0)` (half-rate
    count u = 1 on the active-low prescaler tick q0 = 0), with `DTN = not DT`, and the registered
    `TC`/`TCN` fire one CKL cycle later,
  - the M counter divides by exact period = M for every M in 2-15 (including M = 11, 12, 13 in
    the target window), and every one of the 512 initial flop states converges to that cycle,
  - the divide identity `8*(P-H) + 9*H == N` holds for every N in 90-110 (P = period,
    H = MC-high clocks) with MC a single contiguous run of A ones, including N = 100 and N = 90,
  - negative controls: M = 0 and M = 1 (H = M[3:1] = 0) never assert DT or TC.

Logic-level only: this is not a timing or corner result.
"""
from itertools import product
from unittest.mock import patch

import counter_state_model as csm
import pytest


@pytest.fixture(scope="module")
def subs():
    return csm.subckts(csm._read())


def _relax(cell, ext):
    """Reference evaluation in netlist order, stopping at a fixed point."""
    nets = {**ext, **cell.state, "VDD": 1, "VSS": 0}
    for qn, q in cell.qn_of.items():
        nets[qn] = 1 - nets[q]
    for _ in range(len(cell.gates) + 2):
        previous = nets.copy()
        for kind, inputs, out in cell.gates:
            if all(i in nets for i in inputs):
                nets[out] = csm._gate(kind, [nets[i] for i in inputs])
        if nets == previous:
            break
    return nets


@pytest.mark.parametrize("name, ext", [
    ("mcounter", {"M0": 0, "M1": 1, "M2": 0, "M3": 1}),
    ("acounter", {"A0": 1, "A1": 0, "A2": 1, "TC": 0, "TCN": 1, "TCI": 1, "TCNI": 0}),
])
def test_one_pass_matches_relaxation_for_every_flop_state(subs, name, ext):
    # Reversing the instances makes one pass in file order insufficient.
    pins, instances = subs[name]
    cell = csm.Cell({name: (pins, instances[::-1])}, name)
    with patch.object(csm, "_gate", wraps=csm._gate) as gate:
        cell.settle(ext)
    assert gate.call_count == len(cell.gates)
    for bits in product((0, 1), repeat=len(cell.state)):
        cell.state.update(zip(cell.state, bits))
        assert cell.settle(ext) == _relax(cell, ext)


def test_missing_load_input_leaves_d_unsettled(subs):
    cell = csm.Cell(subs, "mcounter")
    with pytest.raises(AssertionError, match="never settled"):
        cell.settle({"M1": 0, "M2": 0, "M3": 0})


@pytest.mark.parametrize("gates, ext, expected_d, calls", [
    (["X1 loop D VDD VSS inv_hv", "X2 loop VSS loop VDD VSS nand2_hv"], {"loop": 0}, 0, 6),
    (["X1 D D VDD VSS inv_hv"], {"D": 0}, 1, 3),  # oscillates until the pass limit
    (["X1 VSS n VDD VSS inv_hv", "X2 n D VDD VSS inv_hv", "X3 VDD n VDD VSS inv_hv"], {}, 0, 6),
    (["X1 Q D VDD VSS inv_hv", "X2 VSS Q VDD VSS inv_hv"], {}, 0, 6),
    (["X1 QN D VDD VSS inv_hv", "X2 VDD QN VDD VSS inv_hv"], {}, 1, 6),
])
def test_feedback_and_shared_drivers_keep_netlist_order(gates, ext, expected_d, calls):
    instances = ["Xff D CK Q QN VDD VSS dff_tg_hv_qn", *gates]
    cell = csm.Cell({"test": ([], [line.split() for line in instances])}, "test")
    with patch.object(csm, "_gate", wraps=csm._gate) as gate:
        assert cell.settle(ext)["D"] == expected_d
    assert gate.call_count == calls


def test_terminal_decode_is_u1_tick():
    # Derived from the parsed DT/DTN gate network, not typed in: exactly one (u2, u1, u0, q0) asserts.
    hits = csm.decode_sweep()
    assert hits == [csm.TERMINAL_STATE], "DT asserts for %s" % (hits,)


def test_tick_returns_pre_edge_snapshot_and_advances_n100(subs):
    d = csm.DividerCounters(subs, 12, 4)
    before = d.snapshot()
    assert d.tick() == before
    assert d.snapshot() != before


def test_dt_registered_phase_separation(subs):
    # DT asserts once per period on (u=1, q0=0); registered TC fires one CKL cycle later,
    # with TCN = not TC on every cycle of the period.
    assert csm.decode_sweep(subs) == [csm.TERMINAL_STATE]
    for m in range(2, 16):
        d = csm.DividerCounters(subs, m, 0)
        cycle = d.limit_cycle()
        assert len(cycle) == m, "M = %d: period %d != M" % (m, len(cycle))
        dt_at = [k for k, s in enumerate(cycle) if s["dt"]]
        tc_at = [k for k, s in enumerate(cycle) if s["tc"]]
        assert len(dt_at) == 1, "M = %d: DT high %d times per period" % (m, len(dt_at))
        assert len(tc_at) == 1, "M = %d: TC high %d times per period" % (m, len(tc_at))
        assert (dt_at[0] + 1) % m == tc_at[0], "M = %d: TC does not follow DT by one cycle" % m
        for s in cycle:
            assert s["dtn"] == 1 - s["dt"]
            assert s["tcn"] == 1 - s["tc"]
            assert s["dt"] == ((s["u"] + (s["q0"],)) == csm.TERMINAL_STATE)


def test_mcounter_self_recovers_from_all_initial_states(subs):
    # Every one of the 512 initial flop states converges to the unique period-M limit cycle.
    cell = csm.Cell(subs, "mcounter")
    qnames = [q for _, q in cell.flops]
    for m in (11, 12, 13):
        ext = {"M%d" % i: (m >> i) & 1 for i in range(4)}
        cell.state = {q: 0 for q in qnames}
        seen, hist = {}, []
        for _ in range(100):
            key = tuple(cell.state[q] for q in qnames)
            if key in seen:
                cyc = set(hist[seen[key]:])
                break
            seen[key] = len(hist)
            hist.append(key)
            cell.latch(cell.settle(ext))
        assert len(cyc) == m
        for bits in product((0, 1), repeat=len(qnames)):
            cell.state = dict(zip(qnames, bits))
            for _ in range(30):
                if tuple(cell.state[q] for q in qnames) in cyc:
                    break
                cell.latch(cell.settle(ext))
            else:
                pytest.fail("M = %d: initial state %s did not converge" % (m, bits))


def test_window_period_m_for_all_m_2_to_15(subs):
    for m in range(2, 16):
        r = csm.analyse(csm.P_MAIN * m, subs)
        assert r["period"] == m, "M = %d: period %d != M" % (m, r["period"])


def test_divide_identity_every_n_90_110(subs):
    for n in range(csm.N_LO, csm.N_HI + 1):
        r = csm.analyse(n, subs)
        assert r["period"] == r["m"], "N = %d: period %d != M code %d" % (n, r["period"], r["m"])
        assert r["mc_high"] == r["a"], "N = %d: MC high %d clocks, code A = %d" \
            % (n, r["mc_high"], r["a"])
        assert r["identity"] == n, "N = %d: 8*(P-H) + 9*H = %d" % (n, r["identity"])
        runs = [i for i, s in enumerate(r["cycle"]) if s["mc"]]
        assert (runs == [] if r["a"] == 0 else
                len(runs) == r["a"] and runs == list(range(runs[0], runs[0] + r["a"]))), \
            "N = %d: MC not a single contiguous run of A ones: %s" \
            % (n, [s["mc"] for s in r["cycle"]])


def test_n100_and_n90_explicit():
    # The two ratios the existing count bench grades (scripts/divider_speed_counts.py).
    r100 = csm.analyse(100)
    assert (r100["m"], r100["a"], r100["period"], r100["mc_high"]) == (12, 4, 12, 4)
    r90 = csm.analyse(90)
    assert (r90["m"], r90["a"], r90["period"], r90["mc_high"]) == (11, 2, 11, 2)


def test_m_codes_0_and_1_do_not_assert_tc(subs):
    # Negative control: outside the operating range (M < 2 -> H = M[3:1] = 0), u holds at 0
    # and TC never pulses, so period != M.
    for m in (0, 1):
        r = csm.analyse(csm.P_MAIN * m, subs)
        assert all(s["tc"] == 0 for s in r["cycle"]), "M = %d unexpectedly asserted TC" % m
        assert r["period"] != m


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
