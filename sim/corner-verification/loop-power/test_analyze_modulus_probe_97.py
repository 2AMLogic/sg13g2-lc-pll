#!/usr/bin/env python3
"""The modulus-control probe's cycle arithmetic: N, the swallowed count and the MC timing chain, from
crossing series shaped like the SLOW 3.63 V corners of the 2026-12-21 probe."""
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
NS = 1e-9


def _load_module():
    spec = importlib.util.spec_from_file_location("lp_analyze_probe", os.path.join(HERE, "analyze_modulus_probe_97.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ap = _load_module()


def _corner(edges, mcr, mcf, tc, fb, ckl_delay):
    def xing(ts):
        return {"times": [t * NS for t in ts], "edges": ["rise"] * len(ts)}
    return {"measurements": [
        {"name": "fbr", "crossings": xing(fb)}, {"name": "mcr", "crossings": xing(mcr)}, {"name": "mcf", "crossings": xing(mcf)},
        {"name": "tcr", "crossings": xing(tc)}, {"name": "ckr", "crossings": xing([e + ckl_delay for e in edges])},
        {"name": "psx", "crossings": {"times": [t * NS for t in edges], "edges": ["fall", "rise"] * len(edges)}},
    ]}


def test_divide_by_100_cycle_reads_four_swallowed_periods_and_the_mc_margin():
    edges = [71.146, 72.746, 74.546, 76.346, 78.146, 79.946, 81.546, 83.146, 84.746, 86.346, 87.946, 89.546, 91.146]
    c = _corner(edges, [72.547, 92.547], [79.654, 99.654], [71.153, 91.153], [72.526, 92.524], 0.920)
    _, cyc = ap.cycles(c)
    assert len(cyc) == 1
    y = cyc[0]
    assert y["n"] == 100 and y["swallowed"] == 4
    assert y["periods_ns"][:5] == [1.6, 1.8, 1.8, 1.8, 1.8] and len(y["periods_ns"]) == 12
    assert abs(y["ps_to_ckl_ns"] - 0.920) < 1e-6 and abs(y["ckl_to_mc_ns"] - 0.481) < 1e-6
    assert abs(y["mc_to_next_ps_ns"] - 0.199) < 1e-6
    assert abs(y["mc_high_ns"] - 7.107) < 1e-6 and abs(y["tc_to_mc_ns"] - 1.394) < 1e-6


def test_divide_by_99_cycle_reads_three_swallowed_periods_and_the_missed_edge():
    edges = [60.998, 62.598, 64.198, 65.998, 67.798, 69.598, 71.198, 72.798, 74.398, 75.998, 77.598, 79.198, 80.798, 82.398]
    c = _corner(edges, [62.636, 82.435], [69.588, 89.389], [61.291, 81.089], [62.606, 82.405], 1.044)
    _, cyc = ap.cycles(c)
    y = cyc[0]
    assert y["n"] == 99 and y["swallowed"] == 3
    assert y["periods_ns"][:4] == [1.6, 1.8, 1.8, 1.8]
    assert abs(y["ckl_to_mc_ns"] - 0.594) < 1e-6
    assert abs(y["mc_to_next_ps_ns"] - 1.562) < 1e-6


def test_rising_edges_come_from_the_recorded_polarity_not_the_list_position():
    m = {"p": {"crossings": {"times": [1e-9, 2e-9, 3e-9, 4e-9], "edges": ["rise", "fall", "rise", "fall"]}}}
    assert ap.series(m, "p", "rise") == [1e-9, 3e-9]
    assert ap.series(m, "p") == [1e-9, 2e-9, 3e-9, 4e-9]
