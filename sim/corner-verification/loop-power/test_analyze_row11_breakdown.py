"""Row 11 breakdown: reproduces its committed record, refuses an incomplete grid, never turns an allowance into a pass."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

m_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, m_dir)
import analyze_row11_breakdown as b  # noqa: E402
import make_row11_record as m  # noqa: E402
from record_util import load_report  # noqa: E402
from test_make_row11_record import corner, report  # noqa: E402

STAGE1 = os.path.join(m_dir, "records", "20270101-001531-f7e95a7-row11-stage1-klt-report.json")
STAGE2 = os.path.join(m_dir, "records", "20261229-121159-d940e2b-row11-stage2-klt-report.json")
RECORD = os.path.join(m_dir, "records", "20270101-054139-2ef2037-row11-breakdown.md")


@pytest.fixture(scope="module")
def by():
    return b.points([load_report(STAGE1), load_report(STAGE2)])


def breakdown_args(out, stage1=STAGE1, stage2=STAGE2):
    return [b.__file__, "--stage1", str(stage1), "--stage2", str(stage2), "--commit", "2ef2037", "--out", str(out)]


def test_committed_record_regenerates_from_the_two_reports(tmp_path):
    out = tmp_path / "breakdown.md"
    subprocess.run([sys.executable, "-I", *breakdown_args(out)], check=True, capture_output=True)
    assert out.read_bytes() == Path(RECORD).read_bytes()
    assert "within 0.25 % of 20.00 ns" in out.read_text()


@pytest.mark.parametrize("current", [float("nan"), True, -0.001])
def test_changed_divider_current_at_worst_point_is_refused(tmp_path, current):
    stage2 = load_report(STAGE2)
    worst = next(c for c in stage2["corners"] if c["corner_id"] == "FAST/novdd/125C/params:vddv=3.63")
    divider = next(reading for reading in worst["measurements"] if reading["name"] == "idavg")
    divider["value"] = current
    changed = tmp_path / Path(STAGE2).name
    changed.write_text(json.dumps(stage2))
    out = tmp_path / "breakdown.md"
    result = subprocess.run([sys.executable, "-I", *breakdown_args(out, stage2=changed)], capture_output=True, text=True)
    assert result.returncode != 0 and "stage 2" in result.stderr and "SHA-256" in result.stderr
    assert not out.exists()


def test_stage1_must_match_the_committed_bytes(tmp_path):
    changed = tmp_path / Path(STAGE1).name
    changed.write_bytes(Path(STAGE1).read_bytes() + b"\n")
    out = tmp_path / "breakdown.md"
    result = subprocess.run([sys.executable, "-I", *breakdown_args(out, stage1=changed)], capture_output=True, text=True)
    assert result.returncode != 0 and "stage 1" in result.stderr and "SHA-256" in result.stderr
    assert not out.exists()


def test_competing_writer_keeps_its_record(tmp_path, monkeypatch):
    out = tmp_path / "breakdown.md"

    def open_after_competitor(path, *args, **kwargs):
        if Path(path) == out:
            # The competing writer creates the file after any existence check.
            out.write_bytes(b"first record\n")
        return open(path, *args, **kwargs)

    monkeypatch.setattr(b, "open", open_after_competitor, raising=False)
    monkeypatch.setattr(sys, "argv", breakdown_args(out))
    with pytest.raises(SystemExit, match="append-only"):
        b.main()
    assert out.read_bytes() == b"first record\n"


def test_nominal_and_worst_are_the_row11_records(by):
    nom, worst = by[m.NOMINAL], max(by.values(), key=lambda r: r["sum"])
    assert (worst["proc"], worst["t"], worst["vdd"]) == ("FAST", 125, 3.63)
    assert ["%.2f" % nom[k] for k in ("pp", "pd", "sum")] == ["6.41", "20.32", "28.44"]
    assert ["%.2f" % worst[k] for k in ("pp", "pd", "sum")] == ["7.18", "27.29", "36.19"]
    row11 = open(os.path.join(m_dir, "records", "20270101-001531-f7e95a7-row11.md")).read()
    assert "| FAST | 125 | 3.63 | 7.18 | 27.29 | 36.19 | over |" in row11


def test_allowances_only_add_and_the_nominal_constant_is_unscaled(by):
    assert by[m.NOMINAL]["pfd"] == m.OTHER_MW
    for r in by.values():
        assert r["sum"] == pytest.approx(r["rails"] + m.OTHER_MW)
        assert r["pfd"] >= m.OTHER_MW
        assert r["full"] == pytest.approx(r["rails"] + r["pfd"] + b.LOCKDET_MW + b.BUFFER_MW)


def test_lock_detector_allowance_covers_its_arithmetic_ceiling():
    assert b.LOCKDET_CEILING_MW == pytest.approx(2.00, abs=0.005)
    assert b.LOCKDET_MW >= b.LOCKDET_CEILING_MW


def test_incomplete_grid_is_refused():
    grid = m.expected()
    stage1 = report(*[corner(*k) for k in grid[1:135]])  # one stage-1 unit never came back
    stage2 = report(*[corner(*k) for k in grid[135:]])
    with pytest.raises(ValueError, match="1 of 153 units are not power results"):
        b.points([stage1, stage2])


def test_a_margin_is_never_reported_as_a_pass():
    text = open(RECORD).read()
    assert "Row 11 stays `fail`" in text
    assert len(re.findall(r"\bpass\b", text)) == text.count("not a pass") == 1
