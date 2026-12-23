"""Trace the tank divider path, loop nets, supplies and VCO ground on the integrated stream."""
import collections
import sys

import klayout.db as db

METALS = [8, 10, 30, 50, 67, 126, 134]
VIAS = [19, 29, 49, 66, 125, 133]
# Conductors of one loop cell that the top netlist joins. Top-level metal may join no others.
JOINED = {
    # pll_top's XDIV line ties the divider's modulus pins to the supplies.
    "lcpll_divider": ({"VDD", "M2", "M3", "A2"}, {"VSS", "M0", "M1", "A0", "A1"}),
    # The tank nodes: the VCO's spiral is drawn metal between them.
    "lcpll_prescaler": ({"INP", "INN"},),
}


def conductors(layout, cell):
    """Extractor and layer regions for the drawn interconnect under `cell`, flattened."""
    extractor = db.LayoutToNetlist(cell.name, layout.dbu)
    layers = {}
    for number in METALS + VIAS:
        region = db.Region(cell.begin_shapes_rec(layout.layer(number, 0)))
        extractor.register(region, str(number))
        extractor.connect(region)
        layers[number] = region
    for lower, via, upper in zip(METALS, VIAS, METALS[1:]):
        extractor.connect(layers[lower], layers[via])
        extractor.connect(layers[via], layers[upper])
    extractor.extract_netlist()
    return extractor, layers


def joined_in_cell(layout, inst, top_extractor, top_layers):
    """(conductor count, groups) for one placed loop cell: each group lists the pin names of the
    cell's own conductors that sit on one top-level conductor. A conductor without a pin text
    has an empty name set and is described by a point on it."""
    cell = inst.cell
    extractor, layers = conductors(layout, cell)
    names = collections.defaultdict(set)
    for number in METALS:
        for shape in cell.shapes(layout.layer(number, 25)).each(db.Shapes.STexts):
            net = extractor.probe_net(layers[number], db.Point(shape.text_trans.disp))
            if net is not None:
                names[net.cluster_id].add(shape.text_string)
    groups, count = collections.defaultdict(list), 0
    for net in extractor.netlist().circuit_by_name(cell.name).each_net():
        for number in METALS:
            metal = extractor.shapes_of_net(net, layers[number], True)
            if not metal.is_empty():
                break
        else:
            continue
        count += 1
        # A point inside the conductor: the centre of one trapezoid of its first polygon.
        point = next(db.Region(next(metal.each())).decompose_trapezoids_to_region().each()).bbox().center()
        where = f"{cell.name} conductor at ({point.x * layout.dbu:.2f}, {point.y * layout.dbu:.2f}) on {number}/0"
        on_top = top_extractor.probe_net(top_layers[number], inst.cplx_trans * point)
        if on_top is None:
            raise ValueError(f"{where} has no top-level conductor")
        groups[on_top.cluster_id].append((names[net.cluster_id], where))
    return count, [group for group in groups.values() if len(group) > 1]


def check(stream):
    layout = db.Layout()
    layout.read(stream)
    top = layout.cell("lc_pll_top")
    cells = {inst.cell.name: inst for inst in top.each_inst()}

    # Flatten only the interconnect for this check. Probe the conductors at the
    # physical pin texts, independently of the router's paths and collision count.
    metals = METALS
    extractor, layers = conductors(layout, top)

    # A net text the top cell draws must sit on a conductor of its own metal: the runset attaches
    # a <metal>/25 text to <metal>/0 shapes at its point, edge included, so one over nothing names
    # no net. Not probe_net: it searches one database unit around the point and so accepts a text
    # that far off the conductor.
    for index in layout.layer_indexes():
        info = layout.get_info(index)
        if info.datatype != 25 or info.layer not in METALS:
            continue
        for text in db.Texts(top.shapes(index)).not_interacting(layers[info.layer]).each():
            p = text.trans.disp
            print(f"conductor-check: top-level text '{text.string}' at "
                  f"({p.x * layout.dbu:.3f}, {p.y * layout.dbu:.3f}) on {info.layer}/25 has no "
                  f"{info.layer}/0 conductor; refusing")
            return False

    def probe(cell, pin, vco_layer=None):
        inst = cells[cell] if cell != top.name else None
        owner = inst.cell if inst else top
        if vco_layer is None:
            sites = [(n, db.Point(shape.text_trans.disp)) for n in metals
                     for shape in owner.shapes(layout.layer(n, 25)).each(db.Shapes.STexts)
                     if shape.text_string == pin]
            (number, point), = set(sites)
        else:
            # The VCO's labels sit in its own sub-cells and it names `0` on Metal1 and TopMetal2,
            # VCTRL on TopMetal2 and Metal3: take the one on `vco_layer`. Transform the text as a
            # point in the VCO's frame so its child-cell translations are applied.
            sites = {it.trans() * db.Point(it.shape().text_trans.disp)
                     for it in owner.begin_shapes_rec(layout.layer(vco_layer, 25))
                     if it.shape().is_text() and it.shape().text_string == pin}
            if len(sites) != 1:
                raise ValueError(f"{cell}.{pin} has {len(sites)} labels on layer {vco_layer}, expected one")
            number, point = vco_layer, sites.pop()
        # The extractor's conductors are in the top-level frame.
        if inst:
            point = inst.cplx_trans * point
        net = extractor.probe_net(layers[number], point)
        if net is None:
            raise ValueError(f"{cell}.{pin} has no conductor")
        return net.cluster_id

    # VCO `0` is the VCO's TopMetal2 ground landing: the tie must put it on the VSS conductor.
    # Probe the VCO's exposed TopMetal2 tuning pin independently of the ground tie.
    connections = {
        "MC": (("lcpll_divider", "MC"), ("lcpll_prescaler", "MC")),
        "IREFPS": (("lcpll_divider", "IREF"), ("lcpll_prescaler", "IREF")),
        "PSN": (("lcpll_prescaler", "OUTN"), ("lcpll_divider", "INN")),
        "PSP": (("lcpll_prescaler", "OUTP"), ("lcpll_divider", "INP")),
        "VCP": (("lcpll_cp", "VOUT"), ("lcpll_loopfilter", "VIN")),
        "VSS": ((top.name, "VSS"), ("lcpll_divider", "M0"), ("lcpll_cp", "VSS"), ("lcpll_prescaler", "VSS"), ("vco", "0", 134),
                ("lcpll_pfd", "VSS"), ("lcpll_lockdet", "VSS")),
        "VCTRL": (("lcpll_loopfilter", "VCTRL"), ("vco", "VCTRL", 134)),
        "REF": ((top.name, "REF"), ("lcpll_pfd", "REF")),
        "FB": (("lcpll_divider", "FB"), ("lcpll_pfd", "FB")),
        "UP": (("lcpll_pfd", "UP"), ("lcpll_cp", "UP"), ("lcpll_lockdet", "UP")),
        "DN": (("lcpll_pfd", "DN"), ("lcpll_cp", "DN"), ("lcpll_lockdet", "DN")),
        "LOCK": ((top.name, "LOCK"), ("lcpll_lockdet", "LOCK")),
        "VDD": ((top.name, "VDD"), ("lcpll_prescaler", "VDD"), ("lcpll_pfd", "VDD"), ("lcpll_lockdet", "VDD")),
    }
    seen = set()
    for name, pins in connections.items():
        ids = [probe(*pin) for pin in pins]
        names = [f"{pin[0]}.{pin[1]}" + (f"@{pin[2]}" if len(pin) > 2 else "") for pin in pins]
        print(f"{name}: " + ", ".join(f"{site}={n}" for site, n in zip(names, ids)))
        if len(set(ids)) != 1:
            print(f"conductor-check: {name} sits on {len(set(ids))} conductors, not one; refusing")
            return False
        if ids[0] in seen:
            print(f"conductor-check: {name} shares conductor {ids[0]} with a net checked before it; refusing")
            return False
        seen.add(ids[0])

    # The probes above see each named net at its pins only. The router is not net-aware inside
    # the placed cells: a pin tower pad that reaches a neighbouring leg joins that leg's net to
    # the pin's. That is not a DRC violation and it passes every probe above (#665: the tower
    # at the prescaler's MC pin reached the track 0.21 um from the pin's own pad). So top-level
    # metal may join two conductors of one loop cell only where the top netlist does.
    for name in sorted(n for n in cells if n.startswith("lcpll_")):
        count, groups = joined_in_cell(layout, cells[name], extractor, layers)
        shown = [sorted("/".join(sorted(names)) or "unnamed" for names, _ in group) for group in groups]
        print(f"{name}: {count} conductors, joined at top level: {sorted(shown)}")
        for group in groups:
            union = set().union(*(names for names, _ in group))
            if all(names for names, _ in group) and any(union <= allowed for allowed in JOINED.get(name, ())):
                continue
            members = "; ".join(f"{'/'.join(sorted(names)) or 'unnamed'} ({where})" for names, where in group)
            print(f"conductor-check: {name} conductors are joined at top level: {members}; refusing")
            return False
    return True


if __name__ == "__main__":
    sys.exit(0 if check(sys.argv[1]) else 1)
