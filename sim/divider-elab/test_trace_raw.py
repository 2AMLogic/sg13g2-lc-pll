"""Regression tests for the ngspice ASCII trace reader."""
import builtins
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("trace_raw.py")
sys.path.insert(0, str(SCRIPT.parent))
import trace_raw


def _write_raw(path, var_names, rows, *, tail=""):
    lines = [
        f"No. Variables: {len(var_names)}",
        f"No. Points: {len(rows)}",
        "Variables:",
    ]
    for idx, name in enumerate(var_names):
        kind = "time" if idx == 0 else "voltage"
        lines.append(f"\t{idx}\t{name}\t{kind}")
    lines.append("Values:")
    header = "\n".join(lines) + "\n"
    body = "".join(
        f"{p} " + " ".join(str(val) for val in row) + "\n"
        for p, row in enumerate(rows)
    )
    path.write_text(header + body + tail)
    return len(header.encode())


def _linear_last_at_or_before(times, target):
    return max((i for i in range(len(times)) if times[i] <= target), default=None)


def _linear_nearest_index(times, target):
    return min(range(len(times)), key=lambda q: abs(times[q] - target))


@pytest.mark.parametrize(("start", "stop", "edges", "summary"), [
    ("0.75", "1.75", "f1.500", ["3.300", "3.300", "0", "1", "1.500"]),
    ("0.5", "1.5", "r0.500 f1.500", ["3.300", "3.300", "1", "1", "1.500"]),
    ("0.25", "0.75", "r0.500", ["", "", "1", "0", "0.500"]),
])
def test_crossing_window(tmp_path, start, stop, edges, summary):
    raw = tmp_path / "waveform.raw"
    raw.write_text(
        "No. Variables: 2\nNo. Points: 3\nVariables:\n"
        "\t0\ttime\ttime\n\t1\tv(x)\tvoltage\nValues:\n"
        "0 0 0\n1 1e-9 3.3\n2 2e-9 0\n"
    )
    cmd = [sys.executable, str(SCRIPT), str(raw)]
    crossings = subprocess.check_output([*cmd, "--cross", start, stop, "v(x)"], text=True)
    assert crossings.rstrip() == f"v(x) {edges}"
    rows = subprocess.check_output([*cmd, "v(x)", "--t0", start, "--t1", stop], text=True)
    assert rows.splitlines()[1].split("\t") == ["v(x)", *summary]


def test_table_rise_without_pre_edge_sample(tmp_path):
    raw = tmp_path / "early.raw"
    raw.write_text(
        "No. Variables: 2\nNo. Points: 4\nVariables:\n"
        "\t0\ttime\ttime\n\t1\tv(x)\tvoltage\nValues:\n"
        "0 0 0\n1 1e-10 3.3\n2 2e-10 0\n3 3e-10 3.3\n"
    )
    cmd = [sys.executable, str(SCRIPT), str(raw)]
    table = subprocess.check_output([*cmd, "--table", "v(x)", "0", "1", "v(x)"], text=True)
    assert table.splitlines() == ["t_ns\tx", "0.05\tX", "0.25\t1"]


def _header_only_spy(raw, positions):
    real_open = builtins.open

    class HeaderOnlySpy:
        def __init__(self, f):
            self._f = f
            self._saw_values = False

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            positions.append(self._f.tell())
            self._f.close()

        def __iter__(self):
            return self

        def __next__(self):
            if self._saw_values:
                raise AssertionError("read past Values: header terminator")
            line = self._f.readline()
            if not line:
                raise StopIteration
            if line.rstrip(b"\r\n") == b"Values:":
                self._saw_values = True
            return line

        def readline(self, *args):
            if self._saw_values:
                raise AssertionError("read past Values: header terminator")
            line = self._f.readline(*args)
            if line.rstrip(b"\r\n") == b"Values:":
                self._saw_values = True
            return line

        def read(self, *args):
            raise AssertionError("eager read() called during header-only load")

    def spy_open(file, *args, **kwargs):
        f = real_open(file, *args, **kwargs)
        if Path(file) == raw:
            return HeaderOnlySpy(f)
        return f

    return spy_open


def test_list_reads_only_header(tmp_path, monkeypatch, capsys):
    raw = tmp_path / "large.raw"
    header_end = _write_raw(
        raw,
        ["time", "v(xd.ck)", "v(xd.q0)", "i(vdd#branch)", "v(out)"],
        [],
        tail="0 0 0 0 0 0\n" * 10000,
    )
    positions = []
    monkeypatch.setattr(builtins, "open", _header_only_spy(raw, positions))

    trace_raw.main(["trace_raw.py", str(raw), "--list"])
    assert capsys.readouterr().out.splitlines() == ["time", "v(xd.ck)", "v(xd.q0)", "v(out)"]
    assert positions[-1] == header_end

    trace_raw.main(["trace_raw.py", str(raw), "--list", r"^v\(xd\."])
    assert capsys.readouterr().out.splitlines() == ["v(xd.ck)", "v(xd.q0)"]
    assert positions[-1] == header_end

    names, npt, nv = trace_raw.load_header(raw)
    assert (names, npt, nv) == (["time", "v(xd.ck)", "v(xd.q0)", "i(vdd#branch)", "v(out)"], 0, 5)
    assert positions[-1] == header_end


def test_list_cli_with_malformed_body(tmp_path):
    raw = tmp_path / "malformed.raw"
    raw.write_bytes(
        b"No. Variables: 3\nNo. Points: 99999\nVariables:\n"
        b"\t0\ttime\ttime\n\t1\tv(xd.ck)\tvoltage\n\t2\tv(int#node)\tvoltage\n"
        b"Values:\n\xff\xfe not valid utf-8 or floats\n"
    )
    cmd = [sys.executable, str(SCRIPT), str(raw), "--list"]
    assert subprocess.check_output(cmd, text=True).splitlines() == ["time", "v(xd.ck)"]
    assert subprocess.check_output([*cmd, "ck"], text=True).splitlines() == ["v(xd.ck)"]


def test_table_and_at_avoid_full_column_parse(tmp_path, monkeypatch, capsys):
    raw = tmp_path / "sparse.raw"
    _write_raw(
        raw,
        ["time", "v(clk)", "v(xd.a)", "v(xd.b)"],
        [
            [0.0, 0.0, "BAD_UNREAD", "BAD_UNREAD"],
            [0.70e-9, 0.0, 3.3, 0.0],
            [0.85e-9, 0.0, "BAD_UNREAD", "BAD_UNREAD"],
            [1.0e-9, 3.3, 1.5, 2.8],
            [2.0e-9, 0.0, "BAD_UNREAD", "BAD_UNREAD"],
        ],
    )
    called_cols = []
    real_column = trace_raw.column

    def tracking_column(b, n_vars, n_pts, j):
        called_cols.append(j)
        return real_column(b, n_vars, n_pts, j)

    monkeypatch.setattr(trace_raw, "column", tracking_column)

    # Rising edge at 0.925 ns -> te - 0.15 = 0.775 ns -> samples index 1 (0.70 ns).
    # --table must only materialize time (0) and clk (1), not queried data nodes (2, 3).
    trace_raw.main(["trace_raw.py", str(raw), "--table", "v(clk)", "0", "2", "v(xd.a)", "v(xd.b)"])
    assert capsys.readouterr().out.splitlines() == ["t_ns\ta\tb", "0.93\t1\t0"]
    assert called_cols == [0, 1]

    # --at must only materialize time (0), not queried data nodes (2, 3).
    called_cols.clear()
    trace_raw.main(["trace_raw.py", str(raw), "--at", "1.0", "v(xd.a)", "v(xd.b)"])
    assert capsys.readouterr().out.splitlines() == [
        "t = 1.000 ns",
        "v(xd.a)\t1.500",
        "v(xd.b)\t2.800",
    ]
    assert called_cols == [0]

    names, _, nv, body = trace_raw.load(raw)
    assert trace_raw.sample(body, nv, 1, names.index("v(xd.a)")) == 3.3
    assert trace_raw.sample(body, nv, 3, names.index("v(xd.b)")) == 2.8


def test_table_exact_pre_edge_boundary_and_multi_node(tmp_path):
    raw = tmp_path / "boundary.raw"
    # Rising edge at t = 1.00 ns (linear interp between 0.90 ns @ 0 V and 1.10 ns @ 3.3 V -> 1.00 ns).
    # te - 0.15 = 0.85 ns, which matches duplicate timestamps at indices 1 and 2 (should pick last: index 2).
    # Second rising edge at t = 2.00 ns (between 1.90 ns and 2.10 ns), te - 0.15 = 1.85 ns -> index 4 (1.50 ns).
    _write_raw(
        raw,
        ["time", "v(clk)", "v(xd.lo)", "v(xd.hi)", "v(xd.mid)"],
        [
            [0.0e-9, 0.0, 0.0, 0.0, 0.0],
            [0.85e-9, 0.0, 3.3, 0.0, 0.0],
            [0.85e-9, 0.0, 0.0, 3.3, 1.5],
            [0.90e-9, 0.0, 3.3, 0.0, 0.0],
            [1.10e-9, 3.3, 3.3, 3.3, 3.3],
            [1.50e-9, 0.0, 3.3, 0.0, 2.6],
            [1.90e-9, 0.0, 0.0, 3.3, 0.5],
            [2.10e-9, 3.3, 0.0, 0.0, 0.0],
        ],
    )
    cmd = [sys.executable, str(SCRIPT), str(raw), "--table", "v(clk)", "0", "3", "v(xd.lo)", "v(xd.hi)", "v(xd.mid)"]
    out = subprocess.check_output(cmd, text=True).splitlines()
    assert out == [
        "t_ns\tlo\thi\tmid",
        "1.00\t0\t1\tX",
        "2.00\t1\t0\t1",
    ]


@pytest.mark.parametrize(
    ("query_ns", "expected_t", "expected_v"),
    [
        ("-5.0", "1.000", "1.000"),  # before first timestamp
        ("0.5", "1.000", "1.000"),   # before first timestamp (duplicate at t=1.0 -> first index)
        ("1.0", "1.000", "1.000"),   # exact duplicate start -> first index
        ("1.5", "1.000", "1.000"),   # equidistant tie between 1.0 (dup) and 2.0 -> first index of 1.0
        ("1.6", "2.000", "2.100"),   # closer to 2.0 (dup) -> first index of 2.0
        ("2.0", "2.000", "2.100"),   # exact duplicate middle -> first index
        ("3.0", "2.000", "2.100"),   # equidistant tie between 2.0 (dup) and 4.0 (dup) -> first index of 2.0
        ("3.1", "4.000", "4.100"),   # closer to 4.0 (dup) -> first index of 4.0
        ("9.0", "4.000", "4.100"),   # after last timestamp (dup at t=4.0 -> first index of 4.0)
    ],
)
def test_at_nearest_boundaries_ties_and_duplicates(tmp_path, query_ns, expected_t, expected_v):
    raw = tmp_path / "at.raw"
    _write_raw(
        raw,
        ["time", "v(x)"],
        [
            [1.0e-9, 1.0],
            [1.0e-9, 1.5],
            [2.0e-9, 2.1],
            [2.0e-9, 2.9],
            [4.0e-9, 4.1],
            [4.0e-9, 4.9],
        ],
    )
    cmd = [sys.executable, str(SCRIPT), str(raw), "--at", query_ns, "v(x)"]
    out = subprocess.check_output(cmd, text=True).splitlines()
    assert out == [f"t = {expected_t} ns", f"v(x)\t{expected_v}"]


@pytest.mark.parametrize(("query_ns", "rows"), [
    ("1000", [(0.0, 1.5), (1e-9, 0.0), (1.00000000000001e-9, 3.3), (3e-6, 2.5)]),
    ("1e17", [(1e-9, 0.0), (2e-9, 3.3)]),
])
def test_at_first_sample_with_same_rounded_distance(tmp_path, query_ns, rows):
    raw = tmp_path / "rounded.raw"
    _write_raw(raw, ["time", "v(q)"], rows)
    cmd = [sys.executable, str(SCRIPT), str(raw), "--at", query_ns, "v(q)"]
    assert subprocess.check_output(cmd, text=True).splitlines() == ["t = 1.000 ns", "v(q)\t0.000"]


@pytest.mark.parametrize(
    "times",
    [
        [],
        [2.0],
        [2.0, 2.0, 2.0],
        [1.0, 1.0, 2.0, 2.0, 4.0, 4.0],
        [0.0, 3.0, 1.0, 4.0],
        [0.0, float("nan"), 2.0, 4.0],
        [float("-inf"), 1.0, 2.0],
        [1.0, 2.0, float("inf")],
    ],
)
def test_last_at_or_before_matches_linear(times):
    targets = (-1.0, 0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, float("nan"), float("inf"), float("-inf"))
    for target in targets:
        assert trace_raw._last_at_or_before(times, target) == _linear_last_at_or_before(times, target)


@pytest.mark.parametrize(
    "times",
    [
        [2.0],
        [2.0, 2.0, 2.0],
        [1.0, 1.0, 2.0, 2.0, 4.0, 4.0],
        [0.0, 3.0, 1.0, 4.0],
        [0.0, float("nan"), 2.0, 4.0],
        [float("-inf"), 1.0, 2.0],
        [1.0, 2.0, float("inf")],
    ],
)
def test_nearest_index_matches_linear(times):
    targets = (-1.0, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0, float("nan"), float("inf"), float("-inf"))
    for target in targets:
        expected = _linear_nearest_index(times, target)
        got = trace_raw._nearest_index(times, target)
        assert got == expected


def test_unordered_timestamps_fallback_cli(tmp_path):
    raw = tmp_path / "unordered.raw"
    _write_raw(
        raw,
        ["time", "v(clk)", "v(d)"],
        [
            [0.0e-9, 0.0, 0.0],
            [2.0e-9, 3.3, 3.3],
            [0.5e-9, 0.0, 3.3],
            [3.0e-9, 3.3, 0.0],
        ],
    )
    cmd = [sys.executable, str(SCRIPT), str(raw)]
    at_out = subprocess.check_output([*cmd, "--at", "0.6", "v(d)"], text=True).splitlines()
    assert at_out == ["t = 0.500 ns", "v(d)\t3.300"]
    # Rising edge between t=0.0 (0 V) and t=2.0 (3.3 V) is at te=1.00 ns; te - 0.15 = 0.85 ns.
    # Linear max index with t[i] <= 0.85 is index 2 (t = 0.5 ns, v(d) = 3.3 -> 1).
    # Second rising edge between t=0.5 (0 V) and t=3.0 (3.3 V) is at te=1.75 ns; te - 0.15 = 1.60 ns -> index 2 (1).
    table_out = subprocess.check_output([*cmd, "--table", "v(clk)", "0", "3", "v(d)"], text=True).splitlines()
    assert table_out == ["t_ns\td", "1.00\t1", "1.75\t1"]

