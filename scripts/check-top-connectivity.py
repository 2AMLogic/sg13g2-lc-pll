"""Trace the tank divider path, loop nets, supplies and VCO ground on the integrated stream."""
import sys

import klayout.db as db


def check(stream):
    layout = db.Layout()
    layout.read(stream)
    top = layout.cell("lc_pll_top")
    cells = {inst.cell.name: inst for inst in top.each_inst()}

    # Flatten only the interconnect for this check. Probe the conductors at the
    # physical pin texts, independently of the router's paths and collision count.
    extractor = db.LayoutToNetlist(top.name, layout.dbu)
    metals = [8, 10, 30, 50, 67, 126, 134]
    vias = [19, 29, 49, 66, 125, 133]
    layers = {}
    for number in metals + vias:
        region = db.Region(top.begin_shapes_rec(layout.layer(number, 0)))
        extractor.register(region, str(number))
        extractor.connect(region)
        layers[number] = region
    for lower, via, upper in zip(metals, vias, metals[1:]):
        extractor.connect(layers[lower], layers[via])
        extractor.connect(layers[via], layers[upper])
    extractor.extract_netlist()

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
    # VCTRL must reach the VCO's Metal3 pin on a conductor of its own: on the bumped stream the
    # router's least-collision search once ran VCTRL's Metal5 leg over the loop filter's VSS plate,
    # a short its overlap count reads the same as a same-net pad.
    connections = {
        "MC": (("lcpll_divider", "MC"), ("lcpll_prescaler", "MC")),
        "IREFPS": (("lcpll_divider", "IREF"), ("lcpll_prescaler", "IREF")),
        "PSN": (("lcpll_prescaler", "OUTN"), ("lcpll_divider", "INN")),
        "PSP": (("lcpll_prescaler", "OUTP"), ("lcpll_divider", "INP")),
        "VCP": (("lcpll_cp", "VOUT"), ("lcpll_loopfilter", "VIN")),
        "VSS": ((top.name, "VSS"), ("lcpll_divider", "M0"), ("lcpll_cp", "VSS"), ("lcpll_prescaler", "VSS"), ("vco", "0", 134),
                ("lcpll_pfd", "VSS"), ("lcpll_lockdet", "VSS")),
        "VCTRL": (("lcpll_loopfilter", "VCTRL"), ("vco", "VCTRL", 30)),
        "REF": ((top.name, "REF"), ("lcpll_pfd", "REF")),
        "FB": (("lcpll_divider", "FB"), ("lcpll_pfd", "FB")),
        "UP": (("lcpll_pfd", "UP"), ("lcpll_cp", "UP"), ("lcpll_lockdet", "UP")),
        "DN": (("lcpll_pfd", "DN"), ("lcpll_cp", "DN"), ("lcpll_lockdet", "DN")),
        "LOCK": ((top.name, "LOCK"), ("lcpll_lockdet", "LOCK")),
        "VDD": ((top.name, "VDD"), ("lcpll_prescaler", "VDD"), ("lcpll_pfd", "VDD"), ("lcpll_lockdet", "VDD")),
    }
    conductors = set()
    for name, pins in connections.items():
        ids = [probe(*pin) for pin in pins]
        names = [f"{pin[0]}.{pin[1]}" + (f"@{pin[2]}" if len(pin) > 2 else "") for pin in pins]
        print(f"{name}: " + ", ".join(f"{site}={n}" for site, n in zip(names, ids)))
        if len(set(ids)) != 1:
            print(f"conductor-check: {name} sits on {len(set(ids))} conductors, not one; refusing")
            return False
        if ids[0] in conductors:
            print(f"conductor-check: {name} shares conductor {ids[0]} with a net checked before it; refusing")
            return False
        conductors.add(ids[0])
    return True


if __name__ == "__main__":
    sys.exit(0 if check(sys.argv[1]) else 1)
