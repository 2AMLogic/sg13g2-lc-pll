"""The cp-mc record writer takes the worst-corner limit of each measurement from the maximum recorded for that
measurement in the target yield report, the limit `klt yield` graded the samples against (#492). Two mismatch
measurements with different limits and the same samples get their own displayed limit and failure count, and a
sample equal to the limit is not over it. The writer is imported in-process: `render()` returns the markdown and
`main()` is the CLI, so importing it runs neither (#513). Synthetic reports only: no PDK, no fleet."""
import importlib.util
import json

import summarize

CORNER = "mos_tt_mismatch/3.300V/27C"
SAMPLES = [2.0, 2.5, 3.0]  # 2.0 sits on the 2 % limit and 3.0 on the 3 % one: neither is over it
TARGET = {"mm_v165_pct": 2.0, "mm_v200_pct": 3.0}
FALLBACK = {"mm_v165_pct": 6.0, "mm_v200_pct": 9.0}
META = dict(run_id="t", commit="deadbeef", pdk_tag="v0.0.0", host="h", klt="klt 0",
            n=len(SAMPLES), n_control=1, seed=1)


def _yield(names, maxima, warnings=()):
    """A `klt yield` report of SAMPLES, each measurement graded against its own recorded maximum."""
    ms = []
    for n in names:
        over = sum(v > maxima[n] for v in SAMPLES)
        ms.append({"name": n, "unit": "%", "n": len(SAMPLES), "status": "fail" if over else "pass",
                   "limits": {"max": maxima[n], "target_yield": 0.9973},
                   "distribution": {"mean": sum(SAMPLES) / len(SAMPLES), "stddev": 0.1, "max": max(SAMPLES)},
                   "yield": {"empirical": {"estimate": 1 - over / len(SAMPLES),
                                           "confidence_interval": {"low": 0.0, "high": 1.0}}},
                   "sample_size": {"verdict": "sufficient"}, "negative_control": {"verdict": "detected"}})
    return {"measurements": ms, "warnings": list(warnings)}


def _nom(names):
    raw = [{"name": "up_v165.cur", "value": 1e-4}, {"name": "dn_v165.cur", "value": 1.01e-4}]
    return {"corners": [{"corner_id": "%s/mc%d" % (CORNER, i),
                         "measurements": raw + [{"name": n, "value": v} for n in names]} for i, v in enumerate(SAMPLES)],
            "environment": {"engine_version": "46", "engine_host": "worker"}}


def _record(target=TARGET, fallback=FALLBACK, **metadata):
    names = list(target)
    return summarize.render(_nom(names), _yield(names, target), _yield(names, fallback), **dict(META, **metadata))


def _line(md, start):
    return next(l for l in md.splitlines() if l.startswith(start))


def test_observed_corner_count_and_requested_grid():
    md = _record()
    assert "1-corner grid" in _line(md, "**Result")
    corners = _line(md, "- **Corners**")
    assert "1 corner" in corners and "(t-request.json)" in corners
    assert "33" not in corners


def test_observed_grid_includes_corners_missing_the_first_measurement():
    nom = _nom(TARGET)
    # Move one sample of the second measurement to a different corner. The pooled values stay the same.
    sample = nom["corners"][0]["measurements"].pop()
    nom["corners"].append({"corner_id": "mos_ss_mismatch/3.300V/27C/mc0", "measurements": [sample]})
    md = summarize.render(nom, _yield(TARGET, TARGET), _yield(TARGET, FALLBACK), **META)
    assert "2-corner grid" in _line(md, "**Result")
    assert "2 corners" in _line(md, "- **Corners**")


def test_backend_reports_engine_and_links_this_runs_logs():
    backend = _line(_record(), "- **Backend**")
    assert "`ngspice-46` on `worker`" in backend
    assert "(t-nom-klt-sim-stderr.txt)" in backend and "(t-neg-klt-sim-stderr.txt)" in backend
    for history in ("696", "--resume", "capacity", "bit for bit"):
        assert history not in backend


def test_commit_stamp_is_printed_verbatim():
    for commit in ("deadbeef", "deadbeef-dirty"):
        md = _record(commit=commit)
        assert _line(md, "- **Commit**") == f"- **Commit**: `{commit}`; **Host**: h; run id t"


def test_worst_corner_rows_take_each_limit_from_the_target_report():
    md = _record()
    assert _line(md, "| mm_v165_pct |") == "| mm_v165_pct | 2 | %s | 3 | 1 of 1 | 2 of 3 |" % CORNER
    assert _line(md, "| mm_v200_pct |") == "| mm_v200_pct | 3 | %s | 3 | 0 of 1 | 0 of 3 |" % CORNER
    assert "up_v165.cur" not in md  # in the nominal report, but not graded, so not in the target report


def test_limit_text_is_read_from_the_reports_not_typed():
    md = _record()
    est = _line(md, "- **Estimator**")
    assert ("limits `sim/cp-mc/limits-target.json` (maximum recorded per measurement: 2 %, 3 %) and "
            "`limits-fallback.json` (6 %, 9 %)") in est
    assert _line(md, "## Pooled yield") == (
        "## Pooled yield, target limits (spec rows 7 and 9; per-measurement maximum as recorded in the target "
        "yield report)")
    for typed in ("mismatch <= 2 %", "0.52 mV", "1.644"):
        assert typed not in md


def test_warnings_are_the_target_reports_minus_the_no_spec_limits_one():
    names = list(TARGET)
    md = summarize.render(_nom(names), _yield(names, TARGET, ["limits declares no spec limits", "pools corners with equal weight"]),
                          _yield(names, FALLBACK, ["fallback-only warning"]), **META)
    assert "\n- pools corners with equal weight\n" in md
    assert "declares no spec limits" not in md and "fallback-only warning" not in md


def test_cli_prints_the_record_to_stdout(tmp_path, capsys):
    names = list(TARGET)
    paths = {k: tmp_path / (k + ".json") for k in ("nom", "yt", "yf")}
    for k, obj in (("nom", _nom(names)), ("yt", _yield(names, TARGET)), ("yf", _yield(names, FALLBACK))):
        paths[k].write_text(json.dumps(obj))
    summarize.main([str(paths["nom"]), str(paths["yt"]), str(paths["yf"]), "--id", "t", "--commit", "deadbeef",
                    "--pdk-tag", "v0.0.0", "--host", "h", "--klt", "klt 0",
                    "--n", str(len(SAMPLES)), "--n-control", "1", "--seed", "1"])
    assert capsys.readouterr().out == _record()


def test_import_runs_no_cli_and_prints_nothing(capsys):
    spec = importlib.util.spec_from_file_location("summarize_fresh", summarize.__file__)
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    assert capsys.readouterr().out == ""
