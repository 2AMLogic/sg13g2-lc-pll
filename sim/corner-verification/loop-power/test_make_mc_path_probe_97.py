"""The mc_conv path probe: one request per corner with the prescaler's internal nodes, on the stage-2 bench."""
import importlib.util
import json
from pathlib import Path

import pytest

NS = 1e-9


@pytest.fixture
def generator(tmp_path, monkeypatch):
    source = Path(__file__).with_name("make_mc_path_probe_97.py")
    spec = importlib.util.spec_from_file_location("make_mc_path_probe_97", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    base = tmp_path / "base.json"
    base.write_text(json.dumps({
        "_comment": ["base"] * 5,
        "corners": {"process": [{"name": p, "sections": [{"lib": "l", "section": s}]} for p, s in (("SLOW", "ss"), ("TYP", "tt"))]},
        "measurements": [{"name": "ipavg", "spice": ".meas"}, {"name": "fbr", "crossings": {}}],
        "options": {"timeout_s": 600},
    }))
    monkeypatch.setattr(module, "BASE", base)
    return module


def test_one_corner_with_the_bench_measurements_and_the_path_series(generator):
    d = generator.probe(("SLOW", 125, 3.63))
    assert d["corners"] == {"process": [{"name": "SLOW", "sections": [{"lib": "l", "section": "ss"}]}],
                            "temperature_c": [125], "params": {"vddv": [3.63]}}
    names = [m["name"] for m in d["measurements"]]
    assert names[0] == "ipavg" and names.count("fbr") == 1 and names.count("ipavg") == 1
    for n in ("mcr", "psx", "mcpr", "mclr", "mr", "bmr"):
        assert n in names
        assert all(m.get("crossings", {}).get("from") == "40n" for m in d["measurements"] if m["name"] == n)
    assert d["analysis"] == {"kind": "tran", "args": "2p 58n 0 2p"}
    assert d["options"]["waveforms"] is True and d["options"]["timeout_s"] == 2400
    assert "v(xps.x89.xmc.bm)" in d["options"]["save_vectors"] and "v(xps.x89.xc23.ckp)" in d["options"]["save_vectors"]
    assert d["_comment"][:4] == ["base"] * 4 and "SLOW 125 C 3.63 V" in d["_comment"][4]


def test_unknown_process_is_refused(generator):
    with pytest.raises(SystemExit, match="unknown process"):
        generator.probe(("FAST", 27, 3.3))
