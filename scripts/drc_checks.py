#!/usr/bin/env python3
"""DRC-check helpers for the local layout and DRC harnesses (extracted from their inline
heredocs, #504, so scripts/test-py-compile.sh covers them).

Subcommands (each check prints its PASS / FAIL lines and exits 1 on FAIL):
  include-hashes  <prov.json> <pdk_root>  every deck file in the include chain still hashes to
                                           the recorded sha256 (scripts/test-native-rule-categories.sh)
  include-ungated <prov.json>             the include chain carries no density / antenna / maximal
                                           rule file (scripts/test-native-rule-categories.sh)
  layout-premises <top.gds> <list.txt>    MIM (36/0) area under the MIM.gR maximum and no EdgeSeal
                                           boundary (39/4) in the stream (scripts/test-native-
                                           rule-categories.sh)
  strip-svaricap  <src.gds> <dst.gds>     delete every SVaricap text on TEXT_0 (63/0) from a copy of
                                           the stream and print how many went
                                           (scripts/test-drc-svaricap-liveness.sh)

Run as `python -I scripts/drc_checks.py <subcommand> ...`. The provenance checks need only the
stdlib; the two GDS subcommands need `klayout`.
"""
import hashlib
import json
import sys


def include_chain(prov_path):
    with open(prov_path) as fh:
        return json.load(fh)["include_chain"]


def cmd_include_hashes(prov_path, pdk_root):
    chain = include_chain(prov_path)
    drift = []
    for entry in chain:
        path = f"{pdk_root}/{entry['path']}"
        try:
            with open(path, "rb") as fh:
                got = "sha256:" + hashlib.sha256(fh.read()).hexdigest()
        except OSError as exc:
            drift.append(f"{entry['path']}: {exc}")
            continue
        if got != entry["content_hash"]:
            drift.append(f"{entry['path']}: {entry['content_hash']} -> {got}")
    if drift:
        print("FAIL deck include chain drifted from the recorded provenance:")
        for line in drift:
            print("  " + line)
        return 1
    print(f"PASS all {len(chain)} deck files match their recorded sha256")
    return 0


def cmd_include_ungated(prov_path):
    paths = [e["path"] for e in include_chain(prov_path)]
    gated = [p for p in paths if p.endswith(("density.drc", "antenna.drc", "sg13g2_maximal.drc"))]
    if gated:
        print(f"FAIL geometry-gated rule file(s) now in the include chain: {gated}")
        return 1
    print(f"PASS include chain ({len(paths)} files) carries no density/antenna/maximal rule file")
    return 0


def cmd_layout_premises(gds, list_path):
    import klayout.db as db
    with open(list_path) as fh:
        declared = {line.strip() for line in fh if line.strip()}
    ly = db.Layout(); ly.read(gds); dbu = ly.dbu
    def area_um2(layer, datatype):
        li = ly.find_layer(layer, datatype)
        if li is None:
            return 0.0
        r = db.Region(ly.top_cell().begin_shapes_rec(li)); r.merge()
        return r.area() * dbu * dbu
    MIM_GR_MAX = 174800.0          # rule_decks/sg13g2_tech_default.json, Mim_gR
    mim = area_um2(36, 0)          # mim_drw
    seal = area_um2(39, 4)         # edgeseal_bound
    fail = 0
    if mim >= MIM_GR_MAX:
        print(f"FAIL total MIM area {mim:.1f} um2 reaches the MIM.gR maximum {MIM_GR_MAX} um2: "
              "the deck would declare MIM.gR and the committed list is stale")
        fail += 1
    else:
        print(f"PASS total MIM area {mim:.1f} um2 is under the MIM.gR maximum {MIM_GR_MAX} um2")
    if seal > 0.0 or "Seal.l" in declared:
        print(f"FAIL EdgeSeal boundary (39/4) area {seal:.1f} um2: the deck would declare Seal.l")
        fail += 1
    else:
        print("PASS no EdgeSeal boundary (39/4) in the stream, so Seal.l stays undeclared")
    return 1 if fail else 0


def cmd_strip_svaricap(src, dst):
    import klayout.db as db
    ly = db.Layout()
    ly.read(src)
    idx = ly.layer(63, 0)
    removed = 0
    for cell in ly.each_cell():
        shapes = cell.shapes(idx)
        keep, drop = [], 0
        for sh in shapes.each():
            if sh.is_text() and sh.text_string == "SVaricap":
                drop += 1
            else:
                keep.append(sh.dup())
        if drop:
            shapes.clear()
            for sh in keep:
                shapes.insert(sh)
            removed += drop
    ly.write(dst)
    print(removed)
    return 0


COMMANDS = {"include-hashes": (cmd_include_hashes, 2), "include-ungated": (cmd_include_ungated, 1),
            "layout-premises": (cmd_layout_premises, 2), "strip-svaricap": (cmd_strip_svaricap, 2)}


def main(argv):
    if len(argv) < 2 or argv[1] not in COMMANDS or len(argv) - 2 != COMMANDS[argv[1]][1]:
        print(__doc__, file=sys.stderr)
        return 2
    return COMMANDS[argv[1]][0](*argv[2:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
