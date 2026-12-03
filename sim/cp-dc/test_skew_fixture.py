"""PDK-free checks for the shared DC and Monte Carlo negative control."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NETLIST = (ROOT / "design/netlist/cp.spice").read_bytes()
GENERATOR = ROOT / "scripts/skew-cp-netlist.py"
XM1 = b"XM1 tail IBP VDD VDD sg13_hv_pmos w=3.8u"
XM2 = b"XM2 sw ICP tail VDD sg13_hv_pmos w=3.8u"
CONTINUED_WIDTH = b"\\" * 2 + b"\nw=4.0u"


def generate(tmp_path, netlist):
    source = tmp_path / "cp.spice"
    source.write_bytes(netlist)
    return subprocess.run(
        [sys.executable, GENERATOR, source], capture_output=True, check=False
    )


def test_only_the_two_pmos_widths_change(tmp_path):
    expected = NETLIST
    for device in (XM1, XM2):
        assert expected.count(device) == 1
        expected = expected.replace(device, device.replace(b"3.8u", b"4.6u"))
    result = generate(tmp_path, NETLIST)
    assert result.returncode == 0, result.stderr
    assert result.stdout == expected


@pytest.mark.parametrize("device", [XM1, XM2])
def test_rejects_changed_starting_width(tmp_path, device):
    result = generate(
        tmp_path, NETLIST.replace(device, device.replace(b"3.8u", b"4.0u"))
    )
    assert result.returncode != 0
    assert device.split()[0] in result.stderr
    assert not result.stdout


def test_similarly_named_leg_cannot_supply_the_edits(tmp_path):
    result = generate(
        tmp_path, NETLIST.replace(b".subckt cp_leg_p ", b".subckt cp_leg_p_aux ")
    )
    assert result.returncode != 0
    assert not result.stdout


@pytest.mark.parametrize("extra", [b" w=3.8u", b"\n" + XM1])
def test_rejects_ambiguous_edit(tmp_path, extra):
    result = generate(tmp_path, NETLIST.replace(XM1, XM1 + extra))
    assert result.returncode != 0
    assert b"XM1" in result.stderr
    assert not result.stdout


@pytest.mark.parametrize("device", [XM1, XM2])
@pytest.mark.parametrize(
    "override",
    [
        b" w = 4.0u",
        b"\n+ w=4.0u",
        b"\n* device parameters\n\n  +W\t= 4.0u",
        b"\n# comment\n+ w=4.0u",
        b" " + CONTINUED_WIDTH,
        b" $ device parameters " + CONTINUED_WIDTH,
        b" ; device parameters " + CONTINUED_WIDTH,
        b" // device parameters " + CONTINUED_WIDTH,
        b"\n# device parameters " + CONTINUED_WIDTH,
        b"\n// device parameters " + CONTINUED_WIDTH,
        b",w=4.0u",
    ],
)
def test_rejects_width_overrides(tmp_path, device, override):
    start = NETLIST.index(device)
    end = NETLIST.index(b"\n", start)
    result = generate(tmp_path, NETLIST[:end] + override + NETLIST[end:])
    assert result.returncode != 0
    assert device.split()[0] in result.stderr
    assert not result.stdout


@pytest.mark.parametrize("device", [XM1, XM2])
def test_rejects_target_joined_to_preceding_card(tmp_path, device):
    source = NETLIST.replace(device, b"// continued " + b"\\" * 2 + b"\n" + device)
    result = generate(tmp_path, source)
    assert result.returncode != 0
    assert not result.stdout


def test_preserves_spacing_comments_and_unrelated_continuations(tmp_path):
    source = NETLIST.replace(b"w=3.8u", b"W \t=  3.8u")
    source = source.replace(b"m=10\n", b"m=10 $ w=4.0u\n")
    source = source.replace(b"XSWO VOUT UPB", b"XSWO VOUT\n+ UPB")
    source = source.replace(b"XSWD VDUMP UP", b"XSWD VDUMP " + b"\\" * 2 + b"\nUP")
    source = source.replace(b"\n", b"\r\n")
    result = generate(tmp_path, source)
    assert result.returncode == 0, result.stderr
    assert result.stdout == source.replace(b"W \t=  3.8u", b"W \t=  4.6u", 2)
