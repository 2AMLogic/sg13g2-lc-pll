"""Intra-cell routing plan for routed cells (#343): the legs `klt gen-compose` draws.

`klt gen-compose` does not search: a leg is a via-drop landing pad on each endpoint, an
approach stub one leg-width long out of every port along the port's facing direction, then
a Manhattan polyline through the caller's waypoints, so the caller owns the topology. This
module plans those legs from the generator reports and keeps a rectangle model of the
metal every accepted leg draws, per plane and per net:

  * vertical and horizontal metal are separate planes. Column chains -- a net's pins that
    share an x, split wherever a foreign pin sits between two of them -- are drawn on
    Metal3; a chain leg carries the far pin as its only waypoint, which keeps the wire
    centred on its pads (without it the router lifts it a stub width sideways, onto the
    neighbouring column's pads).
  * everything horizontal -- the link between two of a net's chains, an escape to a block
    edge -- is drawn on Metal2, so it crosses chains without touching them. A link that
    cannot go straight runs through a free strip: the planner only accepts a leg whose
    rectangles keep SPACE_UM from every other net's metal on that plane.
  * a link or an escape no strip can draw (a gate pad leaves only northward, 0.46 um from
    its unit's source and drain pads, so a one-bend strip cannot reach it across a row;
    #665) falls back to a least-cost maze path on a track grid: horizontal segments on
    Metal2, vertical ones on either plane (Metal3 costs a via ladder at each end, so it is
    taken where Metal2 has no room). Every candidate segment is tested against the same
    rectangle model, so the path is accepted only where it is legal; the grid lines are
    the block's pin columns and rows, their stub ends and one track pitch (MAZE_PITCH_UM)
    across the block. Links are drawn shortest first, so a net spanning neighbouring units
    takes the strip between them before a longer one can wrap around both of its strips.
  * a leg's ladders stay a landing pad's width apart, and from an endpoint pin's own via
    stack: the router draws a Via2 array at every plane change, and two closer than that
    merge or notch. Two that close are a detour onto the other plane shorter than its via
    arrays, so the run between them stays on the plane it left; one that starts or ends
    its run too near a pin moves out to the pitch. Only in a cell with emitter plates
    (the HBT cells), where the trial showed it; a leg the model refuses spaced is drawn
    as planned.
  * between blocks a signal is chained block to block over trunks above the cells, one
    height per trunk, stacked so that a trunk whose escape lines pass under another is
    itself below that one. Which side a leg leaves or enters a block on is chosen to
    leave no two trunks interlocked (each with an escape line inside the other's span).
    Bulk nets -- the nets of the tap rings -- are stars on Metal3 from their westmost end,
    a plane no signal trunk uses.

A cell too large for that search (the divider: 658 MOS units, where a link between two pins of
one array found no free path) is planned in bands instead (`banded_plan`, #665). Its arrays are
single rows stacked in bands. Every terminal rises on a Metal3 column of its own to its net's
Metal2 track in the channel above its band; a net takes one track per band it has pins in,
packed left-edge; a net with pins in several bands joins its tracks on one Metal3 riser east of
all blocks, and risers with disjoint band spans share a column. Nothing is searched: a column
or riser the rectangle model refuses is a PlanError.
"""
import collections
import heapq
import math

from .netlist import PlanError

TOL_UM = 0.3                 # ports closer than this share a column
PAD_UM = 0.42                # side of the via-drop landing pad the router draws on each plane
MIN_M3_WIDTH_UM = 0.2        # minimum width at the junction of two Metal3 legs (M3.a)
SPACE_UM = 0.21              # Metal2/Metal3 same-layer minimum spacing (deck metalN.space.1)
W_PAD_UM = 0.42              # in-block leg width: equal to its landing pads, so a stub never overhangs one
MAZE_PITCH_UM = W_PAD_UM + SPACE_UM   # maze track pitch: one wire plus its spacing
MAZE_MARGIN_UM = 6.0         # how far beyond a pin pair's span the maze search reaches
RIP_DEPTH = 2                # how many times a link redrawn by a rip-up may rip up in turn
VIA_COST_UM = 0.5            # maze cost of a vertical on the vertical plane: a via ladder at each end
W_TRUNK_UM = 0.6             # bulk-net trunk width above the blocks
TRACK_UM = W_TRUNK_UM + SPACE_UM
CORRIDOR0_UM = 1.6           # first corridor line, from the block edge: clear of pin columns
CORRIDOR_PITCH_UM = W_PAD_UM + SPACE_UM
TRUNK_MARGIN_UM = 1.2        # lowest trunk centre above the tallest block
PLAN_RETRIES = 200           # end-pair attempts finish() makes before it places the rest one at a time
RESOLVE_PAIRS = 24           # end pairs _resolve tries per round before it plans fresh ends
RESOLVE_LINES = 10           # corridor lines per block edge _place tries
RESOLVE_ROUNDS = 4           # candidate batches _resolve tries per placement
DETOUR_LEVELS = 10           # trunk levels a block detour (routing._detour) scans for a free one
DETOUR_START_LEVEL = 24      # first level tried for in-block detours and pin coverage
LADDER_PITCH_UM = W_PAD_UM + SPACE_UM   # least centre spacing of two ladders, or of a ladder and a pin's stack
GRID_UM = 0.005               # SG13G2 manufacturing grid: a ladder the planner moves lands on it
BAND_SPACE_UM = 0.24         # spacing of long parallel 0.42 um lines (wider than 0.39 um: rule Mn.e)
BAND_PITCH_UM = W_PAD_UM + BAND_SPACE_UM   # track and riser pitch of a banded cell
BAND_GAP_UM = 1.5            # from a band's top track to the block boxes of the band above
BAND_JOG_UM = 2 * W_PAD_UM   # how far an HBT base (west) or emitter (east) column sits off its pin
EPS = 1e-6
H_ROLE, V_ROLE = "metal2", "metal3"   # horizontal / vertical planes (ihp-sg13g2 roles)
_DIR = {0: (1.0, 0.0), 90: (0.0, 1.0), 180: (-1.0, 0.0), 270: (0.0, -1.0)}


def _cluster(values, tol):
    out = []
    for v in sorted(values):
        if not out or v - out[-1][-1] > tol:
            out.append([v])
        else:
            out[-1].append(v)
    return [sum(c) / len(c) for c in out]


def _xy(p):
    return (p["x"], p["y"])


def _ref(p):
    return {"block": p["block"], "port": p["port"]}


def _is_tap(p):
    return p["port"].startswith("TAP_")


def _pad(p):
    h = PAD_UM / 2.0
    return (p["x"] - h, p["y"] - h, p["x"] + h, p["y"] + h)


def _seg(p, q, w):
    h = w / 2.0
    return (min(p[0], q[0]) - h, min(p[1], q[1]) - h, max(p[0], q[0]) + h, max(p[1], q[1]) + h)


def _stub_end(p, w):
    dx, dy = _DIR[p.get("escape_dir", p["dir"])]
    return (p["x"] + dx * w, p["y"] + dy * w)


def _near(r, o):
    return (r[0] < o[2] + SPACE_UM - EPS and o[0] < r[2] + SPACE_UM - EPS
            and r[1] < o[3] + SPACE_UM - EPS and o[1] < r[3] + SPACE_UM - EPS)


def _aligned(p, q):
    return abs(p[0] - q[0]) < EPS or abs(p[1] - q[1]) < EPS


class _Metal:
    """The rectangles every planned leg draws, per (plane, net). `free` is the same-layer
    spacing test against every other net; a net's own metal may overlap itself.

    The rectangles are also bucketed (BUCKET_UM squares) per plane so a spacing test reads
    the buckets under its box, not every rectangle: the divider's arrays carry thousands of
    pads and a maze search tests thousands of candidate segments against them."""

    BUCKET_UM = 8.0

    def __init__(self):
        self.rects = collections.defaultdict(list)
        self._index = collections.defaultdict(list)
        self._extent = None
        self.own = {}                # id(leg) -> [(plane, net, rects)]: what _leg drew, for rip()
        self.seed = set()            # id(rect) of every terminal landing and obstacle: never ripped
        self.plate = set()           # id(rect) of every obstacle on a named net: marks a cell with emitter plates

    def draw(self, leg, owned):
        """Register the leg's rectangles for spacing checks and subsequent rip-up."""
        self.own[id(leg)] = owned
        for plane, net, rects in owned:
            self.add(plane, net, rects)

    def rip(self, leg):
        """Remove a leg and return its metal so a failed rip-up can restore it."""
        owned = self.own.pop(id(leg), ())
        for plane, net, rs in owned:
            gone = {id(r) for r in rs}
            self.rects[(plane, net)] = [r for r in self.rects[(plane, net)] if id(r) not in gone]
        self.restore(self.rects)
        return owned

    def _bucket(self, v):
        return math.floor(v / self.BUCKET_UM)

    def _put(self, plane, net, rects):
        for r in rects:
            bs = self._bucket(r[0] - SPACE_UM), self._bucket(r[2] + SPACE_UM)
            bt = self._bucket(r[1] - SPACE_UM), self._bucket(r[3] + SPACE_UM)
            e = self._extent
            self._extent = (min(bs[0], e[0]), min(bt[0], e[1]), max(bs[1], e[2]), max(bt[1], e[3])) if e \
                else (bs[0], bt[0], bs[1], bt[1])
            for bx in range(bs[0], bs[1] + 1):
                for by in range(bt[0], bt[1] + 1):
                    self._index[(plane, bx, by)].append((net, r))

    def add(self, plane, net, rects):
        self.rects[(plane, net)].extend(rects)
        self._put(plane, net, rects)

    def restore(self, snapshot):
        """Roll every leg added since `snapshot` (a copy of `rects`) out of the model."""
        self.rects = collections.defaultdict(list, {k: list(v) for k, v in snapshot.items()})
        self._index = collections.defaultdict(list)
        self._extent = None
        for (plane, net), rs in self.rects.items():
            self._put(plane, net, rs)

    def others(self, plane, net, box):
        x0, y0, x1, y1 = box
        out, seen = [], set()
        if self._extent is None:
            return out
        ex0, ey0, ex1, ey1 = self._extent
        for bx in range(max(self._bucket(x0), ex0), min(self._bucket(x1), ex1) + 1):
            for by in range(max(self._bucket(y0), ey0), min(self._bucket(y1), ey1) + 1):
                for n, o in self._index.get((plane, bx, by), ()):
                    if n != net and id(o) not in seen and o[2] > x0 and o[0] < x1 and o[3] > y0 and o[1] < y1:
                        seen.add(id(o))
                        out.append(o)
        return out

    def free(self, plane, net, rects):
        # one candidate set per rectangle: a leg that spans the cell (a trunk with its two
        # rises) would otherwise gather every rectangle in its bounding box for each of its
        # own segments
        for r in rects:
            box = (r[0] - SPACE_UM, r[1] - SPACE_UM, r[2] + SPACE_UM, r[3] + SPACE_UM)
            if any(_near(r, o) for o in self.others(plane, net, box)):
                return False
        return True


    def seed_blocks(self, net, pin):
        """The port stub of `pin` (net `net`) sits closer than SPACE_UM to a terminal landing
        or obstacle of another net: no leg can ever start on that stub, rip-up or not."""
        r = _seg(_xy(pin), _stub_end(pin, W_PAD_UM), W_PAD_UM)
        box = (r[0] - SPACE_UM, r[1] - SPACE_UM, r[2] + SPACE_UM, r[3] + SPACE_UM)
        return any(id(o) in self.seed for o in self.others(H_ROLE, net, box) if _near(r, o))


class Block:
    """One placed generator block: the pins it contributes (composed frame, um) and its bbox.

    grid: (xs, ys) of a block whose maze runs on a fixed track grid (hbt_grid), else None.
    top_y: where such a block's detour trunks start (above the lower trunk tracks).
    obstacles: [(plane, net, rects)] metal inside the block's own PDK cells that no leg of
    another net may cross (the HBT emitter plates), seeded into the model before any leg."""

    def __init__(self, bid, bbox, pins):
        self.id = bid
        self.x0, self.y0, self.x1, self.y1 = bbox
        self.pins = pins
        self.grid = None
        self.top_y = None
        self.dense = False          # set by plan() on every block of a cell that has a track-grid block
        self.obstacles = []

    def nets(self):
        return sorted({p["net"] for p in self.pins})

    def of(self, net):
        return [p for p in self.pins if p["net"] == net]

    def top(self, p):
        """No pin of any net sits above `p` in its column."""
        return not any(abs(q["x"] - p["x"]) <= TOL_UM and q["y"] > p["y"] + EPS for q in self.pins)

    def chains(self, net):
        """Column chains of `net`'s device pins, in x order: pins sharing an x, bottom-up,
        split wherever a pin of another net sits between two of them."""
        pins = sorted((p for p in self.of(net) if not _is_tap(p)), key=lambda p: (p["x"], p["y"]))
        out = []
        for cx in _cluster([p["x"] for p in pins], TOL_UM):
            col = [p for p in pins if abs(p["x"] - cx) <= TOL_UM]
            foreign = [q for q in self.pins if q["net"] != net and abs(q["x"] - cx) <= TOL_UM]
            chain = []
            for a, b in zip(col, col[1:]):
                chain.append(a)
                if any(a["y"] + EPS < q["y"] < b["y"] - EPS for q in foreign):
                    out.append(chain)
                    chain = []
            chain.append(col[-1])
            out.append(chain)
        return out

    def bands(self, metal, plane, net, x0, x1, w):
        """y centres of free horizontal tracks of width w spanning x0..x1: both ends of
        every strip no other net's metal blocks, inside the block and 1 um beyond it."""
        free, y = [], self.y0 - 1.0
        top = self.y1 + 1.0
        box = (min(x0, x1) - w / 2.0 - SPACE_UM, -1e9, max(x0, x1) + w / 2.0 + SPACE_UM, 1e9)
        for o in sorted(metal.others(plane, net, box), key=lambda o: (o[1], o[3])):
            a, b = o[1] - SPACE_UM - w / 2.0, o[3] + SPACE_UM + w / 2.0
            if a > y + EPS:
                free.append((y, min(a, top)))
            y = max(y, b)
        if y < top - EPS:
            free.append((y, top))
        return [y for a, b in free if b - a > EPS for y in (a, b)]


HBT_TERMINAL_PITCH_UM = 1.825   # npn13G2V: B, E and C ports on one column, this far apart
HBT_COLUMN_UM = 0.65            # first maze column beside an HBT port column (0.23 um clear)


def hbt_grid(bbox, emitters):
    """(xs, ys) of the maze grid of a bjt_array block, from its units' emitter ports
    (composed frame, um): the port columns and Metal3 columns in the x room between them;
    Metal2 tracks in the y room its pads leave.

    A PDK HBT stacks B, E and C on one column, all facing north, so a unit has no escape
    column of its own (a Metal3 rise from B would land on E and C): every pin leaves along
    its stub-end row to a column beside the unit and changes plane there. The rows between
    units are tracks -- below the base pads down to the collector stub-end row of the row
    beneath, above the collector stub-end row up to the base pads of the row above -- each
    keeping SPACE_UM from the stub-end rows and from every port landing."""
    x0, y0, x1, y1 = bbox
    half, clear = W_PAD_UM / 2.0, SPACE_UM + W_PAD_UM / 2.0
    cols = _cluster([e[0] for e in emitters], TOL_UM)
    rows = _cluster([e[1] for e in emitters], TOL_UM)
    xs = set(cols)
    edges = [x0 - 1.0] + cols + [x1 + 1.0]
    for a, b in zip(edges, edges[1:]):
        x = a + HBT_COLUMN_UM
        while x <= b - HBT_COLUMN_UM + EPS:
            xs.add(round(x, 4))
            x += MAZE_PITCH_UM
    # one track set per band between two stub-end rows (or the block edge), laid from the
    # base pads of the row above downward: the track nearest those pads comes first
    bands = [(y0 - 1.0, rows[0] - HBT_TERMINAL_PITCH_UM - half - clear)]
    bands += [(rows[k - 1] + HBT_TERMINAL_PITCH_UM + W_PAD_UM + half + clear,
               rows[k] - HBT_TERMINAL_PITCH_UM - half - clear) for k in range(1, len(rows))]
    bands.append((rows[-1] + HBT_TERMINAL_PITCH_UM + W_PAD_UM + half + clear, y1 + 1.0))
    ys = set()
    for low, high in bands:
        y = high
        while y >= low - EPS:
            ys.add(round(y, 4))
            y -= MAZE_PITCH_UM
    return sorted(xs), sorted(ys)


def _cheb(p, q):
    return max(abs(p[0] - q[0]), abs(p[1] - q[1]))


def _clear_of(p, q, ref, other):
    """Slide from inside ref's clearance along p -> q to the first grid point clear of both pins."""
    axis = 0 if abs(q[0] - p[0]) > abs(q[1] - p[1]) else 1
    direction = 1 if q[axis] > p[axis] else -1
    snap = math.ceil if direction > 0 else math.floor
    point = list(p[:2])
    for pin in (ref, other):
        if _cheb(point, pin) < LADDER_PITCH_UM - EPS:
            # Walk past this pin's exclusion square. Each move is in the same
            # direction, so clearing the second pin cannot undo the first.
            edge = pin[axis] + direction * LADDER_PITCH_UM
            point[axis] = round(snap(edge / GRID_UM - direction * EPS) * GRID_UM, 4)
    return point if direction * (point[axis] - q[axis]) <= EPS else None


def _tidy_ladders(path, a, b):
    """Space the ladders on the path from stub end to stub end. The router draws a Via2
    array at every plane change, and two arrays closer than LADDER_PITCH_UM merge or notch
    (deck via2.space.1, via2.width.1), as do a change and a pin's own via stack. Two
    changes that close are a detour onto the other plane shorter than its via arrays, so
    the run between them stays on the plane it left; a change that begins or ends its run
    less than the pitch from a pin moves along that run out to it."""
    path = [list(p) for p in path]
    A, B = _xy(a), _xy(b)
    close = LADDER_PITCH_UM - EPS
    while changes := [k for k, p in enumerate(path) if len(p) > 2]:
        pair = next(((i, j) for i, j in zip(changes, changes[1:]) if _cheb(path[i], path[j]) < close), None)
        if pair is not None:
            del path[pair[0]][2]
            del path[pair[1]][2]
            continue
        for k, ref, other, step in ((changes[0], A, B, 1), (changes[-1], B, A, -1)):
            if _cheb(path[k], ref) < close:
                point = _clear_of(path[k], path[k + step], ref, other)
                if point is not None:
                    role = path[k].pop()
                    path.insert(k + (step > 0), [*point, role])
                    break
        else:
            break
    return [tuple(p) for p in path]


def _align_landings(metal, net, path, plane, a, b, width):
    """A Metal3 rise ending beside a previous leg can meet its edge over a sliver.
    Continue the rise around its bend on Metal3 until the pad shares a full edge,
    then descend to Metal2. The centreline and the pin stubs stay in place.
    """
    existing = metal.rects.get((V_ROLE, net), ())
    pins = [_xy(a), _xy(b)]
    out = []
    for i, point in enumerate(path):
        if len(point) == 3 and plane == V_ROLE and point[2] == H_ROLE and i + 1 < len(path):
            x, y = point[:2]
            end = path[i + 1]
            half = PAD_UM / 2
            for left, bottom, right, top in existing:
                if min(abs(y - half - top), abs(y + half - bottom)) > EPS:
                    continue
                overlap = min(right, x + half) - max(left, x - half)
                if not EPS < overlap < MIN_M3_WIDTH_UM - EPS or abs(end[1] - y) > EPS:
                    continue
                # Snap inward to the existing run, along the outgoing horizontal.
                east = end[0] > x
                snap = math.ceil if east else math.floor
                edge = left + half if east else right - half
                xx = round(snap(round(edge / GRID_UM, 6)) * GRID_UM, 4)
                if xx == x or not min(x, end[0]) <= xx <= max(x, end[0]):
                    continue
                placed = (xx, y, H_ROLE)
                changes = [p for p in out + path[i + 1:] if len(p) == 3]
                if (metal.free(V_ROLE, net, [_seg(point, placed, width)])
                        and all(_cheb(placed, p) >= LADDER_PITCH_UM - EPS for p in pins + changes)):
                    out.append((x, y))
                    point = placed
                    break
        out.append(point)
        if len(point) == 3:
            plane = point[2]
    return out


def _leg(metal, net, a, b, mid, w, plane, spaced=True):
    """Plan the leg a -> sa -> mid -> sb -> b, starting on `plane`; a mid point of
    (x, y, role) changes plane there (a via ladder with a landing pad on both planes) and
    the leg continues on `role`. None (nothing drawn) when any rectangle would sit closer
    than SPACE_UM to another net's metal on its plane. In a cell with emitter plates the
    ladders are first spaced (_tidy_ladders); a leg that cannot be, is drawn as planned."""
    planned = [_stub_end(a, w), *mid, _stub_end(b, w)]
    path = planned
    if spaced and metal.plate and any(len(p) > 2 for p in mid):
        path = _tidy_ladders(planned, a, b)
        if a["block"] != b["block"]:
            path = _align_landings(metal, net, path, plane, a, b, w)
    pts = [_xy(a), *path, _xy(b)]
    drawn, wp, cur = collections.defaultdict(list), [], plane
    drawn[plane].append(_pad(a))
    for p, q in zip(pts, pts[1:]):
        if not _aligned(p[:2], q[:2]):
            raise PlanError(f"leg {net} {a['port']}->{b['port']}: polyline has a diagonal")
        drawn[cur].append(_seg(p[:2], q[:2], w))
        if len(q) > 2:                       # the plane changes once the route reaches q
            drawn[cur].append(_pad({"x": q[0], "y": q[1]}))
            cur = q[2]
            drawn[cur].append(_pad({"x": q[0], "y": q[1]}))
        wp.append([round(q[0], 3), round(q[1], 3)] + ([q[2]] if len(q) > 2 else []))
    # gen-compose derives a stub from the reported port direction before it visits
    # the waypoints. At a turned port, route back through the port centre first:
    # the backbone collapses that collinear out-and-back, leaving the planned
    # perpendicular stub. The arrival already ends at the port centre.
    if "escape_dir" in a:
        wp.insert(0, list(_xy(a)))
    if "escape_dir" in b:
        wp[-1] = list(_xy(b))
    drawn[cur].append(_pad(b))
    if not all(metal.free(pl, net, rs) for pl, rs in drawn.items()):
        if path != planned:
            return _leg(metal, net, a, b, mid, w, plane, spaced=False)
        return None
    leg = {"from_pin": _ref(a), "to_pin": _ref(b), "width_um": w, "waypoints_um": wp}
    metal.draw(leg, [(pl, net, rs) for pl, rs in drawn.items()])
    if plane != H_ROLE:
        leg["layer_role"] = plane
    return leg


def _straight(metal, net, a, b, plane, w=W_PAD_UM):
    """a -> b along their shared row or column (stubs aside)."""
    return _leg(metal, net, a, b, [_xy(a), _xy(b)], w, plane)


def _strip(metal, block, net, a, b, plane, w=W_PAD_UM):
    """a -> up or down into a free strip -> across -> b, through the nearest strip that takes
    the whole leg."""
    for y in sorted(block.bands(metal, plane, net, a["x"], b["x"], w), key=lambda y: abs(y - a["y"]) + abs(y - b["y"]))[:6]:
        leg = _leg(metal, net, a, b, [_xy(a), (a["x"], y), (b["x"], y), _xy(b)], w, plane)
        if leg is not None:
            return leg
    return None


def _join(metal, block, net, a, b, planes):
    """Link two pins of one net in one block: straight where they share a row or column
    and nothing foreign lies between, else through a strip; on the first plane that
    takes either."""
    for plane in planes:
        if abs(a["y"] - b["y"]) <= TOL_UM or abs(a["x"] - b["x"]) <= TOL_UM:
            leg = _straight(metal, net, a, b, plane)
            if leg is not None:
                return leg
        leg = _strip(metal, block, net, a, b, plane)
        if leg is not None:
            return leg
    return None


def _grid(block, axis, lo, hi, extra):
    """Candidate maze lines on one axis between lo and hi: the block's own origin on the
    track pitch (or, for a block with a track grid -- see hbt_grid -- those lines), plus
    `extra` (pin columns and rows, and their stub ends)."""
    own = block.grid
    if own is not None:
        vals = [v for v in own[axis] if lo - EPS <= v <= hi + EPS]
    else:
        base = block.x0 if axis == 0 else block.y0
        k0 = math.ceil((lo - base) / MAZE_PITCH_UM - EPS)
        k1 = math.floor((hi - base) / MAZE_PITCH_UM + EPS)
        vals = [base + k * MAZE_PITCH_UM for k in range(k0, k1 + 1)]
    vals += [v for v in extra if lo - EPS <= v <= hi + EPS]
    return sorted({round(v, 4) for v in vals})


def _search(metal, block, net, a, b=None, y_top=None, window=None, v_planes=(H_ROLE, V_ROLE), rise_to=None):
    """Least-cost Manhattan path on the track grid from `a`'s stub end to `b`'s stub end
    or, with `y_top`, to a free Metal3 landing reached vertically on that row. `window`
    limits how far the top-row search extends to either side of the pin. With `rise_to`, a
    top landing must have a clear Metal3 rise through that height. Horizontal segments
    use the horizontal plane and vertical ones can use any of `v_planes`, each only where its
    rectangle keeps SPACE_UM from every other net's metal there. Returns the path as
    [(x, y, plane of the segment leaving the point)], stub end to stub end, or None when
    the grid is closed."""
    sa = _stub_end(a, W_PAD_UM)
    ends = [sa] + ([_stub_end(b, W_PAD_UM)] if b is not None else [])
    pins = block.pins
    lo = (block.x0 - 1.0, block.y0 - 1.0)
    hi = (block.x1 + 1.0, block.y1 + 1.0 if y_top is None else y_top)
    if b is not None:
        goal = ends[1]
        lo = (max(lo[0], min(sa[0], goal[0]) - MAZE_MARGIN_UM), max(lo[1], min(sa[1], goal[1]) - MAZE_MARGIN_UM))
        hi = (min(hi[0], max(sa[0], goal[0]) + MAZE_MARGIN_UM), min(hi[1], max(sa[1], goal[1]) + MAZE_MARGIN_UM))
    elif window is not None:
        lo, hi = (max(lo[0], a["x"] - window), lo[1]), (min(hi[0], a["x"] + window), hi[1])
    xs = _grid(block, 0, lo[0], hi[0], {p["x"] for p in pins} | {e[0] for e in ends}
               | {_stub_end(p, W_PAD_UM)[0] for p in pins if p["dir"] in (0, 180)})
    ys = _grid(block, 1, lo[1], hi[1], {p["y"] for p in pins} | {e[1] for e in ends} | ({y_top} if y_top is not None else set())
               | {_stub_end(p, W_PAD_UM)[1] for p in pins if p["dir"] in (90, 270)})
    xi = {x: i for i, x in enumerate(xs)}
    yi = {y: j for j, y in enumerate(ys)}
    start = (xi[round(sa[0], 4)], yi[round(sa[1], 4)])
    target = None if b is None else (xi[round(ends[1][0], 4)], yi[round(ends[1][1], 4)])
    top_row = yi[round(y_top, 4)] if target is None and y_top is not None else None
    endpoint_planes = {}
    for n, pin, stub in zip((start, target), (a, b), ends):
        rect = _seg(_xy(pin), stub, W_PAD_UM)
        endpoint_planes[n] = {pl for pl in (H_ROLE, V_ROLE) if metal.free(pl, net, [rect])}
        if not endpoint_planes[n]:
            return None
    ok = {}

    def step(i, j, di, dj):
        """Planes on which the grid segment leaving (i, j) toward (di, dj) is free: a
        horizontal one on the horizontal plane only, a vertical one on either plane."""
        k = (i, j, di, dj)
        if k not in ok:
            r = [_seg((xs[i], ys[j]), (xs[i + di], ys[j + dj]), W_PAD_UM)]
            planes = (H_ROLE,) if di else v_planes
            source = endpoint_planes.get((i, j), planes)
            dest = endpoint_planes.get((i + di, j + dj), planes)
            ok[k] = [pl for pl in planes if pl in source and pl in dest and metal.free(pl, net, r)]
        return ok[k]

    best, prev, pq, done = {start: 0.0}, {}, [(0.0, 0.0, start)], None
    while pq:
        _, g, n = heapq.heappop(pq)
        if g > best.get(n, math.inf) + EPS:
            continue
        if target is not None and n == target:
            done = n
            break
        i, j = n
        if j == top_row and n != start:
            # The trunk rises on Metal3 even when the maze arrives on Metal2.
            landing = (xs[i], ys[j])
            rise = (xs[i], ys[j] if rise_to is None else rise_to)
            if prev[n][2] and metal.free(V_ROLE, net, [_seg(landing, rise, W_PAD_UM)]):
                done = n
                break
            continue
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if not (0 <= i + di < len(xs) and 0 <= j + dj < len(ys)):
                continue
            d = abs(xs[i + di] - xs[i]) + abs(ys[j + dj] - ys[j])
            for plane in step(i, j, di, dj):
                # a vertical on the vertical plane costs a via ladder at both ends, so a
                # link takes it only where the horizontal plane has no room
                m, g2 = (i + di, j + dj), g + d + (VIA_COST_UM if plane == V_ROLE and len(v_planes) > 1 else 0.0)
                if g2 < best.get(m, math.inf) - EPS:
                    best[m] = g2
                    prev[m] = (n, plane, dj != 0)
                    f = g2 if target is None else g2 + abs(xs[m[0]] - xs[target[0]]) + abs(ys[m[1]] - ys[target[1]])
                    if target is None and y_top is not None and block.grid is not None:
                        f = g2 + max(0.0, y_top - ys[m[1]])    # the rise that remains
                    heapq.heappush(pq, (f, g2, m))
    if done is None:
        return None
    path, planes = [done], []
    while path[-1] != start:
        n, plane, _ = prev[path[-1]]
        path.append(n)
        planes.append(plane)
    pts = [(xs[i], ys[j]) for i, j in reversed(path)]
    return [(p[0], p[1], pl) for p, pl in zip(pts, reversed(planes))] + [pts[-1] + (None,)]


def _mid(path):
    """`_search` output as _leg waypoints and the plane of the first segment: a (x, y, role)
    entry wherever the plane changes, a plain (x, y) at a bend that stays on it; nothing
    where the path runs straight on."""
    mid = []
    for k in range(1, len(path) - 1):
        p, q = path[k], path[k + 1]
        turn = (p[0] != path[k - 1][0]) != (q[0] != p[0])
        if p[2] != path[k - 1][2]:
            mid.append((round(p[0], 3), round(p[1], 3), p[2]))
        elif turn:
            mid.append((round(p[0], 3), round(p[1], 3)))
    return mid, path[0][2]


def _segments(mid, plane):
    """A pin -> meeting-point polyline as [(role, p, q)]: a 3-tuple waypoint changes the
    plane of the segment that leaves it, as in _leg."""
    segs, cur = [], plane
    for p, q in zip(mid, mid[1:]):
        if len(p) > 2:
            cur = p[2]
        segs.append((cur, p[:2], q[:2]))
    return segs


def _leave(mid, plane):
    """The departure polyline of a between-block leg: from the pin to its meeting point on
    `plane`, the plane the escape starts on. The caller continues upward on the vertical
    plane, so an escape that arrives otherwise changes plane at its meeting point here."""
    up = list(mid)
    segs = _segments(up, plane)
    if segs and segs[-1][0] != V_ROLE:
        up.append((up[-1][0], up[-1][1], V_ROLE))
    return up


def _reverse(mid, plane, cur=V_ROLE):
    """The same polyline walked back from its meeting point to the pin, on plane `cur` as
    the leg reaches that point: the waypoints an arriving leg follows, a role only where
    the plane changes."""
    out = []
    for r, p, q in [(r, q, p) for r, p, q in _segments(mid, plane)[::-1]]:
        out.append((round(p[0], 3), round(p[1], 3), r) if r != cur else (p[0], p[1]))
        cur = r
    if out:
        out.append((q[0], q[1]))
    return out


def _maze(metal, net, a, b, path):
    """The leg `path` (from a's stub end to b's) draws, or None when its rectangles fail
    the model as a whole (the search tests segments one at a time)."""
    mid, plane = _mid(path)
    return _leg(metal, net, a, b, mid, W_PAD_UM, plane)


def _detour(metal, block, net, a, b):
    """A link with no path inside the block: both pins escape to one fresh trunk above the
    block (block.top_y, a level per detour, scanning upward until the whole leg keeps its
    spacing) and meet there. Nothing in the block is ripped up for it; finish()
    checks this metal before assigning a between-block trunk."""
    for k in range(DETOUR_LEVELS):
        t = (block.top_y if block.top_y is not None
             else block.y1 + TRUNK_MARGIN_UM + TRACK_UM * DETOUR_START_LEVEL) + k * TRACK_UM
        pa = _search(metal, block, net, a, y_top=t, window=12.0, v_planes=(V_ROLE,)) \
            or _search(metal, block, net, a, y_top=t, v_planes=(V_ROLE,))
        if pa is None:
            continue
        pb = _search(metal, block, net, b, y_top=t, window=12.0, v_planes=(V_ROLE,)) \
            or _search(metal, block, net, b, y_top=t, v_planes=(V_ROLE,))
        if pb is None:
            continue
        ma, plane = _mid(pa)
        mb, plane_b = _mid(pb)
        xa, xb = pa[-1][0], pb[-1][0]
        down = _reverse([pb[0][:2]] + mb + [pb[-1][:2]], plane_b)     # landing -> b's stub end
        level = ([(xa, t, H_ROLE), (xb, t, V_ROLE)] if abs(xa - xb) > EPS
                 else [(xa, t, V_ROLE)])
        leg = _leg(metal, net, a, b, ma + level + down[1:-1], W_PAD_UM, plane)
        if leg is not None:
            return leg
    return None


def _stub_pairs(metal, block, net, a, b):
    """Try facing stubs first, then turn either or both ends of an obstructed link."""
    yield a, b
    if (block.grid is not None or block.dense) and (metal.seed_blocks(net, a) or metal.seed_blocks(net, b)):
        b_options = (b, *_turns(b))
        for qa in (a, *_turns(a)):
            for qb in b_options:
                if qa is not a or qb is not b:
                    yield qa, qb


def _link(metal, block, net, new, joined, planes):
    """Join chain `new` to the nearest pin of the already-joined pins `joined`."""
    pairs = sorted(((a, b) for a in new for b in joined),
                   key=lambda ab: abs(ab[0]["x"] - ab[1]["x"]) + abs(ab[0]["y"] - ab[1]["y"]))
    if block.grid is None:
        for a, b in pairs:
            leg = _join(metal, block, net, a, b, planes)
            if leg is not None:
                return leg
    # No strip takes the link (or the block keeps to its track grid): a maze path, on the
    # vertical plane alone where the block has a grid, so Metal2 stays on the grid's tracks.
    v_planes = (V_ROLE,) if block.grid is not None else (H_ROLE, V_ROLE)
    for a, b in pairs:
        for qa, qb in _stub_pairs(metal, block, net, a, b):
            path = _search(metal, block, net, qa, qb, v_planes=v_planes)
            if path is not None:
                leg = _maze(metal, net, qa, qb, path)
                if leg is not None:
                    return leg
    if block.grid is not None:
        # every track the window holds is taken: over the top, on a trunk of its own
        for a, b in pairs:
            leg = _detour(metal, block, net, a, b)
            if leg is not None:
                return leg
    raise PlanError(f"{block.id}: no free path joins {net} pins "
                    f"{pairs[0][0]['port']} and {pairs[0][1]['port']}")


def _blockers(metal, drawn, box, net, keep):
    """The drawn links, other than `net`'s and those in `keep`, with metal inside `box`."""
    return [t for k, (t, leg) in drawn.items() if k not in keep and t[1] != net and any(
        r[2] > box[0] and r[0] < box[2] and r[3] > box[1] and r[1] < box[3]
        for _, _, rs in metal.own.get(id(leg), ()) for r in rs)]


def _draw_link(metal, block, task, order, drawn, depth, keep):
    """Draw one chain link `task` = (distance, net, chain, joined) into `drawn`. A link no
    path can be given -- the strips and tracks around it are taken by links drawn before it
    -- takes those links back out of the model, draws itself, then redraws them, each by the
    same rule up to RIP_DEPTH; `keep` are the tasks whose legs must stay (the link being
    redrawn and the ones above it in that recursion)."""
    _, net, c, joined = task
    try:
        drawn[id(task)] = (task, _link(metal, block, net, c, joined, order))
        return
    except PlanError:
        if depth >= RIP_DEPTH:
            raise
    xs, ys = [p["x"] for p in c + joined], [p["y"] for p in c + joined]
    blockers = _blockers(metal, drawn, (min(xs) - 2.0, min(ys) - 2.0, max(xs) + 2.0, max(ys) + 2.0), net, keep)
    for t in blockers:
        metal.rip(drawn.pop(id(t))[1])
    drawn[id(task)] = (task, _link(metal, block, net, c, joined, order))   # raises if even that is not room
    for t in blockers:
        _draw_link(metal, block, t, order, drawn, depth + 1, keep | {id(t)})


def _draw_chain(metal, block, net, a, b, order, drawn):
    """One column-chain leg a -> b on the vertical plane. A straight chain runs 0.46 um from
    every gate pad in its column, so it jogs through the free gap west of the column, on the
    vertical plane like every chain, so Metal2 strips still cross it. A jog with no room
    takes the links walling it in out of the model and redraws them after itself."""
    def jog():
        for qa, qb in _stub_pairs(metal, block, net, a, b):
            path = _search(metal, block, net, qa, qb, v_planes=(V_ROLE,))
            leg = _maze(metal, net, qa, qb, path) if path is not None else None
            if leg is not None:
                return leg
        return None

    leg = _straight(metal, net, a, b, V_ROLE) or jog()
    if leg is not None:
        return leg
    blockers = _blockers(metal, drawn, (min(a["x"], b["x"]) - 2.0, min(a["y"], b["y"]) - 2.0,
                                        max(a["x"], b["x"]) + 2.0, max(a["y"], b["y"]) + 2.0), net, set())
    for t in blockers:
        metal.rip(drawn.pop(id(t))[1])
    leg = jog()
    if leg is None:
        raise PlanError(f"{block.id}: {net} chain {a['port']}->{b['port']} has no room on {V_ROLE}")
    for t in blockers:
        _draw_link(metal, block, t, order, drawn, 1, {id(t)})
    return leg


def intra(metal, block, rails, device_nets=frozenset()):
    """Legs inside one block as (net, leg): every column chain on the vertical plane, the
    links that make each net one tree, and the ring ties -- every ring port a device pin
    can still reach, at least one where the net has device pins in the block.

    A link, a chain jog or a tie no strip can draw (a gate pad leaves only northward,
    0.46 um from its unit's source and drain pads, so a one-bend strip cannot reach it
    across a row; #665) falls back to a maze path; a jog or link that still has no room
    takes the links around it back out of the model and redraws them after itself."""
    out, links = [], {}         # out: (net, leg) or, for a link, (net, task) until every leg is final
    order = (H_ROLE, V_ROLE)      # Metal3 is the vertical plane: links stay off it where they can
    nets = block.nets()
    if block.grid is not None:
        # On a track grid the nets with the most pins (a bias or supply shared by every
        # unit row) take the shortest tracks first, then the nets whose pins reach furthest:
        # a link across many units has few tracks to choose from, one between neighbours
        # has a column pair in every gap. Drawn in name order they would arrive after
        # dozens of two-pin nets had cut every row into pieces (#665)
        def spread(net):
            ps = block.of(net)
            return max(abs(p["x"] - q["x"]) + abs(p["y"] - q["y"]) for p in ps for q in ps)
        nets.sort(key=lambda n: (-len(block.of(n)), -spread(n), n))
    for net in nets:
        pins = block.of(net)
        ch = block.chains(net)
        for c in ch:
            for a, b in zip(c, c[1:]):
                out.append((net, _draw_chain(metal, block, net, a, b, order, links)))
        joined = []
        for c in ch:
            if joined:
                d = min(abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]) for a in c for b in joined)
                task = (d, net, c, joined[:])
                _draw_link(metal, block, task, order, links, 0, {id(task)})
                out.append((net, task))     # the leg a rip-up may yet replace: resolved below
            joined += c
        dev = [p for p in pins if not _is_tap(p)]
        taps = [p for p in pins if _is_tap(p)]
        if not dev and len(taps) > 1 and net not in device_nets:
            # a substrate-tie island: its net has no device pin anywhere, only the ring's
            # own ports, so nothing else can ever cover them (#665)
            for k in range(1, len(taps)):
                out.append((net, _link(metal, block, net, taps[k:k + 1], taps[:k], order)))
        # A ring tie hugs the ring's own edge, where the vertical plane is empty: prefer it
        # there so a tie never eats a metal2 strip a signal escape needs.
        tie_order = (V_ROLE, H_ROLE)
        tied = False
        for t in taps:
            near = sorted(dev, key=lambda q: abs(q["y"] - t["y"]) + abs(q["x"] - t["x"]))[:4]
            leg = next((leg for p in near for leg in [_join(metal, block, net, p, t, tie_order)] if leg is not None), None)
            tied |= leg is not None
            if leg is not None:
                out.append((net, leg))
        if dev and taps and not tied:
            # no strip ties the ring: a maze path from the nearest device pin, else the ring
            # stays untied and the router's own completion would be set loose on it
            for t in taps:
                near = sorted(dev, key=lambda q: abs(q["y"] - t["y"]) + abs(q["x"] - t["x"]))[:4]
                leg = next((leg for p in near for path in [_search(metal, block, net, p, t)] if path is not None
                            for leg in [_maze(metal, net, p, t, path)] if leg is not None), None)
                if leg is not None:
                    out.append((net, leg))
                    tied = True
                    break
        # A ring is one closed conductor: one tied ring port biases all of them, so the star
        # may land on a port no device pin can reach.
        if dev and taps and not tied:
            raise PlanError(f"{block.id}: no free path ties {net} to its ring")
    return [(n, leg if not isinstance(leg, tuple) else links[id(leg)][1]) for n, leg in out]


# --- between blocks -------------------------------------------------------------------------


class _End:
    """One way a between-block leg meets a pin: straight up from it (side None), through a
    strip to a corridor line beside the block (side "E" or "W"), or by a maze path to the
    block's top line (side "T", #665). `mid` is the polyline from the pin to that meeting
    point, its waypoints carrying a plane where the path bends; `plane` the plane the
    polyline starts on; `x` its column; `y` where the tall vertical leaves it."""

    def __init__(self, pin, mid, side, plane=H_ROLE):
        self.pin, self.mid, self.side, self.plane = pin, mid, side, plane
        self.x = mid[-1][0]
        self.y = mid[-1][1]


def _turns(p):
    """Perpendicular escapes representable by waypoints at the physical port centre."""
    if p["dir"] in (90, 270) and p.get("width_um", W_PAD_UM) > W_PAD_UM:
        # gen-compose can draw a separate widened stub along a wide port's reported
        # direction, independent of its backbone. Keep the ordinary facing stub.
        return ()
    return tuple({**p, "escape_dir": (p["dir"] + angle) % 360} for angle in (90, 270))


def _exits(metal, block, pin, back=True, y_top=None):
    """The strip ways out of `pin`: straight up on the vertical plane (a top pin), else
    through the nearest free strips out each side on the horizontal plane -- straight out of
    the pin's own column where that column is free, else jogged: along the pin's own row to
    a neighbouring track column (array pin columns pitch 0.46 um, so the pin's own column
    often sits a pad width from the next net's escape), up it to a strip, then out. With
    `back` false a strip is skipped that leaves the pin against its stub. With `y_top` (the
    tallest block top) every rise is tried up to the trunk region, not just clear of the
    pin's own block: blocks stacked in rows put another block's terminals on the column
    above. Nothing is drawn."""
    P, net = _xy(pin), pin["net"]
    dx, dy = _DIR[pin.get("escape_dir", pin["dir"])]
    yt = block.y1 + 1.0
    rise = yt if y_top is None else y_top + TRUNK_MARGIN_UM
    out = []
    stub = [_seg(P, _stub_end(pin, W_PAD_UM), W_PAD_UM)]
    # every leg starts with the port's stub, on the plane its end starts on: a rise on the
    # vertical plane, a strip on the horizontal one. Where that stub has no room the end
    # cannot be drawn at all.
    if metal.free(V_ROLE, net, stub) and metal.free(V_ROLE, net, [_seg(P, (pin["x"], max(yt, rise)), W_PAD_UM)]) \
            and not (dy < 0 and not back):
        out.append(_End(pin, [P], None))
    for side in ("E", "W"):
        sgn = 1.0 if side == "E" else -1.0
        if dx * sgn < 0 and not back:
            continue    # the stub points the other way
        x = block.x1 + CORRIDOR0_UM if side == "E" else block.x0 - CORRIDOR0_UM
        # An emitter can leave its plate directly along its own row. Tracks at
        # the edge of a free band can instead cut a narrow notch beside the plate.
        mids = [[P, (x, P[1])]] if block.grid is not None and pin["port"].endswith("_E") else []
        for y in sorted(block.bands(metal, H_ROLE, net, pin["x"], x, W_PAD_UM), key=lambda y: abs(y - pin["y"]))[:5]:
            if not back and dy * (y - pin["y"]) < 0:
                continue
            mids.append([P, (pin["x"], y), (x, y)])
        for k in range(1, 5):
            mx = pin["x"] + sgn * k * CORRIDOR_PITCH_UM
            if sgn * (x - mx) < CORRIDOR_PITCH_UM:
                break
            if not back and dy:
                break    # a pin stubbed north or south jogs from its own column
            for y in sorted(block.bands(metal, H_ROLE, net, mx, x, W_PAD_UM), key=lambda y: abs(y - pin["y"]))[:4]:
                mids.append([P, (mx, pin["y"]), (mx, y), (x, y)])
        for mid in mids:
            if metal.free(H_ROLE, net, stub) and metal.free(H_ROLE, net, [_seg(a, b, W_PAD_UM) for a, b in zip(mid, mid[1:])]) and (
                    y_top is None or metal.free(V_ROLE, net, [_seg((x, mid[-1][1]), (x, rise), W_PAD_UM)])):
                out.append(_End(pin, mid, side))
    return out


def _options(metal, block, pin, y_top=None):
    """Every feasible way to meet `pin`: _exits on the port's own stub; failing those, _exits
    on a stub at a right angle to it (a resistor terminal of a folded array faces its
    neighbour's pad across a 0.5 um gap, which its own 0.42 um stub cannot enter, #665);
    failing those, a maze path to the block's top line, near the pin first."""
    net = pin["net"]
    dense = block.grid is not None or block.dense
    out = _exits(metal, block, pin, y_top=y_top if dense else None)
    if not out and dense:
        for q in _turns(pin):
            out += _exits(metal, block, q, back=False, y_top=y_top)
    if not out:
        # no strip out of either side: a maze path to the block's top line, near the pin first
        rise_to = y_top + TRUNK_MARGIN_UM if dense and y_top is not None else None
        for q in (pin, *_turns(pin)) if dense else (pin,):
            for window in (12.0, 48.0, None) if dense else (12.0, None):
                path = _search(metal, block, net, q, y_top=block.y1 + 1.0, window=window, rise_to=rise_to)
                if path is not None:
                    bends, plane = _mid(path)
                    return [_End(q, [path[0][:2]] + bends + [path[-1][:2]], "T", plane)]
    return out


def inter(metal, blocks, order, pins_of, rails):
    """Between-block legs, one record each: a signal is chained west to east between
    consecutive blocks, a bulk net is a star from its westmost end. Each end takes its
    shortest feasible option: with verticals and trunks on different planes no choice of
    side can make two legs interlock."""
    legs = []
    y_top = max(bk.y1 for bk in blocks.values())
    for net in sorted(pins_of):
        by = collections.defaultdict(list)
        for p in pins_of[net]:
            by[p["block"]].append(p)
        bids = [b for b in order if b in by]
        if len(bids) < 2:
            continue
        rail = net in rails
        ends = []   # per block: every feasible way to meet any of the net's pins there
        for b in bids:
            opts = _block_ends(metal, blocks, b, by[b], rail, y_top)
            if not opts:
                raise PlanError(f"{net}: no free way into or out of {b}")
            ends.append(opts)
        idx = [order.index(b) for b in bids]
        for k in range(1, len(ends)):
            i0 = 0 if rail else k - 1
            legs.append({"net": net, "rail": rail, "dep_opts": ends[i0], "arr_opts": ends[k],
                         "dep_pins": by[bids[i0]], "arr_pins": by[bids[k]], "bi": (idx[i0], idx[k])})
    return legs


def _block_ends(metal, blocks, bid, pins, rail, y_top):
    """Every feasible way to meet any of a net's `pins` in block `bid`: an end per pin that
    has one, least detoured first."""
    B = blocks[bid]
    tap_first = (lambda p: not _is_tap(p)) if rail else (lambda p: not B.top(p))
    return [o for p in sorted(pins, key=lambda p: (tap_first(p), p["x"]))
            for o in _options(metal, B, p, y_top=y_top)]


def _end_key(e):
    # A strip can move along its row to any corridor line during placement.
    last = (e.y,) if e.side in ("E", "W") else e.mid[-1]
    return (e.pin["port"], e.pin.get("escape_dir", e.pin["dir"]), e.side, e.plane,
            tuple(e.mid[:-1]), last)


def _refresh(metal, blocks, order, L, y_top, pair_key):
    """Return new pairs for this leg, with escapes planned against the metal drawn so far.

    Each leg retains its own discoveries. inter() shares its initial block options
    between neighboring legs, so adding an option in place could make another leg
    consider the option known before it had formed any pairs with it.
    """
    new = set()
    for side, i in (("dep", L["bi"][0]), ("arr", L["bi"][1])):
        key = side + "_opts"
        opts = L[key].copy()
        have = {_end_key(e) for e in opts}
        for e in _block_ends(metal, blocks, order[i], L[side + "_pins"], L["rail"], y_top):
            identity = _end_key(e)
            if identity not in have:
                have.add(identity)
                opts.append(e)
                new.add(e)
        L[key] = opts
    return sorted(((d, a) for d in L["dep_opts"] for a in L["arr_opts"]
                   if d in new or a in new), key=lambda p: pair_key(p, L["rail"]))


def _corridor(order, i, side):
    """The gap a corridor line lies in: ("first",), ("last",) or the index of its west block."""
    if side == "E":
        return ("last",) if i == len(order) - 1 else i
    return ("first",) if i == 0 else i - 1


def _corridor_base(blocks, order, key):
    if key == ("first",):
        return blocks[order[0]].x0, -1
    if key == ("last",):
        return blocks[order[-1]].x1, 1
    return blocks[order[key]].x1, 1


def finish(metal, blocks, order, legs, y_top):
    """Draw the between-block legs. A leg takes a vertical-plane escape out of each block,
    a horizontal-plane trunk between them, and a vertical-plane approach back in, changing
    plane at a via ladder -- so no two legs can interlock, only share a strip or a corridor
    line. When a leg does not fit, it is retried on its next pair of ends (nearest first),
    with the model rolled back between attempts. Legs are drawn most constrained first (fewest
    end pairs), so a leg with one way out of its block claims that strip before a leg with
    many does. Returns [(net, leg)] with a (net, None) entry per between-block leg no attempt
    could draw, so `plan()` can report the net. The legs the retries leave undrawn are then
    placed one at a time against the metal drawn before each (_resolve)."""
    def _pair_key(pair, rail):
        # nearest first; a bulk net meets its blocks at ring ports where it can, so the star
        # covers one port and the in-block tie the other -- no pin is left for the router's
        # own nearest-first search to "complete" (it detours outside the metal2/metal3 pair,
        # which the rectangle model does not see)
        return ((0 if (not rail or any(_is_tap(e.pin) for e in pair)) else 1)
                + sum(abs(e.x - e.pin["x"]) + abs(e.y - e.pin["y"]) for e in pair) / 1e6)

    def _draw_key(L):
        # a leg drawn first keeps its end pair for every later attempt, so the leg with the
        # fewest end pairs goes first: drawn in net order it lost its only strips (UPB out of
        # the cp input pair) to legs that had dozens of other ways out
        return (L["rail"], len(L["pairs"]), L["net"])

    for L in legs:
        L["pairs"] = sorted(((d, a) for d in L["dep_opts"] for a in L["arr_opts"]),
                            key=lambda p: _pair_key(p, L["rail"]))
        L["k"] = 0
    snapshot = {k: list(v) for k, v in metal.rects.items()}
    dead = set()
    for _ in range(PLAN_RETRIES):
        metal.restore(snapshot)
        for L in legs:
            L["dep"], L["arr"] = L["pairs"][min(L["k"], len(L["pairs"]) - 1)]
        users = collections.defaultdict(list)
        for L in legs:
            for end, i in ((L["dep"], L["bi"][0]), (L["arr"], L["bi"][1])):
                if end.side in ("E", "W"):
                    users[_corridor(order, i, end.side)].append(end)
        for key, us in users.items():
            base, sgn = _corridor_base(blocks, order, key)
            for k, end in enumerate(sorted(us, key=lambda e: e.y)):
                x = base + sgn * (CORRIDOR0_UM + k * CORRIDOR_PITCH_UM)
                end.mid[-1] = (x, end.mid[-1][1])
                end.x = x
        tracks = []
        for L in sorted(legs, key=_draw_key):
            lo, hi = sorted((L["dep"].x, L["arr"].x))
            level = 0
            while True:
                h = y_top + TRUNK_MARGIN_UM + level * TRACK_UM
                occupied = any(t == level and a - TRACK_UM < hi and lo < b + TRACK_UM for t, a, b in tracks)
                if not occupied and metal.free(H_ROLE, L["net"], [_seg((lo, h), (hi, h), W_PAD_UM)]):
                    break
                level += 1
            tracks.append((level, lo, hi))
            L["h"], L["level"] = h, level
        # `drawn` is reset every iteration: a leg this attempt could not draw must not
        # survive into the result from an earlier one.
        drawn, failed, owners = [], [], {}
        for L in sorted(legs, key=_draw_key):
            d, a, h = L["dep"], L["arr"], L["h"]
            # d.mid / a.mid are full pin->corridor polylines (straight, jogged through a
            # neighbouring track column, or a maze path to the block's top line); the arrival
            # follows its escape in reverse, on the planes its bends name.
            plane = d.plane if d.side else V_ROLE
            up = _leave(d.mid, plane)
            down = [_xy(a.pin)] if a.side is None else _reverse(a.mid, a.plane)
            mid = up + [(d.x, h), (d.x, h, H_ROLE), (a.x, h), (a.x, h, V_ROLE)] + down
            leg = _leg(metal, L["net"], d.pin, a.pin, mid, W_PAD_UM, plane)
            if leg is None:
                failed.append(L)
            else:
                drawn.append((L["net"], leg))
                L["leg"] = leg
                owners[id(leg)] = L
        if not failed:
            return drawn
        adv = next((L for L in failed if id(L) not in dead), None)
        if adv is None:
            break    # every failed leg has exhausted its end pairs
        if adv["k"] + 1 < len(adv["pairs"]):
            adv["k"] += 1
        else:
            dead.add(id(adv))
    # every remaining leg has tried each of its end pair (or the retry budget ran out):
    # place them one at a time against the metal drawn before each
    return _resolve(metal, blocks, order, owners, failed, y_top, _pair_key, _draw_key)


def _place(metal, blocks, order, L, d, a, tracks, y_top):
    """Draw the between-block leg `L` on the end pair (d, a) into the model as it stands:
    an E/W end takes the lowest corridor lines off its own block edge (RESOLVE_LINES at
    most), the trunk the lowest level free over its span. The first combination whose
    whole leg keeps its spacing is drawn and returned with its trunk level added to
    `tracks`; None when there is none."""
    def lines(end, i):
        if end.side == "E":
            base, sgn = blocks[order[i]].x1, 1.0
        elif end.side == "W":
            base, sgn = blocks[order[i]].x0, -1.0
        else:
            return [end.x]
        out = []
        for k in range(RESOLVE_LINES):
            x = base + sgn * (CORRIDOR0_UM + k * CORRIDOR_PITCH_UM)
            # the rise from the corridor line up to the trunk region decides first: a
            # line whose rise is taken costs one test, not a whole leg
            if metal.free(V_ROLE, L["net"], [_seg((x, end.y), (x, y_top + TRUNK_MARGIN_UM), W_PAD_UM)]):
                out.append(x)
        return out
    for xd in lines(d, L["bi"][0]):
        for xa in lines(a, L["bi"][1]):
            dep_mid = d.mid[:-1] + [(xd, d.y)]
            arr_mid = a.mid[:-1] + [(xa, a.y)]
            lo, hi = sorted((xd, xa))
            level = 0
            while True:
                h = y_top + TRUNK_MARGIN_UM + level * TRACK_UM
                if not any(t == level and b - TRACK_UM < hi and lo < e + TRACK_UM for t, b, e in tracks) \
                        and metal.free(H_ROLE, L["net"], [_seg((lo, h), (hi, h), W_PAD_UM)]):
                    break
                level += 1
            plane = d.plane if d.side else V_ROLE
            up = _leave(dep_mid, plane)
            down = [_xy(a.pin)] if a.side is None else _reverse(arr_mid, a.plane)
            mid = up + [(xd, h), (xd, h, H_ROLE), (xa, h), (xa, h, V_ROLE)] + down
            leg = _leg(metal, L["net"], d.pin, a.pin, mid, W_PAD_UM, plane)
            if leg is not None:
                tracks.append((level, lo, hi))
                # Store the drawn ends without moving options shared with other legs.
                L["level"] = level
                L["dep"] = _End(d.pin, dep_mid, d.side, d.plane)
                L["arr"] = _End(a.pin, arr_mid, a.side, a.plane)
                return leg
    return None


def _free_stubs(metal, pins):
    """Facing stubs as (net, plane, rectangle), on each plane clear of seeded metal."""
    out = []
    for p in pins:
        r = _seg(_xy(p), _stub_end(p, W_PAD_UM), W_PAD_UM)
        box = (r[0] - SPACE_UM, r[1] - SPACE_UM, r[2] + SPACE_UM, r[3] + SPACE_UM)
        for plane in (H_ROLE, V_ROLE):
            if not any(id(o) in metal.seed and _near(r, o) for o in metal.others(plane, p["net"], box)):
                out.append((p["net"], plane, r))
    return out


def _resolve(metal, blocks, order, owners, failed, y_top, pair_key, draw_key):
    """The legs the retry loop left undrawn, placed one at a time, most constrained first,
    each against the metal drawn before it (#665). A leg takes its end pairs nearest
    first, up to RESOLVE_PAIRS per batch. Each later batch starts with any fresh pairs
    planned against the drawn metal. No leg may take a pending pin's facing stub.
    A rise drawn beside a pin can close its only way out. A leg still boxed in takes the
    legs blocking its own stubs back out of the model. If it fits, those legs are queued
    for placement again. If it still has no room, their original routes are restored.
    Returns finish()'s shape."""
    live = dict(owners)    # id(leg) -> its L, for every leg drawn so far
    pending = [(L, True) for L in sorted(failed, key=draw_key)]
    stubs = _free_stubs(metal, [p for L, _ in pending for p in L["dep_pins"] + L["arr_pins"]])
    for net, plane, rect in stubs:
        metal.add(plane, net, [rect])
        metal.seed.add(id(rect))
    undrawn = []

    def place(L, removed=()):
        # _place tries corridor lines the first pass did not search, even for pair 0.
        cursor = 0
        pairs = L["pairs"]
        tracks = [(M["level"], *sorted((M["dep"].x, M["arr"].x)))
                  for k, M in live.items() if k not in removed]
        for attempt in range(RESOLVE_ROUNDS):
            if attempt:
                pairs[cursor:cursor] = _refresh(metal, blocks, order, L, y_top, pair_key)
            stop = min(len(pairs), cursor + RESOLVE_PAIRS)
            if cursor >= stop:
                break
            for d, a in pairs[cursor:stop]:
                leg = _place(metal, blocks, order, L, d, a, tracks, y_top)
                if leg is not None:
                    return leg
            cursor = stop
        return None

    while pending:
        L, may_rip = pending.pop(0)
        leg = place(L)
        if leg is None and may_rip:
            owner = {id(r): k for k in live for _, _, rs in metal.own.get(k, ()) for r in rs}
            taken = set()
            for net, plane, r in stubs:
                if net != L["net"]:
                    continue
                box = (r[0] - SPACE_UM, r[1] - SPACE_UM, r[2] + SPACE_UM, r[3] + SPACE_UM)
                taken.update(owner[id(o)] for o in metal.others(plane, net, box)
                             if id(o) in owner and _near(r, o))
            if taken:
                saved = {k: metal.rip(M["leg"]) for k, M in live.items() if k in taken}
                leg = place(L, removed=taken)
                if leg is None:
                    for k, owned in saved.items():
                        metal.draw(live[k]["leg"], owned)
                else:
                    for k in saved:
                        pending.append((live.pop(k), False))
        if leg is not None:
            L["leg"] = leg
            live[id(leg)] = L
        else:
            undrawn.append((L["net"], None))
    for net, plane, rect in stubs:
        metal.seed.discard(id(rect))
        metal.rects[(plane, net)] = [r for r in metal.rects[(plane, net)] if r is not rect]
    metal.restore(metal.rects)
    return [(M["net"], M["leg"]) for M in live.values()] + undrawn


def _with_undrawn(drawn, failed):
    """The drawn legs, each followed by a (net, None) entry per leg this call could not draw.
    Returning only the drawn legs hid the open: every pin still sat on some in-block leg, so
    `_cover` stayed silent, gen-compose reported each leg it was asked for as routed, and the
    net shipped as two disconnected islands."""
    return drawn + [(L["net"], None) for L in failed]


def _pin_model(blocks):
    """Seed both routing planes with every terminal landing before drawing any leg, and
    with each block's own obstacles (metal inside its PDK cells, on the net it belongs to)."""
    metal = _Metal()
    pins_of = collections.defaultdict(list)
    for block in blocks.values():
        for pin in block.pins:
            pins_of[pin["net"]].append(pin)
            for plane in (H_ROLE, V_ROLE):
                metal.add(plane, pin["net"], [_pad(pin)])
        for plane, net, rects in block.obstacles:
            metal.add(plane, net, rects)
            if net is not None:
                metal.plate.update(id(r) for r in rects)
    metal.seed = {id(r) for rs in metal.rects.values() for r in rs}
    return metal, pins_of


def channel_plan(blocks, y_top):
    """Route single-row arrays with distinct Metal3 escape columns to Metal2 tracks.

    Chain a net's pins west to east along one track above the devices. The port's
    facing stub separates the source and drain columns from their gate. Validate
    each complete leg against the same pad and metal model as the block planner.
    """
    metal, pins_of = _pin_model(blocks)
    conn = {}
    for index, (net, pins) in enumerate(sorted(pins_of.items())):
        y = y_top + TRUNK_MARGIN_UM + index * TRACK_UM
        pins.sort(key=lambda pin: pin["x"])
        legs = []
        for a, b in zip(pins, pins[1:]):
            x1, x2 = (_stub_end(p, W_PAD_UM)[0] for p in (a, b))
            leg = _leg(metal, net, a, b, [(x1, y, H_ROLE), (x2, y, V_ROLE)], W_PAD_UM, V_ROLE)
            if leg is None:
                raise PlanError(f"{net}: channel blocked between {_ref(a)} and {_ref(b)}")
            legs.append(leg)
        conn[net] = {"pins": [_ref(p) for p in pins], "legs": legs}
    return conn, [], metal


def _pack(intervals, gap):
    """Left-edge packing: {key: slot} for [(lo, hi, key)], each interval on the lowest slot
    whose last interval ends at least `gap` before it starts, and the slot count."""
    ends, slot = [], {}
    for lo, hi, key in sorted(intervals):
        k = next((k for k, end in enumerate(ends) if end + gap <= lo + EPS), len(ends))
        if k == len(ends):
            ends.append(hi)
        ends[k] = hi
        slot[key] = k
    return slot, len(ends)


def _snap(v):
    return round(round(v / GRID_UM) * GRID_UM, 4)


def _band_pin(block, p):
    """(pin, x of its Metal3 column, [bend on the way to it]): the column rises from the
    port's stub end. An HBT stacks B, E and C on one north-facing column, so its base
    leaves west and its emitter east, each to a column BAND_JOG_UM off the unit's own,
    which the collector keeps."""
    if p["dir"] == 270:
        raise PlanError(f"{p['block']}.{p['port']} ({p['net']}): a south-facing port has no column into the band's channel")
    if block.grid is not None and p["port"].endswith(("_B", "_E")):
        east = p["port"].endswith("_E")
        x = p["x"] + (BAND_JOG_UM if east else -BAND_JOG_UM)
        return {**p, "escape_dir": 0 if east else 180}, x, [(x, p["y"])]
    return p, _stub_end(p, W_PAD_UM)[0], []


def banded_plan(rows):
    """The plan of a cell too wide for one row (#665): `rows` are its bands, bottom to
    top, each a list of single-row Blocks west to east with every block at y = 0.

    A band is a channel_plan row: each terminal rises on its own Metal3 column to the
    Metal2 track of its net in the channel above the band. Here a track is only as long as
    its net's pins in that band, so nets that do not overlap share one (left-edge packing),
    and a net with pins in several bands runs each of its tracks east to a Metal3 riser of
    its own beyond every block; risers whose bands do not overlap share a column. Tracks
    and risers sit BAND_PITCH_UM apart. Every leg is tested against the same rectangle
    model as the other planners, so a column, track or riser the model refuses fails the
    plan instead of shipping.

    The bands are stacked here, since a channel is as tall as its track count: each block
    (bbox, pins, obstacles) is lifted to its band's height in place. Returns
    (conn, [], metal, [lift per band]); the caller places band k's blocks at y = lift[k]."""
    cols, span = [], {}
    for i, row in enumerate(rows):
        by = collections.defaultdict(list)
        for block in row:
            for p in block.pins:
                by[p["net"]].append(_band_pin(block, p)[1])
        cols.append(by)
        for net in by:
            span[net] = (span.get(net, (i, i))[0], i)
    total = collections.Counter(net for by in cols for net, xs in by.items() for _ in xs)
    multi = [net for net, (lo, hi) in span.items() if hi > lo]
    column, n_risers = _pack([(span[n][0], span[n][1], n) for n in multi], 1)
    east = _snap(max(b.x1 for row in rows for b in row) + CORRIDOR0_UM)
    riser = {net: _snap(east + k * BAND_PITCH_UM) for net, k in column.items()}
    half = W_PAD_UM / 2.0
    lift, track_y, y = [], [], 0.0
    for row, by in zip(rows, cols):
        wires = [(min(xs) - half, (riser[net] if net in riser else max(xs)) + half, net)
                 for net, xs in by.items() if total[net] > 1]
        slot, count = _pack(wires, BAND_SPACE_UM)
        base = _snap(y - min(b.y0 for b in row))
        first = _snap(base + max(b.y1 for b in row) + TRUNK_MARGIN_UM)
        lift.append(base)
        track_y.append({net: _snap(first + k * BAND_PITCH_UM) for net, k in slot.items()})
        y = first + max(count - 1, 0) * BAND_PITCH_UM + half + BAND_GAP_UM
        for b in row:
            b.y0, b.y1 = b.y0 + base, b.y1 + base
            for p in b.pins:
                p["y"] += base
            b.obstacles = [(plane, net, [(r[0], r[1] + base, r[2], r[3] + base) for r in rects])
                           for plane, net, rects in b.obstacles]

    blocks = {b.id: b for row in rows for b in row}
    metal, pins_of = _pin_model(blocks)
    conn = {net: {"pins": [_ref(p) for p in sorted(pins, key=_xy)], "legs": []} for net, pins in pins_of.items()}
    ends = collections.defaultdict(list)    # net -> per band, bottom up: (its eastmost end, track y)

    def draw(net, a, b, across):
        (pa, xa, ja), (pb, xb, jb) = a, b
        mid = ja + [(xa, across[0][1], H_ROLE), *across[1:-1], (xb, across[-1][1], V_ROLE)] + jb[::-1]
        leg = _leg(metal, net, pa, pb, mid, W_PAD_UM, V_ROLE, spaced=False)
        if leg is None:
            raise PlanError(f"{net}: band channel blocked between {_ref(pa)} and {_ref(pb)}")
        conn[net]["legs"].append(leg)

    for row, tracks in zip(rows, track_y):
        by = collections.defaultdict(list)
        for block in row:
            for p in block.pins:
                by[p["net"]].append(_band_pin(block, p))
        for net in sorted(tracks):
            pins = sorted(by[net], key=lambda e: e[1])
            y = tracks[net]
            for a, b in zip(pins, pins[1:]):
                draw(net, a, b, [(a[1], y), (b[1], y)])
            ends[net].append((pins[-1], y))
    for net in sorted(riser):
        x = riser[net]
        for (a, ya), (b, yb) in zip(ends[net], ends[net][1:]):
            draw(net, a, b, [(a[1], ya), (x, ya, V_ROLE), (x, yb, H_ROLE), (b[1], yb)])
    return conn, [], metal, lift


def plan(blocks, order, rails, y_top):
    """The connectivity plan of a routed cell.

    blocks: {id: Block}; order: block ids west to east; rails: the nets drawn as Metal3
    stars (the tap rings' nets); y_top: the tallest block top. Returns
    ({net: {"pins", "legs"}} in gen-compose's shape, [nets with a leg the model rejected],
    the rectangle model itself -- callers use it to place port labels on clear ground)."""
    metal, pins_of = _pin_model(blocks)
    device_nets = {net for net, pins in pins_of.items() if any(not _is_tap(p) for p in pins)}
    conn = {n: {"pins": [_ref(p) for p in ps], "legs": []} for n, ps in pins_of.items()}
    dense = any(b.grid is not None for b in blocks.values())
    for bid in order:
        blocks[bid].dense = dense
        if blocks[bid].grid is not None:
            blocks[bid].top_y = y_top + TRUNK_MARGIN_UM + TRACK_UM * DETOUR_START_LEVEL
        for net, leg in intra(metal, blocks[bid], rails, device_nets):
            conn[net]["legs"].append(leg)
    rejected = []
    for net, leg in finish(metal, blocks, order, inter(metal, blocks, order, pins_of, rails), y_top):
        if leg is None:
            rejected.append(net)
        else:
            conn[net]["legs"].append(leg)
    _cover(metal, blocks, order, rails, conn, pins_of, y_top)
    return conn, rejected, metal


def _cover(metal, blocks, order, rails, conn, pins_of, y_top):
    """Every pin sits on at least one leg. A pin the plan leaves out is fair game for the
    router's own nearest-first completion, which happily detours outside the metal2/metal3
    pair -- geometry the rectangle model never sees. An uncovered pin is wired to the
    nearest covered pin of its net on a fresh trunk above every planned one; the trunk
    level scans upward until the leg fits, so two cover legs never share a level."""
    top = y_top + TRUNK_MARGIN_UM + TRACK_UM * DETOUR_START_LEVEL
    for net in sorted(pins_of):
        if len(pins_of[net]) == 1:
            continue  # a single terminal needs a label, but no connecting wire
        covered = {(l["from_pin"]["block"], l["from_pin"]["port"]) for l in conn[net]["legs"]}
        covered |= {(l["to_pin"]["block"], l["to_pin"]["port"]) for l in conn[net]["legs"]}
        for p in pins_of[net]:
            if (p["block"], p["port"]) in covered:
                continue
            B = blocks[p["block"]]
            opts = _options(metal, B, p, y_top=y_top)
            near = sorted((q for q in pins_of[net] if (q["block"], q["port"]) in covered),
                          key=lambda q: abs(q["x"] - p["x"]) + abs(q["y"] - p["y"]))
            for q in near:
                BQ = blocks[q["block"]]
                qopts = _options(metal, BQ, q, y_top=y_top) or [_End(q, [_xy(q)], None)]
                for e in opts:
                    for f in qopts:
                        for k in range(10):
                            ty = top + k * TRACK_UM
                            for line in range(16, 21):
                                # a fresh corridor line beyond every line finish() handed
                                # out, so the metal3 rise clears the escapes already there
                                emid, fmid = list(e.mid), list(f.mid)
                                for end, mid in ((e, emid), (f, fmid)):
                                    if end.side == "E":
                                        mid[-1] = (blocks[end.pin["block"]].x1 + CORRIDOR0_UM
                                                   + line * CORRIDOR_PITCH_UM, mid[-1][1])
                                    elif end.side == "W":
                                        mid[-1] = (blocks[end.pin["block"]].x0 - CORRIDOR0_UM
                                                   - line * CORRIDOR_PITCH_UM, mid[-1][1])
                                ex, fx = emid[-1][0], fmid[-1][0]
                                epl = e.plane if e.side else V_ROLE
                                # Ordinary strip covers approach on Metal3. A maze or turned
                                # arrival must follow the planes selected for its escape.
                                down = fmid[::-1]
                                if f.side == "T" or (f.side and "escape_dir" in f.pin):
                                    down = _reverse(fmid, f.plane)
                                mid = _leave(emid, epl) + [(ex, ty), (ex, ty, H_ROLE), (fx, ty), (fx, ty, V_ROLE)] + down
                                leg = _leg(metal, net, e.pin, f.pin, mid, W_PAD_UM, epl)
                                if leg is not None:
                                    conn[net]["legs"].append(leg)
                                    covered.add((p["block"], p["port"]))
                                    top = ty + TRACK_UM
                                    break
                            if (p["block"], p["port"]) in covered:
                                break
                        if (p["block"], p["port"]) in covered:
                            break
                    if (p["block"], p["port"]) in covered:
                        break
                if (p["block"], p["port"]) in covered:
                    break
            else:
                raise PlanError(f"{p['block']}.{p['port']} ({net}): no leg covers this pin")
