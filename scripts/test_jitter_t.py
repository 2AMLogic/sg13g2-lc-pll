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


def run_driver(tmp_path, status, klt_rc, data, rung_us=20):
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
unit = json.loads(pathlib.Path(a[-1]).read_text())["decks"][0]["id"]
out = pathlib.Path(a[a.index("-o") + 1]) / unit
out.mkdir(parents=True)
if {data!r}:
    (out / "fb.data").write_text({data!r})
pathlib.Path(a[a.index("--report-out") + 1]).write_text(json.dumps(
    {{"units": [{{"id": unit, "status": {status!r}, "duration_s": 1.0}}]}}))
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
    env = dict(os.environ, PATH=f"{root}/bin:{os.environ['PATH']}", LADDER_US=str(rung_us), RECORD_DIR=str(tmp_path / "rec"))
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


@pytest.mark.parametrize("rung_us,stop_us,clock_until_us,error", [
    (20, 20, 20, None),
    (20, 20, 0, "insufficient feedback"),
    (20, 16, 16, "waveform ends at 16 us, expected 20 us"),
    (50, 25, 25, "waveform ends at 25 us, expected 50 us"),  # two usable windows, wrong rung
    (20, 20, 16, "insufficient feedback"),
    (25, 25, 20, "insufficient feedback"),  # the first window alone is good
    (16, 16, 16, "no complete post-settle estimation window"),
])
def test_ladder_measures_requested_rung(tmp_path, rung_us, stop_us, clock_until_us, error):
    data = "".join(f"{i * 5e-9:.16e} {3.3 if i < clock_until_us * 200 and i % 4 in (1, 2) else 0.0}\n"
                   for i in range(stop_us * 200 + 1))
    proc, record = run_driver(tmp_path, "pass", 0, data, rung_us)
    rows = [line.split("|")[1:-1] for line in record.splitlines() if line.startswith(f"| {rung_us} |")]
    if error is None:
        assert proc.returncode == 0, proc.stderr
        first = [field.strip() for field in rows[0]]
        assert first[1:4] == ["pass", "1", "0.05"]
        assert first[5:8] == ["1000", "5", "1"]
        assert first[8] and not first[9]  # K = 1 estimates sigma, but has no variance
    else:
        assert proc.returncode != 0
        assert len(rows) == 1
        assert f"unusable ({error}" in rows[0][1]
        assert not any(field.strip() for field in rows[0][3:])


@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice is needed for the wrdata control")
def test_noiseless_late_time_export(tmp_path):
    # Use the production export commands with the same noiseless samples shifted to 100-120 us.
    template = (ROOT / "sim/jitter/jitter_t.spice.tmpl").read_text()
    export = template.split(" 0 @@TMAX@@\n", 1)[1].replace("@@DATA_OUT@@", "fb.data")
    deck = tmp_path / "ideal.spice"
    deck.write_text("""Noiseless 50 MHz feedback
Bfb fb 0 V = 1.65 + 1.65*tanh(25*sin(2*pi*50e6*time))
.control
tran 100p 20u 0 17.143p
let time = time + 100u
""" + export)
    subprocess.run(["ngspice", "-n", "-b", deck.name], cwd=tmp_path, stdout=subprocess.PIPE,
                   stderr=subprocess.STDOUT, text=True, check=True)
    out = subprocess.check_output([sys.executable, "-I", str(ANALYZE), str(tmp_path / "fb.data"),
                                   "20e-9", "100e-6", "5e-6"], text=True)
    row = json.loads(out)["windows"][0]
    assert row["windows_used"] == 4
    assert row["sigma_mean_s"] < 0.05e-12  # well below the default export's 0.25 ps floor on this clock
