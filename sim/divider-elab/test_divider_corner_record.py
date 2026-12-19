"""Negative controls for the divider corner grader: a wrong N fails, an unconverged / truncated / non-toggling run is never a pass."""
import gzip
import json
import re
from pathlib import Path

import pytest

import divider_corner_record as dr
import record_util as ru

CK60 = [i + 0.5 for i in range(60)]
NAN, INF = float("nan"), float("inf")


def _run(fb, ck, mc_rise, mc_fall, status="pass", truncated=False, a=4):
    P = {"fin": 625e6, "m0v": 0, "m1v": 0, "m2v": 3.3, "m3v": 3.3, "a0v": 0, "a1v": 0, "a2v": 3.3 if a == 4 else 0}
    cr = lambda t: {"crossings": {"times": t, "edges": [], "truncated": truncated}}
    return {"process": "TYP", "temperature_c": 27, "params": P, "status": status,
            "measurements": [dict(name="ck_rise", **cr(ck)), dict(name="fb_rise", **cr(fb)), dict(name="mc_rise", **cr(mc_rise)), dict(name="mc_fall", **cr(mc_fall))]}


def test_expected_n_passes():
    ck = [i + 0.5 for i in range(60)]
    fb = [0.0, 12.0, 24.0, 36.0]
    fall = [12.0, 24.0, 36.0]
    r = dr.grade_run(_run(fb, ck, [x + 0.01 for x in (8.0, 20.0, 32.0)], fall))
    assert r["status"] == "pass" and r["n"] == 100


def test_wrong_n_fails():
    ck = [i + 0.5 for i in range(60)]
    r = dr.grade_run(_run([0.0, 11.0, 22.0, 33.0], ck, [], []))
    assert r["status"] == "FAIL"


def test_unconverged_truncated_and_no_toggle_are_not_passes():
    ck = [i + 0.5 for i in range(60)]
    # The unconverged and truncated runs carry a crossing set that grades "pass" on its own
    # (the control below), so each assertion can only hold via the guard it names. With fewer
    # than 4 FB edges instead, dropping either guard would just fall through to the no-toggle
    # guard, which returns "not-graded" too -- so both assertions would still pass.
    fb, mc_rise, mc_fall = [0.0, 12.0, 24.0, 36.0], [8.01, 20.01, 32.01], [12.0, 24.0, 36.0]
    assert dr.grade_run(_run(fb, ck, mc_rise, mc_fall))["status"] == "pass"
    assert dr.grade_run(_run(fb, ck, mc_rise, mc_fall, status="error"))["status"] == "not-graded"
    assert dr.grade_run(_run(fb, ck, mc_rise, mc_fall, truncated=True))["status"] == "not-graded"
    assert dr.grade_run(_run([0.0, 12.0, 24.0], ck, [1.0], [2.0]))["status"] == "not-graded"
    assert dr.grade({"corners": [_run([0.0, 12.0], ck, [1.0], [2.0])]})["verdict"] == "INCOMPLETE"


def test_bad_startup_window_is_ignored_but_bad_later_window_fails():
    ck = [i + 0.5 for i in range(80)]
    ok = dr.grade_run(_run([0.0, 7.0, 19.0, 31.0, 43.0], ck, [], [], a=0))   # window 1 is 7 clocks, later ones 12
    assert ok["first_n"] != 100 and ok["status"] == "pass"
    bad = dr.grade_run(_run([0.0, 12.0, 24.0, 35.0, 47.0], ck, [], [], a=0))
    assert bad["status"] == "FAIL"


def _linear_mc_high_at(rise, fall, t):
    """`mc_high_at` before #599: the merged schedule sorted and walked from the start on every call."""
    ev = sorted([(x, 1) for x in rise] + [(x, 0) for x in fall])
    state = 1 if (ev and ev[0][1] == 0) else 0   # first event a fall: MC started high
    for x, s in ev:
        if x > t:
            break
        state = s
    return state


def _linear_grade_run(c):
    """`grade_run` before #599: every FB window scans the whole CK series and every CK edge re-sorts the MC schedule."""
    p = c.get("params") or {}
    m, a = dr._code(p)
    want = 8 * m + a
    row = {"corner": f"{c['process']}/{c['temperature_c']}C", "fin_mhz": float(p["fin"]) / 1e6, "m": m, "a": a, "want": want,
           "fb_edges": None, "first_n": None, "ck": None, "mc_hi": None, "n": None, "status": "not-graded", "why": ""}
    cr = {k: dr._meas(c, k) for k in ("ck_rise", "fb_rise", "mc_rise", "mc_fall")}
    if c["status"] not in ("pass", "fail") or any(not v for v in cr.values()):
        row["why"] = "did not converge" if c["status"] not in ("pass", "fail") else "no crossing data"
        return row
    if any(v.get("truncated") for v in cr.values()):
        row["why"] = "crossing list truncated"
        return row
    fb, ck = cr["fb_rise"]["times"], cr["ck_rise"]["times"]
    row["fb_edges"] = len(fb)
    if len(fb) < 4:
        row["why"] = "no toggle (fewer than 4 FB edges)"
        return row
    ns = []
    for x, y in zip(fb, fb[1:]):
        e = [t for t in ck if x <= t < y]
        hi = sum(1 for t in e if _linear_mc_high_at(cr["mc_rise"]["times"], cr["mc_fall"]["times"], t - dr.LEAD))
        ns.append((8 * len(e) + hi, len(e), hi))
    row["first_n"] = ns[0][0]
    ns = ns[1:]
    row["ck"], row["mc_hi"] = ns[-1][1], ns[-1][2]
    row["n"] = ns[-1][0] if len({n for n, _, _ in ns}) == 1 else None
    row["status"] = "pass" if row["n"] == want else "FAIL"
    row["why"] = "" if row["n"] is not None else "window N inconsistent: " + ",".join(str(n) for n, _, _ in ns)
    return row


class _Counted(list):
    """A crossing series that counts how many times it is walked from the start."""
    def __init__(self, items):
        super().__init__(items)
        self.walks = 0

    def __iter__(self):
        self.walks += 1
        return super().__iter__()


_QUERIES = [0.0, 3.9, 4.0, 4.9, 5.0, 5.1, 6.9, 7.0, 7.1, 7.9, 8.0, 8.1, 11.9, 12.0, 12.1, 19.9, 20.0, 23.9, 24.0, 31.9, 32.0,
            35.9, 36.0, 40.0, NAN, INF, -INF]


def test_mc_high_at_edge_cases():
    assert dr.mc_high_at([], [], 7.0) == 0                                                  # no MC crossings: never high
    assert (dr.mc_high_at([5.0], [], 2.0), dr.mc_high_at([5.0], [], 5.0)) == (0, 1)         # before the first rise; a rise at t counts
    assert (dr.mc_high_at([], [5.0], 2.0), dr.mc_high_at([], [5.0], 5.0)) == (1, 0)         # first event a fall: MC started high
    assert [dr.mc_high_at([5.0], [5.0, 7.0], t) for t in (4.0, 5.0, 6.0, 7.0, 8.0)] == [1, 1, 1, 0, 0]   # a rise wins a fall at the same instant


@pytest.mark.parametrize(("rise", "fall"), [
    ([8.01, 20.01, 32.01], [12.0, 24.0, 36.0]),     # the archived shape
    ([20.0, 8.0, 32.0], [36.0, 24.0, 12.0]),        # unordered crossings
    ([5.0, 5.0, 9.0], [5.0]),                       # simultaneous rise and fall, duplicate rises
    ([], []), ([], [4.0, 9.0]), ([4.0, 9.0], []),
    ([8.0, NAN, 20.0], [12.0]),                     # a NaN crossing keeps the linear walk
    ([8.0, INF, 20.0], [-INF, 12.0]),
])
def test_mc_state_lookup_matches_the_linear_walk(rise, fall):
    expected = [_linear_mc_high_at(rise, fall, t) for t in _QUERIES]
    state_at = dr._mc_state_lookup(rise, fall)
    assert [state_at(t) for t in _QUERIES] == expected
    assert [dr.mc_high_at(rise, fall, t) for t in _QUERIES] == expected


def test_grade_run_windows_are_half_open_on_the_ck_series():
    # CK edges exactly on the FB edges: the one where a window starts is that window's, the one where it ends is the next window's
    r = dr.grade_run(_run([0.0, 12.0, 24.0, 36.0], [0.0, 12.0, 24.0, 36.0, 48.0], [6.0, 18.0, 30.0], [0.0, 12.0, 24.0]))
    assert (r["first_n"], r["ck"], r["mc_hi"], r["n"]) == (9, 1, 1, 9)


@pytest.mark.parametrize(("fb", "ck", "mc_rise", "mc_fall"), [
    ([0.0, 12.0, 24.0, 36.0], CK60, [8.01, 20.01, 32.01], [12.0, 24.0, 36.0]),            # the control that passes
    ([0.0, 12.0, 24.0, 36.0], [0.0, 12.0, 24.0, 36.0, 48.0], [6.0, 18.0, 30.0], [0.0, 12.0, 24.0]),   # CK edges on the FB window bounds
    ([0.0, 12.0, 24.0, 36.0], [0.5, 0.5, 12.5, 12.5, 24.5, 24.5], [], []),               # duplicate CK edges
    ([0.0, 12.0, 24.0, 36.0], CK60, [20.0, 8.0, 32.0], [36.0, 24.0, 12.0]),              # unordered MC crossings
    ([0.0, 12.0, 24.0, 36.0], CK60, [8.0, NAN, 20.0], [12.0, 24.0]),                     # NaN MC crossing
    ([0.0, 24.0, 12.0, 36.0], CK60, [8.01, 20.01, 32.01], [12.0, 24.0, 36.0]),          # unordered FB edges: the backward window is empty
    ([0.0, NAN, 24.0, 36.0], CK60, [], []),                                             # NaN FB edge
    ([0.0, INF, 24.0, 36.0], CK60, [], []),                                             # inf FB edge
    ([0.0, 12.0, 24.0, 36.0], [24.5, 0.5, 36.5, 12.5], [], []),                          # unordered CK series
    ([0.0, 12.0, 24.0, 36.0], [0.5, NAN, 12.5, 24.5], [], []),                           # NaN CK edge
    ([0.0, 12.0, 24.0, 36.0], [0.5, 12.5, 24.5, INF], [], []),                           # inf CK edge
    ([0.0, 12.0, 24.0, 36.0], [0.5, NAN, 12.5, 24.5], [8.0, NAN, 20.0], [12.0]),         # NaN CK and MC crossings
])
def test_grade_run_matches_the_linear_scans(fb, ck, mc_rise, mc_fall):
    assert dr.grade_run(_run(fb, ck, mc_rise, mc_fall)) == _linear_grade_run(_run(fb, ck, mc_rise, mc_fall))


@pytest.mark.parametrize("path", sorted((Path(__file__).parent / "records").glob("*-klt-report.json.gz")), ids=lambda p: p.name)
def test_grade_matches_the_linear_scans_on_every_archived_report(path):
    corners = json.loads(gzip.decompress(path.read_bytes()))["corners"]
    assert dr.grade({"corners": corners})["rows"] == [_linear_grade_run(c) for c in corners]


def test_grade_run_sorts_the_mc_schedule_once_per_corner(monkeypatch):
    fb, mc_rise, mc_fall = [0.0, 12.0, 24.0, 36.0], [8.01, 20.01, 32.01], [12.0, 24.0, 36.0]
    sorts = []

    def counted(seq):
        sorts.append(len(seq))
        return sorted(seq)

    monkeypatch.setattr(dr, "sorted", counted, raising=False)
    rows = dr.grade({"corners": [_run(fb, CK60, mc_rise, mc_fall)] * 2})["rows"]
    assert [r["n"] for r in rows] == [100, 100]
    assert sorts == [len(mc_rise) + len(mc_fall)] * 2   # one merged schedule per corner, whatever the CK edge count


def test_grade_run_walks_the_ck_series_at_most_once_per_corner():
    ck = _Counted(CK60)
    assert dr.grade_run(_run([0.0, 12.0, 24.0, 36.0], ck, [8.01, 20.01, 32.01], [12.0, 24.0, 36.0]))["n"] == 100
    assert ck.walks <= 1   # once to check ordering, never once per FB window


def _parts_verdict(tmp_path, *grades):
    req = tmp_path / "divider_corner_speed.request.json"
    req.write_bytes(b"{}")
    parts = [(f"part{i}", g, {"environment": {}}, req) for i, g in enumerate(grades)]
    headline = dr.render(parts, "t", "deadbeef").splitlines()[2]
    return headline.split("**")[2]


def test_empty_report_grades_incomplete(tmp_path):
    empty = dr.grade({"corners": []})
    assert empty["verdict"] == "INCOMPLETE"
    assert _parts_verdict(tmp_path, empty) == "INCOMPLETE"


def test_passing_part_beside_empty_part_is_incomplete(tmp_path):
    ck = [i + 0.5 for i in range(60)]
    fb, mc_rise, mc_fall = [0.0, 12.0, 24.0, 36.0], [8.01, 20.01, 32.01], [12.0, 24.0, 36.0]
    passing = dr.grade({"corners": [_run(fb, ck, mc_rise, mc_fall)]})
    assert passing["verdict"] == "PASS"
    assert _parts_verdict(tmp_path, passing, dr.grade({"corners": []})) == "INCOMPLETE"


def test_failing_part_beside_empty_part_fails(tmp_path):
    ck = [i + 0.5 for i in range(60)]
    failing = dr.grade({"corners": [_run([0.0, 11.0, 22.0, 33.0], ck, [], [])]})
    assert failing["verdict"] == "FAIL"
    assert _parts_verdict(tmp_path, failing, dr.grade({"corners": []})) == "FAIL"


def _write_report(tmp_path, corners, name):
    rep = tmp_path / name
    rep.write_text(json.dumps({"environment": {"engine_version": "46", "remote": {"job_id": "j", "instance_type": "it", "lifecycle": "spot"}}, "corners": corners}))
    return rep


def _section(text, name):
    _, sep, sec = text.partition(f"## {name}\n")
    assert sep, f"no {name} section"
    return sec.split("\n## ")[0]


def _tables(text, name):
    return [l for l in _section(text, name).splitlines() if l.startswith("|")]


def _verdicts(text, name):
    return [l.split("verdict **")[1].split("**")[0] for l in _section(text, name).splitlines() if "verdict **" in l]


def test_speed_only_replay_claims_only_what_it_ran(tmp_path):
    ck = [i + 0.5 for i in range(60)]
    fb, mc_rise, mc_fall = [0.0, 12.0, 24.0, 36.0], [8.01, 20.01, 32.01], [12.0, 24.0, 36.0]
    rep = _write_report(tmp_path, [_run(fb, ck, mc_rise, mc_fall)], "speed-report.json")
    req = tmp_path / "divider_corner_speed.request.json"
    req.write_bytes(b"{}")
    assert dr.main(["--part", "speed", str(rep), str(req), "--out-dir", str(tmp_path), "--id", "t", "--commit", "deadbeef"]) == 0
    text = (tmp_path / "t-corners.md").read_text()
    speed = _section(text, "speed")
    # the table identifies the one row that ran: TYP/27C, 625 MHz, N = 100, pass
    assert len([l for l in speed.splitlines() if l.startswith("|")]) == 3   # header, separator, exactly one data row
    assert "| TYP/27C | 625 | 12 | 4 | 4 | 100 | 12 | 4 | 100 | 100 | pass |" in speed
    assert "verdict **PASS**" in speed
    # the global prose claims neither the count bench nor corners that were not run
    prose = text.split("\n## speed\n")[0]
    assert "1 of 1 runs" in prose
    assert not re.search(r"\bcount\b", prose, re.IGNORECASE)
    for claim in ("SLOW", "FAST", "hbt_", "-40", "125", "687.5"):
        assert claim not in prose


def test_archived_speed_and_count_replay_preserves_tables_and_verdicts(tmp_path):
    recs = Path(__file__).parent / "records"
    args = ["--out-dir", str(tmp_path), "--id", "t", "--commit", "deadbeef"]
    for part in ("speed", "count"):
        rep = tmp_path / f"{part}-report.json"
        rep.write_bytes(gzip.decompress((recs / f"20261110-pdk-resistors-2022314-{part}-klt-report.json.gz").read_bytes()))
        args += ["--part", part, str(rep), str(recs.parent / f"divider_corner_{part}.request.json")]
    assert dr.main(args) == 0
    new = (tmp_path / "t-corners.md").read_text()
    arch = (recs / "20261110-pdk-resistors-2022314-corners.md").read_text()
    for part in ("speed", "count"):
        assert _tables(new, part) == _tables(arch, part)
        assert _verdicts(new, part) == _verdicts(arch, part)
    assert new.splitlines()[2] == arch.splitlines()[2]   # headline: 43 of 54 runs, INCOMPLETE


def test_second_part_collision_leaves_no_partial_write(tmp_path):
    import pytest
    ck = [i + 0.5 for i in range(60)]
    rep = _write_report(tmp_path, [_run([0.0, 12.0, 24.0, 36.0], ck, [8.01, 20.01, 32.01], [12.0, 24.0, 36.0])], "r.json")
    req = tmp_path / "q.request.json"
    req.write_bytes(b"{}")
    out = tmp_path / "out"
    out.mkdir()
    (out / "t-count-klt-report.json.gz").write_bytes(b"keep")
    with pytest.raises(SystemExit) as e:
        dr.main(["--part", "speed", str(rep), str(req), "--part", "count", str(rep), str(req),
                 "--out-dir", str(out), "--id", "t"])
    assert "t-count-klt-report.json.gz" in str(e.value)
    assert sorted(p.name for p in out.iterdir()) == ["t-count-klt-report.json.gz"]


# ---- kept artifacts: the model-loading audit (--artifacts) and the comparison with an archived report (--baseline)
PRELOAD = ["psp103.osdi", "psp103_nqs.osdi", "r3_cmc.osdi"]
_IGNORED = ("Warning: Model issue on line 1604 :\n  .model xd.1:sg13g2_hv_nmos_psp_rf pspnqs103va type=+1 level=103.60 ...\n"
            "Unknown model type pspnqs103va - ignored\n")


def _kept_corner(root, cid, preload=PRELOAD, ignored=0, job=None):
    """One corner's kept files as klt installs them under an artifacts root: `corner.cir`, whose control block preloads PRELOAD, and `ngspice.log` with IGNORED
    ignored-model cards, in a directory named for the corner, directly under ROOT or one JOB directory below it. Returns the report corner that names them."""
    d = (root / job / cid if job else root / cid)
    d.mkdir(parents=True)
    (d / "corner.cir").write_text("* deck\n.control\n" + "".join(f"pre_osdi /opt/pdk/ihp-sg13g2/libs.tech/ngspice/osdi/{p}\n" for p in preload) + "run\n.endc\n")
    (d / "ngspice.log").write_text("Circuit: deck\n" + _IGNORED * ignored + "ngspice-47 done\n")
    return _run([0.0, 12.0, 24.0, 36.0], CK60, [8.01, 20.01, 32.01], [12.0, 24.0, 36.0]) | {"corner_id": cid, "artifacts": {"deck": f"{cid}/corner.cir", "log": f"{cid}/ngspice.log"}}


def _request(tmp_path, preload=PRELOAD):
    req = tmp_path / "divider_corner_speed.request.json"
    req.write_text(json.dumps({"options": {"osdi_preload": ["$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/" + p for p in preload]}}))
    return req


def test_audit_passes_every_corner_that_preloads_the_request_with_a_clean_log(tmp_path):
    cs = [_kept_corner(tmp_path, "c0"), _kept_corner(tmp_path, "c1", job="klt-sim-job")]   # a single-job and a sharded layout
    a = dr.audit({"corners": cs}, tmp_path, PRELOAD)
    assert a["ok"] and [r["ignored"] for r in a["rows"]] == [0, 0] and all(r["pre_osdi"] == PRELOAD for r in a["rows"])
    assert [r["deck"] for r in a["rows"]] == [ru.sha(tmp_path / "c0" / "corner.cir"), ru.sha(tmp_path / "klt-sim-job" / "c1" / "corner.cir")]
    assert dr.audit_faults(a, PRELOAD) == []


def test_absolute_artifact_paths_use_only_the_supplied_root(tmp_path):
    original = tmp_path / "original"
    relocated = tmp_path / "relocated"
    c = _kept_corner(original, "c0", ignored=1)
    c["artifacts"] = {key: str(original / path) for key, path in c["artifacts"].items()}
    report = {"corners": [c]}
    _kept_corner(relocated, "c0", job="job1")
    assert dr.audit(report, relocated, PRELOAD)["ok"]
    original_log = Path(c["artifacts"]["log"])
    original_log.write_text("ngspice-47 done\n")
    assert not dr.audit(report, tmp_path / "wrong-root", PRELOAD)["ok"]

    original.rename(tmp_path / "offline")
    assert dr.audit(report, relocated, PRELOAD)["ok"]
    _kept_corner(relocated, "c0", job="job2")
    assert not dr.audit(report, relocated, PRELOAD)["ok"]


def test_log_outside_artifact_root_is_not_evidence(tmp_path):
    root = tmp_path / "artifacts"
    c = _kept_corner(root, "c0")
    log = root / c["artifacts"]["log"]
    outside = log.rename(tmp_path / "elsewhere.log")
    log.symlink_to(outside)
    assert not dr.audit({"corners": [c]}, root, PRELOAD)["ok"]


@pytest.mark.parametrize("kwargs, fault", [
    ({"preload": ["psp103.osdi", "r3_cmc.osdi"]}, "deck preloads ['psp103.osdi', 'r3_cmc.osdi'], request declares"),   # the archived two-library deck
    ({"preload": PRELOAD + ["extra.osdi"]}, "deck preloads"),
    ({"ignored": 2632}, "2632 ignored model card lines in ngspice.log"),
])
def test_audit_refuses_a_wrong_preload_and_an_ignored_model_card(tmp_path, kwargs, fault):
    a = dr.audit({"corners": [_kept_corner(tmp_path, "c0", **kwargs)]}, tmp_path, PRELOAD)
    assert not a["ok"] and fault in dr.audit_faults(a, PRELOAD)[0]


def test_audit_refuses_a_corner_whose_files_were_not_kept(tmp_path):
    c = _kept_corner(tmp_path, "c0")
    (tmp_path / "c0" / "ngspice.log").unlink()
    c["artifacts"]["deck"] = None
    r = dr.audit_run(c, dr.kept_files(tmp_path))
    assert (r["deck"], r["pre_osdi"], r["log"], r["ignored"]) == (None, None, None, None)   # a missing file never reads as 0 lines
    assert dr.audit_faults(dr.audit({"corners": [c]}, tmp_path, PRELOAD), PRELOAD) == ["c0: klt kept no deck / log"]


def test_artifacts_are_archived_and_a_failed_audit_writes_nothing(tmp_path):
    cs = [_kept_corner(tmp_path, "c0")]
    rep = tmp_path / "r.json"
    rep.write_text(json.dumps({"environment": {"engine_version": "47", "remote": {"job_id": "klt-sim-job"}}, "corners": cs}))
    args = ["--part", "speed", str(rep), str(_request(tmp_path)), "--artifacts", "speed", str(tmp_path), "--id", "t"]
    assert dr.main(args + ["--out-dir", str(tmp_path / "out")]) == 0
    out = tmp_path / "out"
    assert sorted(p.name for p in out.iterdir()) == ["t-corners.md", "t-speed-artifacts.json.gz", "t-speed-klt-report.json.gz"]
    arc = json.loads(gzip.decompress((out / "t-speed-artifacts.json.gz").read_bytes()))
    assert arc["jobs"] == ["klt-sim-job"] and arc["osdi_preload"] == PRELOAD and [r["corner_id"] for r in arc["corners"]] == ["c0"]
    assert [(r["ignored"], r["pre_osdi"], r["log_text"].count("Unknown model type")) for r in arc["corners"]] == [(0, PRELOAD, 0)]
    text = (out / "t-corners.md").read_text()
    assert "- **Model loading** (1 kept decks, 1 kept ngspice logs, archived in `t-speed-artifacts.json.gz`): every deck preloads `psp103.osdi`, `psp103_nqs.osdi`, `r3_cmc.osdi`; 0 `Unknown model type ... - ignored` lines in all logs." in text
    # the same corner with ignored model cards, or without its log, refuses the record before any write
    (tmp_path / "c0" / "ngspice.log").write_text(_IGNORED * 1316)
    for out_dir in ("bad1", "bad2"):
        assert dr.main(args + ["--out-dir", str(tmp_path / out_dir)]) == 1
        assert not (tmp_path / out_dir).exists()
    (tmp_path / "c0" / "ngspice.log").unlink()
    assert dr.main(args + ["--out-dir", str(tmp_path / "bad3")]) == 1 and not (tmp_path / "bad3").exists()


@pytest.mark.parametrize("contents", [b"", b" \n\t\r\n"])
def test_empty_simulator_log_refuses_record(tmp_path, contents, capsys):
    c = _kept_corner(tmp_path, "c0")
    (tmp_path / c["artifacts"]["log"]).write_bytes(contents)
    rep = _write_report(tmp_path, [c], "r.json")
    out = tmp_path / "out"
    assert dr.main(["--part", "speed", str(rep), str(_request(tmp_path)),
                    "--artifacts", "speed", str(tmp_path), "--out-dir", str(out), "--id", "t"]) == 1
    assert "empty ngspice.log" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize("archive_hash, matches", [("a" * 64, 2), ("b" * 64, 1)])
def test_record_distinguishes_pdk_pins_from_archived_source_hashes(tmp_path, archive_hash, matches):
    pins = json.loads((ru.SIM / "pins.json").read_text())
    pinned = {"name": "cornerMOShv.lib", "source_sha256": pins["pdk"]["model_libs_sha256"]["cornerMOShv.lib"]}
    unpinned = {"name": "sg13g2_moshv_parm.lib", "source_sha256": "a" * 64}
    osdi = {"name": "psp103_nqs.osdi", "sha256": pins["psp103_nqs"]["osdi_sha256"]}
    rep = {"environment": {"staged_model_inputs": [pinned, unpinned], "remote": {"runner_osdi_preload": [osdi]}}, "corners": []}
    archived = {"environment": {"staged_model_inputs": [dict(unpinned, source_sha256=archive_hash), pinned]}, "corners": []}
    new, old = tmp_path / "rerun.json", tmp_path / "archive.json"
    new.write_text(json.dumps(rep))
    old.write_text(json.dumps(archived))
    assert dr.main(["--part", "speed", str(new), str(_request(tmp_path)), "--baseline", "speed", str(old),
                    "--out-dir", str(tmp_path), "--id", "t"]) == 0
    line = next(s for s in (tmp_path / "t-corners.md").read_text().splitlines() if s.startswith("- **Provenance**"))
    assert "1 of 2 staged source hashes match `sim/pins.json` (1 unpinned)" in line
    assert "1 of 1 OSDI digests match their pins" in line
    assert f"{matches} of 2 staged source hashes match the archive by name and digest" in line


def _row(corner, fin, m, a, status, n):
    return {"corner": corner, "fin_mhz": fin, "m": m, "a": a, "status": status, "n": n}


def test_compare_matches_rows_by_grid_point_and_reports_each_moved_verdict():
    old = [_row("SLOW/-40C", 625, 12, 4, "pass", 100), _row("SLOW/-40C", 687.5, 12, 7, "FAIL", 105), _row("TYP/125C", 625, 12, 4, "pass", 100), _row("FAST/27C", 100, 11, 2, "not-graded", None),
           _row("FAST/125C", 687.5, 12, 7, "FAIL", 105), _row("SLOW/125C", 625, 12, 4, "FAIL", None)]
    new = [_row("SLOW/-40C", 625, 12, 4, "pass", 100), _row("SLOW/-40C", 687.5, 12, 7, "pass", 103), _row("TYP/125C", 625, 12, 4, "not-graded", None), _row("TYP/27C", 100, 12, 4, "pass", 100),
           _row("FAST/125C", 687.5, 12, 7, "FAIL", 104), _row("SLOW/125C", 625, 12, 4, "not-graded", None)]
    c = dr.compare(new, old)
    assert (c["matched"], c["agree"]) == (5, 1)
    assert [(k, o["status"], r["status"], o["n"], r["n"]) for k, o, r in c["changed"]] == [
        (("SLOW/-40C", 687.5, 12, 7), "FAIL", "pass", 105, 103), (("TYP/125C", 625, 12, 4), "pass", "not-graded", 100, None),
        (("FAST/125C", 687.5, 12, 7), "FAIL", "FAIL", 105, 104),      # still wrong, but a different wrong ratio
        (("SLOW/125C", 625, 12, 4), "FAIL", "not-graded", None, None)]   # status alone moves: an inconsistent window N against an ungraded run
    assert c["only_new"] == [("TYP/27C", 100, 12, 4)] and c["only_old"] == [("FAST/27C", 100, 11, 2)]


def test_record_with_a_baseline_states_how_many_verdicts_agree_and_lists_the_moved_ones(tmp_path):
    ck = [i + 0.5 for i in range(60)]
    good = _run([0.0, 12.0, 24.0, 36.0], ck, [8.01, 20.01, 32.01], [12.0, 24.0, 36.0])
    old, new = tmp_path / "old.json.gz", tmp_path / "new.json"
    old.write_bytes(gzip.compress(json.dumps({"corners": [_run([0.0, 11.0, 22.0, 33.0], ck, [], []), good]}).encode()))
    new.write_text(json.dumps({"environment": {}, "corners": [good, good]}))
    req = tmp_path / "q.request.json"
    req.write_bytes(b"{}")
    assert dr.main(["--part", "speed", str(new), str(req), "--baseline", "speed", str(old), "--out-dir", str(tmp_path / "out"), "--id", "t"]) == 0
    sec = (tmp_path / "out" / "t-corners.md").read_text().split("## Comparison with the archived reports\n")[1]
    assert "**speed: 2 of 2 rerun rows matched, 1 verdict agrees, 1 changed, 0 only in the rerun, 0 only in the archive.**" in sec
    assert "| speed | TYP/27C | 625 | 12 | 4 | FAIL | pass | 88 | 100 |" in sec   # the wrong-N archived row, at the same grid point, now passes


@pytest.mark.parametrize("path", sorted((Path(__file__).parent / "records").glob("*-klt-report.json.gz")), ids=lambda p: p.name)
def test_an_archived_report_agrees_with_itself_row_for_row(path):
    rows = dr.grade(ru.load_report(path))["rows"]
    c = dr.compare(rows, rows)
    assert (c["matched"], c["agree"], c["changed"], c["only_new"], c["only_old"]) == (len(rows), len(rows), [], [], [])
