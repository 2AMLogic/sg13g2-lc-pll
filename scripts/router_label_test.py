"""A routed net's text sits on the metal its first wire leaves the base pin on, over a conductor.

    python -I scripts/router_label_test.py

The runset attaches a `<metal>/25` text to `<metal>/0` shapes at its point, so a text stamped on
a metal the route never reaches there names no net (#37: FB, PSP and VCP were stamped on Metal5
text above base stacks that stop at Metal4). A vertical first segment leaves on Metal4, a
horizontal one on Metal5; the generator's own attachment guard must name a text over nothing.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layout"))
import gen_integrated as gi
import klayout.db as db


def layout():
    ly = db.Layout()
    ly.dbu = 0.001
    top, vco = ly.create_cell("top"), ly.create_cell("vco")
    vco.shapes(ly.layer(134, 0)).insert(db.Box(-5000, -5000, 5000, 5000))
    top.insert(db.CellInstArray(vco.cell_index(), db.Trans()))
    return ly, top, vco


def texts(ly, top, string):
    return {
        (ly.get_info(i).layer, s.text_trans.disp.x, s.text_trans.disp.y)
        for i in ly.layer_indexes()
        for s in top.shapes(i).each(db.Shapes.STexts)
        if s.text_string == string
    }


def main():
    ly, top, vco = layout()
    r = gi.Router(ly, top, {}, vco)
    base = (8, (-40.0, 0.0))  # a Metal1 pin, clear of the keep-out around the vco
    r.star(
        "south",
        base,
        [("source", "PIN", *base), ("sink", "IN", 8, (-40.0, -40.0))],
        gi.W_SIG,
    )
    r.star(
        "west",
        base,
        [("source", "PIN", *base), ("sink", "IN", 8, (-80.0, 0.0))],
        gi.W_SIG,
    )
    want = {
        ("south", 50),
        ("west", 67),
    }  # first segment vertical: Metal4; horizontal: Metal5
    for net, metal in sorted(want):
        got = texts(ly, top, net)
        if got != {(metal, -40000, 0)}:
            sys.exit(
                f"router-label: text '{net}' is at {sorted(got)}, wanted one on {metal}/25 at the base pin"
            )
        if r.routes[net].get("label_layer") != f"{metal}/25":
            sys.exit(
                f"router-label: route record of '{net}' names label_layer "
                f"{r.routes[net].get('label_layer')!r}, wanted {metal}/25"
            )
    floating = gi.unattached_texts(ly, top)
    if floating:
        sys.exit(
            "router-label: a text the router stamped names no net: "
            + "; ".join(floating)
        )

    # The guard: the same Metal5 text over no Metal5 conductor is named, and nothing else is.
    top.shapes(ly.layer(67, 25)).insert(db.Text("loose", -40000, 20000))
    floating = gi.unattached_texts(ly, top)
    if len(floating) != 1 or not floating[0].startswith(
        "text 'loose' at (-40.000, 20.000) um on 67/25 has no 67/0 conductor"
    ):
        sys.exit(
            f"router-label: the attachment guard reports {floating}, wanted only the loose text"
        )
    print(
        "router-label: net texts sit on their route's first metal; a loose text is named"
    )


if __name__ == "__main__":
    main()
