"""Exercise the nominal record writer with rail currents from the two #97 fleet runs."""
import os
from pathlib import Path
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def replay(tmp_path):
    # Only the simulator and its PDK/netlist setup are stand-ins. Run the real
    # driver, record helpers, and deck, and keep the resulting record in tmp_path.
    for name in ("scripts", "design", "sim/loop-power", "sim/loop-tran/records"):
        (tmp_path / name).mkdir(parents=True)
    for name in ("scripts/run-loop-power.sh", "scripts/lib-record.sh",
                 "design/netlist", "sim/loop-power/loop_power.spice.tmpl", "sim/pins.json"):
        (tmp_path / name).symlink_to(ROOT / name)
    bias_record = "sim/loop-tran/records/20261124-180540-c7e5a6b-dirty.md"
    (tmp_path / bias_record).symlink_to(ROOT / bias_record)
    (tmp_path / "scripts/lib-pdk.sh").write_text(
        "MODELS=unused OSDI_PSP=unused OSDI_PSP_NQS=unused OSDI_R3=unused\n"
        "PINS=$ROOT/sim/pins.json NG_VER=fixture NG_PIN_STATUS=fixture\n"
    )
    netlist = tmp_path / "design/netlist.sh"
    netlist.write_text("#!/bin/sh\nexit 0\n")
    netlist.chmod(0o755)
    simulator = tmp_path / "ngspice-fixture"
    simulator.write_text(
        '#!/bin/sh\ncat "$FIXTURE/rail-currents"\ncp "$FIXTURE/feedback" fb.data\n'
    )
    simulator.chmod(0o755)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "-c", "commit.gpgSign=false", "commit", "-qm", "fixture", "--allow-empty"],
                   cwd=tmp_path, check=True)
    return tmp_path


@pytest.mark.parametrize("ip, idiv, first_ns, period_ns, expected", [
    (-1.92953e-3, -6.13281e-3, 45, 20.0, ("28.32 mW", "50.00 MHz")),  # 1eb2590
    (-1.94381e-3, -6.15672e-3, 45, 20.0038, ("28.45 mW", "49.99 MHz")),  # 3c59672
    (-1.94381e-3, -6.15672e-3, 45, 19.949, ("did NOT reach FB = 50 MHz",)),  # below 19.95 ns
    (-1.94381e-3, -6.15672e-3, 45, 19.8, ("did NOT reach FB = 50 MHz",)),  # /99 control
    # The first crossing lies before W0, even though its second sample is inside.
    (-1.92953e-3, -6.13281e-3, 39.9, 20.0, ("3 edges in window",)),
])
def test_nominal_record(replay, ip, idiv, first_ns, period_ns, expected):
    (replay / "rail-currents").write_text(f"ipavg = {ip}\nidavg = {idiv}\n")
    trace = ["0 0"]
    for cycle in range(4):
        edge_ns = first_ns + cycle * period_ns
        trace.extend([f"{(edge_ns - 1) * 1e-9} 0", f"{(edge_ns + 1) * 1e-9} 3.3"])
    (replay / "feedback").write_text("\n".join(trace) + "\n")
    records = replay / "records"
    env = dict(os.environ, FIXTURE=str(replay), NGSPICE=str(replay / "ngspice-fixture"),
               RECORD_DIR=str(records), W0="40n", TSTOP="120n", OMP_NUM_THREADS="1")
    subprocess.run(["bash", replay / "scripts/run-loop-power.sh"], env=env, check=True)
    record, = records.glob("*.md")
    result = record.read_text().splitlines()[2]
    for field in expected:
        assert field in result
