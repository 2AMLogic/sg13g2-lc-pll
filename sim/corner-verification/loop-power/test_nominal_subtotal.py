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
        'exit "$SIM_RC"\n'
    )
    simulator.chmod(0o755)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "-c", "commit.gpgSign=false", "commit", "-qm", "fixture", "--allow-empty"],
                   cwd=tmp_path, check=True)
    return tmp_path


def run_driver(replay, edges_ns, *, ip=-1.94381e-3, idiv=-6.15672e-3,
               stop_ns=120, last_sample_ns=None, sim_rc=0):
    (replay / "rail-currents").write_text(f"ipavg = {ip}\nidavg = {idiv}\n")
    trace = ["0 0"]
    for edge_ns in edges_ns:
        trace.extend([f"{(edge_ns - 1) * 1e-9} 0", f"{(edge_ns + 1) * 1e-9} 3.3"])
    end_ns = stop_ns if last_sample_ns is None else last_sample_ns
    trace.append(f"{end_ns}e-9 0")
    (replay / "feedback").write_text("\n".join(trace) + "\n")
    env = dict(os.environ, FIXTURE=str(replay), NGSPICE=str(replay / "ngspice-fixture"),
               RECORD_DIR=str(replay / "records"), W0="40n", TSTOP=f"{stop_ns}n",
               OMP_NUM_THREADS="1", SIM_RC=str(sim_rc))
    return subprocess.run(["bash", replay / "scripts/run-loop-power.sh"], env=env,
                          capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("ip, idiv, first_ns, period_ns, expected", [
    (-1.92953e-3, -6.13281e-3, 45, 20.0, ("28.32 mW", "50.00 MHz")),  # 1eb2590
    (-1.94381e-3, -6.15672e-3, 45, 20.0038, ("28.45 mW", "49.99 MHz")),  # 3c59672
    (-1.94381e-3, -6.15672e-3, 45, 19.949, ("N = 100 divide unconfirmed",)),  # below 19.95 ns
    (-1.94381e-3, -6.15672e-3, 45, 19.8, ("N = 100 divide unconfirmed",)),  # /99 control
    (-1.94381e-3, -6.15672e-3, 45, 19.95, ("N = 100 divide confirmed",)),
    (-1.94381e-3, -6.15672e-3, 45, 20.05, ("N = 100 divide confirmed",)),
    # The first crossing lies before W0, even though its second sample is inside.
    (-1.92953e-3, -6.13281e-3, 39.9, 20.0, ("3 edges in window",)),
])
def test_nominal_record(replay, ip, idiv, first_ns, period_ns, expected):
    edges = [first_ns + cycle * period_ns for cycle in range(4)]
    run = run_driver(replay, edges, ip=ip, idiv=idiv)
    assert run.returncode == 0, run.stderr
    records = replay / "records"
    record, = records.glob("*.md")
    result = record.read_text().splitlines()[2]
    for field in expected:
        assert field in result


@pytest.mark.parametrize("sim_rc, last_sample_ns", [(1, 98), (0, 98), (1, 120)])
def test_incomplete_or_failed_run_keeps_only_log(replay, sim_rc, last_sample_ns):
    run = run_driver(replay, [45, 65, 85], sim_rc=sim_rc, last_sample_ns=last_sample_ns)
    assert run.returncode != 0
    records = replay / "records"
    log, = records.glob("*-ngspice.txt")
    assert str(log) in run.stderr
    assert "idavg" in log.read_text()
    assert not list(records.glob("*.md"))


def test_single_divide_by_99_cycle(replay):
    run = run_driver(replay, [45, 65, 85, 104.8, 124.8, 144.8, 164.8], stop_ns=180)
    assert run.returncode == 0, run.stderr
    assert "divide_ok: no" in run.stdout
    record, = (replay / "records").glob("*.md")
    assert "50.08 MHz" in record.read_text()


@pytest.mark.parametrize("edges_ns, confirmed", [
    ([45, 65, 85, 105], True),
    ([45, 65, 85], False),          # missing the final rise
    ([65, 85, 105], False),         # missing the first rise
    ([60.05, 80.05, 100.05], True),  # first rise exactly 20.05 ns after W0
    ([59.95, 79.95, 99.95], True),  # last rise exactly 20.05 ns before TSTOP
    ([60.051, 80.051, 100.051], False),
    ([59.949, 79.949, 99.949], False),
])
def test_feedback_covers_power_window(replay, edges_ns, confirmed):
    run = run_driver(replay, edges_ns)
    assert run.returncode == 0, run.stderr
    record, = (replay / "records").glob("*.md")
    result = record.read_text().splitlines()[2]
    verdict = "confirmed" if confirmed else "unconfirmed"
    assert f"N = 100 divide {verdict}" in result
    assert "50.00 MHz" in result
    if not confirmed:
        assert "currents below cannot be used for row 11" in result
