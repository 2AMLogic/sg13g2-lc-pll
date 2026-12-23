"""Check what the committed top-level LVS mismatch consists of (#37). Diagnostic, not item-4 evidence.

    python3 scripts/check_top_lvs_residual.py [--klt KLT] [--deck-file sg13g2.lvs]
        [--top-text-stream scratch.gds]

1. Both native top-level requests bind the VCO's model-less resistors at the pinned manifest's
   lengths on the 5 nm grid the VCO stream is drawn on.
2. The committed top.subckt.lvs.json has no error besides VCO.L1 and the three nets on it.
3. With L1's two winding terminals exchanged in a scratch reference, every device, net and pin
   pairs, and the runset's strict top-port check is what still fails. The runset orders those
   terminals by x position, so the mirrored spiral reads reversed however it is wired.
4. With the sub-cells' net-naming texts also gone from a scratch stream
   (--top-text-stream, scripts/top_text_scope_stream.py), the only port name left is the VCO's
   own inductor text: the runset flattens the layout, so a sub-cell's pin texts join the name of
   every top-level net they sit on.
5. Exchanging UP and DN at the charge pump in that scratch reference breaks nets again.

The scratch inputs are never committed and cannot grade item 4: a comparison with a changed
input is diagnostic only (operator ruling, 2AMLogic/klayout-tools#6914). Needs klt, the KLayout
binary, the PDK runset and .fetched/ (scripts/fetch-vco.sh), so CI does not run it.

--deck-file may be anywhere. It must be the runset the committed report records, by sha256, and
is refused before any comparison otherwise.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

from lvs_replay import DEFAULT_DECK, LVS, ROOT, executable

MANIFEST = ROOT / ".fetched/sg13g2-vco/layout/vco_manifest.json"
REQUEST = LVS / "request.runset.subckt.json"
REPORT = LVS / "top.subckt.lvs.json"
RUNSET_CHECK = "provenance.runset.content_hash"
GRID_UM = Decimal("0.005")
# A SPICE value with no scale suffix is in metres, so the suffix is part of the length.
MICROMETRES = re.compile(r"[0-9]+(\.[0-9]+)?u")

L1 = ("XL1 VDD OUTP VSS inductor ", "XL1 OUTP VDD VSS inductor ")
CP = ("XCP UP DN IREFCP ", "XCP DN UP IREFCP ")

COMMITTED_ERRORS = {
    ("device.property", "VCO.L1"),
    ("net.unmatched", "VSS"),
    ("net.unmatched", "VOP"),
    ("net.unmatched", "VDDV"),
}
PORT_ERRORS = {
    ("port.name_mismatch", "0,A0,A1,M0,M1,VSS", "VSS"),
    ("port.name_mismatch", "A2,M2,M3,VDD", "VDD"),
    ("port.name_mismatch", "IREF,IREFCP", "IREFCP"),
    ("port.name_mismatch", "IREF,IREFPS", "IREFPS"),
    ("port.name_mismatch", "LA,VDD,VDDV", "VDDV"),
}
# The one of the five that the top cell's own texts cannot cure: `LA` is the pinned VCO's
# inductor text, and the runset reads it as a net name (2AMLogic/sg13g2-vco#162).
VCO_PORT_ERRORS = {("port.name_mismatch", "LA,VDDV", "VDDV")}

failed = 0


def report(name, problem):
    global failed
    failed += bool(problem)
    print(f"FAIL {name}: {problem}" if problem else f"PASS {name}")


def errors(envelope):
    return [m for m in envelope["mismatches"] if m["severity"] == "error"]


def all_paired(envelope):
    # The layout carries extra internal pins as warnings, so pins count on the reference side.
    counts = envelope["counts"]
    return (
        all(
            counts[kind]["layout"] == counts[kind]["reference"] == counts[kind]["matched"] > 0
            for kind in ("devices", "nets")
        )
        and counts["pins"]["reference"] == counts["pins"]["matched"] > 0
    )


def bound_lengths():
    lengths = json.loads(MANIFEST.read_text())["resistor_sizing"]["lengths_um"]
    want = {
        name: (Decimal(str(um)) / GRID_UM).quantize(Decimal(1)) * GRID_UM
        for name, um in lengths.items()
    }
    for request in (LVS / "request.runset.json", REQUEST):
        bound = json.loads(request.read_text())["reference"]["ideal_passives"]["vco"]
        lengths = {name: str(card["l"]) for name, card in bound.items()}
        unscaled = {n: length for n, length in lengths.items() if not MICROMETRES.fullmatch(length)}
        if unscaled:
            return f"{request.name} binds {unscaled}, not micrometre lengths such as '7.47u'"
        got = {name: Decimal(length[:-1]) for name, length in lengths.items()}
        if got != want:
            return f"{request.name} binds {got}, the manifest gives {want}"
    return None


def unconfirmed_inputs(klt):
    """Name the inputs of the committed report that klt lvs --check does not confirm.

    --check takes no runset and reads it only at the recorded path, which a checkout without
    layout/build/pdk does not have. main() has already hashed the supplied runset against the
    same record, so that entry is left out here.
    """
    result = subprocess.run(
        [klt, "lvs", "--check", REPORT.name, "--format", "json"],
        cwd=LVS,
        stdout=subprocess.PIPE,
        check=False,
    )
    if result.returncode not in (0, 3, 4):
        sys.exit(f"top-lvs-residual: klt lvs --check exited {result.returncode}")
    return [
        check["field"]
        for check in json.loads(result.stdout)["checks"]
        if not check["match"] and check["field"] != RUNSET_CHECK
    ]


def compare(klt, deck, scratch, tag, edits, layout=None):
    """Run the committed request against a scratch reference with one-card edits applied, on the
    committed stream or on the scratch `layout`."""
    text = (LVS / "top.reference.spice").read_text()
    for old, new in edits:
        if text.count(old) != 1:
            sys.exit(f"top-lvs-residual: {old!r} is not on exactly one reference card")
        text = text.replace(old, new)
    request = json.loads(REQUEST.read_text())
    request["layout"]["file"] = str(layout or ROOT / "layout/top.gds")
    request["reference"]["netlist"] = f"{tag}.spice"
    (scratch / f"{tag}.spice").write_text(text)
    (scratch / f"{tag}.json").write_text(json.dumps(request))
    result = subprocess.run(
        [klt, "lvs", f"{tag}.json", "--deck-file", str(deck), "--format", "json"],
        cwd=scratch,
        stdout=subprocess.PIPE,
        check=False,
    )
    if result.returncode not in (0, 3):
        sys.exit(f"top-lvs-residual: {tag}: klt lvs exited {result.returncode}")
    return json.loads(result.stdout)


def all_paired_on(envelope, expected_ports):
    """None when every device, net and pin of `envelope` pairs and its errors are exactly
    `expected_ports`; otherwise what differs."""
    if not all_paired(envelope):
        return f"counts are {envelope['counts']}"
    got = {
        (m["category"], m["net"]["layout"], m["net"]["reference"])
        if m["net"]
        else (m["category"], m["description"])
        for m in errors(envelope)
    }
    return None if got == expected_ports else f"errors are {sorted(got)}"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--klt", type=executable, default="klt")
    parser.add_argument("--deck-file", type=Path, default=DEFAULT_DECK)
    parser.add_argument(
        "--top-text-stream",
        type=Path,
        help="a scratch copy of layout/top.gds without its sub-cells' net-naming texts "
        "(scripts/top_text_scope_stream.py); adds the fourth check",
    )
    args = parser.parse_args()

    committed = json.loads(REPORT.read_text())
    deck = args.deck_file.resolve()
    # klt runs in a scratch directory, so a caller-relative path must be resolved here.
    stream = args.top_text_stream and args.top_text_stream.resolve(strict=True)
    recorded = committed["provenance"]["runset"]["content_hash"]
    supplied = f"sha256:{hashlib.sha256(deck.read_bytes()).hexdigest()}"
    if supplied != recorded:
        sys.exit(
            f"top-lvs-residual: {deck} is {supplied}; {REPORT.name} records the runset {recorded}"
        )

    report("resistor lengths follow the pinned VCO manifest", bound_lengths())

    stale = unconfirmed_inputs(args.klt)
    got = {
        (m["category"], (m["device"] or m["net"])["reference"]) for m in errors(committed)
    }
    problem = f"klt lvs --check does not confirm {stale}" if stale else None
    if got != COMMITTED_ERRORS:
        problem = f"errors are {sorted(got)}"
    report("committed report fails on VCO.L1 alone", problem)

    with tempfile.TemporaryDirectory(prefix="top-lvs-") as name, ThreadPoolExecutor(3) as pool:
        scratch = Path(name)
        residual = pool.submit(compare, args.klt, deck, scratch, "l1", [L1])
        swapped = pool.submit(compare, args.klt, deck, scratch, "l1-updn", [L1, CP])
        scoped = (
            pool.submit(
                compare, args.klt, deck, scratch, "l1-top-text", [L1], layout=stream
            )
            if stream
            else None
        )
        residual, swapped = residual.result(), swapped.result()

    report(
        "L1 order removed: all pair, five port names remain",
        all_paired_on(residual, PORT_ERRORS),
    )

    if scoped is not None:
        report(
            "sub-cell texts out of the top-level names: all pair, only the VCO's inductor text remains",
            all_paired_on(scoped.result(), VCO_PORT_ERRORS),
        )

    broken = [m for m in errors(swapped) if m["category"] == "net.unmatched"]
    caught = swapped["status"] == "mismatch" and broken and not all_paired(swapped)
    report(
        "UP and DN exchanged at the charge pump is caught",
        None if caught else f"{swapped['status']}, counts {swapped['counts']}",
    )
    return failed > 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError as error:
        sys.exit(f"top-lvs-residual: {error}")
