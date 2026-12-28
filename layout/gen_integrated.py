#!/usr/bin/env python3
"""Integrated top layout: gen_top.py output (VCO + keep-out + guard ring + fill) plus the six
loop-block cells from gen_cells.py, placed and routed. Writes layout/top.gds and layout/provenance.json.

    layout/gen_integrated.py [--write | --check]

--write regenerates layout/provenance.json and refreshes layout/top.gds only when the geometry
actually changed (GDS records carry wall-clock timestamps, so an unchanged design still produces a
different byte stream, and those bytes are what manifests/layout.attest.json pins -- #257);
--check regenerates into layout/build/ and exits 1 if the top-cell geometry digest differs from the
committed provenance.

Needs the `klayout` Python module and the same inputs as gen_top.py / gen_cells.py (fetched VCO, klt, PDK).

Routing is a placement-level global route, not a signoff route (DRC/LVS/PEX are #36/#37/#41):
  - tank nets VOP/VON (VCO OUTP/OUTN -> prescaler INP/INN): single-layer TopMetal1 (126/0), 2 um wide.
  - VCTRL: TopVia2 at the loop-filter pin, then TopMetal2 to the VCO tuning pin.
  - other inter-block signal nets: Metal5 horizontal / Metal4 vertical, 1 um wide.
  - supplies (#344): VDD and VSS are stars from a labelled top-level landing pad on the south edge
    (Metal5 horizontal / Metal4 vertical, 1 um wide) reaching every block cell's supply port and the
    divider's M0-M3/A0-A2 rail tie-offs (XDIV in design/netlist/pll_top.spice: M0 M1 M2 M3 = VSS VSS
    VDD VDD, A0 A1 A2 = VSS VSS VDD), and -- VSS only -- the top-level p+ guard ring (the substrate
    tap this top draws; cell-internal bulk ties are #343's boundary). VDDV is its own branch (#344,
    spec section 5): a 4 um TopMetal2 strap from a labelled landing straight to the VCO's TopMetal2
    VDD bar, never joined on-chip to VDD. TopMetal2 and TopVia1/2 are outside the keep-out's
    forbidden set, so the strap crosses it legally.
  - the VCO ground `0` is tied the same way (#670): a 4 um TopMetal2 strap from the VSS landing to
    the VCO's TopMetal2 `0` landing, on a fixed path south of the VDDV landing.
  - external pins REF, IREFCP, LOCK are stubs from a labelled top-level landing to their block pin.
  - every endpoint gets a via stack from the pin's layer to the route layer. A landing's via tower
    is drawn once; a signal star's base-pin stack is still drawn per leg, and a leg's collision
    check excludes only shapes this generator drew for the same net (never cell internals).
  - a net's text goes on the metal its first wire leaves the base pin on, over a conductor of
    that metal. A text over no conductor names no net, and the build refuses one.
  - every route polygon is checked against all other geometry on its layer (the VCO, the cells, earlier
    routes); a net whose pin-access stack or wire overlaps foreign geometry is recorded in the route
    record as `collisions`, never silently accepted. Paths are chosen collision-free where one exists.
    Nothing is left unrouted (`not_routed` is empty): the VCO ground tie landed in #670.
  - on legs without a VCO endpoint, forbidden-layer wires and pads must also clear the VCO
    keep-out. This includes landing towers. An unroutable leg stops the build before publication.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys

import klayout.db as db

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import gen_top  # noqa: E402
from cells import common  # noqa: E402
from cells.routing_contract import declared_routed  # noqa: E402

BUILD = os.path.join(ROOT, "layout", "build")
CELLS_DIR = os.path.join(BUILD, "cells")
OUT_GDS = os.path.join(ROOT, "layout", "top.gds")
PROV = os.path.join(ROOT, "layout", "provenance.json")
TOP = "lc_pll_top"

# Metal stack bottom -> top: (name, layer, datatype), via between level i and i+1.
METALS = [("Metal1", 8), ("Metal2", 10), ("Metal3", 30), ("Metal4", 50), ("Metal5", 67), ("TopMetal1", 126),
          ("TopMetal2", 134)]
VIAS = [19, 29, 49, 66, 125, 133]       # Via1, Via2, Via3, Via4, TopVia1, TopVia2
VIA_UM = [0.19, 0.19, 0.19, 0.19, 0.42, 0.9]
PAD_UM = [0.7, 0.7, 0.7, 0.7, 0.7, 2.0, 4.0]
LEVEL = {m[1]: i for i, m in enumerate(METALS)}
KEEPOUT_LAYERS = {gen_top.LAYERS[name] for name in gen_top.FORBIDDEN_LAYERS}
W_TANK, W_SIG = 2.0, 1.0              # TopMetal1 minimum width; Metal4/5 signal width
W_SUP, W_TM2 = 1.0, 4.0               # Metal4/5 supply width (divider M/A pin pitch 1.74 um); TopMetal2 straps
CELL_PIN_PAD_UM = 0.42                  # via-tower pad at a routed-cell pin: the cell's own pad size
CELL_PLANES = (10, 30)                  # the cell planners' routing planes: Metal2 and Metal3
CELL_PIN_SPACE_UM = common.routing.SPACE_UM   # what a cell planner keeps clear around a pin's pad
CHAN_STEP = 20.0
SPAN_UM = 200.0                       # channel search reaches this far outside an endpoint pair's bbox
M1B_SP_UM = 0.18                      # native M1.b Metal1 spacing; the pad trim keeps this to foreign Metal1

# Cell placements: name -> (transform, origin_um). Prescaler is mirrored about the x axis so its
# INP/INN (y = 1.8 um in the cell) face the VCO above it, INP left of INN as OUTP is left of OUTN.
# The committed origin puts the split input pair (layout/cells/prescaler.py) each under its own
# tank pin -- INP label at cell (3.87, 1.775), INN 240 um right -- against vco OUTP/OUTN at
# x = -120/+120, and holds the cell clear of the guard ring (its pSD extends to y = -132.33,
# gen_top.py RING_GAP_UM + RING_W_UM below the VCO bbox, sized out for Activ enclosure): 0.67 um
# pSD-to-pSD against psd.space.1's 0.31 um, the closest placement a clean DRC allows. The
# candidates that were tried for this floorplan, and why the pin positions and the keep-out bound
# every one of them, are recorded in the dated tank-floorplan record under layout/ (#345).
PRESC_TOP_Y = -133.0
PLACE = {
    "lcpll_prescaler": ("M0", (-123.87, PRESC_TOP_Y)),
    # The banded divider is 245 x 422 um. Keep all of it, and so every pin its routes leave from,
    # south of the VCO keep-out (bottom edge y = -126.03), and 10 um east of the loop filter.
    "lcpll_divider": ("R0", (455.0, -560.0)),
    # The prescaler trunks reach y = -298.48. Keep the filter, its landings and
    # the lock detector on the shelves below them.
    "lcpll_loopfilter": ("R0", (-440.0, -495.0)),
    # The single-row PFD fits above the charge pump. Keep the wider lock detector
    # south of the loop filter and the external landing towers.
    "lcpll_pfd": ("R0", (-440.0, -175.0)),
    "lcpll_cp": ("R0", (-380.0, -230.0)),
    "lcpll_lockdet": ("R0", (-185.0, -615.0)),
}
PSP_FLOOR_Y = -300.0                    # between the prescaler (bottom -298.48) and the loop filter (top -308.77)
# net -> list of (cell, port).
NETS = {
    "VOP": [("vco", "OUTP"), ("lcpll_prescaler", "INP")],
    "VON": [("vco", "OUTN"), ("lcpll_prescaler", "INN")],
    "VCTRL": [("lcpll_loopfilter", "VCTRL"), ("vco", "VCTRL")],
    "VCP": [("lcpll_cp", "VOUT"), ("lcpll_loopfilter", "VIN")],
    "UP": [("lcpll_pfd", "UP"), ("lcpll_cp", "UP"), ("lcpll_lockdet", "UP")],
    "DN": [("lcpll_pfd", "DN"), ("lcpll_cp", "DN"), ("lcpll_lockdet", "DN")],
    "FB": [("lcpll_divider", "FB"), ("lcpll_pfd", "FB")],
    "MC": [("lcpll_divider", "MC"), ("lcpll_prescaler", "MC")],
    "PSP": [("lcpll_prescaler", "OUTP"), ("lcpll_divider", "INP")],
    "PSN": [("lcpll_prescaler", "OUTN"), ("lcpll_divider", "INN")],
    "IREFPS": [("lcpll_prescaler", "IREF"), ("lcpll_divider", "IREF")],
}
TANK = ("VOP", "VON")
ROUTED_CELLS = frozenset(declared_routed())

# ---- Supplies and external pins (#344) -------------------------------------------------------------
# Top-level landings: labelled pads on the south edge, 20 um below the loop-filter bottom edge
# (the lowest placed geometry). One landing per pll_top external supply/signal port; each is the
# star base of its net, so no two endpoints of a net share conductor except at the landing itself.
LAND_Y = -515.0
LANDING_X = {"REF": -420.0, "IREFCP": -320.0, "VSS": -220.0, "VDD": -120.0, "VDDV": 0.0, "LOCK": 120.0}
# XDIV tie-offs in design/netlist/pll_top.spice: M0 M1 M2 M3 = VSS VSS VDD VDD, A0 A1 A2 = VSS VSS VDD.
DIV_TIES = {"M0": "VSS", "M1": "VSS", "M2": "VDD", "M3": "VDD", "A0": "VSS", "A1": "VSS", "A2": "VDD"}
_tie_ends = {net: [("lcpll_divider", p) for p, t in sorted(DIV_TIES.items()) if t == net]
             for net in ("VDD", "VSS")}
# Guard-ring tie: on the ring's south arm centre line (the ring is drawn by gen_top.py at VCO
# bbox + KEEPOUT_UM + RING_GAP_UM, 1 um wide) -- west of centre, clear of the keep-out (bbox + 20).
RING_TIE_X = -160.0
# Landings whose tower rises to TopMetal2: VDDV (its strap) and VSS (the VCO ground tie below).
TM2_LANDINGS = ("VDDV", "VSS")

# VCO ground tie (#670). The pinned VCO exposes its ground `0` as a TopMetal2 landing on its bottom
# guard-ring bar (2AMLogic/sg13g2-vco#427). One 4 um TopMetal2 strap from the VSS landing to it, on
# the VDDV strap's layers, which are outside the keep-out's forbidden set. The path is fixed, not
# searched: the VDDV strap (x = 0, landing to VCO bar) splits the TopMetal2 plane below the VCO into
# a west half holding the VSS landing and an east half holding the `0` landing, so the tie passes
# south of the VDDV landing and climbs to the pin from below; a searched path would either cross
# the VDDV strap or run through the VCO. It follows the reference netlist (XVCO VCTRL VOP VON VDDV
# VSS vco); spec section 5's quiet-versus-digital return split stays #38's floorplan decision.
VSS_TIE_SOUTH_UM = 20.0   # how far below the landings the tie crosses the VDDV landing column
VCO_GND = "VCO_GND"       # routes key: a second strap of net VSS, recorded apart from its supply star

# Select the exposed TopMetal2 landings explicitly. Both nets also have lower-metal
# labels in the VCO. OUTP/OUTN keep the core pads used for the tank routes.
VCO_PIN_LAYER = {"0": 134, "VCTRL": 134}

# net -> {"mode", "ends"}: ends[0] is the landing anchor; the rest are star endpoints.
SUPPLY_NETS = {
    "VDD": {"mode": "supply", "ends": _tie_ends["VDD"] + [
        ("lcpll_divider", "VDD"), ("lcpll_prescaler", "VDD"), ("lcpll_pfd", "VDD"),
        ("lcpll_cp", "VDD"), ("lcpll_lockdet", "VDD"),
    ]},
    "VSS": {"mode": "supply", "ends": _tie_ends["VSS"] + [
        ("lcpll_divider", "VSS"), ("lcpll_prescaler", "VSS"), ("lcpll_pfd", "VSS"),
        ("lcpll_cp", "VSS"), ("lcpll_lockdet", "VSS"), ("lcpll_loopfilter", "VSS"),
    ]},
    "VDDV": {"mode": "tm2", "ends": [("vco", "VDD")]},
}
EXT_NETS = {
    "REF": {"mode": "ext", "ends": [("lcpll_pfd", "REF")]},
    "IREFCP": {"mode": "ext", "ends": [("lcpll_cp", "IREF")]},
    "LOCK": {"mode": "ext", "ends": [("lcpll_lockdet", "LOCK")]},
}

# Approach the PFD inputs horizontally on Metal5 and its supplies vertically
# on Metal4. check-top-connectivity.py probes these endpoints on the stream.
FINAL_HORIZONTAL = {
    # CP VSS and VOUT share a column. Approach VSS on Metal5 to clear VOUT on Metal4.
    ("VSS", "lcpll_cp", "VSS"),
    ("FB", "lcpll_pfd", "FB"),
    ("REF", "lcpll_pfd", "REF"),
}

# Drop to the PFD supplies and lock detector on Metal4. A horizontal approach
# would traverse other pin towers or leave too little Metal5 spacing.
FINAL_VERTICAL = {
    ("VSS", "lcpll_prescaler", "VSS"),  # the horizontal approach grazes both tank-input towers
    ("VDD", "lcpll_pfd", "VDD"),
    ("VSS", "lcpll_pfd", "VSS"),
    ("VDD", "lcpll_lockdet", "VDD"),
    ("VSS", "lcpll_lockdet", "VSS"),
    ("UP", "lcpll_lockdet", "UP"),
    ("DN", "lcpll_lockdet", "DN"),
    ("LOCK", "lcpll_lockdet", "LOCK"),
}

NOT_ROUTED = {}   # nothing is left unrouted: the VCO ground tie landed in #670


def publish_stream(fresh, dest, fresh_digest):
    """Install `fresh` at `dest` only when the geometry actually differs (#257).

    GDS records carry wall-clock time (BGNLIB/BGNSTR), so re-running the generator on an
    unchanged design produces a different byte stream with identical geometry. `dest` is the
    stream whose sha256 manifests/layout.attest.json pins, so replacing it unconditionally
    silently invalidates the T1 item 2 attestation while --check -- a geometry digest -- keeps
    passing. Compare the digest of the stream already on disk, not a recorded field: the file is
    what the attestation pins.

    Returns True when `dest` was replaced, False when the committed bytes were kept.
    """
    if os.path.exists(dest):
        try:
            cur = db.Layout()
            cur.read(dest)
            cell = cur.cell(TOP)
        except Exception:               # unreadable/corrupt stream on disk: replace it
            cell = None
        if cell is not None and common.digest(cur, cell) == fresh_digest:
            return False
    shutil.copyfile(fresh, dest)
    return True


def build_base(vco, out):
    subprocess.run([sys.executable, os.path.join(HERE, "gen_top.py"), "--vco", vco, "--out", out],
                   check=True, stdout=subprocess.DEVNULL)


def load_cell(ly, name):
    """Read one cell stream into `ly`, return its cell.

    Sub-cell names are not rewritten here: gen_cells.py already prefixes each block's device cells
    (`lcpll_cp_nfet_w2_l0p5__core`), and copy_tree leaves the rest to KLayout's `$N` uniquifier, so a
    name two blocks share (`via_stack`, `npn13G2V`) lands as `via_stack$1` rather than merging.
    """
    other = db.Layout()
    other.read(os.path.join(CELLS_DIR, f"{name}.gds"))
    c = ly.create_cell(name)
    c.copy_tree(other.cell(name))
    return c


def pins(ly, cell, layer=None):
    """First label per text string -> (layer, DPoint in cell coordinates). Datatype is not kept: a pin
    is matched by layer number alone (LEVEL), while both VCO and loop-block port labels sit on the
    SG13G2 metal text purpose /25 (#416). `layer` keeps only the labels on that layer number: the
    pinned VCO stream names its ground `0` on more than one metal (VCO_PIN_LAYER)."""
    out = {}
    for li in ly.layer_indexes():
        info = ly.get_info(li)
        if layer is not None and info.layer != layer:
            continue
        for it in cell.begin_shapes_rec(li):
            s = it.shape()
            if s.is_text():
                # The label is a point, so instance translations must move it.
                p = it.trans() * db.Point(s.text_trans.disp)
                out.setdefault(s.text_string, (info.layer, db.DPoint(p.x * ly.dbu, p.y * ly.dbu)))
    return out


def trans_of(code, org):
    t = {"R0": db.DTrans.R0, "M0": db.DTrans.M0}[code]
    return db.DTrans(t, db.DVector(*org))


def box(dbu, cx, cy, w, h):
    return db.Box(round((cx - w / 2) / dbu), round((cy - h / 2) / dbu), round((cx + w / 2) / dbu), round((cy + h / 2) / dbu))


def wire(dbu, a, b, w):
    """Rectangle for a Manhattan segment a->b of width w, ends extended by w/2."""
    x0, x1 = sorted((a[0], b[0]))
    y0, y1 = sorted((a[1], b[1]))
    return db.Box(round((x0 - w / 2) / dbu), round((y0 - w / 2) / dbu), round((x1 + w / 2) / dbu), round((y1 + w / 2) / dbu))


def tall_pad(dbu, pt):
    """A routed-cell pin's tower pad: the cell's own pad width, and one pad taller toward +y."""
    h = CELL_PIN_PAD_UM / 2.0
    return db.Box(round((pt[0] - h) / dbu), round((pt[1] - h) / dbu),
                  round((pt[0] + h) / dbu), round((pt[1] + 3 * h) / dbu))


def stack(dbu, pt, lo, hi, cell_pin=False, square=()):
    """Shapes {layer: [Box]} for a via stack at pt from metal level lo to hi (indices into
    METALS). `cell_pin` (#343): the endpoint is a pin inside a routed loop-block cell, whose
    own routing already lands 0.42 um pads there -- a wider tower pad would notch against
    the neighbouring nets' pads in the same row, so the tower matches the cell's pad size.
    `square` (#665): the layers on which that pad stays the cell's own square, because the
    tall one would reach another net's metal there (Router.square_planes)."""
    shapes = {}
    for lv in range(lo, hi + 1):
        # TopVia1 needs the full Metal5 enclosure at each tank input.
        if cell_pin and lv < 5 and not (lv == 4 and hi >= 5):
            # tall, not wide: it reaches the cell's own escape metal above the pin (the
            # router lands a same-net stub there, and a square pad 0.15 um short of it is a
            # notch), while keeping the pin row's 0.5 um pad pitch to neighbouring nets
            pad = (box(dbu, pt[0], pt[1], CELL_PIN_PAD_UM, CELL_PIN_PAD_UM) if METALS[lv][1] in square
                   else tall_pad(dbu, pt))
            shapes.setdefault(METALS[lv][1], []).append(pad)
        else:
            shapes.setdefault(METALS[lv][1], []).append(box(dbu, pt[0], pt[1], PAD_UM[lv], PAD_UM[lv]))
        if lv < hi:
            shapes.setdefault(VIAS[lv], []).append(box(dbu, pt[0], pt[1], VIA_UM[lv], VIA_UM[lv]))
    return shapes


def length(pts):
    return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(pts, pts[1:]))


def candidates(p, q, span):
    """Manhattan paths p->q as lists of points, H-first or V-first, with an intermediate channel."""
    paths = [[p, (q[0], p[1]), q], [p, (p[0], q[1]), q]]
    lo_x, hi_x = min(p[0], q[0]) - span, max(p[0], q[0]) + span
    lo_y, hi_y = min(p[1], q[1]) - span, max(p[1], q[1]) + span
    x = lo_x
    while x <= hi_x:
        paths.append([p, (x, p[1]), (x, q[1]), q])
        x += CHAN_STEP
    y = lo_y
    while y <= hi_y:
        paths.append([p, (p[0], y), (q[0], y), q])
        y += CHAN_STEP
    # dedupe zero-length legs
    clean = []
    for path in paths:
        pts = [path[0]]
        for pt in path[1:]:
            if abs(pt[0] - pts[-1][0]) > 1e-9 or abs(pt[1] - pts[-1][1]) > 1e-9:
                pts.append(pt)
        if len(pts) >= 2:
            clean.append(pts)
    clean.sort(key=length)
    return clean


def path_shapes(dbu, pts, tank, width=None, tm2=False):
    """Wire + via shapes for a Manhattan path (excluding endpoint stacks). Tank: all TM1.
    tm2 (#344): all TopMetal2 at the strap width. Else H=Metal5, V=Metal4 at `width`."""
    shapes = {}
    segs = list(zip(pts, pts[1:]))
    if tank:
        for a, b in segs:
            shapes.setdefault(126, []).append(wire(dbu, a, b, W_TANK))
        return shapes, None
    if tm2:
        for a, b in segs:
            shapes.setdefault(134, []).append(wire(dbu, a, b, W_TM2))
        return shapes, None
    levels = []
    for a, b in segs:
        horiz = abs(a[1] - b[1]) < 1e-9
        lv = 4 if horiz else 3
        levels.append(lv)
        shapes.setdefault(METALS[lv][1], []).append(wire(dbu, a, b, width if width is not None else W_SIG))
    for i in range(1, len(segs)):
        if levels[i] != levels[i - 1]:
            for k, v in stack(dbu, segs[i][0], 3, 4).items():
                shapes.setdefault(k, []).extend(v)
    return shapes, levels


def trim_pad(b, via, base_m1, sp):
    """Trim one Metal1 via-stack pad box `b` back from Metal1 polygons it does not touch.

    `base_m1` is the merged Metal1 of the top cell, `sp` the M1.b spacing in dbu. Returns
    (keep, trimmed, uncovered): the region to insert in place of the pad, whether the trim removed
    anything, and the part of its Via1 box the trim left uncovered -- empty when
    the pad still encloses its via, non-empty when the pad was cut back past it (an open, or at
    best a via-enclosure violation). Callers record `uncovered` rather than dropping the pad:
    changing geometry here would hide a defect DRC (#36) and LVS (#37) must still see.
    """
    pad = db.Region(b)
    foreign = base_m1 - base_m1.interacting(pad)
    keep = pad - foreign.sized(sp)
    uncovered = db.Region(via) - keep
    # `keep != pad` would NOT answer this: db.Region's __eq__ reports two regions holding identical
    # geometry as unequal, so comparing them directly scores every pad as trimmed. keep is a subset
    # of pad by construction, so the set difference is the real test.
    return keep, not (pad - keep).is_empty(), uncovered


def to_region(boxes):
    r = db.Region()
    for b in boxes:
        r.insert(b)
    return r.merged()


def unattached_texts(ly, top):
    """Top-level metal texts with no `<layer>/0` conductor of the top cell under them, one
    description each. The runset attaches a `<layer>/25` text to conductor at its point, edge
    included, so such a text names no net and the net keeps only the pin texts of the cells on
    it. `Texts.not_interacting` is that rule; a box around the point would accept a text up to
    its half-width off the conductor."""
    floating = []
    for li in ly.layer_indexes():
        info = ly.get_info(li)
        if info.datatype != 25 or info.layer not in LEVEL:
            continue
        metal = db.Region(top.shapes(ly.layer(info.layer, 0)))
        for t in db.Texts(top.shapes(li)).not_interacting(metal).each():
            p = t.trans.disp
            floating.append(f"text '{t.string}' at ({p.x * ly.dbu:.3f}, {p.y * ly.dbu:.3f}) um on "
                            f"{info.layer}/25 has no {info.layer}/0 conductor under it")
    return floating


# TopMetal1 over substrate, IHP-Open-PDK libs.tech/magic/ihp-sg13g2-extract.tech (metal6 = TopMetal1):
# defaultareacap 5.649 aF/um^2, defaultperimeter 37.383 aF/um.
TM1_AREA_AF_UM2, TM1_PERIM_AF_UM = 5.649, 37.383
TANK_BUDGET_FF = 2.1


def tank_estimate(routes):
    """Geometric estimate of the tank-to-prescaler-input route capacitance. NOT extracted (PEX is #41)."""
    per_um_ff = (W_TANK * TM1_AREA_AF_UM2 + 2 * TM1_PERIM_AF_UM) / 1000.0
    nets = {n: {"length_um": routes[n]["length_um"], "c_route_ff": round(routes[n]["length_um"] * per_um_ff, 2)}
            for n in TANK}
    return {
        "method": ("route length x (width x area_cap + 2 x perimeter_cap) of an isolated TopMetal1 wire over "
                   "substrate, from IHP-Open-PDK magic extract.tech; excludes sidewall coupling to neighbours, "
                   "the via-stack pads, the underlying devices and the prescaler's own input capacitance"),
        "per_um_ff": round(per_um_ff, 4),
        "width_um": W_TANK,
        "budget_ff": TANK_BUDGET_FF,
        "nets": nets,
        "within_budget": all(v["c_route_ff"] <= TANK_BUDGET_FF for v in nets.values()),
        "status": "estimate, not extracted; klt pex delta is #41",
    }


def trial_origin(value):
    """argparse type for an evaluation-only (transform, (x, y)) placement."""
    parts = value.split(",")
    if len(parts) != 3 or parts[0] not in ("R0", "M0"):
        raise argparse.ArgumentTypeError(f"expected TRANSFORM,X,Y with TRANSFORM R0 or M0, got {value!r}")
    try:
        origin = (float(parts[1]), float(parts[2]))
    except ValueError:
        raise argparse.ArgumentTypeError(f"coordinates are not numbers: {value!r}") from None
    if not all(math.isfinite(v) for v in origin):
        raise argparse.ArgumentTypeError(f"coordinates must be finite: {value!r}")
    return parts[0], origin


def layer_collisions(dbu, bs, obs, pins_on_layer):
    """Overlap of the shapes `bs` with the foreign-obstacle region `obs` on one layer, excluding the
    polygons of `obs` that contain the leg's own pins on that layer (`pins_on_layer`: (x, y) um)."""
    hit = to_region(bs) & obs
    for pt in pins_on_layer:
        pin_poly = db.Region(db.Box(round(pt[0] / dbu) - 1, round(pt[1] / dbu) - 1,
                                    round(pt[0] / dbu) + 1, round(pt[1] / dbu) + 1))
        hit = hit - obs.interacting(pin_poly)
    return hit


class Router:
    """Routing state for the integrated top: the layout, the pin table, and what this run has drawn.

    Shapes drawn per net (`added_net`, #344): a supply star's shared trunk, its landing tower and the
    endpoint stacks its legs redraw at the anchor are all one electrical node, so a later leg's
    overlap with them is not a foreign collision. Only top-level shapes this generator itself drew
    for the same net are excluded -- never geometry inside the placed cells (the generator is not
    net-aware there; #37 decides those overlaps)."""

    def __init__(self, ly, top, pin_tab, vco):
        self.ly, self.top, self.pin_tab, self.dbu = ly, top, pin_tab, ly.dbu
        # gen_top places the VCO at the identity. Match klt keepout-check's bbox + margin in dbu.
        self.keepout = vco.bbox().enlarged(round(gen_top.KEEPOUT_UM / ly.dbu))
        self.routes, self.collisions_total, self.added = {}, 0, {}
        self.added_net = {}
        self.net_label_cache = {}

    def gpin(self, cell, port):
        layer, p = self.pin_tab[cell][port]
        if cell == "vco":
            t = db.DTrans()
        else:
            code, org = PLACE[cell]
            t = trans_of(code, org)
        q = t * p
        return layer, (round(q.x, 3), round(q.y, 3))

    def lidx(self, l):
        return self.ly.layer(l, 0)

    def enters_keepout(self, shapes):
        """Router boxes are on drawing purpose /0. Edge contact has zero area and is legal."""
        return any(self.keepout.overlaps(b) for layer, boxes in shapes.items()
                   if (layer, 0) in KEEPOUT_LAYERS for b in boxes)

    def square_planes(self, pt, net, obs_cache):
        """The cell routing planes on which a routed-cell pin's tall tower pad would come within
        the planner's spacing of metal that is not the pin's own, where the square pad does not.

        A cell planner keeps other nets' legs clear of a terminal's 0.42 um square pad and of
        nothing beyond it. The tall pad's second half reaches 0.42 um further toward +y in this
        frame -- the cell's -y when the cell is placed mirrored -- where a neighbouring track may
        run at exactly that spacing. Overlapping it joins two nets and is not a DRC violation.
        Metal that touches the pin's own square is the pin's net; everything else is not."""
        dbu, out = self.dbu, []
        grow = round(CELL_PIN_SPACE_UM / dbu) - 1
        pin = db.Region(box(dbu, pt[0], pt[1], CELL_PIN_PAD_UM, CELL_PIN_PAD_UM))
        tall = db.Region(tall_pad(dbu, pt))
        for k in CELL_PLANES:
            if k not in obs_cache:
                obs_cache[k] = self.foreign(k, net)
            other = obs_cache[k].interacting(tall.sized(grow)).not_interacting(pin)
            if other.count() > other.interacting(pin.sized(grow)).count():
                out.append(k)
        return out

    def foreign(self, k, net):
        """Obstacle geometry on layer `k`: everything placed so far (VCO, cells, ring, fill)."""
        obs = db.Region(self.top.begin_shapes_rec(self.lidx(k))).merged()
        if net is not None:
            own_net = to_region(self.added_net.get(net, {}).get(k, []))
            if not own_net.is_empty():
                obs = obs - own_net
            # A polygon carrying this net's own label is that net's conductor: overlapping it is a
            # labelled same-net tie, not a foreign collision (e.g. the lock detector's VSS pin is a
            # 46 um Metal5 slab its westward VSS run must cross). The label is evidence, not an
            # assertion -- unlabelled cell internals stay counted, for #37 to resolve.
            if (k, net) not in self.net_label_cache:
                marks = db.Region()
                for li in self.ly.layer_indexes():
                    if self.ly.get_info(li).layer != k:
                        continue
                    for it in self.top.begin_shapes_rec(li):
                        s = it.shape()
                        if s.is_text() and s.text_string == net:
                            # compose the transforms, then take the displacement: multiplying
                            # the instance trans by the raw disp leaves instance texts at cell
                            # coordinates, where they mark nothing (or the wrong thing).
                            p = (it.trans() * s.text_trans).disp
                            marks.insert(db.Box(p.x - 500, p.y - 500, p.x + 500, p.y + 500))
                self.net_label_cache[(k, net)] = marks
            marks = self.net_label_cache[(k, net)]
            if not marks.is_empty():
                obs = obs - obs.interacting(marks)
        return obs

    def commit(self, net, allshapes):
        for k, bs in allshapes.items():
            for b in bs:
                self.top.shapes(self.lidx(k)).insert(b)
            self.added.setdefault(k, []).extend(bs)
            if net is not None:
                self.added_net.setdefault(net, {}).setdefault(k, []).extend(bs)

    def star(self, net, base_pin, ends, width, tank=False, tm2=False, span=SPAN_UM, stack_at_base=True,
             path=None, key=None, label=True):
        """Route one net as a star from `base_pin` (a (layer, (x, y)) pin tuple) to each entry of
        `ends` ((cell, port, layer, (x, y))), choosing the least-colliding Manhattan path per leg.
        `stack_at_base=False` (#344 landings): the anchor's via tower is drawn once by the caller,
        so legs only stack at their far endpoint.
        `path` (#670) fixes the one Manhattan path of a single-leg star whose route is set by the
        floorplan rather than searched; it is collision-checked like any other. `key` files the
        record under `routes[key]` (a second strap of a net routed elsewhere), and `label=False`
        stamps no net text (that net's landing already carries it). The net's text goes on the
        metal of the first leg's first segment (`rec["label_layer"]`) when the base carries a
        stack, since that is the highest metal drawn there; a landing's text stays on Metal5."""
        dbu, top, ly = self.dbu, self.top, self.ly
        rec = {"pins": [], "segments": [], "length_um": 0.0, "collisions": []}
        if key is not None:
            rec["net"] = net
        total = 0.0
        base_exit = None
        for cell, port, l, pt in ends:
            rec["pins"].append({"cell": cell, "port": port, "layer": l, "x_um": pt[0], "y_um": pt[1]})
        for cell, port, l, pt in ends[1:]:
            pa, pb = base_pin, (l, pt)
            p, q = pa[1], pb[1]
            best = None
            obs_cache = {}
            square = {}
            for pts in ([path] if path is not None else candidates(p, q, span)):
                if (net, cell, port) in FINAL_HORIZONTAL and abs(pts[-1][0] - pts[-2][0]) < 1e-9:
                    continue  # forced horizontal approach: skip vertical-final candidates
                if (net, cell, port) in FINAL_VERTICAL and abs(pts[-1][1] - pts[-2][1]) < 1e-9:
                    continue  # forced vertical approach: skip horizontal-final candidates
                # INP is west of INN on the same row: only a Metal5 approach from the east
                # clears INP's tower.
                if (net, cell, port) == ("PSN", "lcpll_divider", "INN") and pts[-2][0] <= pt[0]:
                    continue
                # The divider's inputs are on its south band, below the loop filter's top edge
                # (y = -308.77). West of the divider, PSP's Metal4 stays above PSP_FLOOR_Y, in the
                # shelf under the prescaler, and drops to INP over the divider itself: a drop at
                # the prescaler's own column would cross the whole filter.
                if (net, cell, port) == ("PSP", "lcpll_divider", "INP") and any(
                        abs(a[0] - b[0]) < 1e-9 and a[0] < PLACE[cell][1][0] and min(a[1], b[1]) < PSP_FLOOR_Y
                        for a, b in zip(pts, pts[1:])):
                    continue
                shapes, levels = path_shapes(dbu, pts, tank, width, tm2)
                # endpoint stacks
                if tank:
                    end_levels = [5, 5]
                elif tm2:
                    end_levels = [6, 6]
                else:
                    end_levels = [levels[0], levels[-1]]
                st = {}
                pin_lvls = [(cell, port, pb, end_levels[1])]
                if stack_at_base:
                    pin_lvls.insert(0, (ends[0][0], ends[0][1], pa, end_levels[0]))
                for owner, oport, (lay, ptx), lv in pin_lvls:
                    pl = LEVEL[lay]
                    if owner in ROUTED_CELLS and (owner, oport) not in square:
                        square[owner, oport] = self.square_planes(ptx, net, obs_cache)
                    for k, v in stack(dbu, ptx, min(pl, lv), max(pl, lv), cell_pin=owner in ROUTED_CELLS,
                                       square=square.get((owner, oport), ())).items():
                        st.setdefault(k, []).extend(v)
                allshapes = {k: list(v) for k, v in shapes.items()}
                for k, v in st.items():
                    allshapes.setdefault(k, []).extend(v)
                if ends[0][0] != "vco" and cell != "vco" and self.enters_keepout(allshapes):
                    continue
                # collision check against existing geometry on each layer, excluding the pin's own polygon
                bad = 0
                for k, bs in allshapes.items():
                    if k not in obs_cache:
                        obs_cache[k] = self.foreign(k, net)
                    bad += layer_collisions(dbu, bs, obs_cache[k],
                                            [pt2 for (lay, pt2) in (pa, pb) if lay == k]).count()
                if best is None or bad < best[0]:
                    best = (bad, pts, allshapes, None if levels is None else levels[0])
                if bad == 0:
                    break
            if best is None:
                sys.exit(f"gen_integrated: {net}: no legal route from {ends[0][0]}.{ends[0][1]} "
                         f"to {cell}.{port} satisfies the approach constraints and VCO keep-out; refusing")
            bad, pts, allshapes, exit_level = best
            if base_exit is None:
                base_exit = exit_level
            if os.environ.get("LAYOUT_DEBUG_COLLISIONS"):
                for k, bs in allshapes.items():
                    if k not in obs_cache:
                        obs_cache[k] = self.foreign(k, net)
                    hit = layer_collisions(dbu, bs, obs_cache[k], [pt2 for (lay, pt2) in (pa, pb) if lay == k])
                    for poly in hit.each():
                        b = poly.bbox()
                        print(f"DBG {net}->{cell}.{port} layer {k}/{0}: hits foreign polygon "
                              f"[{b.left*dbu:.2f},{b.bottom*dbu:.2f},{b.right*dbu:.2f},{b.top*dbu:.2f}]")
            self.commit(net, allshapes)
            seglen = length(pts)
            total += seglen
            rec["segments"].append({"from": f"{ends[0][0]}.{ends[0][1]}", "to": f"{cell}.{port}",
                                    "path_um": [list(x) for x in pts], "length_um": round(seglen, 3)})
            if bad:
                rec["collisions"].append({"to": f"{cell}.{port}", "overlapping_polygons": bad})
                self.collisions_total += bad
            for (owner, oport), planes in sorted(square.items()):
                entry = {"pin": f"{owner}.{oport}", "layers": planes}
                if planes and entry not in rec.setdefault("square_pin_pads", []):
                    rec["square_pin_pads"].append(entry)
        rec["length_um"] = round(total, 3)
        if tank:
            rec["layers"] = "TopMetal1 (126/0), width %.1f um" % W_TANK
        elif tm2:
            rec["layers"] = "TopMetal2 (134/0), width %.1f um" % W_TM2
        else:
            rec["layers"] = "Metal5 horizontal / Metal4 vertical, width %.1f um" % width
        self.routes[key or net] = rec
        if not label:
            return rec
        # label the net where its route leaves the base pin, on a metal drawn there: a signal
        # star's base stack rises only to its first leg's exit metal (Metal4 for a vertical first
        # segment, Metal5 for a horizontal one), a landing tower always carries Metal5
        if tank:
            l0 = 126
        elif tm2:
            l0 = base_pin[0]  # VCTRL starts on TopMetal1, VDDV on the Metal5 landing
        else:
            l0 = METALS[base_exit][1] if stack_at_base else 67
        p0 = rec["segments"][0]["path_um"][0]
        top.shapes(ly.layer(l0, 25)).insert(db.Text(f"{net}", round(p0[0] / dbu), round(p0[1] / dbu)))
        rec["label_layer"] = f"{l0}/25"
        return rec


def route_all(r):
    """Signal nets first, then the supplies and external pins (#344), into the Router `r`."""
    dbu = r.dbu
    for net, ends in sorted(NETS.items(), key=lambda kv: (kv[0] not in TANK, kv[0])):
        tank = net in TANK
        # connect first end to each other end (star from the first pin); UP/DN have three pins
        base_pin = r.gpin(*ends[0])
        resolved = [(c, p, *r.gpin(c, p)) for c, p in ends]
        r.star(net, base_pin, resolved, W_SIG, tank=tank, tm2=(net == "VCTRL"))

    # ---- supplies and external pins (#344) ----------------------------------------------
    # One labelled landing tower per pll_top external port on the south edge, 20 um below the
    # loop filter (the lowest placed geometry): a full Metal1..Metal5 via tower (VDDV and VSS:
    # ..TopMetal2) with the net's text on 67/25, drawn once, then a star from it.
    ring_south_y = round(r.keepout.bottom * dbu - gen_top.RING_GAP_UM - gen_top.RING_W_UM / 2, 3)
    for net in list(EXT_NETS) + list(SUPPLY_NETS):
        x = LANDING_X[net]
        tower = stack(dbu, (x, LAND_Y), 0, 6 if net in TM2_LANDINGS else 4)
        if r.enters_keepout(tower):
            sys.exit(f"gen_integrated: {net} landing tower enters VCO keep-out; refusing")
        r.commit(net, tower)
    # VSS also ties the top-level p+ guard ring (the substrate tap this top draws): a stack on the
    # ring's south-arm Metal1, outside the keep-out (bbox + KEEPOUT_UM + RING_GAP_UM).
    ring_pin = (8, (RING_TIE_X, ring_south_y))
    for net, spec in {**EXT_NETS, **SUPPLY_NETS}.items():
        if spec["mode"] == "tm2":
            # VDDV: its own branch (spec section 5) -- one TopMetal2 strap from the labelled
            # landing straight to the VCO's TopMetal2 VDD bar, never joined on-chip to VDD.
            # TopMetal2/TopVia1/2 are outside the keep-out's forbidden set, so it crosses legally.
            ends = [("(landing)", net, 67, (LANDING_X[net], LAND_Y)), ("vco", "VDD", *r.gpin("vco", "VDD"))]
            r.star(net, (67, (LANDING_X[net], LAND_Y)), ends, W_TM2, tm2=True, stack_at_base=False)
        else:
            ends = [("(landing)", net, 67, (LANDING_X[net], LAND_Y))]
            ends += [(c, p, *r.gpin(c, p)) for c, p in spec["ends"]]
            if net == "VSS":
                ends.append(("(guard_ring)", "VSS", *ring_pin))
            r.star(net, (67, (LANDING_X[net], LAND_Y)), ends, W_SUP, stack_at_base=False)

    # VCO ground tie (#670): a second strap of VSS, on the VDDV strap's layers, from the VSS landing
    # to the VCO's TopMetal2 `0` landing.
    base = (67, (LANDING_X["VSS"], LAND_Y))
    (x0, y0), (x1, y1) = base[1], r.gpin("vco", "0")[1]
    south = min(y0, y1) - VSS_TIE_SOUTH_UM
    r.star("VSS", base, [("(landing)", "VSS", 67, base[1]), ("vco", "0", *r.gpin("vco", "0"))], W_TM2,
           tm2=True, stack_at_base=False, key=VCO_GND, label=False,
           path=[(x0, y0), (x0, south), (x1, south), (x1, y1)])
    return ring_south_y


def trim_and_fill_m1_pads(r):
    """Close Metal1 notches that the 0.7 um via-stack pads create against the polygon holding their own pin
    (a pad abutting a device Metal1 shape leaves a 5 nm slit, native M1.b). Closing is per merged polygon, so it only
    fills inside one net's own polygon and never bridges to a different polygon.
    Returns (notch_fill, pads_trimmed, pads_below_via)."""
    dbu, top, added = r.dbu, r.top, r.added
    notch_fill = 0
    pads_trimmed = 0
    pads_below_via = []
    if 8 in added:
        m1l = r.lidx(8)
        # First trim each pad away from Metal1 of a different polygon (a pad wider than the gap to a
        # neighbouring device terminal leaves < 0.18 um): keep M1.b spacing to polygons the pad does not touch.
        pad_boxes = set((b.left, b.bottom, b.right, b.top) for b in added[8])
        for s in list(top.shapes(m1l).each()):
            if s.is_box() and (s.box.left, s.box.bottom, s.box.right, s.box.top) in pad_boxes:
                top.shapes(m1l).erase(s)
        base_m1 = db.Region(top.begin_shapes_rec(m1l)).merged()
        sp = round(M1B_SP_UM / dbu)
        # Each stack reaching Metal1 emits one pad and one Via1 in the same order.
        # Routed-cell pads extend north of the cut, so keep the original cut location.
        for b, via in zip(added[8], added[VIAS[0]], strict=True):
            keep, trimmed, uncovered = trim_pad(b, via, base_m1, sp)
            if trimmed:
                pads_trimmed += 1
            if not uncovered.is_empty():
                cx, cy = via.center().x * dbu, via.center().y * dbu
                pads_below_via.append({"x_um": round(cx, 3), "y_um": round(cy, 3),
                                       "via1_um": VIA_UM[0],
                                       "uncovered_um2": round(uncovered.area() * dbu * dbu, 6)})
            top.shapes(m1l).insert(keep)
        m1 = db.Region(top.begin_shapes_rec(m1l)).merged()
        g = round(0.091 / dbu)  # 2*g > 0.18 um (M1.b)
        for poly in m1.interacting(to_region(added[8])).each():
            pr = db.Region(poly)
            fill = pr.sized(g).sized(-g) - pr
            notch_fill += fill.count()
            top.shapes(m1l).insert(fill)
    return notch_fill, pads_trimmed, pads_below_via


def clear_filler_under_routes(r):
    """Remove filler under the wires and under any cell that sits in the fill band (a chip-level
    fill tool does this; the placeholder fill here must not short the routes, and a cell moved
    up against the guard ring lands inside the band (#345), where its Metal(n) must keep the
    native MFil.c 0.42 um filler clearance the same way). The VCO and the ring never trigger
    removal: the band starts FILL_GAP_UM (5) outside the ring, beyond the 2 um sizing here.
    Returns the number of filler squares removed."""
    ly, top, dbu = r.ly, r.top, r.dbu
    fill_removed = 0
    for m in range(1, 6):
        fl = ly.layer(*gen_top.LAYERS[f"Metal{m}.filler"])
        lay = METALS[m - 1][1]
        fr = db.Region(top.shapes(fl))
        if fr.is_empty():
            continue
        near = r.foreign(lay, None).sized(round(2.0 / dbu))
        keep = fr - fr.interacting(near)
        fill_removed += fr.count() - keep.count()
        top.shapes(fl).clear()
        top.shapes(fl).insert(keep)
    return fill_removed


def build_provenance(a, r, ring_south_y, klayout_module, dg, out, fill_removed,
                     pads_trimmed, pads_below_via, notch_fill):
    routes, added = r.routes, r.added
    return {
        "schema_version": 1,
        "block": "sg13g2-lc-pll",
        "item": "T1 item 2 (Layout)",
        "generator": "python layout/gen_integrated.py --write",
        "generator_chain": ["scripts/fetch-vco.sh", "python layout/gen_cells.py --write",
                            "python layout/gen_top.py", "python layout/gen_integrated.py --write"],
        "klayout_module": klayout_module,
        "inputs": {
            "vco_gds": {"path": ".fetched/sg13g2-vco/layout/vco.gds", "sha256": common.sha256(a.vco),
                        "pinned_in": "reuse.lock.json"},
            "cells_provenance": {"path": "layout/cells.provenance.json", "sha256": common.sha256(os.path.join(ROOT, "layout/cells.provenance.json"))},
            "gen_top": {"path": "layout/gen_top.py", "sha256": common.sha256(os.path.join(HERE, "gen_top.py"))},
            "gen_integrated": {"path": "layout/gen_integrated.py", "sha256": common.sha256(os.path.abspath(__file__))},
        },
        "output": {"path": "layout/top.gds", "top_cell": TOP, "sha256": common.sha256(out), "geometry_sha256": dg},
        "placement_um": {n: {"transform": c, "origin": list(o)} for n, (c, o) in PLACE.items()},
        "routes": routes,
        "landings_um": {n: {"x": LANDING_X[n], "y": LAND_Y,
                            "tower": "Metal1..TopMetal2" if n in TM2_LANDINGS else "Metal1..Metal5",
                            "label_layer": "67/25"}
                        for n in list(EXT_NETS) + list(SUPPLY_NETS)},
        "supply_route_method": {
            "same_net_exclusion": ("a supply/external leg's collision check excludes only the shapes "
                                   "this generator drew for the same net (shared star trunk, landing "
                                   "tower, anchor stacks) -- top-level shapes, never geometry inside "
                                   "the placed cells, which stay counted for #37"),
            "guard_ring_tie": {"net": "VSS", "x_um": RING_TIE_X, "y_um": ring_south_y,
                               "layer": "Metal1 (8/0)"},
            "vco_keepout_margin_um": gen_top.KEEPOUT_UM,
        },
        "tank_node_estimate": tank_estimate(routes),
        "not_routed": NOT_ROUTED,
        "collisions_total": r.collisions_total,
        "fill_squares_removed_under_routes": fill_removed,
        "metal1_pad_trim": {
            "method": (f"Each Metal1 pad is trimmed {M1B_SP_UM} um from non-touching Metal1. "
                       "The actual Via1 cut is compared with the retained pad. via_cover_margin_um "
                       "is the worst-case trim margin for standard square pads only."),
            "via_cover_margin_um": round(PAD_UM[0] / 2 - M1B_SP_UM - VIA_UM[0] / 2, 4),
            "pads_total": len(added.get(8, [])),
            "pads_trimmed": pads_trimmed,
            "pads_trimmed_below_via": len(pads_below_via),
            "below_via": pads_below_via,
            "notch_fill_polygons": notch_fill,
        },
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--vco", default=os.path.join(ROOT, ".fetched/sg13g2-vco/layout/vco.gds"))
    placements = ap.add_mutually_exclusive_group()
    for block in ("prescaler", "divider"):
        placements.add_argument(f"--{block}-origin", metavar="TRANSFORM,X,Y", type=trial_origin,
                                help=f"try an R0 or M0 placement for lcpll_{block}. Writes "
                                     "layout/build/top.gds and prints routes and tank estimate. "
                                     "Evaluation only. Incompatible with --write.")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    a = ap.parse_args()

    trial = a.prescaler_origin or a.divider_origin
    if trial:
        block = "prescaler" if a.prescaler_origin else "divider"
        if a.write:
            ap.error(f"--{block}-origin is evaluation-only and refuses --write; "
                     "to adopt a placement, edit PLACE in this file")
        PLACE[f"lcpll_{block}"] = trial

    os.makedirs(BUILD, exist_ok=True)
    base = os.path.join(BUILD, "lc_pll_base.gds")
    build_base(a.vco, base)
    # cell streams (gen_cells output); regenerate if missing
    need = [n for n in PLACE if not os.path.exists(os.path.join(CELLS_DIR, f"{n}.gds"))]
    if need:
        subprocess.run([sys.executable, os.path.join(HERE, "gen_cells.py")], check=True, stdout=subprocess.DEVNULL)

    ly = db.Layout()
    ly.read(base)
    top = ly.cell(TOP)
    vco = ly.cell("vco")
    pin_tab = {"vco": pins(ly, vco)}
    for port, layer in VCO_PIN_LAYER.items():
        by_layer = pins(ly, vco, layer=layer)
        if port not in by_layer:
            sys.exit(f"gen_integrated: the pinned VCO stream carries no label '{port}' on layer {layer}; refusing")
        pin_tab["vco"][port] = by_layer[port]
    for name, (code, org) in PLACE.items():
        c = load_cell(ly, name)
        pin_tab[name] = pins(ly, c)
        top.insert(db.DCellInstArray(c.cell_index(), trans_of(code, org)))

    r = Router(ly, top, pin_tab, vco)
    ring_south_y = route_all(r)
    notch_fill, pads_trimmed, pads_below_via = trim_and_fill_m1_pads(r)
    fill_removed = clear_filler_under_routes(r)
    floating = unattached_texts(ly, top)
    if floating:
        sys.exit("gen_integrated: " + "; ".join(floating) + "; refusing")
    routes, collisions_total, added = r.routes, r.collisions_total, r.added

    # Always produce the fresh stream under layout/build/; --write then publishes it to
    # layout/top.gds only if the geometry moved (#257).
    build_gds = os.path.join(BUILD, "top.gds")
    ly.write(build_gds)
    chk = db.Layout()
    chk.read(build_gds)
    dg = common.digest(chk, chk.cell(TOP))
    # A placement trial never publishes and never compares: its geometry is expected to
    # differ from the committed record (that difference is the measurement).
    replaced = publish_stream(build_gds, OUT_GDS, dg) if (a.write and trial is None) else None
    # output.sha256 is the hash of the stream as it sits on disk at output.path.
    out = OUT_GDS if (a.write and trial is None) else build_gds

    # klayout_module describes the writer of `output`. When the committed stream is kept, the
    # module running now did not produce it, so carry the recorded value forward rather than
    # re-attributing attested bytes to whichever klayout happens to be installed here (#257).
    klayout_module = getattr(__import__("klayout"), "__version__", None)
    if replaced is False and os.path.exists(PROV):
        try:
            klayout_module = json.load(open(PROV)).get("klayout_module", klayout_module)
        except (OSError, ValueError):
            pass

    rec = build_provenance(a, r, ring_south_y, klayout_module, dg, out, fill_removed,
                           pads_trimmed, pads_below_via, notch_fill)
    mismatch = False
    if a.write and trial is None:
        with open(PROV, "w") as f:
            json.dump(rec, f, indent=1, sort_keys=True)
            f.write("\n")
        print(f"gen_integrated: wrote {PROV}")
        if replaced:
            print(f"gen_integrated: geometry changed -- replaced {OUT_GDS} "
                  f"sha256 {rec['output']['sha256']}")
            print("gen_integrated: manifests/layout.attest.json now pins a STALE stream hash; "
                  "re-stamp item 2 with: klt signoff --attest 2 --input layout/top.gds "
                  "(and refresh the manifests that cite it)")
        else:
            print(f"gen_integrated: geometry unchanged -- kept {OUT_GDS} "
                  f"sha256 {rec['output']['sha256']} (attested bytes preserved)")
    elif trial is not None:
        print(f"gen_integrated: trial placement {trial} -- routes and estimate follow "
              "(layout/build/top.gds, nothing committed)")
        print("gen_integrated: " + json.dumps(tank_estimate(routes), sort_keys=True))
    else:
        want = json.load(open(PROV))
        if want["output"]["geometry_sha256"] != dg:
            print(f"gen_integrated: geometry digest {dg} != committed {want['output']['geometry_sha256']}")
            mismatch = True
        else:
            print("gen_integrated: geometry digest matches layout/provenance.json")
            mismatch = False
    # Built outside the f-string: nesting the same quote type inside an f-string expression
    # needs PEP 701 (Python 3.12+), and CI pins 3.10 (.github/workflows/{harness,signoff}.yml).
    route_summary = ", ".join(f"{k}: {v['length_um']} um" for k, v in routes.items())
    print(f"gen_integrated: routes {{{route_summary}}}; "
          f"collisions={collisions_total}; fill squares removed={fill_removed}")
    print(f"gen_integrated: Metal1 pads {len(added.get(8, []))}, trimmed={pads_trimmed}, "
          f"trimmed below Via1={len(pads_below_via)}; notch-fill polygons={notch_fill}")
    for net in list(EXT_NETS) + list(SUPPLY_NETS) + [VCO_GND]:
        c = routes[net]["collisions"]
        if c:
            print(f"gen_integrated: {net} collisions: {c}")
    if not a.write and mismatch:
        sys.exit(1)


if __name__ == "__main__":
    main()
