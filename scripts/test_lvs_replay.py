"""PDK-free checks for the replay command and its publication boundary."""

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("scripts/lvs_replay.py")


def test_dry_run_covers_tracked_reports():
    lines = subprocess.check_output(
        [sys.executable, ROOT / SCRIPT, "--dry-run"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    paths = []
    for line in lines:
        assert line.startswith("(") and line.endswith(")")
        cd, directory, and_then, *command = shlex.split(line[1:-1])
        assert (cd, and_then) == ("cd", "&&")
        assert command[-2] == "-o"
        paths.append(str(Path(directory) / command[-1]))
    tracked = subprocess.check_output(
        ["git", "ls-files", "--", "layout/lvs/*.lvs.json"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    assert tracked and sorted(paths) == sorted(tracked)


def test_publish_restores_reports_on_replace_error(tmp_path, monkeypatch):
    import lvs_replay

    monkeypatch.setattr(lvs_replay, "LVS", tmp_path)
    stream = tmp_path / "top.gds"
    stream.write_bytes(b"stream")
    digest = hashlib.sha256(stream.read_bytes()).hexdigest()
    first, second = tmp_path / "first.json", tmp_path / "second.json"
    first.write_bytes(b"old first")
    second.write_bytes(b"old second")
    fresh = tmp_path / "staged-first.json"
    fresh.write_bytes(b"new first")
    outputs = [
        lvs_replay.StagedReport(fresh, first, "true", tmp_path),
        lvs_replay.StagedReport(tmp_path / "missing.json", second, "true", tmp_path),
    ]
    with pytest.raises(FileNotFoundError):
        lvs_replay.publish(outputs, stream, digest)
    assert first.read_bytes() == b"old first"
    assert second.read_bytes() == b"old second"


STUB = """#!/usr/bin/env python3
import hashlib, json, os, sys
from pathlib import Path

args = sys.argv[1:]
assert args[0] == "lvs"
if args[1] == "--check":
    report = json.loads(Path(args[2]).read_bytes())
    top = report["top"]
    assert Path(sys.argv[0]).name == ("top-klt" if top == "chip" else "cell-klt")
    reference = Path(report["reference"])
    if hashlib.sha256(reference.read_bytes()).hexdigest() != report["environment"]["reference_sha256"]:
        print("reference hash changed", file=sys.stderr)
        sys.exit(3)
    if os.environ["REPLAY_TEST"] == "check-failed" and args[2].endswith("top.subckt.lvs.json"):
        print("reference drift", file=sys.stderr)
        sys.exit(3)
    sys.exit(0)
request = json.loads(Path(args[1]).read_text())
top = request["layout"]["top"]
assert Path(sys.argv[0]).name == ("top-klt" if top == "chip" else "cell-klt")
assert Path.cwd().name == ("lvs" if top == "chip" else top)
engine = request.get("engine", "klayout")
if engine == "klayout-runset":
    assert Path(args[args.index("--deck-file") + 1]).read_text() == "native deck"
else:
    assert "--deck-file" not in args
assert args[args.index("--format") + 1] == "json"
out = Path(args[args.index("-o") + 1])
status = "match" if engine == "klayout" else "mismatch"
mode = os.environ["REPLAY_TEST"] if args[1] == "request.runset.subckt.json" else "ok"
if mode == "late-reference-change":
    Path("cells/filter/reference.spice").write_text("* changed during top-level comparison")
if mode == "error":
    print("native engine failed", file=sys.stderr)
    sys.exit(1)
if mode == "missing":
    sys.exit(3)
if mode == "bad-json":
    out.write_text("{")
    sys.exit(3)
reference = Path(request["reference"]["netlist"])
report = dict(schema_version=3, engine=engine, top=top, status=status,
              layout=request["layout"]["file"], reference=str(reference),
              environment={"layout_sha256": os.environ["STREAM_HASH"],
                           "reference_sha256": hashlib.sha256(reference.read_bytes()).hexdigest()},
              counts={k: dict(layout=1, reference=1, matched=1) for k in ("devices", "nets", "pins")})
if mode == "stale":
    report["environment"]["layout_sha256"] = "0" * 64
if mode == "wrong-layout":
    report["layout"] = "another.gds"
out.write_text(json.dumps(report))
sys.exit(0 if status == "match" or mode == "wrong-exit" else 3)
"""


@pytest.mark.parametrize(
    "mode",
    [
        "ok",
        "error",
        "missing",
        "bad-json",
        "stale",
        "wrong-layout",
        "wrong-exit",
        "check-failed",
        "late-reference-change",
    ],
)
def test_staged_replay(tmp_path, mode):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in (SCRIPT.name, "lvs_fresh_check.py"):
        shutil.copy(ROOT / "scripts" / name, scripts)
    layout = tmp_path / "layout"
    cell = layout / "lvs/cells/filter"
    cell.mkdir(parents=True)
    stream = layout / "top.gds"
    stream.write_bytes(b"stream")
    for directory in (cell, layout / "lvs"):
        (directory / "reference.spice").write_text(f"* {directory.name} reference")
    reports = []
    for directory, request, report in [
        (cell, "request.flatten.json", "filter.flatten.lvs.json"),
        (cell, "request.runset.json", "filter.runset.lvs.json"),
        (layout / "lvs", "request.runset.json", "top.lvs.json"),
        (layout / "lvs", "request.runset.subckt.json", "top.subckt.lvs.json"),
    ]:
        spec = {
            "layout": {
                "file": os.path.relpath(stream, directory),
                "top": "filter" if directory == cell else "chip",
            },
            "reference": {"netlist": "reference.spice"},
        }
        if ".runset." in request:
            spec["engine"] = "klayout-runset"
        (directory / request).write_text(json.dumps(spec))
        reports.append(directory / report)
        reports[-1].write_bytes(b"previous report")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "layout"], cwd=tmp_path, check=True)
    for name in ("cell-klt", "top-klt"):
        path = tmp_path / name
        path.write_text(STUB)
        path.chmod(0o755)
    (tmp_path / "native deck").write_text("native deck")
    result = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "--cell-klt",
            "./cell-klt",
            "--top-klt",
            "./top-klt",
            "--deck-file",
            "native deck",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "REPLAY_TEST": mode,
            "STREAM_HASH": hashlib.sha256(b"stream").hexdigest(),
        },
    )
    if mode == "ok":
        assert result.returncode == 0, result.stderr
        assert [json.loads(p.read_bytes())["status"] for p in reports] == [
            "match",
            "mismatch",
            "mismatch",
            "mismatch",
        ]
    else:
        assert result.returncode != 0
        assert all(p.read_bytes() == b"previous report" for p in reports)
        if mode == "error":
            assert "native engine failed" in result.stderr
        if mode == "check-failed":
            assert "reference drift" in result.stderr
        if mode == "late-reference-change":
            assert "reference hash changed" in result.stderr
