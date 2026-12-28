"""The mc_conv path probe: one request per corner with the prescaler's internal nodes, on the stage-2 bench."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "make_mc_path_probe_97.py"


@pytest.fixture
def generator():
    spec = importlib.util.spec_from_file_location("make_mc_path_probe_97", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_one_corner_with_the_bench_measurements_and_the_path_series(generator):
    d = generator.probe(("SLOW", 125, 3.63))
    process, = d["corners"]["process"]
    assert process["name"] == "SLOW"
    assert any(section["section"] == "res_wcs" for section in process["sections"])
    assert d["corners"]["temperature_c"] == [125]
    assert d["corners"]["params"] == {"vddv": [3.63]}
    names = [m["name"] for m in d["measurements"]]
    assert names[0] == "ipavg" and names.count("fbr") == 1 and names.count("ipavg") == 1
    for n in ("mcr", "psx", "mcpr", "mclr", "mr", "bmr"):
        assert n in names
        assert all(m.get("crossings", {}).get("from") == "40n" for m in d["measurements"] if m["name"] == n)
    assert d["analysis"] == {"kind": "tran", "args": "2p 58n 0 2p"}
    assert d["options"]["waveforms"] is True and d["options"]["timeout_s"] == 2400
    assert "v(xps.x89.xmc.bm)" in d["options"]["save_vectors"] and "v(xps.x89.xc23.ckp)" in d["options"]["save_vectors"]
    assert "SLOW 125 C 3.63 V" in d["_comment"][4]


def test_unknown_process_is_refused(generator):
    with pytest.raises(SystemExit, match="unknown process"):
        generator.probe(("UNKNOWN", 27, 3.3))


def test_cli_regenerates_committed_request_and_preserves_it_on_error(tmp_path):
    expected = (HERE / "request-mc-path-probe-97-SLOW-125-3.63.json").read_bytes()
    out = tmp_path / "request.json"
    command = [sys.executable, "-I", str(SCRIPT), "--out", str(out), "--corner"]
    subprocess.run(command + ["SLOW:125:3.63"], cwd=tmp_path, check=True)
    assert out.read_bytes() == expected

    failed = subprocess.run(command + ["UNKNOWN:125:3.63"], cwd=tmp_path, capture_output=True)
    assert failed.returncode != 0
    assert b"unknown process" in failed.stderr
    assert out.read_bytes() == expected
