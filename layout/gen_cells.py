#!/usr/bin/env python3
"""Generate the loop-block cells (layout/cells/*.py); write or check layout/cells.provenance.json.

    layout/gen_cells.py [--out layout/build/cells] [--blocks a,b] [--write | --check]

Needs the `klayout` Python module, `klt`, and an IHP-SG13G2 PDK that klt can resolve
(~/share/pdk/ihp-sg13g2). --write rewrites the provenance file; --check regenerates and exits 1
if any cell's geometry digest, area, unit count or netlist hash differs from the committed file,
or if a declared routed cell's fresh routing record is not complete (cells/routing_contract.py).
"""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import klayout.db as db  # noqa: E402
from cells import common, prescaler  # noqa: E402
from cells.routing_contract import TABLE, records_by_cell, routing_problems  # noqa: E402


def _table_block(cell, subckt, netlist, route):
    return lambda out_dir: common.build_block(cell, subckt, os.path.join(common.ROOT, netlist),
                                              out_dir, route=route)


# Order matters: it fixes the order of cells in layout/cells.provenance.json.
# prescaler keeps its own module (input_first placement of the tank-loading INP/INN group).
BLOCKS = {prescaler.CELL: prescaler.generate}
BLOCKS.update({c: _table_block(c, s, n, r) for c, s, n, r in TABLE})
PROV = os.path.join(common.ROOT, "layout", "cells.provenance.json")


def klt_version():
    """`klt --version` of the klt this run drives ($KLT_CMD or `klt`); a failed probe is reported, not hidden."""
    try:
        p = subprocess.run(common.klt_cmd() + ["--version"], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        return f"unknown (version probe failed: {e})"
    v = p.stdout.strip()
    if p.returncode != 0 or not v:
        return f"unknown (version probe exit {p.returncode}: {(p.stderr.strip() or 'no output')[:120]})"
    return v


def pdk_identity():
    """Report the install root and version selected by the generator's PDK resolver."""
    try:
        p = subprocess.run(
            common.klt_cmd() + ["pdk", "find", "--pdk", common.PDK, "--format", "json"],
            capture_output=True, text=True, check=True, timeout=30,
        )
        info = json.loads(p.stdout)
        if not isinstance(info, dict) or not info.get("root"):
            raise ValueError("missing root in resolver output")
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return f"{common.PDK} (identity unknown: klt pdk find failed: {e})"
    version = info.get("version") or info.get("commit") or "version unknown"
    return f"{common.PDK} at {info['root']} ({version})"


def _klt_known(version):
    return isinstance(version, str) and bool(version.strip()) and not version.strip().startswith("unknown")


def toolchain_note(recorded, running):
    """Describe the klt builds when comparing geometry."""
    if not (_klt_known(recorded) and _klt_known(running)):
        return f"klt versions not comparable (recorded: {recorded or 'unknown'}; running: {running})"
    if recorded != running:
        return f"klt differs: recorded {recorded}, running {running}; compare with the recorded build via KLT_CMD"
    return f"same klt build ({running})"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(common.ROOT, "layout/build/cells"))
    ap.add_argument("--blocks", default=",".join(BLOCKS))
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    if a.check:
        with open(PROV) as f:
            old = json.load(f)
        raw_rec = old.get("klt")
        rec_klt = raw_rec.strip() if isinstance(raw_rec, str) and raw_rec.strip() else "unknown"
        klt_v = klt_version()
        print(f"gen_cells: recorded klt: {rec_klt}; running klt: {klt_v}; PDK: {pdk_identity()}", flush=True)
        note = toolchain_note(rec_klt, klt_v)

    recs = []
    bad = False
    for name in a.blocks.split(","):
        r = BLOCKS[name](out)
        if a.check and (not isinstance(r, dict) or r.get("cell") != name):
            print(f"gen_cells: MISMATCH {name}.cell: generator returned no matching cell record")
            bad = True
            continue
        if r["status"] != "undrawn":
            ly = db.Layout()
            ly.read(os.path.join(out, name + ".gds"))
            r["geometry_sha256"] = common.digest(ly, ly.cell(name))
            r["gds"] = f"layout/build/cells/{name}.gds"
        else:
            r["geometry_sha256"] = None
        r["generator"] = f"python layout/gen_cells.py --blocks {name}"
        recs.append(r)
        routing = r.get("routing")
        route_s = f", routing {routing.get('status', 'unknown')}" if isinstance(routing, dict) else ""
        print(f"gen_cells: {name}: {r['status']}: {r['device_units']} units drawn, {len(r['undrawn_devices'])} undrawn, {r['area_um2']} um2, "
              f"{len(r['port_labels'])}/{len(r['ports'])} ports labelled{route_s}"
              + (f" (UNLABELLED: {r['ports_unlabelled']})" if r["ports_unlabelled"] else ""))
    if a.write:
        doc = {"schema": 1, "klt": klt_version(), "pdk": common.PDK,
               "command": ".venv/bin/python layout/gen_cells.py --write", "cells": recs}
        with open(PROV, "w") as f:
            json.dump(doc, f, indent=1, sort_keys=True)
            f.write("\n")
        print(f"gen_cells: wrote {PROV}")
    elif a.check:
        recorded = records_by_cell(old["cells"])
        for r in recs:
            o = recorded.get(r["cell"])
            for k in ("geometry_sha256", "area_um2", "netlist_sha256", "device_units"):
                if o is None or o[k] != r[k]:
                    detail = f" ({note})" if k in ("geometry_sha256", "area_um2") else ""
                    print(f"gen_cells: MISMATCH {r['cell']}.{k}: recorded {o and o[k]}, current {r[k]}{detail}")
                    bad = True
        # A declared routed cell's fresh record must be complete (#350): the recorded file passing
        # cannot mask a partial fresh route whose compared fields all still match.
        for p in routing_problems(recs, a.blocks.split(",")):
            print(f"gen_cells: ROUTING {p}")
            bad = True
        sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
