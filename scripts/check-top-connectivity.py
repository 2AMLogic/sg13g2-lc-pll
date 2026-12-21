"""Check the divider inputs, charge-pump output and ground on the integrated stream (#343)."""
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

    def probe(cell, pin):
        inst = cells[cell] if cell != top.name else None
        owner = inst.cell if inst else top
        sites = [(n, db.Point(shape.text_trans.disp)) for n in metals
                 for shape in owner.shapes(layout.layer(n, 25)).each(db.Shapes.STexts)
                 if shape.text_string == pin]
        (number, point), = set(sites)
        net = extractor.probe_net(layers[number], inst.trans * point if inst else point)
        if net is None:
            raise ValueError(f"{cell}.{pin} has no conductor")
        return net.cluster_id

    connections = {
        "PSN": (("lcpll_prescaler", "OUTN"), ("lcpll_divider", "INN")),
        "PSP": (("lcpll_prescaler", "OUTP"), ("lcpll_divider", "INP")),
        "VCP": (("lcpll_cp", "VOUT"), ("lcpll_loopfilter", "VIN")),
        "VSS": ((top.name, "VSS"), ("lcpll_divider", "M0"), ("lcpll_cp", "VSS")),
    }
    conductors = set()
    for name, pins in connections.items():
        ids = [probe(cell, pin) for cell, pin in pins]
        print(f"{name}: " + ", ".join(f"{c}.{p}={n}" for (c, p), n in zip(pins, ids)))
        if len(set(ids)) != 1 or ids[0] in conductors:
            return False
        conductors.add(ids[0])
    return True


if __name__ == "__main__":
    sys.exit(0 if check(sys.argv[1]) else 1)
