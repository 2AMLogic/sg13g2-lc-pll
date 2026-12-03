"""Negative controls for the divider corner grader: a wrong N fails, an unconverged / truncated / non-toggling run is never a pass."""
import gzip
import json
import re
from pathlib import Path

import pytest

import divider_corner_record as dr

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
