#!/usr/bin/env bash
# Loop-block cell check: regenerate every cell, compare with layout/cells.provenance.json, and
# check each cell's pin labels against its `.subckt` ports (design/netlist/*.spice).
# `klt interface-check` pairs labels of two placed blocks, so it does not apply to a
# pin-vs-port comparison of one cell; this script is the stated alternative. Cells with
# undrawn devices (tool gaps, recorded in the provenance) may lack labels only for ports
# whose nets touch an undrawn device; that case prints KNOWN-GAP, not PASS.
# Needs .venv/bin/python with `klayout` (override LAYOUT_PY), klt, and an sg13g2 PDK klt resolves.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${LAYOUT_PY:-${ROOT}/.venv/bin/python}"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
bad=0

# plan() unit check (#415): a split-off singleton's id is built from the unit's base net, so
# two units of one HBT flavour on one split base would plan two groups with one id (and
# build_block keys reports/origins by it). The post-assembly uniqueness check must refuse
# that -- and the .lower()-folded spelling of two different base nets -- while the
# one-unit-per-base shape still plans. Pure python + klayout only; runs before the klt parts.
"${PY}" -I "${ROOT}/scripts/layout_cells_check.py" plan "${ROOT}" || bad=$((bad+1))

# Planner give-up path (#343): a between-block leg layout/cells/routing.py could not draw comes
# back as (net, None), so plan() names the net instead of dropping the leg. Pure python.
"${PY}" -I "${ROOT}/scripts/layout_cells_check.py" legs "${ROOT}" || bad=$((bad+1))

# The planner on an HBT array (#665): the PDK HBT stacks B, E and C on one column, so the block
# routes on a track grid with the emitter plates as obstacles, links with no track detour over
# the block, and a folded array's inner resistor terminal leaves its port at a right angle. Pure python.
"${PY}" -I "${ROOT}/scripts/layout_cells_check.py" hbt "${ROOT}" || bad=$((bad+1))

# The banded planner (#665): single-row arrays stacked in bands, a Metal2 track per net per band
# packed left-edge, Metal3 risers east of the blocks, HBT columns, and its refusals. Pure python.
"${PY}" -I "${ROOT}/scripts/layout_cells_check.py" bands "${ROOT}" || bad=$((bad+1))

# Render the planner's turned departure and arrival, then measure clearance on both GDS planes.
"${PY}" -I "${ROOT}/scripts/layout_cells_check.py" endpoints "${ROOT}" "${T}/endpoints" || bad=$((bad+1))

"${PY}" -I "${ROOT}/scripts/layout_cells_check.py" emitters "${ROOT}" "${T}/emitters" || bad=$((bad+1))

# Routing evidence (#350): gen_cells.py --check must refuse a partial fresh routing record even when
# every compared field matches, and build_block must fail a placement-only compose that exits 3. Both
# run against a stubbed klt (klayout only, no PDK), before the real regeneration below.
"${PY}" -I "${ROOT}/scripts/layout_cells_check.py" fresh "${ROOT}" "${T}/fresh" || bad=$((bad+1))

"${PY}" "${ROOT}/layout/gen_cells.py" --out "${T}/cells" --check || { echo "FAIL regenerate vs provenance"; bad=$((bad+1)); }
[ "${bad}" = 0 ] && echo "PASS regenerated cells match layout/cells.provenance.json"

# layout/gen_cells.py's digest() is billed as writer-independent, so each cell's digest must
# survive a KLayout read->write->read of its stream -- a clip, a merge, a DRC-prep step. It did
# not before #263: digest() hashed per-layer records in ly.layer_indexes() order, and a re-save
# permutes that order, so the digest moved for a stream whose geometry was untouched. On `main`
# before the fix this was live, not hypothetical: the check above mismatched four of the six
# committed digests on a host whose klt writes the layers in a different order, while the cells'
# geometry was identical. Each cell carries its own guards so the case cannot pass vacuously.
# scripts/layout_rt.py compares both streams and the recorded digest for this harness and
# scripts/test-layout-top.sh (#379).
"${PY}" -I "${ROOT}/scripts/layout_cells_check.py" roundtrip "${ROOT}" "${T}/cells" "${T}/rt" || bad=$((bad+1))

"${PY}" -I "${ROOT}/scripts/layout_cells_check.py" labels "${ROOT}" "${T}/cells" "${T}/neg" || bad=$((bad+1))

[ "${bad}" = 0 ] && echo "layout cells: OK" || echo "layout cells: ${bad} failure(s)"
[ "${bad}" = 0 ]
