"""Check that the probe request schedules exactly the selected corners."""
import importlib.util
import itertools
import json
from pathlib import Path

import pytest


@pytest.fixture
def generator(tmp_path, monkeypatch):
    source = Path(__file__).with_name("make_modulus_probe_97.py")
    spec = importlib.util.spec_from_file_location("make_modulus_probe_97", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    base = tmp_path / "base.json"
    base.write_text(json.dumps({
        "_comment": ["base"] * 4,
        "corners": {"process": [{"name": p} for p in ("SLOW", "TYP", "FAST")]},
        "measurements": [],
        "options": {},
    }))
    monkeypatch.setattr(module, "BASE", base)
    return module


@pytest.mark.parametrize("corners", [
    [("SLOW", 125, 3.63)],
    [("SLOW", 125, 3.63), ("SLOW", 27, 3.63)],
    list(itertools.product(("SLOW", "TYP"), (27, 125), (2.97, 3.63))),
])
def test_complete_grid_emits_exact_selected_tuples(generator, corners):
    grid = generator.probe(corners)["corners"]
    actual = set(itertools.product(
        (p["name"] for p in grid["process"]),
        grid["temperature_c"],
        grid["params"]["vddv"],
    ))
    assert actual == set(corners)


def test_non_cartesian_selection_is_rejected(generator):
    with pytest.raises(SystemExit, match="generate separate requests"):
        generator.probe([("SLOW", 27, 2.97), ("TYP", 125, 3.63)])
