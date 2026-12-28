#!/usr/bin/env python3
"""The mc_conv path probe's reading: the lead of an MC rise over the next prescaler output rise, the
delays along the path and whether the period that rise launches is swallowed, from crossing series shaped
like the SLOW 125 C 3.63 V probe of 2026-12-28."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
NS = 1e-9


def _load_module():
    spec = importlib.util.spec_from_file_location("lp_analyze_mc_path", os.path.join(HERE, "analyze_mc_path_probe_97.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ap = _load_module()


def _corner(edges, mc, mcpr, mclr, mr):
    """Prescaler output rises at `edges` (ns) with a fall between each pair; one MC rise with its path crossings."""
    times = list(edges) + [(a + b) / 2 for a, b in zip(edges, edges[1:])]
    edges_ = ["rise"] * len(edges) + ["fall"] * (len(edges) - 1)
    order = sorted(range(len(times)), key=lambda i: times[i])
    return {"measurements": [
        {"name": "psx", "crossings": {"times": [times[i] * NS for i in order], "edges": [edges_[i] for i in order]}},
        {"name": "mcr", "crossings": {"times": [mc * NS], "edges": ["rise"]}},
        {"name": "mcpr", "crossings": {"times": [t * NS for t in mcpr], "edges": ["fall", "rise"]}},
        {"name": "mclr", "crossings": {"times": [t * NS for t in mclr], "edges": ["fall", "rise"]}},
        {"name": "mr", "crossings": {"times": [t * NS for t in mr], "edges": ["fall", "rise"]}},
    ]}


def test_swallowed_period_after_the_mc_rise():
    # 8 divide-by-8 periods, then a swallowed one (1.8 ns): MC rises 0.05 ns before the 9th output rise.
    edges = [41.605, 43.200, 44.800, 46.400, 48.000, 49.600, 51.200, 52.800, 54.399, 56.203, 58.006]
    c = _corner(edges, 54.350, [41.1, 54.607], [41.2, 54.619], [41.3, 54.768])
    y = ap.row(c)
    assert len(y) == 1
    r = y[0]
    assert abs(r["lead"] - 0.049 * NS) < 1e-15 and r["swallow"] is True
    assert abs(r["period"] - 1.804 * NS) < 1e-15
    assert abs(r["mcpr"] - 0.257 * NS) < 1e-15 and abs(r["mclr"] - 0.269 * NS) < 1e-15 and abs(r["mr"] - 0.418 * NS) < 1e-15


def test_missed_period_after_the_mc_rise():
    # The 2026-12-21 failure: the period after the MC rise divides by 8 (1.6 ns) and the one after it is swallowed.
    edges = [41.205, 42.800, 44.400, 46.000, 47.600, 49.200, 50.800, 52.400, 53.999, 55.599, 57.403]
    c = _corner(edges, 53.946, [41.1, 54.557], [41.2, 54.573], [41.3, 54.628])
    r = ap.row(c)[0]
    assert abs(r["lead"] - 0.053 * NS) < 1e-15 and r["swallow"] is False
    assert abs(r["period"] - 1.600 * NS) < 1e-15
    assert abs(r["mcpr"] - 0.611 * NS) < 1e-15


def test_missing_end_of_period_is_incomplete():
    c = _corner([41.0, 42.6, 44.2], 44.0, [40.5, 44.3], [40.6, 44.4], [40.7, 44.5])
    with pytest.raises(ValueError, match="incomplete prescaler output period"):
        ap.row(c)


def test_late_mc_uses_the_period_already_in_progress():
    c = _corner([41.0, 42.6, 44.4], 42.613, [41.1, 42.84], [41.2, 42.85], [41.3, 42.97])
    r = ap.row(c)[0]
    assert r["lead"] == pytest.approx(-0.013 * NS, abs=1e-15)
    assert r["swallow"] is True


def test_intervening_output_rise_invalidates_period():
    c = _corner([52.8, 54.399, 56.203], 54.350, [41.1, 54.607], [41.2, 54.619], [41.3, 54.768])
    psx = c["measurements"][0]["crossings"]
    psx["times"][3:3] = [54.499 * NS, 54.599 * NS]
    psx["edges"][3:3] = ["fall", "rise"]
    with pytest.raises(ValueError, match="invalid prescaler period"):
        ap.row(c)


@pytest.mark.parametrize("name", ["mcpr", "mclr", "mr"])
def test_falling_edge_cannot_replace_an_assertion(name):
    c = _corner([52.8, 54.399, 56.203], 54.350, [41.1, 54.607], [41.2, 54.619], [41.3, 54.768])
    crossing = next(m["crossings"] for m in c["measurements"] if m["name"] == name)
    crossing["times"][1] = 55.174 * NS
    crossing["edges"][1] = "fall"
    with pytest.raises(ValueError, match="expected %s rise" % name):
        ap.row(c)


def test_later_cycle_cannot_supply_missing_m_assertion():
    c = _corner([52.8, 54.399, 56.203], 54.350, [41.1, 54.607], [41.2, 54.619], [41.3, 56.5])
    with pytest.raises(ValueError, match="expected mr rise"):
        ap.row(c)


def test_truncated_series_cannot_grade_a_cycle():
    c = _corner([52.8, 54.399, 56.203], 54.350, [41.1, 54.607], [41.2, 54.619], [41.3, 54.768])
    c["measurements"][0]["crossings"]["truncated"] = True
    with pytest.raises(ValueError, match="incomplete psx"):
        ap.row(c)


def test_cli_rejects_missing_or_incomplete_reports_without_a_table(tmp_path):
    path = tmp_path / "report.json"
    command = [sys.executable, "-I", str(Path(HERE) / "analyze_mc_path_probe_97.py"), "--report", str(path)]
    for data, error in [(None, "no report matches"), ({"corners": []}, "no corners"),
                        ({"corners": [{"corner_id": "SLOW"}]}, "missing psx")]:
        if data is not None:
            path.write_text(json.dumps(data))
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode != 0 and error in result.stderr
        assert not result.stdout
