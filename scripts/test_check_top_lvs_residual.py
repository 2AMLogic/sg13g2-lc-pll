"""PDK-free checks for the inputs check_top_lvs_residual.py accepts, over a stub klt."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import check_top_lvs_residual as residual

ROOT = Path(__file__).resolve().parents[1]
DECK = "build/pdk/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs"
RUNSET = b"# the runset the committed report records\n"
REQUESTS = ("request.runset.json", "request.runset.subckt.json")

# Answers `klt lvs --check` from the files on disk, with the real exit codes: 3 for a changed
# input, 4 for a runset that is not at its recorded path. A comparison returns the envelope
# prepared for the exact scratch reference it was given, and logs the runset it was given.
STUB = """#!/usr/bin/env python3
import hashlib, json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
assert args[0] == "lvs"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


if args[1] == "--check":
    report = json.loads(Path(args[2]).read_text())
    checks = [
        {"field": f"environment.{side}_sha256",
         "match": sha256(path) == report["environment"][f"{side}_sha256"]}
        for side, path in (("layout", "../top.gds"), ("reference", report["reference"]))
    ]
    runset = report["provenance"]["runset"]
    found = Path(runset["deck_file"]).is_file()
    same = found and "sha256:" + sha256(runset["deck_file"]) == runset["content_hash"]
    drifted = not all(c["match"] for c in checks) or (found and not same)
    checks.append({"field": "provenance.runset.content_hash", "match": same})
    print(json.dumps({"checks": checks}))
    sys.exit(3 if drifted else 0 if found else 4)

request = json.loads(Path(args[1]).read_text())
with (HERE / "comparisons").open("a") as log:
    log.write(args[args.index("--deck-file") + 1] + "\\n")
# An answer is prepared per scratch reference, or per stream and reference where the stream
# itself is what the comparison varies.
reference = sha256(request["reference"]["netlist"])
by_stream = HERE / "canned" / (sha256(request["layout"]["file"]) + "-" + reference)
sys.stdout.write((by_stream if by_stream.is_file() else HERE / "canned" / reference).read_text())
sys.exit(3)
"""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def envelope(matched_nets, mismatches):
    row = {"layout": 3, "reference": 3}
    return {
        "status": "mismatch",
        "counts": {
            "devices": {**row, "matched": 3},
            "nets": {**row, "matched": matched_nets},
            "pins": {"layout": 5, "reference": 3, "matched": 3},
        },
        "mismatches": [
            {"severity": "error", "description": "", "net": None, "device": None, **m}
            for m in mismatches
        ],
    }


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "scripts").mkdir()
    for name in ("check_top_lvs_residual.py", "lvs_replay.py", "lvs_fresh_check.py"):
        shutil.copy(ROOT / "scripts" / name, tmp_path / "scripts")
    manifest = tmp_path / ".fetched/sg13g2-vco/layout/vco_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"resistor_sizing": {"lengths_um": {"RTE": 7.468, "RRE": 15.206}}})
    )
    lvs = tmp_path / "layout/lvs"
    lvs.mkdir(parents=True)
    (tmp_path / "layout/top.gds").write_bytes(b"stream")
    (tmp_path / "layout/top_text_scope.gds").write_bytes(b"scope")
    (tmp_path / "layout/still_leaking.gds").write_bytes(b"leaking")
    reference = f"{residual.L1[0]}w=1\n{residual.CP[0]}VCP cp\n"
    (lvs / "top.reference.spice").write_text(reference)
    cards = {"RTE": {"l": "7.47u"}, "RRE": {"l": "15.205u"}}
    for name in REQUESTS:
        (lvs / name).write_text(
            json.dumps(
                {
                    "layout": {"file": "../top.gds"},
                    "reference": {
                        "netlist": "top.reference.spice",
                        "ideal_passives": {"vco": cards},
                    },
                }
            )
        )
    committed = envelope(
        0,
        [
            {"category": category, category.split(".")[0]: {"reference": name}}
            for category, name in residual.COMMITTED_ERRORS
        ],
    )
    committed["reference"] = "top.reference.spice"
    committed["environment"] = {
        "layout_sha256": sha256(b"stream"),
        "reference_sha256": sha256(reference.encode()),
    }
    committed["provenance"] = {
        "runset": {"deck_file": f"../{DECK}", "content_hash": f"sha256:{sha256(RUNSET)}"}
    }
    (lvs / "top.subckt.lvs.json").write_text(json.dumps(committed))

    canned = tmp_path / "canned"
    canned.mkdir()
    l1 = reference.replace(*residual.L1)
    ports = [
        {"category": category, "net": {"layout": layout, "reference": name}}
        for category, layout, name in residual.PORT_ERRORS
    ]
    (canned / sha256(l1.encode())).write_text(json.dumps(envelope(3, ports)))
    unmatched = [{"category": "net.unmatched", "net": {"layout": "UP", "reference": "DN"}}]
    (canned / sha256(l1.replace(*residual.CP).encode())).write_text(
        json.dumps(envelope(1, unmatched))
    )
    # The same reference on the stream without its sub-cells' net-naming texts, and on one that
    # still leaks a sub-cell pin text into a top-level port name.
    vco = [{"category": category, "net": {"layout": layout, "reference": name}}
           for category, layout, name in residual.VCO_PORT_ERRORS]
    (canned / f"{sha256(b'scope')}-{sha256(l1.encode())}").write_text(json.dumps(envelope(3, vco)))
    (canned / f"{sha256(b'leaking')}-{sha256(l1.encode())}").write_text(json.dumps(envelope(3, ports)))
    (tmp_path / "comparisons").touch()
    (tmp_path / "klt").write_text(STUB)
    (tmp_path / "klt").chmod(0o755)
    return tmp_path


def place(path, content):
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    return path


def run(tree, *flags, cwd=None):
    return subprocess.run(
        [sys.executable, tree / "scripts/check_top_lvs_residual.py", "--klt", tree / "klt", *flags],
        cwd=cwd or tree,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("relocated", [False, True])
def test_recorded_runset_passes_wherever_it_is_installed(tree, relocated):
    if relocated:
        # A clean checkout: nothing at the path the committed report recorded.
        deck = place(tree / "elsewhere/sg13g2.lvs", RUNSET)
        result = run(tree, "--deck-file", deck)
    else:
        deck = place(tree / "layout" / DECK, RUNSET)
        result = run(tree)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("PASS ") == 4
    assert (tree / "comparisons").read_text().splitlines() == [str(deck.resolve())] * 2


@pytest.mark.parametrize("relative", [False, True])
def test_top_text_stream_leaves_only_the_vco_inductor_text(tree, relative):
    place(tree / "layout" / DECK, RUNSET)
    stream = tree / "layout/top_text_scope.gds"
    # klt runs in a scratch directory; a relative path is the caller's, not klt's.
    result = run(tree, "--top-text-stream", stream.name if relative else stream, cwd=stream.parent)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("PASS ") == 5
    assert (tree / "comparisons").read_text().splitlines() == [
        str((tree / "layout" / DECK).resolve())
    ] * 3


def test_top_text_stream_that_still_leaks_a_pin_text_fails(tree):
    place(tree / "layout" / DECK, RUNSET)
    result = run(tree, "--top-text-stream", tree / "layout/still_leaking.gds")
    assert result.returncode == 1
    assert "FAIL sub-cell texts out of the top-level names" in result.stdout
    assert result.stdout.count("PASS ") == 4


def test_missing_top_text_stream_is_refused_before_any_comparison(tree):
    place(tree / "layout" / DECK, RUNSET)
    result = run(tree, "--top-text-stream", "absent.gds")
    assert result.returncode != 0
    assert "absent.gds" in result.stderr and "Traceback" not in result.stderr
    assert (tree / "comparisons").read_text() == ""


def test_changed_runset_is_refused_before_any_comparison(tree):
    # The recorded runset is at its recorded path; the flag selects an edited copy.
    place(tree / "layout" / DECK, RUNSET)
    edited = RUNSET + b"# edited\n"
    result = run(tree, "--deck-file", place(tree / "elsewhere/sg13g2.lvs", edited))
    assert result.returncode != 0
    assert f"is sha256:{sha256(edited)}" in result.stderr
    assert f"records the runset sha256:{sha256(RUNSET)}" in result.stderr
    assert (tree / "comparisons").read_text() == ""


@pytest.mark.parametrize("name", REQUESTS)
def test_length_without_its_micrometre_suffix_fails(tree, name):
    place(tree / "layout" / DECK, RUNSET)
    request = json.loads((tree / "layout/lvs" / name).read_text())
    request["reference"]["ideal_passives"]["vco"]["RTE"]["l"] = "7.47"
    (tree / "layout/lvs" / name).write_text(json.dumps(request))
    result = run(tree)
    assert result.returncode == 1
    assert f"FAIL resistor lengths follow the pinned VCO manifest: {name}" in result.stdout
    assert result.stdout.count("PASS ") == 3
