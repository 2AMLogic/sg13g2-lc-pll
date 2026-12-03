#!/usr/bin/env python3
"""PDK-free, fleet-free unit tests for the vco-prescaler-load C-grid record writer.

Synthetic klt report dicts only. Every write is redirected into tmp_path by pointing the module's
HERE at a scratch tree, so nothing under the real records/ directory is touched (append-only).
"""
import csv
import importlib.util
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "make_record.py")


def _load_module():
    spec = importlib.util.spec_from_file_location("vpl_make_record", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mr = _load_module()


def test_import_leaves_sys_path_and_output_untouched(capsys):
    before = list(sys.path)
    _load_module()
    assert sys.path == before
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


# ---- parse_args ----

def test_dsubw_is_an_exact_flag():
    dsubw, ramp, _, _, _, pos = mr.parse_args(["--dsubw", "id", "loaded=r.json"])
    assert dsubw is True and ramp is False and pos == ["id", "loaded=r.json"]
    dsubw, ramp, _, _, _, pos = mr.parse_args(["--dsub", "id"])
    assert dsubw is False and ramp is False
    assert pos == ["--dsub", "id"]  # not an abbreviation: left as a positional


def test_ramp_is_an_exact_flag_that_implies_dsubw():
    dsubw, ramp, controls, requests, note, pos = mr.parse_args(["--ramp", "--control", "c.csv", "id", "loaded=r.json"])
    assert dsubw is True and ramp is True
    assert controls == ["c.csv"] and requests == [] and note is None
    assert pos == ["id", "loaded=r.json"]
    dsubw, ramp, _, _, _, pos = mr.parse_args(["--ram", "id", "--dsubw"])
    assert ramp is False and dsubw is True
    assert pos == ["--ram", "id"]  # --dsubw is consumed, --ram is not an abbreviation
    dsubw, ramp, _, _, _, pos = mr.parse_args(["--dsubw", "--ramp", "id"])
    assert dsubw is True and ramp is True and pos == ["id"]


def test_value_flags_take_next_argument_verbatim():
    _, _, controls, requests, note, pos = mr.parse_args(
        ["--control", "-c.csv", "--request", "-x=-r.json", "--note", "-n.md", "id", "loaded=r.json"])
    assert controls == ["-c.csv"]
    assert requests == ["-x=-r.json"]
    assert note == "-n.md"
    assert pos == ["id", "loaded=r.json"]


def test_last_note_wins_and_repeats_accumulate():
    _, _, controls, requests, note, _ = mr.parse_args(
        ["--note", "a.md", "--control", "c1", "--note", "b.md", "--control", "c2", "id"])
    assert note == "b.md"
    assert controls == ["c1", "c2"]
    assert requests == []


def test_no_note_is_none():
    assert mr.parse_args(["id"])[4] is None


def test_ramp_duration_matches_the_deck_generator():
    """make_record.py's --ramp label quotes a ramp duration; it is the deck's, in make_requests.py (1n -> 1 ns)."""
    spec = importlib.util.spec_from_file_location("vco_make_requests", os.path.join(HERE, "make_requests.py"))
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    assert mr.RAMP == "%g ns" % float(mk.RAMP.rstrip("n"))


# ---- requested_by_label ----

def _request(path, vddv, vctrl, temps=(27, 125), procs=("TYP", "SLOW")):
    path.write_text(json.dumps({"corners": {
        "temperature_c": list(temps), "process": [{"name": p} for p in procs],
        "params": {"vddv": vddv, "vctrl": vctrl}}}))
    return str(path)


def test_requested_by_label_rejects_other_labels(tmp_path):
    r = _request(tmp_path / "r.json", [3.3], [0.9])
    with pytest.raises(SystemExit):
        mr.requested_by_label(["both=" + r])
    with pytest.raises(SystemExit):
        mr.requested_by_label(["Loaded=" + r])


def test_requested_by_label_unions_and_keeps_empty_declared_grid(tmp_path):
    a = _request(tmp_path / "a.json", [3.3], [0.9], procs=("TYP",))
    b = _request(tmp_path / "b.json", [3.0], [1.1], procs=("TYP",))
    no125 = _request(tmp_path / "c.json", [3.3], [0.9], temps=(27,))
    got = mr.requested_by_label(["loaded=" + a, "loaded=" + b, "unloaded=" + no125])
    assert got["loaded"] == {("TYP", 3.3, 0.9), ("TYP", 3.0, 1.1)}
    assert "unloaded" in got and got["unloaded"] == set()  # declared, but asks for no 125 C unit
    assert "other" not in got


# ---- classify_units ----

def _u(status="pass", f=5.0, vpp=0.5, tst=100.0):
    return {"status": status, "f_ghz": f, "vpp": vpp, "tst_ps": tst}


def test_classify_units_partitions():
    good = _u()
    errored = _u(status="error", f=None, vpp=None, tst=None)
    no_osc = _u(f=None, vpp=None, tst=None)  # passed but never oscillated
    out_band = _u(f=6.0)
    low = _u(vpp=0.30)
    unreached = _u(tst=None)
    c = mr.classify_units([good, errored, no_osc, out_band, low, unreached])
    assert c["ok"] == [good, out_band, low, unreached]
    assert c["bad"] == [errored, no_osc]
    assert c["inband"] == [good, low, unreached]
    assert c["low"] == [low]
    assert c["unreached"] == [unreached]


def test_classify_units_empty():
    assert mr.classify_units([]) == {"ok": [], "bad": [], "inband": [], "low": [], "unreached": []}


# ---- main(): atomicity and write redirection ----

def _report(path, case_corners):
    corners = []
    for row in case_corners:
        cid, proc, t, vdd, vctrl, status = row[:6]
        vpp = row[6] if len(row) > 6 else 0.5
        tst = row[7] if len(row) > 7 else 1e-10
        corners.append({
            "corner_id": cid, "process": proc, "temperature_c": t,
            "params": {"vddv": vdd, "vctrl": vctrl}, "status": status,
            "measurements": [{"name": "fosc_t40", "value": 6e-9}, {"name": "vpp", "value": vpp},
                             {"name": "tst", "value": tst}] if status == "pass" else [],
            "diagnostics": [] if status == "pass" else [{"severity": "error", "code": "abort"}]})
    path.write_text(json.dumps({"corners": corners,
                                "environment": {"engine_version": "46", "remote": {"job_id": "job-1"}}}))
    return str(path)


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """A scratch tree shaped like sim/corner-verification/vco-prescaler-load, with HERE pointed at it."""
    here = tmp_path / "sim" / "corner-verification" / "vco-prescaler-load"
    (here / "records").mkdir(parents=True)
    monkeypatch.setattr(mr, "HERE", str(here))
    rep = _report(tmp_path / "report.json", [("TYP/27C/a", "TYP", 27, 3.3, 0.9, "pass"),
                                              ("TYP/27C/b", "TYP", 27, 3.3, 1.1, "error")])
    return here, tmp_path, rep


def _snapshot(d):
    return {n: (d / n).read_bytes() for n in sorted(os.listdir(d))}


def test_main_writes_pair_only_into_scratch_records(scratch, capsys):
    here, tmp_path, rep = scratch
    spice = tmp_path / "design" / "netlist"
    spice.mkdir(parents=True)
    (spice / "prescaler.spice").write_text("* stub\n")
    real_records = os.path.join(HERE, "records")
    before = sorted(os.listdir(real_records))
    mr.main(["rid1", "loaded=" + rep])
    assert sorted(os.listdir(here / "records")) == ["rid1-corners.csv", "rid1.md"]
    assert sorted(os.listdir(real_records)) == before
    text = (here / "records" / "rid1.md").read_text()
    assert text.startswith("# vco-prescaler-load C-grid rid1")
    assert "1 errored" in text
    assert capsys.readouterr().out.strip() == text.strip()


def test_main_render_failure_leaves_existing_record_byte_identical(scratch):
    here, _, rep = scratch  # no design/netlist/prescaler.spice in the scratch tree: render raises
    md, csv_ = here / "records" / "rid1.md", here / "records" / "rid1-corners.csv"
    md.write_bytes(b"old markdown\n")
    csv_.write_bytes(b"old,csv\n")
    before = _snapshot(here / "records")
    with pytest.raises(FileNotFoundError):
        mr.main(["rid1", "loaded=" + rep])
    assert _snapshot(here / "records") == before


def test_main_render_failure_creates_no_new_record(scratch):
    here, _, rep = scratch
    with pytest.raises(FileNotFoundError):
        mr.main(["rid2", "loaded=" + rep])
    assert os.listdir(here / "records") == []


# ---- render_control_27c ----

def test_render_control_27c_calls_the_direction_extracted_not_measured(tmp_path):
    data = {"loaded": [{"corner_id": "a", "process": "TYP", "T": 27, "f_ghz": 5.0, "vpp": 0.5, "tst_ps": 100.0}]}
    ctrl = tmp_path / "control-corners.csv"
    ctrl.write_text("case,corner_id,process,T,vddv,vctrl,status,f_ghz,vpp,tst_ps,diag\n"
                    "loaded,a,TYP,27,3.3,0.9,pass,5.0,0.5,100.0,\n")
    text = "\n".join(mr.render_control_27c(data, [str(ctrl)]))
    assert "the direction above is extracted from the simulation, not attributed" in text
    assert text.lower().count("measured") == 0


# ---- --ramp (issue #173 supply ramp: a labelled, bounded deck-level initialisation) ----

def test_ramp_header_labels_both_approximations_and_the_closed_309():
    text = "\n".join(mr.render_header(True, True))
    assert mr.APPROX_BASE in text and "Deck-level initialisation (%s supply ramp)" % mr.RAMP in text
    assert "PWL" in text and "Operator ruling 2026-12-01" in text and "applied at t = 0 with the supply at 0" in text
    assert "rising zero crossings 40 to 70" in text
    assert "Vpp over 10-20 ns (9-19 ns after the ramp ends)" in text
    assert "closed 2026-11-10" in text and "solver/model-card artefact" in text
    step = "\n".join(mr.render_header(True))
    assert "supply ramp" not in step and "closed 2026-11-10" in step


def test_ramp_control_says_the_ramp_is_an_initialisation_not_a_measured_shift(tmp_path):
    data = {"loaded": [{"corner_id": "a", "process": "TYP", "T": 27, "f_ghz": 5.0, "vpp": 0.5, "tst_ps": 1100.0}]}
    ctrl = tmp_path / "control-corners.csv"
    ctrl.write_text("case,corner_id,process,T,vddv,vctrl,status,f_ghz,vpp,tst_ps,diag\n"
                    "loaded,a,TYP,27,3.3,0.9,pass,5.0,0.5,100.0,\n")
    text = "\n".join(mr.render_control_27c(data, [str(ctrl)], ramp=True))
    assert "ramp decks vs the step-start result" in text and "Ramp minus step-start" in text
    assert "startup proxy +1000.00 to +1000.00 ps" in text
    assert "The ramp is an initialisation only" in text
    assert "above the step-start value's 4-significant-figure rounding at 0 of 1 pairs" in text
    assert "Each shift is a paired difference in simulation results" in text
    assert text.lower().count("measured") == 0
    # a control unit that never reached 0.2 V on one side: the proxy is reported not comparable, never as a number
    data["loaded"][0]["tst_ps"] = None
    text = "\n".join(mr.render_control_27c(data, [str(ctrl)], ramp=True))
    assert "not comparable (a side never reached 0.2 V)" in text
    # without the flag the step-start text is unchanged
    data["loaded"][0]["tst_ps"] = 100.0
    assert "same substitution vs the unmodified 27 C result" in "\n".join(mr.render_control_27c(data, [str(ctrl)]))


def test_ramp_leakage_bound_skips_the_t0_supply_current():
    text = "\n".join(mr.render_leakage_bound({"loaded": [1e-3]}, ramp=True))
    assert "16.2 nA total" in text and "not the operating current" in text
    assert "Supply current printed" not in text
    assert "Supply current printed" in "\n".join(mr.render_leakage_bound({"loaded": [1e-3]}))


def test_dsubw_section_ramp_label_and_no_reached_unit():
    units = [{"corner_id": "a", "process": "TYP", "T": 125, "vddv": 2.97, "vctrl": 3.3, "status": "pass", "f_ghz": 3.7, "vpp": 0.39, "tst_ps": None, "diag": ""}]
    old = mr.APPROX
    try:
        mr.APPROX = mr.APPROX_RAMP
        text = "\n".join(mr.render_dsubw_section("loaded", 125, units, ramp=True))
    finally:
        mr.APPROX = old
    assert mr.APPROX_RAMP in text and "includes the %s ramp" % mr.RAMP in text
    assert "startup proxy (0.2 V reached) none reached it" in text
    assert "not reached in 1 unit(s)" in text
    assert "below 0.40 V (row 7): 1 of 1" in text


def test_main_ramp_writes_the_ramp_label_into_the_csv(scratch, capsys):
    here, tmp_path, rep = scratch
    spice = tmp_path / "design" / "netlist"
    spice.mkdir(parents=True)
    (spice / "prescaler.spice").write_text("* stub\n")
    hot = _report(tmp_path / "hot.json", [("TYP/125C/a", "TYP", 125, 3.3, 1.65, "pass")])
    req = _request(tmp_path / "r.json", [3.3], [1.65], temps=(125,), procs=("TYP",))
    mr.main(["--ramp", "--request", "loaded=" + req, "rid-ramp", "loaded=" + rep, "loaded=" + hot])
    csv_text = (here / "records" / "rid-ramp-corners.csv").read_text()
    assert mr.APPROX_RAMP in csv_text and "control: same dsubw substitution + supply ramp at 27 C" in csv_text
    md = (here / "records" / "rid-ramp.md").read_text()
    assert "includes the %s supply ramp" % mr.RAMP in md and "the #173 supply ramp" in md
    assert "Job IDs come from `environment.remote.job_id`" in md and "`job-1`" in md
    assert "--batch-set" not in md
    # the synthetic grid is complete (the request's one 125 C unit came back, Vpp 0.5 V, 0.2 V reached): closure is printed under the ramp label
    assert "G2 is recorded as closed for 125 C by this stage, under the %s label only" % mr.APPROX_RAMP in md
    assert mr.APPROX == mr.APPROX_BASE   # the module label is restored after a --ramp run


# ---- standard mode unreached startup and shared summary wording ----

def test_main_standard_mixed_unreached_startup(scratch, capsys):
    here, tmp_path, _ = scratch
    spice = tmp_path / "design" / "netlist"
    spice.mkdir(parents=True)
    (spice / "prescaler.spice").write_text("* stub\n")
    rep = _report(tmp_path / "mixed.json", [
        ("TYP/125C/a", "TYP", 125, 3.3, 1.65, "pass", 0.39, 1e-10),
        ("SLOW/27C/a", "SLOW", 27, 2.97, 3.3, "pass", 0.50, 1.8e-10),
        ("SLOW/125C/b", "SLOW", 125, 2.97, 3.3, "pass", 0.39, None),
    ])
    mr.main(["rid-std-mixed", "loaded=" + rep])
    md = (here / "records" / "rid-std-mixed.md").read_text()
    assert "## loaded: 3 units returned, 3 converged and oscillating, 0 errored" in md
    assert "- Vpp differential: 0.390 to 0.500 V; below 0.40 V (row 7): 2 of 3." in md
    assert ("- startup proxy (0.2 V reached): 100 to 180 ps; "
            "**not reached in 1 unit(s)** (SLOW 125 C 2.97 V / Vctrl 3.3 V), startup ungraded there.") in md
    with open(here / "records" / "rid-std-mixed-corners.csv", newline="") as f:
        csv_rows = list(csv.DictReader(f))
    assert "label" not in csv_rows[0]
    by_id = {r["corner_id"]: r for r in csv_rows}
    assert by_id["TYP/125C/a"]["tst_ps"] == "100"
    assert by_id["SLOW/27C/a"]["tst_ps"] == "180"
    assert by_id["SLOW/125C/b"]["tst_ps"] == ""
    assert by_id["SLOW/125C/b"]["f_ghz"] == "5" and by_id["SLOW/125C/b"]["vpp"] == "0.39"
    assert capsys.readouterr().out.strip() == md.strip()


def test_main_standard_all_unreached_startup(scratch, capsys):
    here, tmp_path, _ = scratch
    spice = tmp_path / "design" / "netlist"
    spice.mkdir(parents=True)
    (spice / "prescaler.spice").write_text("* stub\n")
    rep = _report(tmp_path / "all_unr.json", [
        ("SLOW/125C/a", "SLOW", 125, 2.97, 3.3, "pass", 0.39, None),
        ("TYP/125C/b", "TYP", 125, 2.97, 3.3, "pass", 0.39, None),
    ])
    mr.main(["rid-std-unr", "loaded=" + rep])
    md = (here / "records" / "rid-std-unr.md").read_text()
    assert "## loaded: 2 units returned, 2 converged and oscillating, 0 errored" in md
    assert "- Vpp differential: 0.390 to 0.390 V; below 0.40 V (row 7): 2 of 2." in md
    assert ("- startup proxy (0.2 V reached): none reached it; "
            "**not reached in 2 unit(s)** (SLOW 125 C 2.97 V / Vctrl 3.3 V; TYP 125 C 2.97 V / Vctrl 3.3 V), startup ungraded there.") in md
    with open(here / "records" / "rid-std-unr-corners.csv", newline="") as f:
        csv_rows = list(csv.DictReader(f))
    assert len(csv_rows) == 2
    assert all(r["tst_ps"] == "" and r["f_ghz"] == "5" and r["vpp"] == "0.39" for r in csv_rows)
    assert capsys.readouterr().out.strip() == md.strip()
    single = _report(tmp_path / "one_unr.json", [("SLOW/125C/a", "SLOW", 125, 2.97, 3.3, "pass", 0.39, None)])
    mr.main(["rid-std-one-unr", "loaded=" + single])
    md_one = (here / "records" / "rid-std-one-unr.md").read_text()
    assert ("- startup proxy (0.2 V reached): none reached it; "
            "**not reached in 1 unit(s)** (SLOW 125 C 2.97 V / Vctrl 3.3 V), startup ungraded there.") in md_one
    with open(here / "records" / "rid-std-one-unr-corners.csv", newline="") as f:
        one_rows = list(csv.DictReader(f))
    assert len(one_rows) == 1 and one_rows[0]["tst_ps"] == ""


def test_startup_summary_retains_existing_wording():
    std_all = [
        {"corner_id": "a", "process": "TYP", "T": 27, "vddv": 3.3, "vctrl": 1.65, "status": "pass", "f_ghz": 5.0, "vpp": 0.5, "tst_ps": 140.0, "diag": ""},
        {"corner_id": "b", "process": "SLOW", "T": 27, "vddv": 2.97, "vctrl": 3.3, "status": "pass", "f_ghz": 5.0, "vpp": 0.5, "tst_ps": 154.0, "diag": ""},
    ]
    std_lines = mr.render_standard_section("loaded", std_all)
    assert "- startup proxy (0.2 V reached): 140 to 154 ps." in std_lines

    dsubw_27 = [
        {"corner_id": "a", "process": "TYP", "T": 27, "vddv": 3.3, "vctrl": 1.65, "status": "pass", "f_ghz": 5.0, "vpp": 0.5, "tst_ps": 150.0, "diag": ""},
        {"corner_id": "b", "process": "SLOW", "T": 27, "vddv": 2.97, "vctrl": 3.3, "status": "pass", "f_ghz": 5.0, "vpp": 0.5, "tst_ps": 154.0, "diag": ""},
    ]
    assert "- startup proxy (0.2 V reached) 150 to 154 ps." in mr.render_dsubw_section("loaded", 27, dsubw_27)

    dsubw_125_mixed = [
        {"corner_id": "a", "process": "TYP", "T": 125, "vddv": 3.3, "vctrl": 1.65, "status": "pass", "f_ghz": 4.1, "vpp": 0.5, "tst_ps": 166.0, "diag": ""},
        {"corner_id": "b", "process": "FAST", "T": 125, "vddv": 2.97, "vctrl": 1.65, "status": "pass", "f_ghz": 4.0, "vpp": 0.5, "tst_ps": 672.0, "diag": ""},
        {"corner_id": "c", "process": "SLOW", "T": 125, "vddv": 2.97, "vctrl": 3.3, "status": "pass", "f_ghz": 3.7, "vpp": 0.39, "tst_ps": None, "diag": ""},
        {"corner_id": "d", "process": "TYP", "T": 125, "vddv": 2.97, "vctrl": 3.3, "status": "pass", "f_ghz": 3.7, "vpp": 0.39, "tst_ps": None, "diag": ""},
    ]
    assert ("- startup proxy (0.2 V reached) 166 to 672 ps [%s]; "
            "**not reached in 2 unit(s)** (SLOW 2.97 V / Vctrl 3.3 V; TYP 2.97 V / Vctrl 3.3 V), startup ungraded there."
            % mr.APPROX_BASE) in mr.render_dsubw_section("loaded", 125, dsubw_125_mixed)

    ramp_125_mixed = [
        {"corner_id": "a", "process": "TYP", "T": 125, "vddv": 3.3, "vctrl": 1.65, "status": "pass", "f_ghz": 4.1, "vpp": 0.5, "tst_ps": 1175.0, "diag": ""},
        {"corner_id": "b", "process": "FAST", "T": 125, "vddv": 2.97, "vctrl": 1.65, "status": "pass", "f_ghz": 4.0, "vpp": 0.5, "tst_ps": 2717.0, "diag": ""},
        {"corner_id": "c", "process": "SLOW", "T": 125, "vddv": 2.97, "vctrl": 3.3, "status": "pass", "f_ghz": 3.7, "vpp": 0.39, "tst_ps": None, "diag": ""},
    ]
    old = mr.APPROX
    try:
        mr.APPROX = mr.APPROX_RAMP
        ramp_lines = mr.render_dsubw_section("loaded", 125, ramp_125_mixed, ramp=True)
    finally:
        mr.APPROX = old
    assert ("- startup proxy (0.2 V reached) 1175 to 2717 ps [includes the %s ramp] [%s]; "
            "**not reached in 1 unit(s)** (SLOW 2.97 V / Vctrl 3.3 V), startup ungraded there."
            % (mr.RAMP, mr.APPROX_RAMP)) in ramp_lines
