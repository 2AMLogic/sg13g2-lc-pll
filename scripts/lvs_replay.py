"""Replay the tracked integrated-stream LVS reports from their request directories."""

import argparse
import fcntl
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from lvs_fresh_check import names_stream, read_envelope

ROOT = Path(__file__).resolve().parents[1]
LVS = ROOT / "layout/lvs"
DEFAULT_DECK = (
    ROOT / "layout/build/pdk/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs"
)


def comparisons():
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "layout/lvs"], cwd=ROOT
    )
    tracked = {ROOT / os.fsdecode(name) for name in files.split(b"\0") if name}
    pairs = []
    for request in sorted(tracked):
        if request.parent.parent == LVS / "cells" and (
            request.name == "request.json" or request.match("request.*.json")
        ):
            suffix = request.stem.removeprefix("request")
            report = request.with_name(f"{request.parent.name}{suffix}.lvs.json")
            pairs.append((request, report))
    pairs.extend(
        [
            (LVS / "request.runset.json", LVS / "top.lvs.json"),
            (LVS / "request.runset.subckt.json", LVS / "top.subckt.lvs.json"),
        ]
    )
    reports = {p for p in tracked if p.name.endswith(".lvs.json")}
    planned = {report for _, report in pairs}
    if planned != reports:
        paths = ", ".join(str(p.relative_to(ROOT)) for p in sorted(reports ^ planned))
        sys.exit(f"lvs-replay: request/report inventory differs at {paths}")
    return pairs


def executable(value):
    # Resolve caller-relative executables before changing to the request directory.
    return os.path.abspath(value) if os.sep in value else value


def run_klt(command, directory, accepted):
    result = subprocess.run(command, cwd=directory, stdout=subprocess.PIPE, check=False)
    if result.returncode not in accepted:
        sys.stderr.buffer.write(result.stdout)
        sys.exit(
            f"lvs-replay: {directory.relative_to(ROOT)}: {shlex.join(command)} exited {result.returncode}"
        )
    return result.returncode


def validate(staged, report, spec, rc, digest):
    envelope = read_envelope(staged)
    if (
        not isinstance(envelope, dict)
        or envelope.get("status") != {0: "match", 3: "mismatch"}[rc]
    ):
        sys.exit(
            f"lvs-replay: {report.name} has no comparison verdict consistent with exit {rc}"
        )
    if (
        envelope.get("engine") != spec.get("engine", "klayout")
        or envelope.get("top") != spec["layout"]["top"]
    ):
        sys.exit(
            f"lvs-replay: {report.name} does not describe the requested engine and top cell"
        )
    if not names_stream(envelope.get("layout"), report, ROOT):
        sys.exit(f"lvs-replay: {report.name} does not name layout/top.gds")
    environment = envelope.get("environment")
    if not isinstance(environment, dict) or environment.get("layout_sha256") != digest:
        sys.exit(f"lvs-replay: {report.name} does not pin the shipped stream {digest}")
    counts = envelope.get("counts")
    for kind in ("devices", "nets", "pins"):
        row = counts.get(kind) if isinstance(counts, dict) else None
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), Decimal) and row[key] >= 0
            for key in ("layout", "reference", "matched")
        ):
            sys.exit(f"lvs-replay: {report.name} has invalid {kind} counts")
    return envelope["status"]


@dataclass(frozen=True)
class StagedReport:
    path: Path
    destination: Path
    tool: str
    request_dir: Path


def publish(outputs, stream, digest):
    lock = os.open(LVS, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # Inputs may have changed during later comparisons or while waiting for the lock.
        for output in outputs:
            run_klt(
                [output.tool, "lvs", "--check", str(output.path)],
                output.request_dir,
                (0,),
            )
        if hashlib.sha256(stream.read_bytes()).hexdigest() != digest:
            sys.exit("lvs-replay: layout/top.gds changed during the replay")
        with ExitStack() as rollback:
            for output in outputs:
                report = output.destination
                previous = output.path.with_suffix(".previous")
                if report.exists():
                    os.link(report, previous)
                    rollback.callback(previous.replace, report)
                else:
                    rollback.callback(report.unlink, missing_ok=True)
                output.path.replace(report)
            rollback.pop_all()
    finally:
        os.close(lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="list comparisons and final paths"
    )
    parser.add_argument(
        "--cell-klt", type=executable, default="klt", help="per-cell klt executable"
    )
    parser.add_argument(
        "--top-klt", type=executable, default="klt", help="top-level klt executable"
    )
    parser.add_argument(
        "--deck-file", type=Path, default=DEFAULT_DECK, help="native sg13g2.lvs runset"
    )
    args = parser.parse_args()
    plan = []
    for request, report in comparisons():
        spec = json.loads(request.read_bytes())
        tool = args.top_klt if request.parent == LVS else args.cell_klt
        command = [tool, "lvs", request.name]
        if spec.get("engine") == "klayout-runset":
            # Keep layout/build/pdk in the envelope when it is a symlink to a host install.
            command.extend(
                ["--deck-file", os.path.relpath(args.deck_file, request.parent)]
            )
        command.extend(["--format", "json", "-o"])
        if args.dry_run:
            directory = shlex.quote(str(request.parent.relative_to(ROOT)))
            print(f"(cd {directory} && {shlex.join([*command, report.name])})")
        plan.append((request, report, spec, command))
    if args.dry_run:
        return

    stream = ROOT / "layout/top.gds"
    digest = hashlib.sha256(stream.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(
        prefix=".lvs-replay-", dir=stream.parent
    ) as scratch:
        outputs = []
        for request, report, spec, command in plan:
            staged = Path(scratch) / report.relative_to(LVS)
            staged.parent.mkdir(parents=True, exist_ok=True)
            print(f"Replaying {request.relative_to(ROOT)}", flush=True)
            rc = run_klt([*command, str(staged)], request.parent, (0, 3))
            status = validate(staged, report, spec, rc, digest)
            print(f"{report.relative_to(ROOT)}: {status}", flush=True)
            outputs.append(StagedReport(staged, report, command[0], request.parent))
        publish(outputs, stream, digest)
    print(f"Refreshed {len(outputs)} LVS reports for {digest}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"lvs-replay: {error}")
