"""Method T cost bench (sim/jitter): window counting and the driver's failure status. PDK-free, no fleet."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ANALYZE = ROOT / "scripts" / "jitter_t_analyze.py"
SETTLE = 15e-6


def analyze(tmp_path, stop, window):
    """50 MHz square clock, four samples per period, ending exactly at `stop` as wrdata prints it."""
    data = tmp_path / "fb.data"
    n = round(stop / 5e-9)
    data.write_text("".join(f"{i * 5e-9:.8e} {3.3 if i % 4 in (1, 2) else 0.0}\n" for i in range(n))
                    + f"{stop:.8e} 0.0\n")
    out = subprocess.run([sys.executable, "-I", str(ANALYZE), str(data), "20e-9", str(SETTLE), str(window)],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)["windows"][0]


@pytest.mark.parametrize("stop,window,k", [(100e-6, 5e-6, 17), (200e-6, 5e-6, 37), (815e-6, 100e-6, 8),
                                           (99.99e-6, 5e-6, 16), (814.99e-6, 100e-6, 7)])
def test_window_count(tmp_path, stop, window, k):
    row = analyze(tmp_path, stop, window)
    assert (row["windows_available"], row["windows_used"]) == (k, k)


def run_driver(tmp_path, status, klt_rc, data):
    """Run the real driver in a copy of the tree with the PDK, netlists and `klt` stubbed."""
    root = tmp_path / "repo"
    for name in ("scripts/run-jitter-t-cost.sh", "scripts/jitter_t_analyze.py", "sim/jitter/jitter_t.spice.tmpl"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, root / name)
    stubs = {
        "scripts/lib-pdk.sh": f'MODELS=/m OSDI_PSP=/p OSDI_R3=/r PINS="{root}/pins.json" NG_VER=stub NGSPICE=false\n',
        "scripts/fetch-pll.sh": "#!/bin/sh\n",
        "design/netlist.sh": "#!/bin/sh\n",
        ".fetched/sg13g2-pll/design/netlist/pfd.spice": "*\n",
        "design/netlist/cp.spice": "*\n",
        "design/netlist/loopfilter.spice": "*\n",
        "pins.json": json.dumps({"psp103": {"osdi": "a"}, "r3_cmc": {"osdi": "b"}, "pdk": {"release_tag": "t"}}),
        "bin/klt": f"""#!{sys.executable}
import json, pathlib, sys
a = sys.argv
out = pathlib.Path(a[a.index("-o") + 1]) / "t20us"
out.mkdir(parents=True)
if {data!r}:
    (out / "fb.data").write_text({data!r})
pathlib.Path(a[a.index("--report-out") + 1]).write_text(json.dumps(
    {{"units": [{{"id": "t20us", "status": {status!r}, "duration_s": 1.0}}]}}))
sys.exit({klt_rc})
""",
    }
    for name, text in stubs.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
                    "--allow-empty", "-m", "fixture"], check=True)
    env = dict(os.environ, PATH=f"{root}/bin:{os.environ['PATH']}", LADDER_US="20", RECORD_DIR=str(tmp_path / "rec"))
    env.pop("OUTDIR", None)
    proc = subprocess.run(["bash", str(root / "scripts/run-jitter-t-cost.sh")], env=env, capture_output=True, text=True)
    records = list((tmp_path / "rec").glob("*-tcost.md"))
    assert len(records) == 1, proc.stderr
    return proc, records[0].read_text()


GOOD = "".join(f"{i * 5e-9:.8e} {3.3 if i % 4 in (1, 2) else 0.0}\n" for i in range(4001))


@pytest.mark.parametrize("status,klt_rc,data,rc", [
    ("pass", 0, GOOD, 0),
    ("error", 1, "", 1),
    ("error", 0, "", 1),
    ("pass", 1, GOOD, 1),
    ("pass", 0, "", 1),
    ("pass", 0, "0 0\n", 1),
])
def test_driver_exit_status(tmp_path, status, klt_rc, data, rc):
    proc, record = run_driver(tmp_path, status, klt_rc, data)
    assert proc.returncode == rc, proc.stderr
    assert "| 20 |" in record
