#!/usr/bin/env python3
"""Build the negative-control GDS streams the local layout harnesses feed their checkers.

usage: layout_top_fixtures.py [--vco-scaffold] <top.gds> <out_dir>

Default mode (scripts/test-layout-top.sh) writes edited, intr, vctrl_vss, vctrl_cut, vco_gnd_cut,
translated_ground, translated_ground_cut, mc_tower_short, fb_label_floating, psp_label_edge, psp_label_off,
ind_intr, ind_touch, ind_shift, ind_missing, ind_dup, ind_array, ind_rot, ind_mirror, ind_nested and ind_away (.gds) into
<out_dir>. Every fixture is read back and the property it exists to exercise is asserted; a
fixture that cannot discriminate exits non-zero with a message, which the caller scores as a
harness failure rather than a passing control.
--vco-scaffold (scripts/test-layout-vco.sh) writes vco_edited, intruder and cut_ring (.gds): the
same VCO edit and keep-out intruder as edited / intr, plus the guard ring (Activ) with its left
side cut out. klt's own refusal status lines discriminate those, so they carry no readback guard.
Run as `python -I` with a python that can import klayout.
"""
import sys
from pathlib import Path
import klayout.db as db


def load_layout(path):
    ly = db.Layout()
    ly.read(path)
    return ly


def direct_placements(ly, cell_index):
    """(element count, cplx trans) of each direct placement of cell_index under lc_pll_top."""
    return [(i.cell_inst.size(), str(i.cplx_trans)) for i in ly.cell("lc_pll_top").each_inst()
            if i.cell.cell_index() == cell_index]


def first_ind_marker(ly):
    """First merged 27/0 marker polygon of the vco cell, in the vco cell's own frame."""
    return next(db.Region(ly.cell("vco").begin_shapes_rec(ly.layer(27, 0))).merged().each())


def vco_edit(ly, path):
    """A shape inside the VCO cell: the placed subtree must then differ from the pinned stream."""
    ly.cell("vco").shapes(ly.layer(8, 0)).insert(db.Box(0, 0, 1000, 1000)); ly.write(path)


def keepout_intruder(ly, path):
    """An intruder box on 8/0 inside the keep-out margin, outside the VCO: keepout-check flags it."""
    ly.cell("lc_pll_top").shapes(ly.layer(8, 0)).insert(db.Box(-320000, 100000, -315000, 105000)); ly.write(path)


def cut_ring(ly, path):
    """The guard ring (Activ, 1/0) minus a box on its left side: ring-check reports it broken."""
    ring = ly.cell("lc_pll_top").shapes(ly.layer(1, 0))
    cut = db.Region(db.Box(-332000, 100000, -330000, 102000))
    kept = db.Region(ring) - cut
    ring.clear(); ring.insert(kept); ly.write(path)


def tm2_labels(ly, text):
    """The VCO's own `text` labels on TopMetal2 (134/25), in top-level dbu coordinates."""
    inst, = (i for i in ly.cell("lc_pll_top").each_inst() if i.cell.name == "vco")
    return {inst.cplx_trans * (it.trans() * db.Point(it.shape().text_trans.disp))
            for it in inst.cell.begin_shapes_rec(ly.layer(134, 25))
            if it.shape().is_text() and it.shape().text_string == text}


def translated_ground_label(source, path):
    """Move only the ground text into a translated VCO child, preserving its physical location."""
    ly = load_layout(source)
    top, vco, li = ly.cell("lc_pll_top"), ly.cell("vco"), ly.layer(134, 25)
    inst, = (i for i in top.each_inst() if i.cell == vco)
    ground, = tm2_labels(ly, "0")
    vss, = (db.Point(s.text_trans.disp) for s in top.shapes(ly.layer(67, 25)).each(db.Shapes.STexts)
            if s.text_string == "VSS")
    # The child's local text sits at the top-level VSS landing. A vector transform
    # drops the child translation and falsely probes VSS even with the tie cut.
    label, = (it.shape() for it in vco.begin_shapes_rec(li)
              if it.shape().is_text() and it.shape().text_string == "0")
    label.delete()
    child = ly.create_cell("translated_ground_label")
    child.shapes(li).insert(db.Text("0", db.Trans(vss.x, vss.y)))
    p = inst.cplx_trans.inverted() * ground
    vco.insert(db.CellInstArray(child.cell_index(), db.Trans(p - vss)))

    # Also give the VCO instance a nonidentity placement, compensating in its own
    # frame so every physical shape and label remains where it was before.
    shift = db.Trans(10000, 20000)
    vco.transform(shift.inverted())
    inst.trans = inst.trans * shift
    ly.write(path)

    original, moved = load_layout(source), load_layout(path)
    if tm2_labels(moved, "0") != {ground}:
        sys.exit("translated-ground: ground label moved in the top-level frame; fixture cannot discriminate")
    placed, = (i for i in moved.cell("lc_pll_top").each_inst() if i.cell.name == "vco")
    if placed.trans == db.Trans():
        sys.exit("translated-ground: VCO placement read back as identity; fixture cannot discriminate")
    local_text, = (it.shape().text_trans.disp
                   for it in placed.cell.begin_shapes_rec(moved.layer(134, 25))
                   if it.shape().is_text() and it.shape().text_string == "0")
    if db.Point(local_text) != vss:
        sys.exit("translated-ground: ground text no longer sits at VSS in its child frame; fixture cannot discriminate")
    for index in original.layer_indexes():
        info = original.get_info(index)
        before = db.Region(original.cell("lc_pll_top").begin_shapes_rec(index))
        after = db.Region(moved.cell("lc_pll_top").begin_shapes_rec(moved.layer(info)))
        if not (before ^ after).is_empty():
            sys.exit(f"translated-ground: drawing geometry changed on {info}; fixture cannot discriminate")

    # Check the router's layer-specific lookup in the VCO's own frame as well.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layout"))
    from gen_integrated import pins
    local = placed.cplx_trans.inverted() * ground
    if pins(moved, placed.cell, layer=134)["0"] != (134, local.to_dtype(moved.dbu)):
        sys.exit("translated-ground: router did not locate the ground label in VCO coordinates; refusing")


def conductor_faults(g, t):
    """Open the tuning and ground connections independently, and short VCTRL to VSS."""
    # Run a vertical TopMetal2 bridge from the VCTRL landing south to the VSS tie.
    # This remains west of the VDDV strap instead of crossing it along the VCO's bottom edge.
    ly = load_layout(g)
    top, li = ly.cell("lc_pll_top"), ly.layer(134, 0)
    vco_inst, = (i for i in top.each_inst() if i.cell.name == "vco")
    vco_tm2 = db.Region(vco_inst.cell.begin_shapes_rec(li)).transformed(vco_inst.cplx_trans)
    ctl, gnd = tm2_labels(ly, "VCTRL"), tm2_labels(ly, "0")
    if len(ctl) != 1 or len(gnd) != 1:
        sys.exit("vctrl-vss: %d TopMetal2 VCTRL and %d TopMetal2 `0` labels in the VCO, wanted one each; "
                 "fixture cannot discriminate" % (len(ctl), len(gnd)))
    a, b = ctl.pop(), gnd.pop()
    vss, = (db.Point(s.text_trans.disp) for s in top.shapes(ly.layer(67, 25)).each(db.Shapes.STexts)
            if s.text_string == "VSS")
    south = vss.y - 20000
    if (db.Region(db.Box(a.x - 500, a.y - 500, a.x + 500, a.y + 500)) & vco_tm2).is_empty():
        sys.exit("vctrl-vss: no VCO TopMetal2 under VCTRL label; fixture cannot discriminate")
    if (db.Region(db.Box(a.x - 500, south - 500, a.x + 500, south + 500)) & db.Region(top.shapes(li))).is_empty():
        sys.exit("vctrl-vss: no top-level TopMetal2 at the VSS tie; fixture cannot discriminate")
    top.shapes(li).insert(db.Box(a.x - 500, south - 500, a.x + 500, a.y + 500))
    ly.write(t + "/vctrl_vss.gds")

    # Break only the top-level contact to the VCO's VCTRL landing. The pinned
    # cell keeps its own metal and both of its electrically connected VCTRL labels.
    contact = db.Region(db.Box(a.x - 1, a.y - 1, a.x + 1, a.y + 1))
    landing = vco_tm2.merged().interacting(contact)
    ly = load_layout(g)
    top, li = ly.cell("lc_pll_top"), ly.layer(134, 0)
    drawn = db.Region(top.shapes(li))
    if (drawn & landing).is_empty():
        sys.exit("vctrl-cut: no top-level TopMetal2 on VCTRL; fixture cannot discriminate")
    top.shapes(li).clear()
    top.shapes(li).insert(drawn - landing.sized(1))
    ly.write(t + "/vctrl_cut.gds")

    # The top cell's own TopMetal2 removed from a window on the tie's vertical run, 190-200 um
    # below the `0` landing: the VCO ground no longer reaches the VSS landing.
    ly = load_layout(g)
    top, li = ly.cell("lc_pll_top"), ly.layer(134, 0)
    window = db.Region(db.Box(b.x - 5000, b.y - 200000, b.x + 5000, b.y - 190000))
    own = db.Region(top.shapes(li))
    if (own & window).is_empty():
        sys.exit("vco-gnd-cut: no top-level TopMetal2 in the cut window; fixture cannot discriminate")
    top.shapes(li).clear()
    top.shapes(li).insert(own - window)
    cut_path = t + "/vco_gnd_cut.gds"
    ly.write(cut_path)

    translated_ground_label(g, t + "/translated_ground.gds")
    translated_ground_label(cut_path, t + "/translated_ground_cut.gds")


def floating_label(g, t):
    """#37: the top cell's FB text moved off the metal it names. Every drawn shape stays, so the
    pin probes still pass and only the text check can refuse it: a `<metal>/25` text attaches to
    `<metal>/0` shapes at its point, and over none it names no net."""
    ly = load_layout(g)
    top = ly.cell("lc_pll_top")
    found = [(i, s) for i in ly.layer_indexes() for s in top.shapes(i).each(db.Shapes.STexts)
             if s.text_string == "FB"]
    if len(found) != 1:
        sys.exit("floating-label: %d FB texts in the top cell, wanted one; fixture cannot discriminate" % len(found))
    index, shape = found[0]
    info = ly.get_info(index)
    metal = db.Region(top.begin_shapes_rec(ly.layer(info.layer, 0)))
    p = shape.text_trans.disp

    def under(q):
        return not metal.interacting(db.Region(db.Box(q.x - 1500, q.y - 1500, q.x + 1500, q.y + 1500))).is_empty()

    if not under(p):
        sys.exit("floating-label: the FB text does not sit on %d/0; fixture cannot discriminate" % info.layer)
    q = next((db.Point(p.x, p.y + 1000 * step) for step in range(1, 400)
              if not under(db.Point(p.x, p.y + 1000 * step))), None)
    if q is None:
        sys.exit("floating-label: no clear %d/0 within 400 um north of the FB text; fixture cannot discriminate" % info.layer)
    top.shapes(index).erase(shape)
    top.shapes(index).insert(db.Text("FB", db.Trans(q.x, q.y)))
    ly.write(t + "/fb_label_floating.gds")

    moved = load_layout(t + "/fb_label_floating.gds")
    top = moved.cell("lc_pll_top")
    if [(moved.get_info(i).layer, s.text_trans.disp.x, s.text_trans.disp.y)
            for i in moved.layer_indexes() for s in top.shapes(i).each(db.Shapes.STexts)
            if s.text_string == "FB"] != [(info.layer, q.x, q.y)]:
        sys.exit("floating-label: the FB text did not read back where it was moved; fixture cannot discriminate")
    metal = db.Region(top.begin_shapes_rec(moved.layer(info.layer, 0)))
    if not metal.interacting(db.Region(db.Box(q.x - 1500, q.y - 1500, q.x + 1500, q.y + 1500))).is_empty():
        sys.exit("floating-label: the moved FB text still sits on %d/0; fixture cannot discriminate" % info.layer)
    original = load_layout(g)
    for i in original.layer_indexes():
        info = original.get_info(i)
        before = db.Region(original.cell("lc_pll_top").begin_shapes_rec(i))
        after = db.Region(moved.cell("lc_pll_top").begin_shapes_rec(moved.layer(info)))
        if not (before ^ after).is_empty():
            sys.exit(f"floating-label: drawing geometry changed on {info}; fixture cannot discriminate")


def edge_labels(g, t):
    """#37: the top cell's PSP text on the edge of its conductor (psp_label_edge, attached) and one
    database unit past it (psp_label_off, names no net). A probe that searches a box around the
    point, as LayoutToNetlist.probe_net does, accepts both."""
    for name, past in (("psp_label_edge", 0), ("psp_label_off", 1)):
        ly = load_layout(g)
        top = ly.cell("lc_pll_top")
        (index, shape), = ((i, s) for i in ly.layer_indexes() for s in top.shapes(i).each(db.Shapes.STexts)
                           if s.text_string == "PSP")
        metal = db.Region(top.begin_shapes_rec(ly.layer(ly.get_info(index).layer, 0))).merged()
        p = db.Point(shape.text_trans.disp)
        pad, = (poly for poly in metal.each() if poly.inside(p))
        edge = next(x for x in range(p.x, pad.bbox().right + 1) if not pad.inside(db.Point(x + 1, p.y)))
        q = db.Point(edge + past, p.y)
        top.shapes(index).erase(shape)
        top.shapes(index).insert(db.Text("PSP", db.Trans(q.x, q.y)))
        ly.write(f"{t}/{name}.gds")

        moved = load_layout(f"{t}/{name}.gds")
        got = [db.Point(s.text_trans.disp) for s in moved.cell("lc_pll_top").shapes(
               moved.layer(ly.get_info(index))).each(db.Shapes.STexts) if s.text_string == "PSP"]
        if got != [q]:
            sys.exit(f"{name}: the PSP text read back at {got}, wanted {q}; fixture cannot discriminate")
        if any(poly.inside(q) for poly in metal.each()) == bool(past):
            sys.exit(f"{name}: the PSP text at {q} is on the wrong side of the edge; fixture cannot discriminate")
        if metal.interacting(db.Region(db.Box(q.x - 1, q.y - 1, q.x + 1, q.y + 1))).is_empty():
            sys.exit(f"{name}: the PSP text at {q} is over one unit off its conductor; fixture cannot discriminate")


def pin_tower_short(g, t):
    """#665: the tall tower pad the router once drew on Metal2 at the prescaler's MC pin. The
    prescaler is placed mirrored, so the pad's second half points at the cell's -y, where the
    planner runs another net's track 0.21 um from the pin's own pad. scripts/check-top-connectivity.py
    must refuse it; the guards prove the pad reaches cell metal that is not the pin's."""
    ly = load_layout(g)
    top, li = ly.cell("lc_pll_top"), ly.layer(10, 0)
    inst, = (i for i in top.each_inst() if i.cell.name == "lcpll_prescaler")
    pin, = (inst.cplx_trans * db.Point(s.text_trans.disp)
            for s in inst.cell.shapes(ly.layer(8, 25)).each(db.Shapes.STexts) if s.text_string == "MC")
    cell_m2 = db.Region(inst.cell.begin_shapes_rec(li)).transformed(inst.cplx_trans)
    square = db.Region(db.Box(pin.x - 210, pin.y - 210, pin.x + 210, pin.y + 210))
    tall = db.Box(pin.x - 210, pin.y - 210, pin.x + 210, pin.y + 630)
    if not (cell_m2 & square).is_empty():
        sys.exit("mc-tower-short: the prescaler draws its own Metal2 on the MC pin, so Metal2 the pad "
                 "reaches may be the pin's own; fixture cannot discriminate")
    if (cell_m2 & db.Region(tall)).is_empty():
        sys.exit("mc-tower-short: the tall pad reaches no prescaler Metal2; fixture cannot discriminate")
    top.shapes(li).insert(tall)
    ly.write(t + "/mc_tower_short.gds")


def vco_scaffold(g, t):
    ly = load_layout(g)   # 1: a shape inside the VCO cell
    vco_edit(ly, t + "/vco_edited.gds")
    ly = load_layout(g)   # 2: an intruder inside the keep-out margin, outside the VCO
    keepout_intruder(ly, t + "/intruder.gds")
    ly = load_layout(g)   # 3: cut the guard ring (Activ) on its left side
    cut_ring(ly, t + "/cut_ring.gds")


def main(g, t):
    ly = load_layout(g)
    vco_edit(ly, t + "/edited.gds")
    ly = load_layout(g)
    keepout_intruder(ly, t + "/intr.gds")
    conductor_faults(g, t)
    pin_tower_short(g, t)    # #665: a pin tower pad joining a neighbouring prescaler net to MC
    floating_label(g, t)     # #37: a top-level net text over no conductor of its metal
    edge_labels(g, t)        # #37: a top-level net text on its conductor's edge, and one unit past it
    # #361: a 5 um TopMetal2 box on a 27/0 marker's own bbox centre, drawn on the top cell the way a
    # rerouted VDDV strap would be. The markers are two octagons with a channel between them (their
    # joint bbox centre falls inside that channel), so the centre of ONE marker is used, and the guard
    # must prove the box landed on marker material -- otherwise the refusal below proves nothing.
    ly = load_layout(g)
    mark = first_ind_marker(ly)
    c = mark.bbox().center()
    indbox = db.Box(c.x - 2500, c.y - 2500, c.x + 2500, c.y + 2500)
    if (db.Region(indbox) & db.Region(mark)).is_empty():
        sys.exit("ind-intruder: a box at the 27/0 bbox centre (%d, %d) misses the marker; fixture cannot discriminate" % (c.x, c.y))
    ly.cell("lc_pll_top").shapes(ly.layer(134, 0)).insert(indbox); ly.write(t + "/ind_intr.gds")
    # ... and the zero-clearance edge case: the same box butted exactly against a marker's bottom
    # edge -- touching without overlapping. Guarded both ways: it must not overlap (that case is the
    # fixture above) and it must touch (a box that stops short would never exercise distance 0).
    ly = load_layout(g)
    mark = first_ind_marker(ly)
    bot = min((e for e in mark.each_edge() if e.p1.y == e.p2.y), key=lambda e: e.p1.y)
    mid = (bot.p1.x + bot.p2.x) // 2
    tbox = db.Box(mid - 2500, bot.p1.y - 5000, mid + 2500, bot.p1.y)
    if not (db.Region(tbox) & db.Region(mark)).is_empty():
        sys.exit("ind-touch: the butted box overlaps the marker; wanted touch-only")
    if (db.Region(tbox) & db.Region(mark).sized(1)).is_empty():
        sys.exit("ind-touch: the butted box does not reach the marker; fixture cannot discriminate")
    ly.cell("lc_pll_top").shapes(ly.layer(134, 0)).insert(tbox); ly.write(t + "/ind_touch.gds")

    # #369: placement fixtures. indclear.py reads the markers in the vco cell's own frame, so any
    # placement other than one direct, single-element, identity-transform instance must be refused
    # instead of silently mis-measured. ind_shift is the issue's measured false pass: the shifted
    # markers overlap the top cell's own metal (292 um^2 on the committed stream) while the
    # pre-guard checker still reports 23.00 um. The array uses a POSITIVE Y pitch -- KLayout
    # normalizes a negative-pitch array to a displaced origin on readback (verified in #369), which
    # would test the transform leg, not the multiplicity leg this fixture exists for.
    def replace_vco(path, build, expect):
        """Rewrite the stream with the top cell's direct vco placements replaced, then re-read and
        require the recorded placement state -- (element count, cplx trans) per direct record -- so
        a KLayout normalization on write cannot quietly substitute a different fixture."""
        ly = load_layout(g)
        top, vco = ly.cell("lc_pll_top"), ly.cell("vco")
        for i in [i for i in top.each_inst() if i.cell.cell_index() == vco.cell_index()]:
            top.erase(i)
        for a in build(vco.cell_index()):
            top.insert(a)
        ly.write(path)
        ly = load_layout(path)
        got = direct_placements(ly, ly.cell("vco").cell_index())
        if got != expect:
            sys.exit("ind-placement: %s read back as %s, wanted %s; fixture cannot discriminate"
                     % (path, got, expect))

    replace_vco(t + "/ind_shift.gds",
                lambda ci: [db.CellInstArray(ci, db.Trans(db.Trans.R0, 0, -50000))],
                [(1, "r0 *1 0,-50000")])
    replace_vco(t + "/ind_missing.gds", lambda ci: [], [])
    replace_vco(t + "/ind_dup.gds",
                lambda ci: [db.CellInstArray(ci, db.Trans()),
                            db.CellInstArray(ci, db.Trans(db.Trans.R0, 281000, -185000))],
                [(1, "r0 *1 0,0"), (1, "r0 *1 281000,-185000")])
    replace_vco(t + "/ind_array.gds",
                lambda ci: [db.CellInstArray(ci, db.Trans(), db.Vector(0, 50000), db.Vector(0, 0), 2, 1)],
                [(2, "r0 *1 0,0")])
    replace_vco(t + "/ind_rot.gds",
                lambda ci: [db.CellInstArray(ci, db.Trans(db.Trans.R90, 0, 0))],
                [(1, "r90 *1 0,0")])
    replace_vco(t + "/ind_mirror.gds",
                lambda ci: [db.CellInstArray(ci, db.Trans(db.Trans.M0, 0, 0))],
                [(1, "m0 *1 0,0")])
    # #373: nested-placement fixture. The direct vco is left untouched (one identity instance, so
    # every direct leg above still passes) while a holder cell placed at the origin carries a second
    # vco at (0, -50 um) through one intermediate cell -- the issue's measured false pass: the
    # translated IND marker overlaps the top cell's own top metal by 292.22 um^2 while the pre-#373
    # checker still reported 23.00 um. The intermediate cell puts vco TWO levels below the holder,
    # so the readback guard's called_cells() test holds only while called_cells() stays transitive
    # -- the property the hierarchy guard relies on for "at any depth".
    ly = load_layout(g)
    top, vco = ly.cell("lc_pll_top"), ly.cell("vco")
    holder, mid = ly.create_cell("nest_holder"), ly.create_cell("nest_mid")
    mid.insert(db.CellInstArray(vco.cell_index(), db.Trans(db.Trans.R0, 0, -50000)))
    holder.insert(db.CellInstArray(mid.cell_index(), db.Trans()))
    top.insert(db.CellInstArray(holder.cell_index(), db.Trans()))
    ly.write(t + "/ind_nested.gds")
    ly = load_layout(t + "/ind_nested.gds")
    vi, hi = ly.cell("vco").cell_index(), ly.cell("nest_holder").cell_index()
    direct = direct_placements(ly, vi)
    if direct != [(1, "r0 *1 0,0")]:
        sys.exit("ind-nested: the direct placement read back as " + str(direct)
                 + ", wanted [(1, 'r0 *1 0,0')]; a direct leg would fire instead of the nested one")
    hpl = direct_placements(ly, hi)
    if hpl != [(1, "r0 *1 0,0")] or vi not in ly.cell("nest_holder").called_cells():
        sys.exit("ind-nested: the holder-to-vco path read back as " + str(hpl)
                 + "; fixture cannot discriminate")
    # ... and the scoping control for the same guard: a cell that calls vco but is placed NOWHERE
    # under lc_pll_top must not affect the result -- only the hierarchy rooted at the top cell is
    # the checker's business. away_holder becomes a second top-level cell of its own.
    ly = load_layout(g)
    away = ly.create_cell("away_holder")
    away.insert(db.CellInstArray(ly.cell("vco").cell_index(), db.Trans(db.Trans.R0, 0, -50000)))
    ly.write(t + "/ind_away.gds")
    ly = load_layout(t + "/ind_away.gds")
    ai, vi = ly.cell("away_holder").cell_index(), ly.cell("vco").cell_index()
    if vi not in ly.cell("away_holder").called_cells() or ai in ly.cell("lc_pll_top").called_cells():
        sys.exit("ind-away: the out-of-tree holder is in-tree or holds no vco; fixture cannot discriminate")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--vco-scaffold"]:
        args, build = args[1:], vco_scaffold
    else:
        build = main
    if len(args) != 2:
        sys.exit("usage: layout_top_fixtures.py [--vco-scaffold] <top.gds> <out_dir>")
    build(args[0], args[1])
