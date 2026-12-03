"""sim/record_util.py: the verdict rule, request-grid reader, append-only deterministic archive, the klt
report reader, the grade / record command skeleton and the shared run-record template the pump-noise
and pfd benches share."""
import argparse
import gzip
import re
import sys
import time

import pytest

import ngpin
import record_util as ru


def test_verdict_precedence_and_empty():
    assert ru.verdict(["PASS", "FAIL", "INCOMPLETE"]) == "FAIL"
    assert ru.verdict(["PASS", "INCOMPLETE"]) == "INCOMPLETE"
    assert ru.verdict([]) == "INCOMPLETE"
    assert ru.verdict(["PASS", "PASS"]) == "PASS"
    assert ru.verdict(iter(["PASS"])) == "PASS"


def test_verdict_ungraded_states_are_configurable():
    assert ru.verdict(["PASS", "not-graded"], ungraded=("INCOMPLETE", "not-graded")) == "INCOMPLETE"


def test_section_of_picks_lib_by_basename_prefix():
    b = {"name": "SLOW", "sections": [{"lib": "/p/cornerRES.lib", "section": "res_wcs"},
                                      {"lib": "/p/cornerHBT.lib", "section": "hbt_wcs"}, "junk", {"lib": "x"}]}
    assert ru.section_of(b, "cornerHBT") == "hbt_wcs"
    assert ru.section_of(b, "cornerRES") == "res_wcs"
    assert ru.section_of(b, "cornerMOS") is None
    assert ru.section_of({"name": "T"}, "cornerHBT") is None


def test_request_corners_normalises_missing_axes():
    req = {"corners": {"process": [{"name": "A"}, "bad", {"nope": 1}], "temperature_c": [-40, 27],
                       "params": {"vddv": [3.63, 2.97, 3.63]}}}
    blocks, temps, vddv, supplies = ru.request_corners(req)
    assert [b["name"] for b in blocks] == ["A"] and temps == [-40, 27]
    assert vddv == [3.63, 2.97, 3.63] and supplies == [2.97, 3.63]
    assert ru.request_corners({}) == ([], [], [], [])
    assert ru.request_corners(None) == ([], [], [], [])


def test_ensure_new_names_the_colliding_path_and_writes_nothing(tmp_path):
    a, b = tmp_path / "a.md", tmp_path / "b.json.gz"
    b.write_bytes(b"x")
    with pytest.raises(SystemExit) as e:
        ru.ensure_new(a, b)
    assert str(b) in str(e.value) and "append-only" in str(e.value)
    assert not a.exists()
    ru.ensure_new(a, tmp_path / "c")  # nothing exists: no error


def test_write_report_gz_is_deterministic_across_timestamps(tmp_path):
    raw = b'{"corners": []}' * 50
    ru.write_report_gz(tmp_path / "1.gz", raw)
    time.sleep(1.1)
    ru.write_report_gz(tmp_path / "2.gz", raw)
    assert (tmp_path / "1.gz").read_bytes() == (tmp_path / "2.gz").read_bytes()
    assert gzip.decompress((tmp_path / "1.gz").read_bytes()) == raw
    assert ru.sha256_bytes(raw) == ru.sha256_bytes(gzip.decompress((tmp_path / "2.gz").read_bytes()))


# ---------------------------------------------------------------- klt report reader (issue #530)
LOST_SHARD_REMOTE = {"job_id": "klt-sim-done", "job_ids": ["klt-sim-done"], "unrun_units": 1, "resumable": True,
                     "fleet": [None, {"job_id": "klt-sim-done", "state": "done", "instance_type": "c7i.4xlarge", "runner_klt_version": "0.9.0"}]}


def test_job_ids_skip_a_lost_shards_null_slot():
    """A shard the fleet lost is a null entry in `remote.fleet[]` at its own index. The reader is
    null-safe: the fix reached only sim/pfd's private copy while sim/pump-noise's raised
    AttributeError on the same report (issue #530); there is one reader now."""
    rep = {"environment": {"remote": {"job_id": "j0", "fleet": [{"job_id": "j1"}, None, {"job_id": "j3"}]}}}
    assert ru.job_ids(rep) == ["j1", "j3", "j0"]
    assert ru.job_ids({"environment": {"remote": LOST_SHARD_REMOTE}}) == ["klt-sim-done"]
    assert ru.job_ids({}) == [] and ru.job_ids({"environment": {"remote": "not a dict"}}) == []
    assert ru.fleet(LOST_SHARD_REMOTE) == [LOST_SHARD_REMOTE["fleet"][1]] and ru.fleet({}) == []


def test_closure_sha_needs_a_hash_and_skips_an_unhashed_match():
    """The two copies drifted here: one returned the first path match's sha256 even when it was None,
    the other skipped to the first entry that has one. Same report, same answer now."""
    env = {"netlist_closure": [{"path": "design/netlist/cp.spice"}, {"path": "x/design/netlist/cp.spice", "sha256": "b" * 64}]}
    assert ru.closure_sha(env, "design/netlist/cp.spice") == "b" * 64
    assert ru.closure_sha({"netlist_closure": [{"path": "design/netlist/cp.spice", "sha256": None}]}, "cp.spice") is None
    assert ru.closure_sha({}, "cp.spice") is None


def _envelope(remote=None, closure=(), process="mos_tt"):
    env = {"engine_version": "47", "netlist_closure": list(closure), "remote": remote}
    return {"schema_version": 3, "status": "pass", "corner_count": 1, "environment": env, "corners": [{"corner_id": "c", "process": process}]}


def _parse_corner(c):
    return {"corner_id": c["corner_id"], "process": c["process"]}


def test_parse_report_tags_every_corner_with_its_sections_and_the_closure_hashes():
    """`parse_report` is the bench-agnostic half: the run-level provenance once, then every corner
    through the bench's `parse_corner`, tagged with the model sections its process name resolves to
    and with the run's closure hashes. The lost-shard report parses, null-safe."""
    closure = {"cp_sha256": "design/netlist/cp.spice"}
    rep = _envelope(LOST_SHARD_REMOTE, [{"path": "design/netlist/cp.spice", "sha256": "b" * 64}])
    run = ru.parse_report(rep, {"corners": {"process": ["mos_tt"]}}, _parse_corner, closure)
    assert run["job_ids"] == ["klt-sim-done"] and run["runner_klt_version"] == "0.9.0" and run["instance_type"] == "c7i.4xlarge"
    assert run["backend"] == "batch" and run["cp_sha256"] == "b" * 64
    assert run["corners"] == [{"corner_id": "c", "process": "mos_tt", "sections": ["mos_tt"], "cp_sha256": "b" * 64}]
    # the sections come from the request: klt's shortened name resolves by suffix, a bundled block by its name
    assert ru.parse_report(_envelope(process="tt"), {"corners": {"process": ["mos_tt"]}}, _parse_corner, closure)["corners"][0]["sections"] == ["mos_tt"]
    bundled = {"corners": {"process": [{"name": "SLOW", "sections": [{"lib": "x/cornerMOShv.lib", "section": "mos_ss"}]}]}}
    assert ru.parse_report(_envelope(process="SLOW"), bundled, _parse_corner, closure)["corners"][0]["sections"] == ["cornerMOShv.lib mos_ss"]
    assert ru.parse_report(_envelope(), None, _parse_corner, closure)["corners"][0]["sections"] == ["mos_tt"]
    # a report whose closure does not hash the netlist reads None, never a stand-in
    run = ru.parse_report(_envelope(), None, _parse_corner, closure)
    assert run["cp_sha256"] is None and run["corners"][0]["cp_sha256"] is None


def test_record_formatters_never_print_a_missing_reading_as_a_number(tmp_path):
    assert (ru.g(None), ru.g(1.5), ru.g(3.3, "%.3f")) == ("n/a", "1.5", "3.300")
    assert (ru.ua(None), ru.ua(183e-6), ru.ua(1.9627e-4, "%.4f")) == ("n/a", "183.00", "196.2700")
    assert (ru.volts(2.0), ru.volts(1.65), ru.volts(3.3)) == ("2.0", "1.65", "3.3")
    assert ru.sha(tmp_path / "no-such-file") is None
    (tmp_path / "f").write_bytes(b"x")
    assert ru.sha(tmp_path / "f") == ru.sha256_bytes(b"x")


# ---------------------------------------------------------------- generated documents (issue #555)
def test_generated_documents_write_and_check_with_one_exit_code(tmp_path, capsys):
    """Both request generators `--check` the files they would write: 0 when every one is current, 1 when
    one is missing or stale (naming it and the command that regenerates it); `write` returns 0 too (the
    two private copies disagreed on that)."""
    docs = {tmp_path / "a.json": "1\n", tmp_path / "b.json": "2\n"}
    assert ru.check_generated(docs, tmp_path, "regen") == 1                       # nothing on disk yet
    assert ru.write_generated(docs, tmp_path) == 0
    assert (tmp_path / "a.json").read_text() == "1\n" and (tmp_path / "b.json").read_text() == "2\n"
    out = capsys.readouterr().out
    assert "wrote a.json" in out and "wrote b.json" in out
    assert ru.check_generated(docs, tmp_path, "regen") == 0
    assert "ok   b.json is current" in capsys.readouterr().out
    (tmp_path / "b.json").write_text("stale\n")
    assert ru.check_generated(docs, tmp_path, "regen") == 1
    assert "STALE b.json: regen" in capsys.readouterr().out


# ---------------------------------------------------------------- the corner both benches share (issue #555)
def test_process_sections_lists_bare_and_bundled_lib_sections():
    """Every `.lib` section a request's `corners.process` names: a bare name as it is, a bundled block's
    sections (DR-007 section 5 field 2). Nothing checks them here: the run script does that against the
    model library (`scripts/lib-klt-corners.sh`)."""
    req = {"corners": {"process": ["mos_tt", {"name": "SLOW", "sections": [{"lib": "x.lib", "section": "mos_ss"}, "res_wcs", {"section": None}]},
                                   {"name": "EMPTY"}]}}
    assert ru.process_sections(req) == ["mos_tt", "mos_ss", "res_wcs"]
    assert ru.process_sections({}) == [] and ru.process_sections(None) == []
    assert ru.process_sections({"corners": {"process": []}}) == []


def test_base_corner_reads_the_fields_both_benches_share():
    """The report-corner fields the two benches' parse_corner both read: identity, the point's supplies
    (V_ctrl through the bench's own source name), status and diagnostics. `sections` is filled in by
    parse_report; a missing reading stays None, never 0."""
    c = {"corner_id": "c", "process": "mos_tt", "temperature_c": 27, "supply_v": {"VDD": 3.3, "VCTRL": 2.0, "VO": 1.65},
         "variant": "vctrl_2p00", "status": "pass", "runtime_s": 1.5,
         "diagnostics": [{"severity": "error", "code": "x", "message": "m"}, "junk", {"code": "y"}]}
    want = {"corner_id": "c", "process": "mos_tt", "sections": [], "temperature_c": 27.0,
            "supply_v": {"VDD": 3.3, "VCTRL": 2.0, "VO": 1.65}, "vctrl_v": 2.0, "status": "pass",
            "diagnostics": [{"severity": "error", "code": "x", "message": "m"}, {"severity": None, "code": "y", "message": None}]}
    assert ru.base_corner(c, "VCTRL") == want
    assert ru.base_corner(c, "VO") == {**want, "vctrl_v": 1.65}                   # the PFD deck holds the pump at VO
    e = ru.base_corner({"status": "error", "diagnostics": None, "temperature_c": "n/a"}, "VCTRL")
    assert e == {"corner_id": "?", "process": None, "sections": [], "temperature_c": None, "supply_v": {},
                 "vctrl_v": None, "status": "error", "diagnostics": []}


def test_corner_error_is_the_only_check_of_a_corner_klt_did_not_run():
    """A corner klt itself could not run reports CORNER_ERROR alone: the status and the diagnostics' codes
    and first lines (cut at 160 characters); a corner that ran gets an empty list, so a grader starts
    with it. The two benches carried this formatter as a private copy each. A code beside an empty or
    absent message contributes the code alone rather than an IndexError that would abort the whole
    run's grade / record (issue #557): a fleet report carries whatever its runner wrote, and klt's own
    sim_exit_reason reads a diagnostic's message as optional."""
    c = {"status": "error", "diagnostics": [{"severity": "error", "code": "lost_shard", "message": "batch shard lost\nmore"}]}
    assert ru.corner_error(c) == [("CORNER_ERROR", "klt reports status error: lost_shard batch shard lost")]
    assert ru.corner_error({"status": "fail", "diagnostics": [{"code": None, "message": "x"}]}) == [("CORNER_ERROR", "klt reports status fail: no diagnostics")]
    long = ru.corner_error({"status": "fail", "diagnostics": [{"code": "c", "message": "x" * 300}]})
    assert long == [("CORNER_ERROR", "klt reports status fail: c " + "x" * 160)]
    assert ru.corner_error({"status": "pass", "diagnostics": c["diagnostics"]}) == []
    for no_message in ("", None):
        assert ru.corner_error({"status": "fail", "diagnostics": [{"code": "c", "message": no_message}]}) == [
            ("CORNER_ERROR", "klt reports status fail: c ")]
    absent = ru.base_corner({"status": "error", "diagnostics": [{"severity": "error", "code": "c"}]}, "VCTRL")
    assert ru.corner_error(absent) == [("CORNER_ERROR", "klt reports status error: c ")]


# ---------------------------------------------------------------- the shared run record (issue #555)
def _bench_run(**over):
    """A parsed run as both benches hand it to the record: three corners, two fleet jobs, the pinned engine."""
    run = {"corners": [{"corner_id": "c0", "vctrl_v": 2.0}, {"corner_id": "c1", "vctrl_v": 1.65}, {"corner_id": "c2", "vctrl_v": None}],
           "job_ids": ["j1", "j2"], "pin_mismatches": [], "engine_version": "47", "backend": "batch", "engine_host": "worker",
           "instance_type": "c7i.4xlarge", "client_klt_version": "0.9.3", "runner_klt_version": "0.9.0",
           "status": "pass", "corner_count": 3, "pins_used": [("cornerMOShv.lib", "a" * 64)]}
    run.update(over)
    return run


_PROV = {"id": "x", "label": "synthetic", "scope_note": "fixture", "commit": "0" * 7, "replay": True, "host": "h", "date": "d",
         "tables": "summary", "request": "r", "request_sha256": "1", "body": "b", "body_sha256": "2",
         "template_sha256": "3", "generator_sha256": "4", "report": "p"}


def _render(run=None, verdicts=None, prov=None, **over):
    """The shared template around stub bench pieces; an `over` key replaces one of them."""
    kw = {"bench": "stub", "result_tag": "a stub bench", "netlist_bullet": "- **Netlist**: `x.spice` `n/a`.",
          "method": "## Method (stub)", "template": "sim/stub/x.spice.tmpl", "generator": "sim/stub/gen.py",
          "corner_block": lambda c, fails, tables: ["### %s" % c["corner_id"], "", "tables %s; %s" % (tables, fails), ""]}
    kw.update(over)
    run = run or _bench_run()
    return ru.bench_record_markdown(run, prov or dict(_PROV), verdicts or {c["corner_id"]: [] for c in run["corners"]}, **kw)


def test_bench_record_renders_the_run_header_both_benches_share():
    """The DR-007 section 5 run header, once: the heading, the Result line (the bench's tag, the pass
    count with the failing corners named, the fleet jobs, the scope note), the V_ctrl caveat, the request
    and body provenance, the bench's own netlist line, the simulator with its engine host AND fleet
    instance (the pump-noise copy dropped the instance), the pins, the commit, the klt status, then the
    method and `## Corners`: one block per corner through the bench's `corner_block`, `---`-separated."""
    md = _render(verdicts={"c0": [], "c1": [("X_CHECK", "why")], "c2": []})
    L = md.splitlines()
    assert L[0] == "# stub run x: synthetic" and L[1] == ""
    assert L[2] == ("**Result (a stub bench; simulated, not measured; no spec row graded): 2 of 3 corners pass the grader "
                    "(1 fail: c1). Batch jobs `j1`, `j2`.** fixture")
    assert L[3] == ""
    assert L[4] == ("- **V_ctrl is a stated parameter, not the VCO's graded lock point (gate G4, `sg13g2-vco`, open): until G4 "
                    "closes no number here is a C-grid grade.** V_ctrl list run: 1.65 V, 2.0 V.")
    assert L[5] == ("- **Request**: `r` sha256 `1`; circuit body `b` sha256 `2`, rendered from `sim/stub/x.spice.tmpl` sha256 `3` "
                    "by `sim/stub/gen.py` sha256 `4`; `klt sim` report `p`.")
    assert L[6] == "- **Netlist**: `x.spice` `n/a`."
    assert L[7] == ("- **Simulator (DR-007 section 5 field 9)**: `ngspice-47` on the batch, `engine_host` worker, instances "
                    "c7i.4xlarge; pin check: %s. klt 0.9.3 (client), runner klt 0.9.0." % ngpin.verdict("47"))
    assert L[8] == ("- **PDK / OSDI pins (what the run loaded, against `sim/pins.json`)**: Loaded, as recorded in the report: "
                    "`cornerMOShv.lib` sha256 `%s`. Each is the hash `sim/pins.json` pins." % ("a" * 64))
    assert L[9] == "- **Commit**: `0000000` of this repository (replayed from the saved report; not recorded there). Run on h at d."
    assert L[10] == "- **klt status**: pass, 3 corner(s) reported."
    assert L[11:14] == ["", "## Method (stub)", "## Corners"]
    assert L[14:] == ["", "### c0", "", "tables summary; []", "", "---", "", "### c1", "", "tables summary; [('X_CHECK', 'why')]", "",
                      "---", "", "### c2", "", "tables summary; []"]
    assert md.endswith("tables summary; []\n")                  # no separator after the last corner


def test_bench_record_variations():
    """All corners passing names no failure; one job is singular and none is `none recorded`; a report without an
    engine version states it and leaves the pin check unchecked; a missing host, instance or backend is `n/a`;
    a pin mismatch closes the Result line; the bench's tail sits between the bold sentence and the scope note;
    the bench's status detail follows the corner count; a corner without V_ctrl reads `unrecorded`."""
    md = _render(run=_bench_run(job_ids=["j1"], engine_version=None, backend=None, instance_type=None, engine_host=None))
    assert "3 of 3 corners pass the grader. Batch job `j1`.** fixture\n" in md
    assert ("**Simulator (DR-007 section 5 field 9)**: not reported on the backend not recorded, `engine_host` n/a, instances n/a; "
            "pin check: pin not checked: no `engine_version` in the report.") in md
    md = _render(run=_bench_run(job_ids=[], pin_mismatches=[("psp103.osdi", "pinned", "ran")]), result_tail="Every corner's term is **missing**, never 0.")
    assert ("**Result (a stub bench; simulated, not measured; no spec row graded): 3 of 3 corners pass the grader. Batch job none "
            "recorded.** Every corner's term is **missing**, never 0. fixture **The run did not load the pinned PDK files (see "
            "PDK / OSDI pins): not a result.**") in md
    assert "**MISMATCH against `sim/pins.json`: psp103.osdi pinned pinned, ran ran.**" in md
    md = _render(run=_bench_run(corners=[{"corner_id": "c", "vctrl_v": None}], corner_count=1), status_detail=" One reading per cycle.")
    assert "V_ctrl list run: unrecorded." in md and "- **klt status**: pass, 1 corner(s) reported. One reading per cycle." in md
    assert md.count("### c") == 1 and "---" not in md


def test_bench_record_renders_pre_method_for_the_first_corner_on_full_tables_only():
    """`pre_method` is the pfd bench's nominal comparison: one line about the first corner, between the header
    bullets and the method, on `--tables full` only, and not at all when it returns None or the run holds
    no corner."""
    calls = []

    def pre(c):
        calls.append(c["corner_id"])
        return "**Nominal comparison**: within tolerance"

    md = _render(prov={**_PROV, "tables": "full"}, pre_method=pre)
    assert "- **klt status**: pass, 3 corner(s) reported.\n\n**Nominal comparison**: within tolerance\n\n## Method (stub)\n## Corners" in md
    assert "tables full; []" in md
    assert "**Nominal comparison**" not in _render(pre_method=pre)                         # summary tables: not rendered
    assert "**Nominal comparison**" not in _render(prov={**_PROV, "tables": "full"}, pre_method=lambda c: None)
    assert "**Nominal comparison**" not in _render(run=_bench_run(corners=[]), prov={**_PROV, "tables": "full"}, pre_method=pre)
    assert calls == ["c0"]


def test_bench_record_replays_the_committed_debug_records_of_both_benches(monkeypatch):
    """Through each bench's own `record` chain (replay from the saved request and report, no simulator
    tooling), the shared template reproduces the committed debug records' run headers: every line the
    report and the stage decide is the committed one. The lines a replay states differently by design
    (commit, host, date, the generator's current hash, no current netlist file to claim) are left to
    scripts/test-lib-klt-corners.sh; the one other difference is the pump-noise simulator line gaining
    the fleet instance the pfd record already stated (DR-007 section 5 field 9)."""
    for bench in ("pfd", "pump-noise"):
        sys.path.insert(0, str(ru.SIM / bench))
    try:
        import pfd_balance as pb
        import pump_noise as pn
    finally:
        del sys.path[:2]
    monkeypatch.chdir(ru.ROOT)
    for bench, tool in (("pfd", pb), ("pump-noise", pn)):
        run_dir = next(d for d in (ru.SIM / bench / "records").iterdir() if d.is_dir() and d.name.endswith("-debug"))
        rel = run_dir.relative_to(ru.ROOT)
        committed = run_dir.with_suffix(".md").read_text().split("\n## Method")[0].splitlines()
        a = argparse.Namespace(dir=str(rel), report="report.json.gz", replay=True, commit=None, id=rel.name.rsplit("-", 1)[0],
                               stage="debug", host="an unrecorded host", date="an unrecorded time", dir_rel=str(rel), tables="full")
        a.label, a.scope_note = tool.LABELS["debug"]
        run, prov = tool._record_provenance(a)
        replayed = tool.record_markdown(run, prov, tool.grade(run)).split("\n## Method")[0].splitlines()
        assert len(replayed) == len(committed), bench
        diff = [i for i, (x, y) in enumerate(zip(committed, replayed), 1) if x != y]
        assert set(diff) <= {6, 7, 8, 10}, (bench, [(i, committed[i - 1], replayed[i - 1]) for i in diff])
        assert replayed[9].startswith("- **Commit**: `unrecorded` of this repository (replayed from the saved report; not recorded there).")
        # the generator's hash is the one thing the Request line states from the current tree
        assert re.sub(r"sha256 `[0-9a-f]{64}`; `klt sim` report", "", replayed[5]) == re.sub(r"sha256 `[0-9a-f]{64}`; `klt sim` report", "", committed[5])
        if bench == "pump-noise":
            assert 8 in diff and replayed[7] == committed[7].replace("`engine_host` worker;", "`engine_host` worker, instances c7i.4xlarge;")
        else:
            assert 8 not in diff and "**Nominal comparison" in replayed[12]
