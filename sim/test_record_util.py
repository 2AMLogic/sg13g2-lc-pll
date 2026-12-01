"""sim/record_util.py: the verdict rule, request-grid reader, append-only deterministic archive, the klt
report reader and the grade / record command skeleton the pump-noise and pfd benches share."""
import gzip
import time

import pytest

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
