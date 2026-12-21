"""The per-cell routing contract (#350): which generated cells are declared routed, and the one
rule a cell's routing record must satisfy to count as complete routing evidence.

Two consumers, one predicate. scripts/layout_cells_check.py `routing` reads the committed
layout/cells.provenance.json against the declaration on the PDK-free PR harness
(scripts/ci-harness.sh), and layout/gen_cells.py --check applies the same predicate to the
freshly generated records of the selected --blocks, so a recorded pass cannot mask a partial
fresh route whose geometry digest still matches. Dependency-free on purpose (no klayout, no
`common`): the CI runner has neither.
"""

# Blocks that differ only in cell name, .subckt and netlist file: (CELL, SUBCKT, NETLIST, ROUTE).
# pfd and lock_detector are the sg13g2-pll subckts as carried in design/netlist/pll_top.spice
# (adopted at the netlist level, pinned sg13g2-pll@e71ff61, see reuse.lock.json and layout/README.md).
# ROUTE (#343): the charge pump and the loop filter are wired intra-cell by
# layout/cells/routing.py (explicit legs for klt gen-compose: Metal3 verticals, Metal2
# horizontals, plane changes at via ladders; a substrate-tie island where no MOS ring covers the
# resistor bodies). Every other cell was trialled routed in #346 and stays placement-only: the
# automatic router leaves 33 of 37 nets unrouted on the pfd, 18 of 23 on the lock detector,
# 252 of 288 on the divider and 135 of 138 on the prescaler ("crosses already-routed net" etc.,
# klayout-tools#6961; trials and reports in layout/routing/cells/).
TABLE = (
    ("lcpll_divider", "divider", "design/netlist/divider.spice", False),
    ("lcpll_cp", "cp", "design/netlist/cp.spice", True),
    ("lcpll_loopfilter", "loopfilter", "design/netlist/loopfilter.spice", True),
    ("lcpll_pfd", "pfd", "design/netlist/pll_top.spice", False),
    ("lcpll_lockdet", "lock_detector", "design/netlist/pll_top.spice", False),
)

# The prescaler keeps its own generator module (layout/cells/prescaler.py: input_first placement of
# the tank-loading INP/INN group, so it imports klayout). Its row is declared here so the contract
# covers every generated cell, and prescaler.py takes its identity and ROUTE from it.
PRESCALER = ("lcpll_prescaler", "prescaler", "design/netlist/prescaler.spice", False)

# Every generated cell, in layout/cells.provenance.json order.
DECLARED = (PRESCALER,) + TABLE

ROUTED = "routed"


def declared_routed():
    """Names of the cells declared ROUTE=True, in declaration order."""
    return [cell for cell, _, _, route in DECLARED if route]


def record_problems(cell, rec):
    """Why `rec` -- one cell's provenance record, committed or fresh from the generator -- is not
    complete routing evidence for the declared-routed `cell`; [] when it is. Each message names
    the cell, so a caller can print the list verbatim."""
    if not isinstance(rec, dict):
        return [f"{cell}: no provenance record (declared routed)"]
    routing = rec.get("routing")
    if not isinstance(routing, dict):
        return [f"{cell}: no routing record (declared routed)"]
    problems = []
    if routing.get("status") != ROUTED:
        problems.append(f"{cell}: routing status {routing.get('status')!r} != {ROUTED!r}")
    if routing.get("unrouted_nets") != []:
        problems.append(f"{cell}: unrouted_nets {routing.get('unrouted_nets')!r} != []")
    return problems


def records_by_cell(records):
    """Index identifiable records so callers can check for each expected cell by name."""
    return {r["cell"]: r for r in records if isinstance(r, dict) and isinstance(r.get("cell"), str)}


def routing_problems(records, cells=None):
    """record_problems over `records` -- an iterable of per-cell records, a provenance `cells[]`
    list or gen_cells.py's fresh results -- for every declared routed cell in `cells` (default:
    all of them). A declared cell with no record is itself a problem, so dropping a record from
    the committed file cannot make the check pass."""
    by_cell = records_by_cell(records)
    wanted = None if cells is None else set(cells)
    return [p for cell in declared_routed() if wanted is None or cell in wanted
            for p in record_problems(cell, by_cell.get(cell))]
