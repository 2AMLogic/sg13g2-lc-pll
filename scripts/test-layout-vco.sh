#!/usr/bin/env bash
# Layout scaffold check: the generated top cell holds the pinned VCO unmodified, and the
# keep-out / guard-ring checks both pass and can fail. Needs .fetched/ (scripts/fetch-vco.sh),
# klt, jq and a python with `klayout` (default .venv/bin/python; override with LAYOUT_PY).
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${LAYOUT_PY:-${ROOT}/.venv/bin/python}"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
# expect()/expect_summary and the pass/bad tally, including when `refuse:<ERE>` is required
# over a bare `refuse`: see the contract in scripts/lib-expect.sh.
# shellcheck source=lib-expect.sh
source "${ROOT}/scripts/lib-expect.sh"
VCO="${ROOT}/.fetched/sg13g2-vco/layout/vco.gds"
G="${T}/top.gds"
FORB="${T}/forbidden.json"
RING='[-331.13,-132.03,331.13,316.26]'   # ring outer edge = vco bbox + 20 (keep-out) + 5 + 1
# layout/gen_top.py's refusal on a VCO stream whose sha256 differs from reuse.lock.json.
REFUSAL='gen_top: .* sha256 [0-9a-f]{64} != pinned [0-9a-f]{64}; refusing'

# Preflight: the fixture builder and generators below run under `${PY} -I`, which excludes user
# site-packages, so a LAYOUT_PY that cannot import klayout there must fail here, naming itself,
# before it can degrade the negative controls (#282).
expect "klayout importable under ${PY} -I" ok "${PY}" -I -c 'import klayout.db'
expect "fetched VCO files verify"   ok "${ROOT}/scripts/fetch-vco.sh" --verify
expect "generate top cell"          ok "${PY}" "${ROOT}/layout/gen_top.py" --out "${G}" --forbidden-json "${FORB}"
klt clip "${G}" --cell vco -o "${T}/vco_placed.gds" >/dev/null 2>&1
klt clip "${VCO}" --cell vco -o "${T}/vco_pinned.gds" >/dev/null 2>&1
expect "placed VCO subtree == pinned stream" ok klt diff "${T}/vco_placed.gds" "${T}/vco_pinned.gds"
expect "keepout-check clean"        ok klt keepout-check "${G}" --forbidden "${FORB}" --margin 20 --cells vco
expect "ring-check closed annulus"  ok klt ring-check "${G}" --layers '[[1,0]]' --region "${RING}" --ignore-enclosed

# Negative controls. The fixture build is guarded: a fixture that did not build is a harness failure,
# not a passing negative control (the script has no set -e; #282).
"${PY}" -I "${ROOT}/scripts/layout_top_fixtures.py" --vco-scaffold "${G}" "${T}" || { echo "FAIL fixture generation: negative-control streams did not build (see above)"; bad=$((bad+1)); }
klt clip "${T}/vco_edited.gds" --cell vco -o "${T}/vco_edited_clip.gds" >/dev/null 2>&1
# Must carry klt's own violation status line (rc=3 detection), not merely exit non-zero: a missing
# input exits rc=1 with `file not found` and no status line, which bare `refuse` scored as a pass
# (#282). The status strings are klt's, not this repo's — re-measure if the klt pin moves.
expect "NEG edited VCO cell detected"   "refuse:^status: different" klt diff "${T}/vco_edited_clip.gds" "${T}/vco_pinned.gds"
expect "NEG keep-out intruder detected" "refuse:^status: violated" klt keepout-check "${T}/intruder.gds" --forbidden "${FORB}" --margin 20 --cells vco
expect "NEG cut guard ring detected"    "refuse:^status: broken" klt ring-check "${T}/cut_ring.gds" --layers '[[1,0]]' --region "${RING}" --ignore-enclosed

# Tamper with a scratch copy of the fetched stream: the generator refuses. The fetch verifier's
# refusal of a tampered GDS is scripts/test-fetch-vco.sh's case, which scripts/ci-harness.sh runs
# on layout/vco.gds against a complete import (#641).
cp "${VCO}" "${T}/vco_tampered.gds"
printf 'X' | dd of="${T}/vco_tampered.gds" bs=1 seek=100 conv=notrunc 2>/dev/null
# Must carry gen_top.py's own sha256 refusal, not merely exit non-zero: see scripts/lib-expect.sh.
expect "NEG tampered stream: generator refuses"  "refuse:${REFUSAL}" \
  "${PY}" "${ROOT}/layout/gen_top.py" --vco "${T}/vco_tampered.gds" --out "${T}/x.gds"

expect_summary || exit 1
