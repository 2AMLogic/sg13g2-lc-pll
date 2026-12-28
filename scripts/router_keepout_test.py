"""Exercise a legal detour on a small layout and an unroutable FB leg through --write."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layout"))
import gen_integrated as gi
import klayout.db as db


def grazing_wire():
    ly = db.Layout()
    ly.dbu = 0.001
    top, vco = ly.create_cell("top"), ly.create_cell("vco")
    vco.shapes(ly.layer(134, 0)).insert(db.Box(-5000, -5000, 5000, 5000))
    top.insert(db.CellInstArray(vco.cell_index(), db.Trans()))
    r = gi.Router(ly, top, {}, vco)

    # The 60 µm straight centreline clears the south edge (y = -25), but the 1 µm wire clips it.
    p, q = (-30.0, -25.2), (30.0, -25.2)
    ends = [("source", "OUT", 67, p), ("sink", "IN", 67, q)]
    rec = r.star("signal", (67, p), ends, width=1.0)
    if rec["length_um"] <= 60:
        sys.exit("expected a detour around the VCO for the grazing wire")
    zone = db.Region(db.Box(-25000, -25000, 25000, 25000))
    for layer in (50, 67):
        if not (db.Region(top.shapes(ly.layer(layer, 0))) & zone).is_empty():
            sys.exit(f"detour still enters the VCO keep-out on {layer}/0")


def blocked_feedback(dest):
    # Both FB pins are outside the VCO, at opposite sides around y = 93. Neither the north
    # nor the south edge of the keep-out is within the 200 µm candidate search span.
    gi.PLACE["lcpll_divider"] = ("R0", (445.0, -310.0))
    gi.PLACE["lcpll_pfd"] = ("R0", (-440.0, 90.0))
    gi.BUILD = str(dest / "build")
    gi.OUT_GDS = str(dest / "top.gds")
    gi.PROV = str(dest / "provenance.json")
    sys.argv[1:] = ["--write"]
    gi.main()


if __name__ == "__main__":
    if sys.argv[1:] == ["--grazing-wire"]:
        grazing_wire()
    elif len(sys.argv) == 3 and sys.argv[1] == "--blocked-feedback":
        blocked_feedback(Path(sys.argv[2]))
    else:
        sys.exit("usage: router_keepout_test.py --grazing-wire | --blocked-feedback <out_dir>")
