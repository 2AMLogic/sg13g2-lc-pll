#!/usr/bin/env python3
"""The modulus-control probe's cycle arithmetic: N, the swallowed count and the MC timing chain, from
crossing series shaped like the SLOW 3.63 V corners of the 2026-12-21 probe."""
import importlib.util
import json
import os
from pathlib import Path
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
NS = 1e-9


def _load_module():
    spec = importlib.util.spec_from_file_location("lp_analyze_probe", os.path.join(HERE, "analyze_modulus_probe_97.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ap = _load_module()


def _corner(edges, mcr, mcf, tc, fb, ckl_delay):
    def xing(ts, edge="rise"):
        return {"times": [t * NS for t in ts], "edges": [edge] * len(ts)}
    ps = [(t, "rise") for t in edges]
    ps += [((a + b) / 2, "fall") for a, b in zip(edges, edges[1:])]
    ps.sort()
    return {"measurements": [
        {"name": "fbr", "crossings": xing(fb)}, {"name": "mcr", "crossings": xing(mcr)}, {"name": "mcf", "crossings": xing(mcf, "fall")},
        {"name": "tcr", "crossings": xing(tc)}, {"name": "ckr", "crossings": xing([e + ckl_delay for e in edges])},
        {"name": "psx", "crossings": {"times": [t * NS for t, _ in ps], "edges": [edge for _, edge in ps]}},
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


def _archived_report():
    return ap.read_report(Path(HERE) / "records/20261221-45e9833-modulus-probe-klt-report.json.gz")


def test_archived_cycles_have_twelve_observed_prescaler_periods():
    for c in _archived_report()["corners"]:
        _, rows = ap.cycles(c)
        assert len(rows) == 3
        assert all(len(row["periods_ns"]) == 12 for row in rows)
        assert {row["n"] for row in rows} == ({99} if c["temperature_c"] == 125 else {100})


def _report_with_partial_first_cycle():
    report = ap.read_report(Path(HERE) / "records/20261221-b9aca0c-modulus-probe-klt-report.json.gz")
    corner = next(c for c in report["corners"] if c["corner_id"] == "TYP/novdd/125C/params:vddv=3.63")
    mc = next(m["crossings"] for m in corner["measurements"] if m["name"] == "mcr")
    ps = next(m["crossings"] for m in corner["measurements"] if m["name"] == "psx")
    first_ps_rise = next(t for t, edge in zip(ps["times"], ps["edges"]) if edge == "rise")
    assert mc["times"][0] < first_ps_rise < mc["times"][1]
    return report, corner, mc


def test_partial_first_cycle_is_skipped_when_later_cycles_are_complete():
    _, corner, mc = _report_with_partial_first_cycle()
    _, rows = ap.cycles(corner)
    assert len(rows) == len(mc["times"]) - 2
    assert rows[0]["mc_rise_ns"] == pytest.approx(mc["times"][1] / NS)
    assert {row["n"] for row in rows} == {100}


@pytest.mark.parametrize("export_waves", [False, True])
def test_corner_with_only_partial_cycle_is_rejected_before_writing_outputs(tmp_path, monkeypatch, capsys, export_waves):
    report, corner, mc = _report_with_partial_first_cycle()
    del mc["times"][2:]
    del mc["edges"][2:]
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report))
    record, waves = tmp_path / "record.md", tmp_path / "waves.json.gz"
    args = ["analyze", "--report", str(report_path), "--out", str(record)]
    if export_waves:
        args += ["--waves", str(waves)]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as exc:
        ap.main()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert corner["corner_id"] in err and "no complete MC cycle" in err
    assert not record.exists() and not waves.exists()


def test_missed_mc_and_fb_pulse_is_flagged_as_twenty_four_periods():
    c = next(c for c in _archived_report()["corners"] if c["temperature_c"] == 125)
    for m in c["measurements"]:
        if m["name"] in ("fbr", "mcr", "mcf"):
            del m["crossings"]["times"][1]
            del m["crossings"]["edges"][1]
    with pytest.raises(ValueError, match="observed 24 prescaler periods, expected 12"):
        ap.cycles(c)


def test_missed_fb_pulse_is_flagged_even_with_twelve_prescaler_periods():
    c = next(c for c in _archived_report()["corners"] if c["temperature_c"] == 125)
    fb = next(m["crossings"] for m in c["measurements"] if m["name"] == "fbr")
    del fb["times"][1]
    del fb["edges"][1]
    with pytest.raises(ValueError, match="FB interval inconsistent"):
        ap.cycles(c)


@pytest.fixture
def waveform_report(tmp_path):
    report = _archived_report()
    excerpts = ap.read_report(Path(HERE) / "records/20261221-45e9833-modulus-probe-waveforms.json.gz")
    for c in report["corners"]:
        key = "%s_%sC_%sV" % (c["process"], c["temperature_c"], c["params"]["vddv"])
        signals = excerpts[key]["signals"]
        raw = tmp_path / ("%s.json" % key)
        raw.write_text(json.dumps({
            "variables": [{"name": "time"}] + [{"name": s} for s in signals],
            "points": [[t * NS] + list(range(len(signals))) for t in range(121)],
        }))
        c["artifacts"]["waveform"] = str(raw)
    return report, excerpts


def test_wave_export_accepts_both_archived_signal_sets(tmp_path, monkeypatch, waveform_report):
    report, excerpts = waveform_report
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report))
    record, waves = tmp_path / "record.md", tmp_path / "waves.json.gz"
    monkeypatch.setattr(sys, "argv", ["analyze", "--report", str(report_path), "--out", str(record), "--waves", str(waves)])
    ap.main()
    generated = ap.read_report(waves)
    assert set(generated) == set(excerpts) == {"SLOW_125C_3.63V", "SLOW_27C_3.63V"}
    for key, excerpt in generated.items():
        assert excerpt["signals"] == excerpts[key]["signals"]
        assert excerpt["points"]
        assert excerpt["points"][0] == list(range(len(excerpt["signals"])))
    assert record.exists()


@pytest.mark.parametrize("missing", ["missing.json", "v(xdiv.xa.s2)"])
def test_wave_export_requires_every_corner_before_creating_outputs(
    tmp_path, monkeypatch, capsys, waveform_report, missing
):
    report, _ = waveform_report
    # The first corner remains readable; the second is missing a file or an independent signal.
    corner = report["corners"][1]
    if missing == "missing.json":
        corner["artifacts"]["waveform"] = str(tmp_path / missing)
    else:
        raw = Path(corner["artifacts"]["waveform"])
        data = json.loads(raw.read_text())
        index = next(i for i, v in enumerate(data["variables"]) if v["name"] == missing)
        del data["variables"][index]
        for point in data["points"]:
            del point[index]
        raw.write_text(json.dumps(data))
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report))
    record, waves = tmp_path / "record.md", tmp_path / "waves.json.gz"
    monkeypatch.setattr(sys, "argv", ["analyze", "--report", str(report_path), "--out", str(record), "--waves", str(waves)])
    with pytest.raises(SystemExit) as exc:
        ap.main()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert corner["corner_id"] in err and missing in err
    assert report["corners"][0]["corner_id"] not in err
    assert not record.exists() and not waves.exists()
