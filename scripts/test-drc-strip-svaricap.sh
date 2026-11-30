#!/usr/bin/env bash
# Regression test for `scripts/drc_checks.py strip-svaricap` on the path #505 fixed (PR #510): a
# cell whose 63/0 layer holds SVaricap texts TOGETHER WITH other shapes. The pre-fix
# clear-and-reinsert was a use-after-free there -- a segfault on klayout 0.30.12, no output
# written -- but scripts/test-drc-svaricap-liveness.sh runs the strip on layout/top.gds, whose
# varactor cells carry only the label on 63/0. So that script passed before the fix, passes
# after it, and cannot catch a regression. This one builds synthetic streams with klayout.db
# (no klt, no PDK), runs the strip on each and asserts the exit status, the printed count and a
# shape-by-shape read-back of what it wrote:
#
#   1. Mixed cell. Three SVaricap texts on 63/0 next to an unrelated label, the near-misses
#      `SVaricapX`, `svaricap`, `SVaricap `, `SVaricap$1` and `SVARICAP` (the match is exact
#      string equality), a box and a polygon; the same string on 63/1 and on 62/0, and a box on
#      63/1. Exactly the three must go; everything else must come back as it went in.
#   2. No-match control. The same stream without the three labels -- which is also leg 1's
#      expected output, so this leg doubles as an idempotence check: count 0, stream unchanged.
#
#   scripts/test-drc-strip-svaricap.sh
#
# Needs a python with the `klayout` module (default .venv/bin/python, override with LAYOUT_PY).
# Without one it prints SKIP and exits 0, so it cannot fail in CI, which has no klayout -- and it
# is deliberately not in scripts/ci-harness.sh. Local-only, like the liveness script.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${LAYOUT_PY:-${ROOT}/.venv/bin/python}"
STRIP="${ROOT}/scripts/drc_checks.py"

if [ ! -x "${PY}" ] || ! "${PY}" -I -c 'import klayout.db' 2>/dev/null; then
  echo "SKIP scripts/test-drc-strip-svaricap.sh: no klayout module via ${PY} (set LAYOUT_PY)"
  exit 0
fi
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
pass=0; bad=0
ok()   { echo "PASS $1"; pass=$((pass+1)); }
fail() { echo "FAIL $1"; bad=$((bad+1)); }

# Fixture builder and read-back checker: `build` writes a fixture and confirms it survived its own
# GDS round-trip; `check` reads the strip's input and output back and diffs them shape by shape.
cat >"${T}/fixture.py" <<'PY'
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
    for k, n in removed.items():
        print(f"    missing or changed x{n}: {show(k)}")
    for k, n in added.items():
        print(f"    added or changed x{n}: {show(k)}")


def build(name, out):
    spec = FIXTURES[name]
    ly = db.Layout()
    cell = ly.create_cell("MIXED")
    for s in spec:
        cell.shapes(ly.layer(*s[0])).insert(shape(s))
    ly.write(out)
    got = read_keys(out)
    want = Counter(spec_key(s) for s in spec)
    if got != want:
        print("the fixture did not survive its own GDS round-trip")
        report(want - got, got - want)
        return 1
    layers = sorted({s[0] for s in spec})
    print(f"{len(spec)} shapes on {len(layers)} layers ({', '.join(f'{l}/{d}' for l, d in layers)}), "
          f"{sum(1 for s in spec if is_stripped(s))} of them SVaricap texts on 63/0")
    return 0


def check(src, dst, expect_removed):
    before, after = read_keys(src), read_keys(dst)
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
        print(f"{'; '.join(problems)}. Shapes that moved:")
        report(removed, added)
        return 1
    by_layer = Counter()
    for k, n in after.items():
        by_layer[k[0]] += n
    print(f"removed {gone} SVaricap texts on 63/0; "
          f"{', '.join(f'{n} on {l}/{d}' for (l, d), n in sorted(by_layer.items()))} unchanged")
    return 0


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    if cmd == "build":
        sys.exit(build(args[0], args[1]))
    if cmd == "check":
        sys.exit(check(args[0], args[1], int(args[2])))
    sys.exit(f"FAIL unknown fixture command: {cmd}")
PY

# Runs one leg: write the fixture, strip it, and read the result back against the fixture.
leg() {  # <fixture name> <SVaricap texts the strip must report>
  local name="$1" want="$2" src="${T}/$1.gds" dst="${T}/$1.out.gds" out rc
  if out="$("${PY}" -I "${T}/fixture.py" build "${name}" "${src}")"; then
    ok "${name} fixture: ${out}"
  else
    fail "${name} fixture: ${out}"
  fi
  out="$("${PY}" -I "${STRIP}" strip-svaricap "${src}" "${dst}" 2>"${T}/strip.err")"; rc=$?
  if [ "${rc}" = 0 ] && [ "${out}" = "${want}" ]; then
    ok "${name} cell: strip-svaricap exits 0 and prints ${want}"
  else
    fail "${name} cell: strip-svaricap rc=${rc}, printed '${out}' (expected rc=0, '${want}')"
    sed 's/^/    /' "${T}/strip.err"
  fi
  if [ -s "${dst}" ]; then
    if out="$("${PY}" -I "${T}/fixture.py" check "${src}" "${dst}" "${want}")"; then
      ok "${name} cell: ${out}"
    else
      fail "${name} cell: ${out}"
    fi
  else
    fail "${name} cell: no stripped stream was written"
  fi
}

leg mixed 3
leg nomatch 0

echo
echo "${pass} passed, ${bad} failed"
[ "${bad}" = 0 ] || exit 1
