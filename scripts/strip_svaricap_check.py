#!/usr/bin/env python3
"""Regression test for `scripts/drc_checks.py strip-svaricap` on a mixed 63/0 cell (#505, #510),
extracted from scripts/test-drc-strip-svaricap.sh's inline heredoc (#560) so
scripts/test-py-compile.sh covers it; that script stays the documented entry point and its header
describes the two legs. This builds each synthetic stream with klayout.db (no klt, no PDK), runs
the strip on it through the real CLI as a subprocess (so its exit status and printed count stay
under test) and diffs a shape-by-shape read-back of what it wrote against its input's.

Run as `python -I scripts/strip_svaricap_check.py <drc_checks.py> <tmpdir>`; needs `klayout`.
Prints PASS / FAIL lines, then `<pass> passed, <bad> failed`, and exits 1 on any FAIL.
"""
import os
import subprocess
import sys
from collections import Counter
import klayout.db as db

MATCH = "SVaricap"
# (layer, kind, ...): a text is (string, x, y), a box (left, bottom, right, top), a polygon a
# vertex list. Database units, at the GDS default dbu of 0.001 um.
MIXED = [
    ((63, 0), "text", "SVaricap", 1000, 0),
    ((63, 0), "text", "SVaricap", 2000, 0),
    ((63, 0), "text", "SVaricap", 3000, 0),
    ((63, 0), "text", "VCO_IN", 4000, 0),
    ((63, 0), "text", "SVaricapX", 5000, 0),
    ((63, 0), "text", "svaricap", 6000, 0),
    ((63, 0), "text", "SVaricap ", 7000, 0),
    ((63, 0), "text", "SVaricap$1", 8000, 0),
    ((63, 0), "text", "SVARICAP", 9000, 0),
    ((63, 0), "box", 0, -500, 400, -100),
    ((63, 0), "polygon", ((0, 1000), (600, 1000), (600, 1400), (300, 1600), (0, 1400))),
    ((63, 1), "text", "SVaricap", 50, 50),
    ((63, 1), "box", 0, 2000, 100, 2100),
    ((62, 0), "text", "SVaricap", 70, 70),
]

# <fixture name> -> SVaricap texts the strip must report.
LEGS = (("mixed", 3), ("nomatch", 0))


def is_stripped(spec):
    # What strip-svaricap must delete: the exact string, on 63/0 only.
    return spec[0] == (63, 0) and spec[1] == "text" and spec[2] == MATCH


FIXTURES = {"mixed": MIXED, "nomatch": [s for s in MIXED if not is_stripped(s)]}


def cycle(pts):
    # A polygon's vertex order (orientation and start vertex) is not stable across a GDS
    # round-trip, so compare a polygon as a cyclic sequence walked clockwise from its least vertex.
    pts = list(pts)
    if sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1])) > 0:
        pts.reverse()
    start = pts.index(min(pts))
    return tuple(pts[start:] + pts[:start])


def poly_key(p):
    return (cycle((q.x, q.y) for q in p.each_point_hull()),
            tuple(cycle((q.x, q.y) for q in p.each_point_hole(i)) for i in range(p.holes())))


def key(layer, sh):
    if sh.is_text():
        return (layer, "text", sh.text_string, sh.text.x, sh.text.y)
    if sh.is_box():
        b = sh.box
        return (layer, "box", b.left, b.bottom, b.right, b.top)
    if sh.is_polygon():
        return (layer, "polygon") + poly_key(sh.polygon)
    sys.exit(f"FAIL fixture holds a shape of an unhandled kind: {sh}")


def spec_key(spec):
    layer, kind, *rest = spec
    if kind == "polygon":
        return (layer, kind) + poly_key(db.Polygon([db.Point(*p) for p in rest[0]]))
    return (layer, kind, *rest)


def shape(spec):
    layer, kind, *rest = spec
    if kind == "text":
        return db.Text(rest[0], db.Trans(rest[1], rest[2]))
    if kind == "box":
        return db.Box(*rest)
    if kind == "polygon":
        return db.Polygon([db.Point(*p) for p in rest[0]])
    sys.exit(f"FAIL unknown fixture shape kind: {kind}")


def read_keys(path):
    # Every shape in the stream, over all cells, as comparison key -> count.
    ly = db.Layout(); ly.read(path)
    found = Counter()
    for cell in ly.each_cell():
        for li in ly.layer_indexes():
            info = ly.get_info(li)
            for sh in cell.shapes(li).each():
                found[key((info.layer, info.datatype), sh)] += 1
    return found


def show(k):
    return f"{k[0][0]}/{k[0][1]} {k[1]} {k[2:]!r}"


def report(removed, added):
    lines = [f"    missing or changed x{n}: {show(k)}" for k, n in removed.items()]
    lines += [f"    added or changed x{n}: {show(k)}" for k, n in added.items()]
    return lines


class Tally:
    def __init__(self):
        self.passed = self.failed = 0

    def add(self, good, msg):
        if good:
            self.passed += 1
            print(f"PASS {msg}")
        else:
            self.failed += 1
            print(f"FAIL {msg}")


def build(name, out):
    # Write the fixture and read it back: the read-back is the `before` the strip's output is
    # diffed against, so it must first equal what the spec says went in.
    spec = FIXTURES[name]
    ly = db.Layout()
    cell = ly.create_cell("MIXED")
    for s in spec:
        cell.shapes(ly.layer(*s[0])).insert(shape(s))
    ly.write(out)
    before = read_keys(out)
    want = Counter(spec_key(s) for s in spec)
    if before != want:
        return before, False, "\n".join(
            ["the fixture did not survive its own GDS round-trip"] + report(want - before, before - want))
    layers = sorted({s[0] for s in spec})
    return before, True, (f"{len(spec)} shapes on {len(layers)} layers "
                          f"({', '.join(f'{l}/{d}' for l, d in layers)}), "
                          f"{sum(1 for s in spec if is_stripped(s))} of them SVaricap texts on 63/0")


def run_strip(drc_checks, src, dst, want):
    # Through the real CLI in a subprocess, so its exit status, stdout and stderr stay under test.
    proc = subprocess.run([sys.executable, "-I", drc_checks, "strip-svaricap", src, dst],
                          capture_output=True, text=True, check=False)
    printed = proc.stdout.rstrip("\n")
    if proc.returncode == 0 and printed == str(want):
        return True, f"strip-svaricap exits 0 and prints {want}"
    lines = [f"strip-svaricap rc={proc.returncode}, printed '{printed}' (expected rc=0, '{want}')"]
    if proc.stderr:
        lines += ["    " + line for line in proc.stderr.rstrip("\n").split("\n")]
    return False, "\n".join(lines)


def check(before, dst, expect_removed):
    # Diff the strip's output against the `before` read back from its input at build time.
    after = read_keys(dst)
    removed, added = before - after, after - before
    gone = sum(n for k, n in removed.items() if is_stripped(k))
    other = sum(removed.values()) - gone
    problems = []
    if gone != expect_removed:
        problems.append(f"removed {gone} SVaricap texts on 63/0, expected {expect_removed}")
    if other:
        problems.append(f"{other} other shape(s) missing or changed")
    if added:
        problems.append(f"{sum(added.values())} shape(s) added or changed")
    if problems:
        return False, "\n".join([f"{'; '.join(problems)}. Shapes that moved:"] + report(removed, added))
    by_layer = Counter()
    for k, n in after.items():
        by_layer[k[0]] += n
    return True, (f"removed {gone} SVaricap texts on 63/0; "
                  f"{', '.join(f'{n} on {l}/{d}' for (l, d), n in sorted(by_layer.items()))} unchanged")


def leg(tally, drc_checks, tmpdir, name, want):
    # Write the fixture, strip it, and read the result back against the fixture.
    src, dst = os.path.join(tmpdir, f"{name}.gds"), os.path.join(tmpdir, f"{name}.out.gds")
    before, good, msg = build(name, src)
    tally.add(good, f"{name} fixture: {msg}")
    good, msg = run_strip(drc_checks, src, dst, want)
    tally.add(good, f"{name} cell: {msg}")
    if not (os.path.isfile(dst) and os.path.getsize(dst)):
        tally.add(False, f"{name} cell: no stripped stream was written")
        return
    good, msg = check(before, dst, want)
    tally.add(good, f"{name} cell: {msg}")


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    tally = Tally()
    for name, want in LEGS:
        leg(tally, argv[1], argv[2], name, want)
    print()
    print(f"{tally.passed} passed, {tally.failed} failed")
    return 1 if tally.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
