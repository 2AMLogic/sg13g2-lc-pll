"""Write a scratch copy of the integrated stream without the net-naming texts of its sub-cells.

    python scripts/top_text_scope_stream.py <in.gds> <out.gds>

Diagnostic only, never evidence (#37). The IHP sg13g2 LVS runset attaches a `<metal>/25` text to
conductor at its point and flattens the layout, so every pin text a sub-cell draws joins the name
of the top-level net it sits on. This erases, in every cell below the top, the texts on the
runset's net-naming text layers (`general_connections.lvs` and `ind_connections.lvs`). The
inductor's `LA`/`LB` texts (27/25) stay: `ind_derivations.lvs` reads them to find an inductor's two
ports, and without them no inductor device is extracted. Nothing drawn moves, and the top cell's
own texts stay. Needs a python that imports klayout.
"""

import sys

import klayout.db as db

NAMING_TEXTS = (
    (31, 25),
    (8, 25),
    (10, 25),
    (30, 25),
    (50, 25),
    (67, 25),
    (126, 25),
    (134, 25),
)


def main(source, dest):
    ly = db.Layout()
    ly.read(source)
    removed = {}
    for index in range(ly.cells()):
        cell = ly.cell(index)
        if cell.is_top():
            continue
        for layer, datatype in NAMING_TEXTS:
            li = ly.find_layer(layer, datatype)
            if li is None:
                continue
            shapes = cell.shapes(li)
            for shape in list(shapes.each(db.Shapes.STexts)):
                shapes.erase(shape)
                key = f"{layer}/{datatype}"
                removed[key] = removed.get(key, 0) + 1
    ly.write(dest)
    print(
        f"top-text-scope: removed {sum(removed.values())} sub-cell net-naming texts "
        f"{dict(sorted(removed.items()))}; wrote {dest}"
    )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: top_text_scope_stream.py <in.gds> <out.gds>")
    main(sys.argv[1], sys.argv[2])
