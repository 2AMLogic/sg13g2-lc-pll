"""scripts/run-loop-power.sh refuses an averaging window that overlaps the 3 ns supply ramp (PR #733).

No PDK or simulator: PDK_ROOT points nowhere, so an accepted window stops at the PDK check.
"""
import os
import pathlib
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[3] / "scripts" / "run-loop-power.sh"
REFUSALS = ("averaging window", "must be given in ns")


def run(**window):
    env = {k: v for k, v in os.environ.items() if k not in ("W0", "TSTOP")}
    env.update(PDK_ROOT="/nonexistent", **window)
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("window", [
    {"W0": "0n"}, {"W0": "2.9n"}, {"W0": "0"}, {"W0": "0.04u"}, {"W0": "120n"}, {"TSTOP": "30n"},
])
def test_bad_window_is_refused(window):
    proc = run(**window)
    assert proc.returncode != 0
    assert any(text in proc.stderr for text in REFUSALS), proc.stderr


@pytest.mark.parametrize("window", [{}, {"W0": "3n"}, {"W0": "40n", "TSTOP": "200n"}])
def test_window_after_ramp_passes_the_guard(window):
    proc = run(**window)
    assert proc.returncode != 0  # stops later, at the missing PDK
    assert not any(text in proc.stderr for text in REFUSALS), proc.stderr
