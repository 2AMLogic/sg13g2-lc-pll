#!/usr/bin/env python3
"""Checks driven by scripts/test-layout-cells.sh (extracted from its inline heredocs, #450).

Subcommands (each prints PASS / FAIL / KNOWN-GAP lines and exits 1 on any FAIL):
  plan      <root>                      common.plan() / port_net_label_sites() unit checks (#415, #416)
  roundtrip <root> <cells_dir> <rt_dir> per-cell GDS round-trip digest check + negative control (#263, #379)
  labels    <root> <cells_dir> <neg_dir> per-cell port-label check + negative controls (#349, #416)
  routing   <root>                      committed routing record of every declared routed cell + doctored
                                        copies (#350); needs no klayout, so scripts/ci-harness.sh runs
                                        it on the PDK-free PR runner
  legs      <root>                      routing.finish() / plan() report a between-block leg no end
                                        pair could draw (#343); pure python, no klayout, PDK or klt
  hbt       <root>                      the planner on a bjt_array block: track grid, emitter plates as
                                        obstacles, the detour trunk, a terminal stubbed at a right angle
                                        and the per-rectangle spacing test (#665); pure python
  bands     <root>                      routing.banded_plan(): single-row arrays stacked in bands, shared
                                        tracks and risers, HBT columns, blocked-column refusal (#665);
                                        pure python
  endpoints <root> <scratch>            render turned endpoints with gen-compose and check metal clearance
  emitters  <root> <scratch>            join two emitters on a PDK-generated npn13G2v array
  fresh     <root> <scratch>            gen_cells.py --check and common.build_block on a stubbed klt (#350):
                                        a partial fresh routing record is refused, a placement-only
                                        compose exit 3 fails; needs klayout, no PDK or klt

Run as `python -I scripts/layout_cells_check.py <subcommand> ...`; every subcommand but `routing`
and `legs`/`hbt`/`bands` needs `klayout` (layout/cells/common.py imports it).
"""
import collections
import json
import os
import sys


def _setup(root, scripts=False):
    sys.path.insert(0, os.path.join(root, "layout"))
    if scripts:
        sys.path.insert(0, os.path.join(root, "scripts"))


def _provenance(root):
    with open(os.path.join(root, "layout/cells.provenance.json")) as f:
        return json.load(f)


def cmd_plan(root):
    _setup(root)
    from cells import common


    def hbt(path, base):
        return {"path": path, "model": "npn13G2v", "nets": ["vcc", base, "vee"],
                "params": {"nx": "1"}}

    fail = 0

    # Two units of one flavour on one split base: refused, naming the colliding id and the units.
    try:
        common.plan("blk", [hbt("xck1", "INP"), hbt("xck2", "INP"), hbt("xd1", "VB")],
                    hbt_split_bases=("INP",))
        print("FAIL plan: two units on one split base did not raise"); fail += 1
    except common.PlanError as e:
        msg = str(e)
        ok = "blk_hbt_npn13g2v_base_inp" in msg and "xck1" in msg and "xck2" in msg
        print(("PASS" if ok else "FAIL") + f" plan: two units on one split base raise: {msg}")
        fail += 0 if ok else 1

    # One unit per split base: still plans, ids unique, both singletons present.
    groups = common.plan("blk", [hbt("xck1", "INP"), hbt("xck2", "INN"), hbt("xd1", "VB")],
                         hbt_split_bases=("INP", "INN"))
    ids = [g["id"] for g in groups]
    ok = len(ids) == len(set(ids)) and {"blk_hbt_npn13g2v_base_inp", "blk_hbt_npn13g2v_base_inn"} <= set(ids)
    print(("PASS" if ok else "FAIL") + f" plan: one unit per split base plans {len(ids)} unique-id groups")
    fail += 0 if ok else 1

    # Nets differing only by case fold to one id: also refused.
    try:
        common.plan("blk", [hbt("xck1", "INP"), hbt("xck2", "inp"), hbt("xd1", "VB")],
                    hbt_split_bases=("INP", "inp"))
        print("FAIL plan: case-folded split bases did not raise"); fail += 1
    except common.PlanError as e:
        print(f"PASS plan: case-folded split bases raise: {e}")

    # Banded cells (#665): array_units draws a MOS group as single-row arrays of at most that
    # many units in netlist order and a resistor group as one array per unit; without it the
    # groups are the ones the placement-only cells are drawn from.
    def mos(i, model):
        return {"path": f"xg{i}.{model[-4]}", "model": model, "nets": [f"o{i}", f"i{i}", "VSS", "VSS"],
                "params": {"w": "2u", "l": "0.5u", "ng": "1", "m": "1"}}

    devs = [d for i in range(5) for d in (mos(i, "sg13_hv_nmos"), mos(i, "sg13_hv_pmos"))]
    devs += [{"path": f"xr{i}", "model": "rhigh", "nets": [f"a{i}", f"b{i}", "VSS"],
              "params": {"w": "0.5u", "l": "15.35u", "m": "1"}} for i in range(2)]
    whole = common.plan("blk", devs)
    split = common.plan("blk", devs, array_units=2)
    by_id = {g["id"]: g for g in split}
    units = lambda gs, gen: sorted(t["unit"] for g in gs if g["generator"] == gen for t in g["terminals"])
    ok = (sorted(g["id"] for g in whole) == ["blk_nfet_w2_l0p5", "blk_pfet_w2_l0p5", "blk_resrhigh_w0p5_l15p35"]
          and [g["params"]["rows"] for g in whole if g["generator"] == "mos_array"] == [1, 1]
          and len(by_id) == len(split) == 8
          and [by_id[f"blk_nfet_w2_l0p5_a0{k}"]["count"] for k in range(3)] == [2, 2, 1]
          and all(g["params"]["rows"] == 1 and g["params"]["cols"] == g["count"]
                  for g in split if g["generator"] == "mos_array")
          and [by_id[f"blk_resrhigh_w0p5_l15p35_a0{k}"]["params"]["num"] for k in range(2)] == [1, 1]
          and all(units(split, gen) == units(whole, gen) for gen in ("mos_array", "res_array"))
          and [by_id[f"blk_{f}_w2_l0p5_a01"]["seq"] for f in ("nfet", "pfet")] == [4, 5]
          and {t["port"] for t in by_id["blk_pfet_w2_l0p5_a02"]["terminals"]} == {"U0_D", "U0_G", "U0_S"})
    print(("PASS" if ok else "FAIL") + f" plan: array_units=2 draws 5+5 MOS units as {sum(g['generator'] == 'mos_array' for g in split)} "
          "single-row arrays in netlist order and each resistor as its own array; without it the groups are whole")
    fail += 0 if ok else 1

    # port_net_label_sites() unit check (#416): every SG13G2 metal terminal (8, 10, 30, 50, 67,
    # 126, 134) reported on drawing datatype 0 must resolve to metal text datatype 25, while a
    # port terminal on an unmapped layer (e.g. GatPoly 5/0) must raise PlanError loudly.
    metal_layers = (8, 10, 30, 50, 67, 126, 134)
    syn_groups = [{"id": "g0", "terminals": [
        {"port": f"P{la}", "net": f"N{la}", "unit": "u0"} for la in metal_layers
    ]}]
    syn_reports = {"g0": {"ports": [
        {"name": f"P{la}", "x_um": 1.0, "y_um": 2.0, "layer": {"layer": la, "datatype": 0}}
        for la in metal_layers
    ]}}
    syn_origins = {"g0": {"x": 10.0, "y": 20.0}}
    sites = common.port_net_label_sites(syn_groups, syn_reports, syn_origins)
    want_sites = {f"N{la}": (11.0, 22.0, la, 25) for la in metal_layers}
    if sites == want_sites:
        print("PASS port_net_label_sites: all 7 SG13G2 metal layers map drawing /0 -> text /25")
    else:
        print(f"FAIL port_net_label_sites: got {sites}, wanted {want_sites}"); fail += 1

    bad_groups = [{"id": "g_poly", "terminals": [{"port": "G0", "net": "IN", "unit": "u0"}]}]
    bad_reports = {"g_poly": {"ports": [
        {"name": "G0", "x_um": 0.0, "y_um": 0.0, "layer": {"layer": 5, "datatype": 0}}
    ]}}
    try:
        common.port_net_label_sites(bad_groups, bad_reports, {"g_poly": {"x": 0.0, "y": 0.0}})
        print("FAIL port_net_label_sites: unmapped layer 5/0 did not raise"); fail += 1
    except (common.PlanError, RuntimeError) as e:
        ok = "g_poly" in str(e) and "IN" in str(e) and "5/0" in str(e)
        print(("PASS" if ok else "FAIL") + f" port_net_label_sites: unmapped layer 5/0 raises: {e}")
        fail += 0 if ok else 1
    return 1 if fail else 0


def cmd_routing(root):
    """Committed routing evidence for every declared routed cell (#350), PDK-free: the file as
    committed must satisfy the contract, and a doctored copy of each defect must be refused."""
    _setup(root)
    from cells import routing_contract as contract

    prov = _provenance(root)
    fail = 0
    routed = contract.declared_routed()
    if not routed:
        print("FAIL routing: no cell is declared routed, so the check would be vacuous")
        return 1
    problems = contract.routing_problems(prov["cells"])
    if problems:
        for problem in problems:
            print(f"FAIL routing (committed): {problem}")
        return 1

    by_cell = contract.records_by_cell(prov["cells"])
    for cell in routed:
        routing = by_cell[cell]["routing"]
        print(f"PASS routing (committed) {cell}: status {routing['status']}, unrouted_nets {routing['unrouted_nets']}")
    placement_only = [cell for cell, _, _, route in contract.DECLARED if not route]
    carrying = [c for c in placement_only if c in by_cell and "routing" in by_cell[c]]
    print(f"PASS routing placement-only: {len(placement_only)} declared placement-only cells need no routing "
          f"record ({len(carrying)} carry one{': ' + ', '.join(carrying) if carrying else ''})")

    # Negative controls on doctored copies of the committed file, each through the call the committed
    # check makes: the status alone dropping to partial with the list left empty, a `routed` record
    # listing one unrouted net, the list removed, the whole routing record removed, and the cell's
    # record deleted. Each must be refused naming the cell; the committed file itself is untouched.
    victim = routed[0]
    victim_index = prov["cells"].index(by_cell[victim])

    def rec(doc):
        return doc["cells"][victim_index]
    cases = (
        ("partial-status", lambda doc: rec(doc)["routing"].update(status="partial"), "status"),
        ("unrouted-net", lambda doc: rec(doc)["routing"].update(unrouted_nets=["fixture_net"]), "unrouted_nets"),
        ("unrouted-list-missing", lambda doc: rec(doc)["routing"].pop("unrouted_nets"), "unrouted_nets"),
        ("status-missing", lambda doc: rec(doc)["routing"].pop("status"), "status"),
        ("routing-record-missing", lambda doc: rec(doc).pop("routing"), "no routing record"),
        ("cell-name-missing", lambda doc: rec(doc).pop("cell"), "no provenance record"),
        ("cell-record-missing", lambda doc: doc["cells"].remove(rec(doc)), "no provenance record"),
    )
    for label, doctor, expected in cases:
        doc = json.loads(json.dumps(prov))
        doctor(doc)
        problems = contract.routing_problems(doc["cells"])
        if len(problems) == 1 and victim in problems[0] and expected in problems[0]:
            print(f"PASS NEG routing {label}: {problems[0]}")
        else:
            print(f"FAIL NEG routing {label}: wanted one problem for {victim} mentioning {expected!r}, "
                  f"got {problems}"); fail += 1
    return 1 if fail else 0


def cmd_roundtrip(root, cells, rtdir):
    import klayout.db as db
    _setup(root, scripts=True)
    import cells.common as cc
    import layout_rt as rt

    prov = _provenance(root)
    os.makedirs(rtdir, exist_ok=True)
    fail = 0

    for rec in prov["cells"]:
        if rec["status"] == "undrawn":
            continue
        name = rec["cell"]
        gds = os.path.join(cells, name + ".gds")
        rtp = os.path.join(rtdir, name + ".rt.gds")
        want = rec["geometry_sha256"]
        trip = rt.RoundTrip(gds, rtp, name, want)
        result = trip.compare(cc.digest)
        if not result.order_changed:
            # No permutation to survive on this klayout: say so rather than banking a vacuous PASS.
            print(f"KNOWN-GAP {name}: the re-save did not permute the layer-index order, so this cell cannot discriminate the fix")
        elif not result.digest_survived:
            print(f"FAIL {name}: round-tripped digest {result.resaved_digest} != {result.original_digest}"); fail += 1
        elif trip.compare(rt.enum_digest).digest_survived:
            print(f"FAIL NEG {name}: the pre-#263 enumeration-order digest survived the re-save too, so this cell cannot discriminate the fix"); fail += 1
        else:
            print(f"PASS {name}: digest survives a KLayout re-save that moves the pre-#263 one")
        if not result.matches_record:
            print(f"FAIL {name}: digest {result.original_digest} != recorded {want}"); fail += 1

    # Negative control: a real geometry change must still move the digest. The box is placed clear of
    # the cell's bounding box so a merge with existing geometry cannot absorb it.
    rec = next(r for r in prov["cells"] if r["status"] == "drawn")
    name = rec["cell"]
    ly = rt.read(os.path.join(cells, name + ".gds"))
    b = ly.cell(name).bbox()
    ly.cell(name).shapes(ly.layer(8, 0)).insert(db.Box(b.right + 1000, b.top + 1000, b.right + 2000, b.top + 2000))
    ed = os.path.join(rtdir, name + ".edited.gds"); ly.write(ed)
    if rt.digest_of(ed, name, cc.digest) == rec["geometry_sha256"]:
        print(f"FAIL NEG {name}: an inserted shape did not move the digest"); fail += 1
    else:
        print(f"PASS NEG {name}: an inserted shape moves the digest")
    return 1 if fail else 0



def labels(gds, cell):
    """name -> [(layer, x_um, y_um)]: the cell's own labels only (PDK-authored sub-cells such as
    the sg13g2 HBT carry their own B/C/E text below instances). NOT a set of names: the contract
    is one label per port at the recorded site, and a set cannot see a second copy of the same
    string -- routed cells shipped two labels per port through exactly that blind spot (#349)."""
    import klayout.db as db
    ly = db.Layout(); ly.read(gds); c = ly.cell(cell)
    out = collections.defaultdict(list)
    for li in ly.layer_indexes():
        info = ly.get_info(li)
        for s in c.shapes(li).each():
            if s.is_text():
                d = s.dtext.trans.disp
                out[s.text_string].append((f"{info.layer}/{info.datatype}", round(d.x, 3), round(d.y, 3)))
    return out

# SG13G2 metal pin/net text layers read by sg13g2.lvs (layers_definitions.lvs +
# general_connections.lvs:57-63) and klt's curated sg13g2 EXTRACTION_DECK.metal_labels (#416).

METAL_TEXT_LAYERS = {f"{la}/25" for la in (8, 10, 30, 50, 67, 126, 134)}


def check(root, rec, gds):
    from cells import common
    ports = common.read_subckts(os.path.join(root, rec["netlist"]))[rec["subckt"]]["ports"]
    got = labels(gds, rec["cell"])
    counts = collections.Counter({n: len(v) for n, v in got.items()})
    extra = [l for l in got if l not in ports]
    missing = [p for p in ports if p not in got]
    allowed = set(rec["undrawn_only_ports"])
    dupes = sorted(f"{n} x{c}" for n, c in counts.items() if c > 1)
    # Every direct text shape on the cell -- and every recorded port_labels entry -- must sit on
    # an SG13G2 */25 metal text layer (#416: sg13g2.lvs ignores drawing */0 texts).
    bad_purpose = sorted(
        [f"{n}:{lay}" for n, v in got.items() for lay, _, _ in v if lay not in METAL_TEXT_LAYERS]
        + [f"recorded {p}:{site['layer']}" for p, site in rec.get("port_labels", {}).items()
           if site["layer"] not in METAL_TEXT_LAYERS])
    # Each stamped port's one label must sit on the layer and at the um site the provenance
    # recorded. The 0.002 um tolerance is 2 dbu: it absorbs float -> 1 nm-dbu quantisation on the
    # GDS round trip, while a foreign copy of the label sits um away or on a router label layer.
    misplaced = sorted(
        f"{p}:{lay},{x},{y} != recorded {site['layer']},{site['x_um']},{site['y_um']}"
        for p, site in rec.get("port_labels", {}).items()
        for lay, x, y in got.get(p, [])
        if lay != site["layer"] or abs(x - site["x_um"]) > 0.002 or abs(y - site["y_um"]) > 0.002)
    return ports, extra, missing, dupes, misplaced, bad_purpose, [m for m in missing if m not in allowed]


def cmd_labels(root, cells, neg):
    import klayout.db as db
    _setup(root)
    prov = _provenance(root)
    fail = 0

    for rec in prov["cells"]:
        if rec["status"] == "undrawn":
            print(f"KNOWN-GAP {rec['cell']}: no drawable device ({len(rec['undrawn_devices'])} undrawn); ports {rec['ports']} unlabelled")
            continue
        gds = os.path.join(cells, rec["cell"] + ".gds")
        ports, extra, missing, dupes, misplaced, bad_purpose, unexplained = check(root, rec, gds)
        if extra or dupes or misplaced or bad_purpose or unexplained:
            print(f"FAIL {rec['cell']}: labels not in subckt ports {extra}; duplicated labels {dupes}; "
                  f"labels off the recorded site {misplaced}; labels off */25 metal text purpose {bad_purpose}; "
                  f"ports missing without an undrawn-device reason {unexplained}"); fail += 1
        elif missing:
            print(f"KNOWN-GAP {rec['cell']}: ports {missing} reach only undrawn devices; {len(ports)-len(missing)}/{len(ports)} labelled and matching")
        else:
            print(f"PASS {rec['cell']}: {len(ports)} labels == {len(ports)} subckt ports (all on */25)")

    # Negative controls on a drawn, complete cell: a dropped label, a renamed label, a duplicated
    # label (a second copy of a valid port name -- the exact defect that shipped in #349, invisible
    # to a set-based check because the set of names is unchanged), and a port label moved from */25
    # to drawing purpose */0 (#416: invisible to sg13g2.lvs) are all detected.
    rec = next(r for r in prov["cells"] if r["status"] == "drawn")
    gds = os.path.join(cells, rec["cell"] + ".gds")
    os.makedirs(neg, exist_ok=True)
    for name, mutate in (("drop", lambda _ly, sh, _info, s: sh.erase(s)),
                         ("rename", lambda _ly, sh, _info, s: sh.replace(s, db.DText("BOGUS", s.dtext.trans))),
                         ("duplicate", lambda _ly, sh, _info, s: sh.insert(db.DText(s.text_string, s.dtext.trans)))):
        ly = db.Layout(); ly.read(gds); c = ly.cell(rec["cell"])
        for li in ly.layer_indexes():
            info = ly.get_info(li)
            done = False
            for s in list(c.shapes(li).each()):
                if s.is_text():
                    mutate(ly, c.shapes(li), info, s); done = True; break
            if done: break
        p = os.path.join(neg, name + ".gds"); ly.write(p)
        _, extra, _, dupes, misplaced, bad_purpose, unexplained = check(root, rec, p)
        if extra or dupes or misplaced or bad_purpose or unexplained:
            print(f"PASS NEG {name} label detected")
        else:
            print(f"FAIL NEG {name} label NOT detected"); fail += 1

    # Drawing-purpose (/0) negative control (#416): move one port label from <la>/25 to <la>/0 and
    # assert check() rejects it via bad_purpose even if port_labels also recorded <la>/0.
    ly = db.Layout(); ly.read(gds); c = ly.cell(rec["cell"])
    moved = None
    for li in ly.layer_indexes():
        info = ly.get_info(li)
        for s in list(c.shapes(li).each()):
            if s.is_text():
                txt, dtrans = s.text_string, s.dtext.trans
                moved = (txt, info.layer, info.datatype)
                c.shapes(li).erase(s)
                c.shapes(ly.layer(info.layer, 0)).insert(db.DText(txt, dtrans))
                break
        if moved is not None:
            break
    p_dt0 = os.path.join(neg, "drawing_dt0.gds"); ly.write(p_dt0)
    if moved is None or moved[2] != 25:
        print(f"FAIL NEG drawing_dt0: expected a source /25 port label to move to /0, got {moved}"); fail += 1
    else:
        _, _, _, _, misplaced, bad_purpose, _ = check(root, rec, p_dt0)
        forged_rec = dict(rec, port_labels=dict(rec["port_labels"],
                          **{moved[0]: dict(rec["port_labels"][moved[0]], layer=f"{moved[1]}/0")}))
        _, _, _, _, _, forged_bad_purpose, _ = check(root, forged_rec, p_dt0)
        if bad_purpose and misplaced and forged_bad_purpose:
            print(f"PASS NEG drawing_dt0 ({moved[0]} {moved[1]}/25 -> {moved[1]}/0) label detected")
        else:
            print(f"FAIL NEG drawing_dt0 not cleanly detected: bad_purpose={bad_purpose} "
                  f"misplaced={misplaced} forged_bad_purpose={forged_bad_purpose}"); fail += 1
    return 1 if fail else 0


def cmd_fresh(root, scratch):
    """The fresh-evidence half of #350 on a stubbed klt (klayout only, no PDK): gen_cells.py --check
    must refuse a partial fresh routing record even when every compared field matches the recorded
    file, and common.build_block must fail a placement-only compose that exits 3 while still
    recording a requested partial route."""
    import contextlib
    import copy
    import io
    from unittest import mock
    import klayout.db as db
    _setup(root)
    import cells.common as cc
    import gen_cells as gc
    from cells import routing_contract as contract

    os.makedirs(scratch, exist_ok=True)
    fail = 0
    routed = contract.declared_routed()
    if not routed:
        print("FAIL fresh: no cell is declared routed, so the check would be vacuous")
        return 1
    cell = routed[0]
    placement_only = "fixture_placement_only"

    def run(recs, mode):
        """gen_cells.main() with the generator table swapped for `recs`: (exit code, output)."""
        stubs = {name: (lambda out_dir, r=r: copy.deepcopy(r)) for name, r in recs.items()}
        out = io.StringIO()
        argv = ["gen_cells.py", "--out", scratch, "--blocks", ",".join(stubs), mode]
        with mock.patch.object(gc, "BLOCKS", stubs), mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(out):
            try:
                gc.main()
            except SystemExit as e:
                return e.code, out.getvalue()
        return 0, out.getvalue()

    # common.build_block on one stub resistor group: `klt gen` returns a canned report and
    # `klt gen-compose` a canned (exit code, report) plus a tiny composed GDS.
    group = {"id": "blk_res_rppd_w1_l1", "generator": "res_array", "klass": "rppd", "count": 2,
             "params": {"length_um": 1.0, "width_um": 1.0, "num": 2, "dummy": 0, "rows": 1, "flavor": "rppd"},
             "terminals": [{"port": "R0_A", "net": "A", "unit": "x.r0"}, {"port": "R0_B", "net": "B", "unit": "x.r0"},
                           {"port": "R1_A", "net": "B", "unit": "x.r1"}, {"port": "R1_B", "net": "A", "unit": "x.r1"},
                           {"port": "PIN", "net": "INPUT", "unit": "x.r2"}]}
    gen_report = {"bbox_um": {"x0": 0.0, "y0": 0.0, "x1": 9.0, "y1": 2.0}, "device_count": 2,
                  "ports": [{"name": n, "x_um": x, "y_um": 1.0, "direction_deg": 90,
                             "layer": {"layer": 67, "datatype": 0}}
                            for n, x in (("R0_A", 0.5), ("R0_B", 1.5), ("R1_A", 2.5), ("R1_B", 5.5), ("PIN", 8.5))]}

    def stub_klt(compose_rc, compose_rep):
        def klt(args, cwd):
            if args[0] == "gen":
                return 0, copy.deepcopy(gen_report)
            name = os.path.basename(args[1])[:-len(".compose.json")]
            ly = db.Layout()
            ly.create_cell(name).shapes(ly.layer(67, 0)).insert(db.Box(0, 0, 9000, 2000))
            ly.write(os.path.join(cwd, name + ".raw.gds"))
            return compose_rc, copy.deepcopy(compose_rep)
        return klt

    def compose(rc, b_routed):
        return rc, {"nets": [{"net": "A", "status": "routed", "routed": True},
                              {"net": "B", "status": "routed" if b_routed else "unrouted", "routed": b_routed}],
                    "unrouted_nets": [] if b_routed else ["B"]}

    def build(route, canned):
        """Run build_block on the stub resistor group and return its record or RuntimeError."""
        name = cell if route else placement_only
        nl = os.path.join(scratch, name + ".spice")
        with open(nl, "w") as f:
            f.write(".subckt blk A B INPUT\n.ends\n")
        with mock.patch.object(cc, "klt", stub_klt(*canned)), \
                mock.patch.object(cc, "read_subckts", lambda path: {"blk": {"ports": ["A", "B", "INPUT"]}}), \
                mock.patch.object(cc, "flatten", lambda *a, **k: []), \
                mock.patch.object(cc, "plan", lambda *a, **k: [copy.deepcopy(group)]):
            try:
                return cc.build_block(name, "blk", nl, scratch, route=route)
            except RuntimeError as e:
                return e

    plain_declaration = (placement_only, "blk", placement_only + ".spice", False)
    with mock.patch.object(contract, "DECLARED", (*contract.DECLARED, plain_declaration)), \
            mock.patch.object(gc, "PROV", os.path.join(scratch, "fresh.provenance.json")), \
            mock.patch.object(gc, "klt_version", lambda: "klt stub"), \
            mock.patch.object(gc, "pdk_identity", lambda: "pdk stub"):
        base = build(True, compose(0, True))
        plain = build(False, compose(0, True))
        if not isinstance(base, dict) or contract.record_problems(cell, base):
            print(f"FAIL fresh compose exit 0 on a requested route: got {base}")
            return 1
        if not isinstance(plain, dict) or "routing" in plain:
            print(f"FAIL fresh compose exit 0 on a placement-only request: got {plain}")
            return 1
        with open(os.path.join(scratch, cell + ".compose.json")) as f:
            requested = [n["net"] for n in json.load(f)["connectivity"]]
        if (base["routing"]["single_pin_nets"] != ["INPUT"] or "INPUT" in requested
                or "INPUT" not in base["port_labels"]):
            print("FAIL fresh single-pin port must be labelled, recorded and omitted from connectivity")
            return 1
        if (base["port_labels"]["A"]["x_um"], plain["port_labels"]["A"]["x_um"]) != (5.5, 0.5):
            print("FAIL fresh port A must use the clearest routed site and first placement-only site")
            return 1
        print("PASS fresh single-pin port and routed label clearance")
        code, out = run({cell: base, placement_only: plain}, "--write")
        if code != 0:
            print(f"FAIL fresh baseline --write exited {code}: {out.strip()}")
            return 1
        code, out = run({cell: base}, "--check")
        if code == 0 and "MISMATCH" not in out:
            print(f"PASS fresh {cell}: a complete fresh routing record against its recorded baseline exits 0")
        else:
            print(f"FAIL fresh {cell}: baseline --check exited {code}: {out.strip()}")
            return 1
        for label, routing in (("partial", {"status": "partial", "unrouted_nets": ["fixture_net"]}),
                               ("partial-empty-unrouted", {"status": "partial", "unrouted_nets": []}),
                               ("routed-with-unrouted-net", {"status": "routed", "unrouted_nets": ["fixture_net"]}),
                               ("routing-status-missing", {"unrouted_nets": []}),
                               ("routing-record-malformed", "invalid"),
                               ("routing-record-missing", None)):
            # Same GDS, area, netlist hash and unit count as the recorded cell: the routing rule alone
            # is left to fail the run.
            altered = base.copy()
            if routing is None:
                del altered["routing"]
            else:
                altered["routing"] = routing
            code, out = run({cell: altered}, "--check")
            if code == 1 and "MISMATCH" not in out and f"gen_cells: ROUTING {cell}" in out:
                print(f"PASS NEG fresh {label}: refused by the routing rule alone")
            else:
                print(f"FAIL NEG fresh {label}: exit {code}, output: {out.strip()}"); fail += 1
        unnamed = base.copy()
        del unnamed["cell"]
        for label, malformed in (("missing cell name", unnamed), ("missing record", None)):
            code, out = run({cell: malformed}, "--check")
            if code == 1 and f"gen_cells: ROUTING {cell}: no provenance record" in out:
                print(f"PASS NEG fresh {label}: check names {cell}")
            else:
                print(f"FAIL NEG fresh {label}: exit {code}, output: {out.strip()}")
                fail += 1
        code, out = run({placement_only: plain}, "--check")
        if code == 0:
            print(f"PASS fresh {placement_only}: a placement-only fresh record without routing exits 0")
        else:
            print(f"FAIL fresh {placement_only}: exit {code}, output: {out.strip()}"); fail += 1

        for rc, omit_unrouted in ((3, False), (0, True), (3, True)):
            _, report = compose(rc, True)
            if omit_unrouted:
                del report["unrouted_nets"]
            r = build(True, (rc, report))
            code, out = run({cell: r}, "--check")
            routing = r.get("routing", {}) if isinstance(r, dict) else {}
            label = f"compose exit {rc}, unrouted_nets {'missing' if omit_unrouted else 'empty'}"
            if (routing.get("status") == "partial" and routing.get("unrouted_nets") == report.get("unrouted_nets")
                    and code == 1 and "MISMATCH" not in out and f"gen_cells: ROUTING {cell}" in out):
                print(f"PASS NEG fresh {label}: all nets report routed, but the record is incomplete")
            else:
                print(f"FAIL NEG fresh {label}: got {routing}, exit {code}: {out.strip()}")
                fail += 1

    r = build(False, compose(3, False))
    if isinstance(r, RuntimeError) and placement_only in str(r) and "gen-compose" in str(r):
        print("PASS fresh compose exit 3 on a placement-only request fails, naming the cell")
    else:
        print(f"FAIL fresh compose exit 3 on a placement-only request did not fail: {r}"); fail += 1
    r = build(True, compose(3, False))
    if isinstance(r, dict) and r.get("routing", {}).get("status") == "partial" \
            and r["routing"].get("unrouted_nets") == ["B"] and contract.record_problems(cell, r):
        print("PASS fresh compose exit 3 on a requested route is recorded partial, and the record rule refuses it")
    else:
        print(f"FAIL fresh compose exit 3 on a requested route: got {r}"); fail += 1
    for label, canned in (("exit 2", compose(2, False)), ("error report", (0, {"error": {"message": "stub refusal"}}))):
        for route in (False, True):
            r = build(route, canned)
            kind = "requested route" if route else "placement-only request"
            if isinstance(r, RuntimeError):
                print(f"PASS fresh compose {label} on a {kind} fails (unchanged)")
            else:
                print(f"FAIL fresh compose {label} on a {kind} did not fail: {r}"); fail += 1
    return 1 if fail else 0


def cmd_legs(root):
    """The intra-cell planner's give-up path (#343): routing.finish() must return a (net, None)
    entry for every between-block leg no end pair could draw, so plan() names the net and
    build_block refuses the cell. Pure python; needs neither klayout nor a PDK."""
    _setup(root)
    from unittest import mock
    from cells import routing as R

    def pin(block, port, net, x):
        return {"block": block, "port": port, "net": net, "x": x, "y": 1.0, "dir": 90}

    blocks = {"w": R.Block("w", (0.0, 0.0, 4.0, 2.0), [pin("w", "P0", "N", 1.0), pin("w", "Q0", "M", 3.0)]),
              "e": R.Block("e", (10.0, 0.0, 14.0, 2.0), [pin("e", "P1", "N", 11.0), pin("e", "Q1", "M", 13.0)])}
    order, y_top = ["w", "e"], 2.0
    fail = 0

    conn, _, _ = R.channel_plan(blocks, y_top)
    ok = all(len(conn[n]["legs"]) == 1 and len(conn[n]["pins"]) == 2 for n in ("M", "N"))
    print(("PASS" if ok else "FAIL") + " legs: each channel net connects its two pins")
    fail += 0 if ok else 1
    # Move an unrelated terminal into N's vertical escape. The channel must
    # refuse the whole plan, including when the obstacle needs no leg itself.
    obstacle = dict(pin("obstacle", "P", "single", 1.0), y=2.0)
    blocked = dict(blocks, obstacle=R.Block("obstacle", (0, 1, 2, 3), [obstacle]))
    try:
        R.channel_plan(blocked, 3.0)
    except R.PlanError as exc:
        ok = "N: channel blocked" in str(exc)
    else:
        ok = False
    print(("PASS" if ok else "FAIL") + " NEG legs: a blocked escape refuses the channel plan")
    fail += 0 if ok else 1

    def model():
        """Pins on both planes, as plan() seeds them; returns the legs inter() plans."""
        metal, pins_of = R._Metal(), collections.defaultdict(list)
        for b in blocks.values():
            for p in b.pins:
                metal.add(R.H_ROLE, p["net"], [R._pad(p)])
                metal.add(R.V_ROLE, p["net"], [R._pad(p)])
                pins_of[p["net"]].append(p)
        return metal, R.inter(metal, blocks, order, pins_of, set())

    def undrawn(*a, **k):
        return None                      # every leg fails to draw

    metal, legs = model()
    out = R.finish(metal, blocks, order, legs, y_top)
    ok = len(out) == 2 and all(leg is not None for _, leg in out)
    print(("PASS" if ok else "FAIL") + f" legs: finish() draws both between-block legs: {len(out)} planned")
    fail += 0 if ok else 1

    metal, legs = model()
    with mock.patch.object(R, "_leg", undrawn):
        out = R.finish(metal, blocks, order, legs, y_top)
    ok = out == [("M", None), ("N", None)]
    print(("PASS" if ok else "FAIL") + f" NEG legs: finish() reports each leg it could not draw: {out}")
    fail += 0 if ok else 1

    conn, rejected, _ = R.plan(blocks, order, set(), y_top)
    ok = rejected == [] and all(conn[n]["legs"] for n in ("M", "N"))
    print(("PASS" if ok else "FAIL") + f" legs: plan() with both legs drawn rejects {rejected}")
    fail += 0 if ok else 1

    # plan() calls _cover() after finish(); with nothing drawn it would raise first, so it is
    # silenced here to observe the rejected list build_block acts on.
    with mock.patch.object(R, "_leg", undrawn), mock.patch.object(R, "_cover", lambda *a, **k: None):
        conn, rejected, _ = R.plan(blocks, order, set(), y_top)
    ok = rejected == ["M", "N"]
    print(("PASS" if ok else "FAIL") + f" NEG legs: plan() names the nets of the undrawn legs: {rejected}")
    fail += 0 if ok else 1

    # The legs the retry loop leaves undrawn are placed one at a time against the metal
    # drawn before each (#665). _resolve keeps finish()'s shape: a leg with room is a leg,
    # one without is a (net, None) entry next to the legs already drawn.
    def primed():
        """model() with finish()'s pair bookkeeping set up, as the retry loop leaves it."""
        metal, legs = model()
        for L in legs:
            L["pairs"], L["k"] = [(L["dep_opts"][0], L["arr_opts"][0])], 0
        return metal, {L["net"]: L for L in legs}
    metal, by_net = primed()
    first = R._place(metal, blocks, order, by_net["N"], *by_net["N"]["pairs"][0], [], y_top)
    by_net["N"]["leg"] = first
    out = R._resolve(metal, blocks, order, {id(first): by_net["N"]}, [by_net["M"]], y_top,
                     lambda p, rail: 0.0, lambda L: L["net"])
    ok = [n for n, _ in out] == ["N", "M"] and all(leg is not None for _, leg in out)
    print(("PASS" if ok else "FAIL") + f" legs: _resolve places the leg the first pass left, next to the drawn one: {len(out)} entries")
    fail += 0 if ok else 1
    metal, by_net = primed()
    first = R._place(metal, blocks, order, by_net["N"], *by_net["N"]["pairs"][0], [], y_top)
    by_net["N"]["leg"] = first
    with mock.patch.object(R, "_leg", undrawn):
        out = R._resolve(metal, blocks, order, {id(first): by_net["N"]}, [by_net["M"]], y_top,
                         lambda p, rail: 0.0, lambda L: L["net"])
    ok = out[-1] == ("M", None) and out[0][1] is first
    print(("PASS" if ok else "FAIL") + f" NEG legs: _resolve names the leg it cannot place: {out[-1]}")
    fail += 0 if ok else 1

    # A leg has more old pairs than the fallback can try. Once it refreshes,
    # the fresh pair must be tried in the following round.
    metal, by_net = primed()
    task = by_net["M"]
    dep, arr = task["pairs"][0]
    task["dep_opts"] = [R._End(dep.pin, [R._xy(dep.pin), (dep.x, dep.y + i)], "T")
                        for i in range(1, R.RESOLVE_ROUNDS * R.RESOLVE_PAIRS + 2)]
    task["pairs"] = [(old, arr) for old in task["dep_opts"]]
    fresh = R._End(dep.pin, [R._xy(dep.pin), (dep.x - 1, dep.y)], "T")
    result = {}
    with mock.patch.object(R, "_block_ends", side_effect=lambda *args: [fresh] if args[2] == "w" else [arr]), \
            mock.patch.object(R, "_place", side_effect=lambda *args: result if args[4] is fresh else None) as place:
        out = R._resolve(metal, blocks, order, {}, [task], y_top, lambda p, rail: 0.0, lambda L: L["net"])
    ok = out[0][1] is result and place.call_count == R.RESOLVE_PAIRS + 1
    print(("PASS" if ok else "FAIL") + " legs: refreshed pairs are tried before the remaining old pairs")
    fail += 0 if ok else 1

    # A drawn signal blocks a rail's east-facing stub. Both legs must be able
    # to start their candidate lists again after the signal is displaced.
    rail_w = dict(pin("w", "M0", "M", 1.0), dir=0)
    rail_e = dict(pin("e", "M1", "M", 11.0), dir=0)
    sig_w = dict(pin("w", "N0", "N", 1.85), y=-1.0)
    sig_e = dict(pin("e", "N1", "N", 14.0), y=-1.0)
    pads = [R._pad({"x": x, "y": 1.0}) for x in (1.85, 11.85)]
    rip_blocks = {
        "w": R.Block("w", (0.0, -2.0, 4.0, 2.0), [rail_w, sig_w]),
        "e": R.Block("e", (10.0, -2.0, 15.0, 2.0), [rail_e, sig_e]),
    }
    metal, pins_of = R._pin_model(rip_blocks)
    metal.add(R.H_ROLE, "pad", pads)
    rail, signal = R.inter(metal, rip_blocks, order, pins_of, {"M"})
    rail["pairs"], rail["k"] = [(rail["dep_opts"][0], rail["arr_opts"][0])], 0
    signal["pairs"] = [(d, a) for d in signal["dep_opts"] for a in signal["arr_opts"]]
    first = R._place(metal, rip_blocks, order, signal, *signal["pairs"][0], [], y_top)
    signal["leg"], signal["k"] = first, len(signal["pairs"])
    with mock.patch.object(R, "_block_ends", return_value=[]):
        out = R._resolve(metal, rip_blocks, order, {id(first): signal}, [rail], y_top,
                         lambda p, rail: 0.0, lambda L: L["net"])
    ok = (first is not None and id(first) not in metal.own
          and [n for n, _ in out] == ["M", "N"] and all(leg is not None for _, leg in out))
    print(("PASS" if ok else "FAIL") + " legs: rip-up retries the rail's and the displaced signal's pairs")
    fail += 0 if ok else 1

    # With device pads on Metal2 the rail still needs its facing stubs on Metal3.
    rip_blocks["w"].obstacles = [(R.H_ROLE, "pad", [pads[0]])]
    rip_blocks["e"].obstacles = [(R.H_ROLE, "pad", [pads[1]])]
    try:
        conn, rejected, _ = R.plan(rip_blocks, order, {"M"}, y_top)
        ok = rejected == [] and all(len(conn[n]["legs"]) == 1 for n in ("M", "N"))
    except R.PlanError:
        ok = False
    print(("PASS" if ok else "FAIL") + " legs: seeded Metal2 pads leave the Metal3 stubs available")
    fail += 0 if ok else 1

    # The signal blocks a rail stub, but even removing it cannot free the rail's rise.
    # Keep the signal routed and its rectangles registered for spacing and later rip-up.
    stuck = {"w": R.Block("w", (0, -2, 4, 2), [rail_w, dict(sig_w, x=2.2, y=1.0, dir=180)]),
             "e": R.Block("e", (10, -2, 15, 2), [rail_e, sig_e]),
             "far": R.Block("far", (30, 0, 34, 6), [])}
    stuck["e"].obstacles = [(R.H_ROLE, "pad", [pads[1]]), (R.V_ROLE, "wall", [(10.8, 4, 11.2, 4.4)])]
    metal, pins_of = R._pin_model(stuck)
    seed = metal.seed.copy()
    tasks = R.inter(metal, stuck, list(stuck), pins_of, {"M"})
    out = R.finish(metal, stuck, list(stuck), tasks, 6.0)
    signal = dict(out)["N"]
    ok = len(out) == 2 and ("M", None) in out and signal is not None and bool(metal.own.get(id(signal)))
    if ok:
        for plane, net, rects in metal.own[id(signal)]:
            ok &= all(any(o is r for o in metal.others(plane, "probe", r)) for r in rects)
        metal.rip(signal)
        ok &= {id(r) for rs in metal.rects.values() for r in rs} == metal.seed == seed
    print(("PASS" if ok else "FAIL") + " legs: a failed rail rip-up preserves the signal and its metal")
    fail += 0 if ok else 1

    # The fixed corridor exhausts the pairs, but an earlier east exit has a free
    # rise on a farther corridor line that only the fallback tries.
    corridor = {"w": R.Block("w", (0, 0, 4, 2), [pin("w", "P0", "N", 3.5)]),
                "e": R.Block("e", (10, 0, 14, 2), [pin("e", "P1", "N", 11.0)])}
    corridor["w"].obstacles = [(R.V_ROLE, "wall", [(-10, 3.1, 6.3, 3.3)])]
    corridor["e"].obstacles = [(R.H_ROLE, "pad", [R._pad({"x": 11.0, "y": 1.85})])]
    try:
        conn, rejected, _ = R.plan(corridor, order, set(), y_top)
        ok = rejected == [] and len(conn["N"]["legs"]) == 1
    except R.PlanError:
        ok = False
    print(("PASS" if ok else "FAIL") + " legs: the wider corridor search retries earlier end pairs")
    fail += 0 if ok else 1

    # #665: the fallbacks the denser loop cells need, on stubs of an mos_array block (unit
    # origin X, Y: source at X+0.21 facing west, gate at X+0.67 facing north, drain at
    # X+1.13 facing east, rows 5.32 um apart; every pad 0.42 um, so a gate pad sits 0.46 um
    # from its unit's source and drain pads).
    def unit(r, c, nets):
        X, Y = 3.74 * c, 5.32 * r
        return [pin("arr", f"U{r}{c}_S", nets[0], X + 0.21) | {"y": Y + 1.0, "dir": 180},
                pin("arr", f"U{r}{c}_G", nets[1], X + 0.67) | {"y": Y + 2.71, "dir": 90},
                pin("arr", f"U{r}{c}_D", nets[2], X + 1.13) | {"y": Y + 1.0, "dir": 0}]

    def seeded(pins):
        metal = R._Metal()
        for p in pins:
            metal.add(R.H_ROLE, p["net"], [R._pad(p)])
            metal.add(R.V_ROLE, p["net"], [R._pad(p)])
        return metal

    def on_model(metal, leg):
        """Every rectangle of a drawn leg is on the model (a ripped-up leg is not)."""
        return id(leg) in metal.own and all(r in metal.rects[(pl, n)] for pl, n, rs in metal.own[id(leg)] for r in rs)

    def ends(leg, *ports):
        return {leg["from_pin"]["port"], leg["to_pin"]["port"]} == set(ports)

    # 1. A column chain past a gate pad: two source pins share a column with a foreign gate
    #    0.46 um east between them, so the straight Metal3 chain is not free; the chain jogs
    #    through the gap west of its column and stays on the vertical plane.
    pins = unit(0, 0, ("N", "g0", "d0")) + unit(1, 0, ("N", "g1", "d1"))
    arr = R.Block("arr", (-1.25, -1.25, 2.59, 7.42), pins)
    chain = [p for p in pins if p["net"] == "N"]
    metal = seeded(pins)
    ok = R._straight(metal, "N", chain[0], chain[1], R.V_ROLE) is None
    print(("PASS" if ok else "FAIL") + " legs: a straight chain 0.46 um from a gate pad is not free")
    fail += 0 if ok else 1
    leg = R._draw_chain(metal, arr, "N", chain[0], chain[1], (R.H_ROLE, R.V_ROLE), {})
    ok = leg is not None and on_model(metal, leg) and leg.get("layer_role") == R.V_ROLE and ends(leg, "U00_S", "U10_S")
    print(("PASS" if ok else "FAIL") + f" legs: the chain jogs west of its column on {R.V_ROLE}: {leg and leg['waypoints_um']}")
    fail += 0 if ok else 1

    # 2. A link no strip can draw: the gate of a unit fenced in by its own source and drain
    #    pads, reached from a drain pin a row below. _join finds no strip; the maze path does,
    #    and rip() takes the leg back out whole.
    pins = unit(0, 0, ("s0", "g0", "N")) + unit(0, 1, ("s1", "g1", "N")) \
        + unit(1, 0, ("s2", "g2", "d2")) + unit(1, 1, ("s3", "N", "d3"))
    arr = R.Block("arr", (-1.25, -1.25, 6.33, 12.74), pins)
    a = next(p for p in pins if p["port"] == "U01_D")
    b = next(p for p in pins if p["port"] == "U11_G")
    metal = seeded(pins)
    ok = R._join(metal, arr, "N", b, a, (R.H_ROLE, R.V_ROLE)) is None
    print(("PASS" if ok else "FAIL") + " legs: no one-bend strip reaches the fenced-in gate")
    fail += 0 if ok else 1
    leg = R._link(metal, arr, "N", [b], [a], (R.H_ROLE, R.V_ROLE))
    ok = ends(leg, "U11_G", "U01_D") and on_model(metal, leg)
    print(("PASS" if ok else "FAIL") + f" legs: the maze links it: {leg['waypoints_um']}")
    fail += 0 if ok else 1
    metal.rip(leg)
    ok = not on_model(metal, leg) and R._link(metal, arr, "N", [b], [a], (R.H_ROLE, R.V_ROLE)) is not None
    print(("PASS" if ok else "FAIL") + " legs: rip() takes a leg out of the model whole, and it redraws")
    fail += 0 if ok else 1

    # 3. A link the links drawn before it wall in: _draw_link takes those out of the model,
    #    draws it, then redraws them; every task ends with a leg on the model. The refusal is
    #    staged (a _link that fails for N while b's leg stands in for the congestion).
    pins = unit(0, 0, ("a", "g", "b")) + unit(0, 1, ("N", "g", "b")) \
        + unit(1, 0, ("c", "g", "d")) + unit(1, 1, ("N", "g", "d"))
    arr = R.Block("arr", (-1.25, -1.25, 6.33, 12.74), pins)
    metal, drawn, calls = seeded(pins), {}, []
    real_link = R._link

    def staged(metal, block, net, new, joined, planes):
        calls.append(net)
        if net == "N" and any(n == "b" for _, n, _ in sum(metal.own.values(), [])):
            raise R.PlanError("staged: b's leg walls N in")
        return real_link(metal, block, net, new, joined, planes)

    tasks = [(0.0, n, [ps[0]], ps[1:]) for n in ("N", "b", "d") for ps in [[x for x in pins if x["net"] == n]]]
    with mock.patch.object(R, "_link", staged):
        for t in sorted(tasks, key=lambda t: t[1], reverse=True):
            R._draw_link(metal, arr, t, (R.H_ROLE, R.V_ROLE), drawn, 0, {id(t)})
    ok = (len(drawn) == 3 and all(on_model(metal, leg) for _, leg in drawn.values())
          and calls.count("N") == 2 and calls.count("b") == 2)
    print(("PASS" if ok else "FAIL") + f" legs: a walled-in link rips up its blockers and they redraw: {calls}")
    fail += 0 if ok else 1

    # 4. A substrate-tie island: its net has no device pin anywhere, only the ring's two
    #    ports, so _cover could never wire them; intra() gives the ring one leg itself, and a
    #    ring whose net has a device pin somewhere is left to the tie and _cover as before.
    isle = [pin("isle", "TAP_N", "sub!", 1.5) | {"y": 2.5}, pin("isle", "TAP_W", "sub!", 0.21) | {"dir": 180}]
    block = R.Block("isle", (0.0, 0.0, 3.84, 2.84), isle)
    legs = R.intra(seeded(isle), block, {"sub!"}, set())
    ok = (len(legs) == 1 and legs[0][0] == "sub!" and ends(legs[0][1], "TAP_N", "TAP_W")
          and R.intra(seeded(isle), block, {"sub!"}, {"sub!"}) == [])
    print(("PASS" if ok else "FAIL") + " legs: an island net with no device pin gets one leg; a ring net with one gets none here")
    fail += 0 if ok else 1

    # 5. A top escape: a pin with a foreign gate above its column keeps its strip options;
    #    with no strip out of either side it leaves through a maze path to the block's top
    #    line, and finish() draws the between-block leg on it.
    pins = unit(0, 0, ("s", "g", "d")) + unit(1, 0, ("N", "g", "d")) + [pin("e", "P1", "N", 11.0)]
    # The recorded PFD pfet block top rounds to 11.54 on the maze grid.
    blocks = {"arr": R.Block("arr", (-1.25, -1.25, 2.59, 11.540000000000001), pins[:-1]),
              "e": R.Block("e", (10.0, 0.0, 14.0, 2.0), pins[-1:])}
    mid = next(p for p in pins if p["port"] == "U10_S")
    metal = seeded(pins)
    opts = R._options(metal, blocks["arr"], mid)
    ok = opts and all(o.side in ("E", "W") for o in opts)
    print(("PASS" if ok else "FAIL") + " legs: a pin with a free strip keeps its strip options (no top escape)")
    fail += 0 if ok else 1
    with mock.patch.object(R.Block, "bands", lambda *a, **k: []):
        opts = R._options(metal, blocks["arr"], mid)
    ok = len(opts) == 1 and opts[0].side == "T" and opts[0].y == 12.54
    print(("PASS" if ok else "FAIL") + f" legs: with no strip, the pin escapes to the block's top line: {[(o.side, o.x, o.y) for o in opts]}")
    fail += 0 if ok else 1
    with mock.patch.object(R.Block, "bands", lambda *a, **k: []):
        legs = R.finish(metal, blocks, ["arr", "e"], R.inter(metal, blocks, ["arr", "e"], {"N": [mid, pins[-1]]}, set()), blocks["arr"].y1)
    ok = len(legs) == 1 and legs[0][0] == "N" and legs[0][1] is not None and ends(legs[0][1], "U10_S", "P1")
    print(("PASS" if ok else "FAIL") + f" legs: finish() draws the between-block leg on a top escape: {len(legs)} leg")
    fail += 0 if ok else 1

    # 6. Metal2 walls close both side exits. The shortest path to the top arrives
    # on Metal2 directly under a foreign Metal3 pad. It must move to a clear column
    # before finish() can continue the leg toward the trunk on Metal3.
    west = pin("w", "P0", "N", 3.0)
    east = pin("e", "P1", "N", 13.0)
    blocks = {"w": R.Block("w", (0.0, 0.0, 6.0, 5.0), [west]),
              "e": R.Block("e", (10.0, 0.0, 16.0, 5.0), [east])}

    def landing_model(blocks):
        metal, pins_of = R._pin_model(blocks)
        for x in (1.0, 5.0):
            metal.add(R.H_ROLE, "wall", [R._seg((x, -2.0), (x, 7.0), R.W_PAD_UM)])
        metal.add(R.V_ROLE, "blocker", [R._pad({"x": 3.0, "y": 6.0})])
        return metal, R.inter(metal, blocks, list(blocks), pins_of, set())

    metal, legs = landing_model(blocks)
    drawn = R.finish(metal, blocks, order, legs, y_top=10.0)
    dep = legs[0]["dep"]
    ok = (dep.side == "T" and dep.y == 6.0 and dep.x != west["x"]
          and len(drawn) == 1 and drawn[0][0] == "N" and drawn[0][1] is not None
          and ends(drawn[0][1], "P0", "P1"))
    print(("PASS" if ok else "FAIL") + f" legs: blocked Metal3 landing at (3, 6), leg draws via ({dep.x}, {dep.y})")
    fail += 0 if ok else 1

    # A pad added after inter() blocks the original path to the same top landing.
    metal, legs = landing_model(blocks)
    old = legs[0]["dep_opts"][0]
    metal.add(R.H_ROLE, "pad", [R._pad({"x": 3.0, "y": 1.9})])
    out = R.finish(metal, blocks, order, legs, y_top=10.0)
    dep = legs[0]["dep"]
    ok = (out[0][1] is not None and ends(out[0][1], "P0", "P1")
          and (dep.x, dep.y) == (old.x, old.y) and dep.mid != old.mid)
    print(("PASS" if ok else "FAIL") + " legs: refresh finds a different path to the same top landing")
    fail += 0 if ok else 1

    # Both legs touching the middle block must form pairs with its new landing.
    far_west = pin("far", "P2", "N", -7.0)
    blocks = {"far": R.Block("far", (-10.0, 0.0, -4.0, 5.0), [far_west]), **blocks}
    with mock.patch.object(R.Block, "bands", return_value=[]):
        metal, legs = landing_model(blocks)
        old = legs[0]["arr_opts"][0]
        metal.add(R.V_ROLE, "pad", [R._pad({"x": old.x, "y": old.y})])
        out = R.finish(metal, blocks, list(blocks), legs, y_top=10.0)
    connected = {frozenset((leg["from_pin"]["port"], leg["to_pin"]["port"]))
                 for _, leg in out if leg is not None}
    ok = connected == {frozenset(("P2", "P0")), frozenset(("P0", "P1"))}
    print(("PASS" if ok else "FAIL") + " legs: both neighboring legs use the middle block's refreshed landing")
    fail += 0 if ok else 1
    return 1 if fail else 0


def cmd_hbt(root):
    """The planner on a bjt_array block (#665): its track grid, the PDK HBT's emitter plate as
    an obstacle, the maze on the grid alone, the detour over the block when every track is
    taken, a resistor terminal leaving its port at a right angle, and the per-rectangle
    spacing test. Pure python; needs neither klayout nor a PDK."""
    _setup(root)
    from cells import routing as R

    fail = 0

    def check(ok, what):
        nonlocal fail
        print(("PASS" if ok else "FAIL") + " " + what)
        fail += 0 if ok else 1

    def hbt_block(rows, cols):
        """A rows x cols npn13G2V array in the generator's frame (unit pitch 9.74 x 9.2 um,
        ports B/E/C on the unit's centre column), with a bias net on the base of every even
        unit and the emitter of every odd one, a supply on the even units' collectors, a
        two-pin net per odd unit and one net per fourth column across the rows."""
        pins, plates = [], []
        for r in range(rows):
            for c in range(cols):
                X, Y = 9.74 * c, 9.2 * r
                if c % 2 == 0:
                    b, e, col = "IB", f"n{r}{c}", "VDD"
                else:
                    b, e, col = f"n{r}{c - 1}", "IB", f"x{c}" if c % 4 == 3 else f"q{r}{c}"
                for t, net, dy in (("B", b, 1.775), ("E", e, 3.6), ("C", col, 5.425)):
                    pins.append({"block": "arr", "port": f"Q{r}{c}_{t}", "net": net, "x": X + 3.87, "y": Y + dy, "dir": 90})
                plates.append((R.H_ROLE, e, [(X + 2.7, Y + 2.82, X + 5.04, Y + 4.38)]))
        blk = R.Block("arr", (0.0, 0.0, 9.74 * cols - 2.0, 9.2 * (rows - 1) + 7.2), pins)
        blk.grid = R.hbt_grid((blk.x0, blk.y0, blk.x1, blk.y1),
                              [(p["x"], p["y"]) for p in pins if p["port"].endswith("_E")])
        blk.obstacles = plates
        return blk

    def seeded(blk):
        metal, _ = R._pin_model({"arr": blk})
        return metal

    def covered(blk, metal, legs):
        """Every pin of a multi-pin net sits on a leg, and every leg is on the model."""
        on = {(l[k]["port"]) for _, l in legs for k in ("from_pin", "to_pin")}
        multi = {p["port"] for n in blk.nets() if len(blk.of(n)) > 1 for p in blk.of(n)}
        return multi <= on and all(id(l) in metal.own for _, l in legs)

    # 1. The grid: columns clear of every port landing, tracks clear of every port landing
    #    and stub-end row, several tracks per band between two unit rows.
    blk = hbt_block(2, 12)
    xs, ys = blk.grid
    ports = [p["x"] for p in blk.pins]
    ok = all(any(abs(x - px) < 1e-9 for px in ports) or min(abs(x - px) for px in ports) >= R.HBT_COLUMN_UM - 1e-9
             for x in xs) and all(min(abs(x - px) for px in ports if abs(x - px) > 1e-9) >= R.HBT_COLUMN_UM - 1e-9
                                  for x in xs if x not in ports)
    check(ok, f"hbt: {len(xs)} grid columns keep {R.HBT_COLUMN_UM} um from the port columns")
    ends = [R._stub_end(p, R.W_PAD_UM)[1] for p in blk.pins] + [p["y"] for p in blk.pins]
    ok = all(min(abs(y - v) for v in ends) >= R.W_PAD_UM + R.SPACE_UM - 1e-9 for y in ys)
    band = [y for y in ys if R._stub_end(blk.pins[2], R.W_PAD_UM)[1] < y < blk.pins[3 * 12]["y"]]
    check(ok and len(band) >= 5, f"hbt: {len(ys)} grid tracks keep {R.W_PAD_UM + R.SPACE_UM:.2f} um from the pads and stub-end rows; {len(band)} tracks between the unit rows")

    # 2. The emitter plate is on the model: a foreign net's Metal2 cannot cross it, the
    #    emitter's own net can.
    metal = seeded(blk)
    plate = blk.obstacles[0]
    mid = ((plate[2][0][0] + plate[2][0][2]) / 2, (plate[2][0][1] + plate[2][0][3]) / 2)
    cross = [R._seg((plate[2][0][0] - 1.0, mid[1]), (plate[2][0][2] + 1.0, mid[1]), R.W_PAD_UM)]
    check(not metal.free(R.H_ROLE, "IB" if plate[1] != "IB" else "VDD", cross) and metal.free(R.H_ROLE, plate[1], cross),
          "hbt: the emitter plate blocks Metal2 of every other net and not its own")

    emitter = next(p for p in blk.pins if p["port"].endswith("_E"))
    exits = R._exits(metal, blk, emitter)
    check(any(e.mid == [R._xy(emitter), (e.x, emitter["y"])] for e in exits if e.side),
          "hbt: emitter can leave directly along its Metal2 plate")

    # A Metal3 rise meets a previous 0.42 um stub along just 0.15 um of the pad.
    # Moving its ladder along the Metal2 exit widens the shared edge to 0.42 um.
    landings = R._Metal()
    landings.add(R.V_ROLE, "CK", [(0.06, -0.63, 1.11, -0.21)])
    path = [(0.0, 4.0), (0.0, 0.0, R.H_ROLE), (2.0, 0.0)]
    ends = ({"x": 0.0, "y": 4.42}, {"x": 2.42, "y": 0.0})
    def aligned():
        return R._align_landings(landings, "CK", path, R.V_ROLE, *ends, R.W_PAD_UM)
    check(aligned() == [path[0], (0.0, 0.0), (0.27, 0.0, R.H_ROLE), path[-1]],
          "hbt: the rise reaches a full-width junction before changing plane")
    landings.add(R.V_ROLE, "other", [(0.65, -0.21, 1.07, 0.21)])
    check(aligned() == path, "hbt: a foreign wire blocks extending the rise")

    # 3. intra() on the grid: every multi-pin net is one tree of legal legs -- no two
    #    rectangles of different nets on one plane closer than the spacing.
    metal = seeded(blk)
    legs = R.intra(metal, blk, set(), set(blk.nets()))
    on = {l[k]["port"] for _, l in legs for k in ("from_pin", "to_pin")}
    multi = {p["port"] for n in blk.nets() if len(blk.of(n)) > 1 for p in blk.of(n)}
    check(multi <= on and all(id(l) in metal.own for _, l in legs),
          f"hbt: intra() joins every multi-pin net on the grid: {len(legs)} legs, {len(multi)} pins")
    planes = {}
    for (pl, n), rs in metal.rects.items():
        for r in rs:
            planes.setdefault(pl, []).append((n, r))
    clash = sum(1 for pl, rs in planes.items() for i, (n, r) in enumerate(rs) for m, o in rs[i + 1:]
                if m != n and R._near(r, o))
    check(clash == 0, f"hbt: no two rectangles of different nets on one plane breach the spacing ({clash})")

    # 4. Without the plates on the model the same plan crosses them: a link runs along the
    #    emitter stub-end row over a foreign unit's emitter plate.
    blind = R.Block("arr", (blk.x0, blk.y0, blk.x1, blk.y1), blk.pins)
    blind.grid, blind.obstacles = blk.grid, []
    blind_metal = seeded(blind)
    legs = R.intra(blind_metal, blind, set(), set(blk.nets()))
    crossing = sum(1 for _, l in legs for pl, n, rs in blind_metal.own.get(id(l), ()) if pl == R.H_ROLE
                   for r in rs for _, pn, prs in blk.obstacles if pn != n and pn is not None
                   for o in prs if r[2] > o[0] and o[2] > r[0] and r[3] > o[1] and o[3] > r[1])
    check(crossing > 0, f"NEG hbt: with the plates off the model {crossing} leg rectangles cross a foreign emitter plate")

    # 5. A detour: with every band track of the block taken by a foreign net, the link goes
    #    over the block on a trunk of its own at block.top_y.
    blk = hbt_block(1, 6)
    metal = seeded(blk)
    a, b = blk.of("IB")[0], blk.of("IB")[-1]
    mid = (blk.x0 + blk.x1) / 2
    for y in blk.grid[1]:
        metal.add(R.H_ROLE, "wall", [R._seg((blk.x0 - 1.0, y), (blk.x1 + 1.0, y), R.W_PAD_UM)])
    for p in blk.pins[::3]:
        for y in (p["y"], R._stub_end(p, R.W_PAD_UM)[1]):
            metal.add(R.H_ROLE, "wall", [R._seg((mid - 5.0, y), (mid + 5.0, y), R.W_PAD_UM)])
    blk.top_y = 40.0
    check(R._search(metal, blk, "IB", b, a, v_planes=(R.V_ROLE,)) is None,
          "hbt: with the band tracks taken, no path stays inside the block")
    leg = R._link(metal, blk, "IB", [b], [a], (R.H_ROLE, R.V_ROLE))
    top = [w for w in leg["waypoints_um"] if len(w) == 3 and w[2] == R.H_ROLE]
    check(bool(top) and blk.top_y - 1e-9 <= top[0][1] < blk.top_y + R.TRACK_UM * R.DETOUR_LEVELS,
          f"hbt: the link detours over the block on a trunk at y={top and top[0][1]}")

    # 6. A resistor terminal facing its neighbour's pad 0.92 um away (a 0.5 um gap): no way
    #    out on its own stub, a straight rise on a stub at a right angle.
    def rpin(port, net, x, direction):
        return {"block": "res", "port": port, "net": net, "x": x, "y": 1.0, "dir": direction}
    res = R.Block("res", (0.0, 0.5, 20.0, 1.5), [rpin("R0_A", "A", 0.21, 180), rpin("R0_B", "B", 9.68, 0),
                                                 rpin("R1_A", "C", 10.6, 180), rpin("R1_B", "D", 20.07, 0)])
    far = R.Block("far", (30.0, 0.5, 34.0, 1.5), [rpin("P", "B", 32.0, 90) | {"block": "far"}])
    res.dense = far.dense = True          # a cell with a track-grid block, as plan() marks it
    metal = seeded(res)
    for p in far.pins:
        metal.add(R.H_ROLE, p["net"], [R._pad(p)])
        metal.add(R.V_ROLE, p["net"], [R._pad(p)])
    metal.seed = {id(r) for rs in metal.rects.values() for r in rs}
    inner = res.pins[1]
    check(R._exits(metal, res, inner) == [] and R._exits(metal, res, inner, back=False) == [],
          "hbt: a terminal whose stub enters its neighbour's landing has no exit on that stub")
    opts = R._options(metal, res, inner)
    ok = opts and all(o.pin["dir"] == inner["dir"] and o.pin["escape_dir"] in (90, 270) for o in opts)
    check(ok, f"hbt: _options offers the inner terminal a stub at a right angle: {[(o.side, o.pin.get('escape_dir')) for o in opts]}")
    blocks = {"res": res, "far": far}
    legs = R.finish(metal, blocks, ["res", "far"], R.inter(metal, blocks, ["res", "far"], {"B": [inner, far.pins[0]]}, set()), 1.5)
    ok = len(legs) == 1 and legs[0][1] is not None and legs[0][1]["waypoints_um"][:2] == [[inner["x"], 1.0], [inner["x"], 1.42]]
    check(ok, f"hbt: the between-block leg leaves the terminal at a right angle: {legs[0][1] and legs[0][1]['waypoints_um'][:2]}")

    wide = dict(inner, dir=90, width_um=0.84)
    check(not R._turns(wide), "hbt: a wide north-facing port keeps its generator's widened stub")

    # A Metal3 obstruction above the local top makes the closest maze landing unusable.
    # Metal2 walls rule out the strip escapes. The maze can reach a clear column beside it.
    lo = R.Block("lo", (0, 0, 20, 7), [dict(rpin("P", "N", 10, 90), block="lo")])
    lo.obstacles = [(R.H_ROLE, "wall", [(1, -2, 2, 9), (18, -2, 19, 9)]),
                    (R.V_ROLE, "upper", [(7, 9, 13, 10)])]
    hi = R.Block("hi", (29, 0, 35, 12), [dict(rpin("P", "N", 32, 90), block="hi")])
    hi.grid = ([32], [1.42])
    try:
        conn, rejected, _ = R.plan({"lo": lo, "hi": hi}, ["lo", "hi"], set(), 12)
        leg = conn["N"]["legs"][0]
        x, y, _ = next(w for w in leg["waypoints_um"] if len(w) == 3 and w[2] == R.H_ROLE)
        ok = not rejected and y >= 12 + R.TRUNK_MARGIN_UM and (x < 7 or x > 13)
    except R.PlanError:
        ok = False
    check(ok, "hbt: the maze passes the upper obstruction on a clear column")

    # One end pair per net, 25 overlapping spans. A detour occupies part of level 24.
    metal = R._Metal()
    level24 = 1 + R.TRUNK_MARGIN_UM + 24 * R.TRACK_UM
    metal.add(R.H_ROLE, "detour", [R._seg((55, level24), (95, level24), R.W_PAD_UM)])
    trunks = []
    for i in range(25):
        net = f"N{i:02}"
        a = rpin("A", net, 2 * i, 90)
        b = rpin("B", net, 100 + 2 * i, 90)
        trunks.append({"net": net, "rail": False, "bi": (0, 1),
                       "dep_opts": [R._End(a, [R._xy(a)], None)],
                       "arr_opts": [R._End(b, [R._xy(b)], None)]})
    drawn = R.finish(metal, {}, ["west", "east"], trunks, 1)
    check(len(drawn) == 25 and all(leg is not None for _, leg in drawn)
          and abs(trunks[-1]["h"] - level24 - R.TRACK_UM) < R.EPS,
          "hbt: the 25th overlapping trunk takes the free level above a detour")

    # The spacing test per rectangle equals one candidate set over the whole leg.
    import random
    rng = random.Random(665)
    metal = R._Metal()
    for i in range(300):
        x, y = rng.uniform(0, 60), rng.uniform(0, 30)
        metal.add(rng.choice((R.H_ROLE, R.V_ROLE)), f"n{i % 7}", [(x, y, x + rng.uniform(0.2, 9), y + rng.uniform(0.2, 4))])
    same = True
    for i in range(300):
        plane, net = rng.choice((R.H_ROLE, R.V_ROLE)), f"n{rng.randrange(7)}"
        rects = [(lambda x, y: (x, y, x + rng.uniform(0.2, 30), y + rng.uniform(0.2, 3)))(rng.uniform(0, 60), rng.uniform(0, 30))
                 for _ in range(rng.randrange(1, 4))]
        others = [o for (pl, n), rs in metal.rects.items() if pl == plane and n != net for o in rs]
        whole = not any(R._near(r, o) for r in rects for o in others)
        same &= metal.free(plane, net, rects) == whole
    check(same, "hbt: free() per rectangle agrees with one candidate set over all rectangles (300 cases)")
    _ladder_checks(R, check)
    return 1 if fail else 0


def cmd_bands(root):
    """routing.banded_plan() (#665): the planner of a cell too wide for one row. Single-row
    arrays in bands, a Metal2 track per net per band, a Metal3 riser per net that spans
    bands. Pure python; needs neither klayout nor a PDK."""
    _setup(root)
    from cells import routing as R

    fail = 0

    def check(ok, what):
        nonlocal fail
        print(("PASS" if ok else "FAIL") + " " + what)
        fail += 0 if ok else 1

    def array(bid, x, units, tap):
        """A single-row mos_array in the generator's frame (unit pitch 3.74 um; S faces west,
        D east, G north; the ring's west port), at origin (x, 0). units: [(d, g, s)] nets."""
        pins = [{"block": bid, "port": "TAP_W", "net": tap, "x": x - 0.86, "y": 1.46, "dir": 180}]
        for i, (d, g, s) in enumerate(units):
            X = x + 3.74 * i
            pins += [{"block": bid, "port": f"U{i}_S", "net": s, "x": X + 0.21, "y": 1.0, "dir": 180},
                     {"block": bid, "port": f"U{i}_D", "net": d, "x": X + 1.13, "y": 1.0, "dir": 0},
                     {"block": bid, "port": f"U{i}_G", "net": g, "x": X + 0.67, "y": 2.71, "dir": 90}]
        return R.Block(bid, (x - 1.25, -1.25, x + 3.74 * len(units) - 1.15, 4.17), pins)

    def hbt(bid, x, nets):
        """One npn13G2V unit: B, E and C on one north-facing column, the emitter plate on the
        horizontal plane as the block's obstacle."""
        pins = [{"block": bid, "port": f"Q1_{t}", "net": n, "x": x + 3.87, "y": y, "dir": 90}
                for t, n, y in zip("BEC", nets, (1.775, 3.6, 5.425))]
        blk = R.Block(bid, (x, 0.0, x + 7.74, 7.2), pins)
        blk.grid = R.hbt_grid((blk.x0, blk.y0, blk.x1, blk.y1), [(x + 3.87, 3.6)])
        blk.obstacles = [(R.H_ROLE, nets[1], [(x + 2.7, 2.82, x + 5.04, 4.38)])]
        return blk

    def bands():
        """Four bands. `a`/`b` live in band 0 with x extents that do not overlap; `up` spans
        bands 0-1 and `hi` bands 2-3 (disjoint spans), `mid` bands 1-2 (overlaps both);
        `lone` has one pin; VSS is on every ring; the HBT's three nets reach band 0's nfets."""
        return [
            [hbt("q", 0.0, ("ib", "te", "tail")),
             array("n0", 14.0, [("a", "ib", "VSS"), ("a", "te", "VSS"), ("up", "tail", "VSS")], "VSS"),
             array("n1", 30.0, [("b", "up", "VSS"), ("b", "lone", "VSS")], "VSS")],
            [array("n2", 0.0, [("up", "mid", "VSS"), ("c", "mid", "VSS"), ("c", "up", "VSS")], "VSS")],
            [array("n3", 0.0, [("mid", "hi", "VSS"), ("d", "hi", "VSS")], "VSS")],
            [array("n4", 0.0, [("hi", "d2", "VSS"), ("d2", "hi", "VSS")], "VSS")],
        ]

    rows = bands()
    conn, rejected, metal, lift = R.banded_plan(rows)
    pins = {(p["block"], p["port"]): p for row in rows for b in row for p in b.pins}

    # 1. Every multi-pin net is one tree over its pins; nothing is rejected; a single pin gets no leg.
    def tree(net):
        e = conn[net]
        group = {(r["block"], r["port"]): (r["block"], r["port"]) for r in e["pins"]}

        def find(k):
            while group[k] != k:
                k = group[k]
            return k
        for leg in e["legs"]:
            group[find((leg["from_pin"]["block"], leg["from_pin"]["port"]))] = find((leg["to_pin"]["block"], leg["to_pin"]["port"]))
        return len(e["legs"]) == len(e["pins"]) - 1 and len({find(k) for k in group}) == 1
    multi = [n for n, e in conn.items() if len(e["pins"]) > 1]
    check(rejected == [] and len(multi) == 11 and all(tree(n) for n in multi) and conn["lone"]["legs"] == []
          and sum(len(e["pins"]) for e in conn.values()) == len(pins),
          f"bands: {len(multi)} multi-pin nets are each one tree over their pins, the single-pin net has no leg")

    # 2. The model the legs were accepted on keeps the spacing, by an independent pairwise test.
    def clean(m):
        for plane in (R.H_ROLE, R.V_ROLE):
            rs = [(net, r) for (pl, net), v in m.rects.items() if pl == plane for r in v]
            for i, (n1, a) in enumerate(rs):
                for n2, b in rs[i + 1:]:
                    if n1 != n2 and a[0] < b[2] + R.SPACE_UM - 1e-6 and b[0] < a[2] + R.SPACE_UM - 1e-6 \
                            and a[1] < b[3] + R.SPACE_UM - 1e-6 and b[1] < a[3] + R.SPACE_UM - 1e-6:
                        return False
        return True
    legs = [leg for e in conn.values() for leg in e["legs"]]
    check(clean(metal) and all(id(leg) in metal.own for leg in legs),
          f"bands: {len(legs)} legs are on the rectangle model and no two nets sit closer than {R.SPACE_UM} um on a plane")

    # 3. The bands are stacked: each band's tracks lie above its blocks and below the next band.
    def tracks(net):
        """y of the horizontal-plane runs the legs of `net` draw (longer than a landing pad)."""
        return sorted({round((r[1] + r[3]) / 2, 4) for r in metal.rects[(R.H_ROLE, net)]
                       if r[2] - r[0] > R.PAD_UM + 1e-6 and id(r) not in metal.seed})
    tops = [max(b.y1 for b in row) for row in rows]
    floors = [min(b.y0 for b in row) for row in rows]
    band_of = lambda y: max(k for k, f in enumerate(floors) if f <= y)
    ys = sorted({y for n in multi for y in tracks(n)})
    check(lift == [round(f + 1.25, 4) for f in floors]
          and all(tops[band_of(y)] + R.TRUNK_MARGIN_UM - 1e-6 <= y for y in ys)
          and all(max(y for y in ys if band_of(y) == k) + R.W_PAD_UM / 2 + R.BAND_GAP_UM <= floors[k + 1] + 1e-6 for k in range(3)),
          f"bands: 4 bands lifted to {lift}; every track is above its band's blocks and {R.BAND_GAP_UM} um below the next band")

    # 4. Tracks: nets that do not overlap in x share one, nets that do sit a pitch apart.
    ta, tb, tu = tracks("a"), tracks("b"), [y for y in tracks("up") if band_of(y) == 0]
    check(ta == tu and len(ta) == len(tb) == 1 and abs(tu[0] - tb[0]) >= R.BAND_PITCH_UM - 1e-6,
          f"bands: `a` and `up` (disjoint in x) share the track at y={ta}; `b`, which `up` runs past, has its own at y={tb}")

    # 5. Risers: one per net spanning bands; disjoint band spans share a column, overlapping ones do not.
    def risers(net):
        return sorted({round((r[0] + r[2]) / 2, 4) for r in metal.rects[(R.V_ROLE, net)]
                       if r[3] - r[1] > 8.0 and r[0] > max(b.x1 for row in rows for b in row)})
    ru, rh, rm, rv = risers("up"), risers("hi"), risers("mid"), risers("VSS")
    check(ru == rh and len(ru) == len(rm) == len(rv) == 1 and len({ru[0], rm[0], rv[0]}) == 3
          and min(abs(x - y) for x in (ru[0], rm[0], rv[0]) for y in (ru[0], rm[0], rv[0]) if x != y) >= R.BAND_PITCH_UM - 1e-6
          and risers("a") == risers("c") == [],
          f"bands: `up` (bands 0-1) and `hi` (2-3) share the riser at x={ru}; `mid` (1-2) and VSS take their own; one-band nets have none")

    # 6. An HBT's base leaves west and its emitter east to columns of their own; the collector rises on the unit's.
    q = {t: pins[("q", f"Q1_{t}")] for t in "BEC"}
    first = {t: next(leg for leg in conn[q[t]["net"]]["legs"] if leg["from_pin"] == {"block": "q", "port": f"Q1_{t}"})
             for t in "BEC"}
    check(first["B"]["waypoints_um"][:3] == [[3.87, q["B"]["y"]], [3.45, q["B"]["y"]], [round(3.87 - R.BAND_JOG_UM, 3), q["B"]["y"]]]
          and first["E"]["waypoints_um"][:3] == [[3.87, q["E"]["y"]], [4.29, q["E"]["y"]], [round(3.87 + R.BAND_JOG_UM, 3), q["E"]["y"]]]
          and first["C"]["waypoints_um"][0] == [3.87, round(q["C"]["y"] + R.W_PAD_UM, 3)],
          "bands: the HBT base turns west and the emitter east at the pin centre, to columns "
          f"{R.BAND_JOG_UM} um off the collector's")

    # 7. Negative: foreign metal on a terminal's column, and a south-facing port, fail the plan by name.
    rows = bands()
    rows[1][0].obstacles = [(R.V_ROLE, "other", [(0.5, 5.0, 0.84, 5.4)])]     # across U0_G's column alone
    try:
        R.banded_plan(rows)
        check(False, "bands: a blocked column did not raise")
    except R.PlanError as e:
        check("mid" in str(e) and "band channel blocked" in str(e) and "U0_G" in str(e), f"bands: a blocked column raises: {e}")
    rows = bands()
    rows[2][0].pins[0]["dir"] = 270
    try:
        R.banded_plan(rows)
        check(False, "bands: a south-facing port did not raise")
    except R.PlanError as e:
        check("n3.TAP_W" in str(e) and "south-facing" in str(e), f"bands: a south-facing port raises: {e}")

    # 8. _pack: left-edge, the gap counted between one interval's end and the next one's start.
    slot, count = R._pack([(0.0, 1.0, "p"), (1.2, 2.0, "q"), (1.3, 3.0, "r"), (2.24, 4.0, "s")], 0.24)
    check((slot, count) == ({"p": 0, "q": 1, "r": 0, "s": 1}, 2),
          f"bands: _pack reuses a slot only once the gap is kept ({slot}, {count} slots)")
    return 1 if fail else 0


def _ladder_checks(R, check):
    """A leg's ladders stay a landing pad's width apart (#665). Pure python."""
    import faulthandler

    def spaced(wp, pins):
        """Every plane change is a pitch from the next one and from each endpoint pin."""
        at = [(p[0], p[1]) for p in wp if len(p) > 2]
        pairs = list(zip(at, at[1:])) + [(q, (p["x"], p["y"])) for q in at for p in pins]
        return all(R._cheb(p, q) >= R.LADDER_PITCH_UM - 1e-9 for p, q in pairs)

    a = {"block": "arr", "port": "Q00_E", "net": "n", "x": 3.87, "y": 3.6, "dir": 90}
    b = {"block": "arr", "port": "Q01_E", "net": "n", "x": 13.61, "y": 3.6, "dir": 90}
    mid = [(5.0, 4.02, R.V_ROLE), (5.29, 4.02, R.H_ROLE), (9.0, 4.02), (9.0, 5.5, R.V_ROLE),
           (13.61, 5.5), (13.61, 4.02, R.H_ROLE)]
    path = [R._stub_end(a, R.W_PAD_UM), *mid, R._stub_end(b, R.W_PAD_UM)]
    out = R._tidy_ladders(path, a, b)[1:-1]
    on_grid = all(round(v / R.GRID_UM, 6) == round(round(v / R.GRID_UM), 6) for p in out for v in p[:2])
    check(out[:4] == [(5.0, 4.02), (5.29, 4.02), (9.0, 4.02), (9.0, 5.5, R.V_ROLE)] and len(out) == 7
          and out[5][0] == 13.61 and out[5][2] == R.H_ROLE and 4.229 < out[5][1] < 4.236
          and out[6] == (13.61, 4.02) and on_grid,
          "hbt: two ladders 0.29 um apart lose their detour; one 0.42 um from its pin slides to the pitch on grid")
    check(spaced(out, (a, b)) and not spaced(mid, (a, b)),
          "hbt: the spaced leg's ladders clear each other and both pins; the planned ones do not")

    # A cell with emitter plates draws the spaced leg; one without (the committed routed
    # cells) draws the leg as planned.
    metal = R._Metal()
    metal.add(R.H_ROLE, "plate", [(100.0, 100.0, 102.34, 101.56)])
    metal.plate.update(id(r) for rs in metal.rects.values() for r in rs)
    leg = R._leg(metal, "n", a, b, list(mid), R.W_PAD_UM, R.H_ROLE)
    plain = R._Metal()
    as_planned = R._leg(plain, "n", a, b, list(mid), R.W_PAD_UM, R.H_ROLE)
    check(leg is not None and spaced(leg["waypoints_um"], (a, b)) and not any(len(p) > 2 for p in leg["waypoints_um"][1:3]),
          "hbt: _leg draws the spaced leg in a cell with emitter plates")
    check(as_planned is not None and as_planned["waypoints_um"][1] == [5.0, 4.02, R.V_ROLE],
          "hbt: _leg keeps the planned ladders in a cell without emitter plates")

    # A spaced leg the model refuses falls back to the planned one: completeness is not
    # traded for the spacing. The obstacle sits a spacing above the planned leg's landing
    # pad, inside the run the moved ladder adds.
    slide = [(4.2, 4.02, R.V_ROLE), (4.2, 6.0, R.H_ROLE), (13.61, 6.0), (13.61, 4.02)]
    clean = R._Metal()
    clean.add(R.H_ROLE, "plate", [(100.0, 100.0, 102.34, 101.56)])
    clean.plate.update(id(r) for rs in clean.rects.values() for r in rs)
    moved = R._leg(clean, "n", a, b, list(slide), R.W_PAD_UM, R.H_ROLE)
    blocked = R._Metal()
    blocked.add(R.H_ROLE, "plate", [(100.0, 100.0, 102.34, 101.56)])
    blocked.plate.update(id(r) for rs in blocked.rects.values() for r in rs)
    blocked.add(R.H_ROLE, "x", [(4.05, 4.45, 4.3, 4.5)])
    fell_back = R._leg(blocked, "n", a, b, list(slide), R.W_PAD_UM, R.H_ROLE)
    check(moved is not None and moved["waypoints_um"][1] == [4.2, 4.02]
          and moved["waypoints_um"][2][0] == 4.2 and 4.229 < moved["waypoints_um"][2][1] < 4.236
          and moved["waypoints_um"][2][2] == R.V_ROLE,
          "hbt: _leg moves a ladder that starts 0.42 um from its pin out to the pitch")
    check(fell_back is not None and fell_back["waypoints_um"][1] == [4.2, 4.02, R.V_ROLE],
          "hbt: a spaced leg the model refuses is drawn as planned instead")

    # _mid strips both stub ends from the maze path. On a one-bend leg the stub
    # is the only waypoint toward which the ladder can move.
    a = dict(a, x=0, y=0, dir=0)
    b = dict(b, x=0.55, y=4, dir=270)
    forward = [(0.42, 0, R.H_ROLE), (0.55, 0, R.V_ROLE), (0.55, 3.58, None)]
    reverse = [(0.55, 3.58, R.V_ROLE), (0.55, 0, R.H_ROLE), (0.42, 0, None)]
    for start, end, path in ((a, b, forward), (b, a, reverse)):
        leg = R._maze(metal, "n", start, end, path)
        changes = [p for p in leg["waypoints_um"] if len(p) == 3] if leg else []
        check(changes == [[0.55, 0.63, path[1][2]]],
              f"hbt: the one-bend leg from {start['port']} slides its ladder along the stub-end segment")

    # No point on this run clears both pins. Sliding to clear each in turn
    # used to alternate forever between x=0.63 and x=0.47.
    b = dict(b, x=1.1, y=0, dir=90)
    short = [(0.42, 0, R.V_ROLE), (0.42, 0.2, R.H_ROLE), (1.1, 0.2, R.H_ROLE), (1.1, 0.42, None)]
    planned = R._maze(plain, "n", a, b, short)
    faulthandler.dump_traceback_later(5, exit=True)
    try:
        leg = R._maze(metal, "n", a, b, short)
    finally:
        faulthandler.cancel_dump_traceback_later()
    check(planned is not None and leg == planned,
          "hbt: a short leg whose ladder cannot clear both pins terminates with the planned route")

    # The same start on a longer horizontal run has room beyond both pins.
    longer = short[:2] + [(2.0, 0.2, R.H_ROLE), (2.0, 0.42, R.H_ROLE), short[-1]]
    leg = R._maze(metal, "n", a, b, longer)
    check(leg is not None and [p for p in leg["waypoints_um"] if len(p) == 3] == [[1.73, 0.2, R.H_ROLE]],
          "hbt: a single ladder slides past the second pin if the run has room")


def cmd_endpoints(root, scratch):
    """Compare the metal gen-compose draws at both turned pins with their planned clearance."""
    _setup(root)
    import klayout.db as db
    from cells import common, routing as R

    os.makedirs(scratch, exist_ok=True)
    groups, reports, origins = [], {}, {}
    # A north-facing departure and an east-facing arrival each face a foreign landing.
    for bid, offset, direction, neighbour in (("west", 0, 90, (3, 1.92)), ("east", 29, 0, (3.92, 1))):
        layout = db.Layout()
        layout.dbu = 0.001
        cell = layout.create_cell(bid)
        ports = []
        for name, (x, y) in (("P", (3, 1)), ("Q", neighbour)):
            ports.append(dict(name=name, x_um=x, y_um=y, direction_deg=direction, width_um=0.42,
                              layer={"layer": 8, "datatype": 0}))
            cell.shapes(layout.layer(8, 0)).insert(db.DBox(x - 0.21, y - 0.21, x + 0.21, y + 0.21))
        gds = os.path.abspath(os.path.join(scratch, bid + ".gds"))
        layout.write(gds)
        groups.append({"id": bid, "generator": "pads", "terminals": [{"port": "P", "net": "N"},
                                                                     {"port": "Q", "net": bid}]})
        reports[bid] = {"generator": "pads", "cell_name": bid, "gds_path": gds, "ports": ports,
                        "bbox_um": {"x0": 0, "y0": 0, "x1": 6, "y1": 3}}
        origins[bid] = {"x": offset, "y": 0}
    blocks = common.pin_table(groups, reports, origins)
    blocks["east"].grid = ([32], [1.42])
    conn, rejected, metal = R.plan(blocks, list(blocks), set(), 3)
    req = {"schema": "klt.gen_compose.request/1", "pdk": {"variant": common.PDK},
           "blocks": [{"id": bid, "generator_report": rep} for bid, rep in reports.items()],
           "placement": {"strategy": "explicit", "order": list(blocks), "origins_um": origins},
           "connectivity": [{"net": "N", **conn["N"]}],
           "routing": {"layer_role": R.H_ROLE, "width_um": R.W_PAD_UM, "cross_block_layer_role": R.V_ROLE},
           "options": {"cell_name": "endpoint_check", "output": "route.gds"}}
    with open(os.path.join(scratch, "route.json"), "w") as f:
        json.dump(req, f)
    rc, rep = common.klt(["gen-compose", "route.json", "--format", "json"], scratch)
    if rejected or rc or rep.get("unrouted_nets") != []:
        print(f"FAIL endpoints: gen-compose did not route N: {rep}")
        return 1
    layout = db.Layout()
    layout.read(os.path.join(scratch, "route.gds"))
    ok = True
    for plane, layer in ((R.H_ROLE, 10), (R.V_ROLE, 30)):
        drawn = db.Region(layout.top_cell().shapes(layout.layer(layer, 0)))
        allowed = db.Region()
        for rect in metal.rects[(plane, "N")]:
            allowed.insert(db.DBox(*rect).to_itype(layout.dbu))
        ok &= not drawn.is_empty() and (drawn - allowed).is_empty()
        for block in blocks.values():
            foreign = db.DBox(*R._pad(block.pins[1])).to_itype(layout.dbu)
            ok &= (drawn.sized(round(R.SPACE_UM / layout.dbu)) & db.Region(foreign)).is_empty()
    print(("PASS" if ok else "FAIL") + " endpoints: generated departure and arrival fit the model and clear both landings")
    return 0 if ok else 1


def cmd_emitters(root, scratch):
    """Route one EE leg through build_block and inspect the resulting SG13G2 metal and cuts."""
    _setup(root)
    import klayout.db as db
    from cells import common

    os.makedirs(scratch, exist_ok=True)
    netlist = os.path.join(scratch, "pair.spice")
    with open(netlist, "w") as f:
        f.write(".subckt pair C1 B1 EE C2 B2 VSS\n"
                "XQ1 C1 B1 EE VSS npn13G2v Nx=1\n"
                "XQ2 C2 B2 EE VSS npn13G2v Nx=1\n"
                ".ends pair\n")
    rec = common.build_block("pair", "pair", netlist, scratch, route=True)
    route = rec["routing"]
    layout = db.Layout()
    layout.read(os.path.join(scratch, "pair.gds"))
    top = layout.cell("pair")
    metal2, via1 = layout.layer(10, 0), layout.layer(19, 0)
    array = next(top.each_inst()).cell
    plates = db.Region(array.begin_shapes_rec(metal2)).merged()
    cuts = db.Region(array.begin_shapes_rec(via1))
    metal = db.Region(top.begin_shapes_rec(metal2)).merged()
    ok = (route["status"] == "routed" and route["unrouted_nets"] == [] and route["legs"].get("EE") == 1
          and plates.count() == 2 and plates.not_interacting(cuts).is_empty() and metal.count() == 1
          and db.Region(top.shapes(via1)).is_empty())
    print(("PASS" if ok else "FAIL") + f" emitters: {plates.count()} PDK plates, {metal.count()} routed Metal2 "
          f"component(s), {top.shapes(via1).size()} added Via1 cuts, unrouted {route['unrouted_nets']}")
    bad = 0 if ok else 1

    # The compose cell of a bjt_array block declares the block's own bbox as its one navigable
    # region (#665): without it gen-compose measures a between-block escape's run inside the
    # array against its pin's edge margin and refuses every emitter escape. The generator
    # report's own empty list is the negative control.
    def navigable(cell):
        b = cell["bbox_um"]
        return cell.get("navigable_regions") == [{"x0_um": b["x0"], "y0_um": b["y0"], "x1_um": b["x1"], "y1_um": b["y1"]}]

    with open(os.path.join(scratch, "pair.compose.json")) as f:
        hbt = [b["cell"] for b in json.load(f)["blocks"] if "cell" in b]
    ok = len(hbt) == 1 and navigable(hbt[0]) and not navigable({**hbt[0], "navigable_regions": []})
    print(("PASS" if ok else "FAIL") + f" emitters: {len(hbt)} bjt_array compose cell(s), navigable region "
          f"{hbt[0].get('navigable_regions') if hbt else None}; the generator's empty list is refused")
    return bad + (0 if ok else 1)


COMMANDS = {"plan": (cmd_plan, 1), "roundtrip": (cmd_roundtrip, 3), "labels": (cmd_labels, 3),
            "routing": (cmd_routing, 1), "fresh": (cmd_fresh, 2), "legs": (cmd_legs, 1),
            "hbt": (cmd_hbt, 1), "bands": (cmd_bands, 1), "endpoints": (cmd_endpoints, 2),
            "emitters": (cmd_emitters, 2)}


def main(argv):
    if len(argv) < 2 or argv[1] not in COMMANDS or len(argv) - 2 != COMMANDS[argv[1]][1]:
        print(__doc__, file=sys.stderr)
        return 2
    return COMMANDS[argv[1]][0](*argv[2:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
