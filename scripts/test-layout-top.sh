#!/usr/bin/env bash
# Integrated layout check (#35): committed layout/top.gds reproduces, still matches the stream hash
# manifests/layout.attest.json pins (#257), every committed LVS envelope under layout/lvs/ pins the
# shipped stream too (#413), and the VCO subtree matches its pin. Check the VCO keep-out,
# top-metal clearance to the inductor exclusion markers (#361), and the negative controls.
# Needs .fetched/ (scripts/fetch-vco.sh), klt, a python with `klayout` (default .venv/bin/python; LAYOUT_PY).
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${LAYOUT_PY:-${ROOT}/.venv/bin/python}"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
# expect()/expect_summary and the pass/bad tally, including when `refuse:<ERE>` is required
# over a bare `refuse`: see the contract in scripts/lib-expect.sh.
# shellcheck source=lib-expect.sh
source "${ROOT}/scripts/lib-expect.sh"
# vco_subtree_check(), the VCO subtree clip-and-diff check scripts/test-layout-vco.sh shares with
# scripts/test-layout-top.sh: see scripts/lib-layout-vco.sh.
# shellcheck source=lib-layout-vco.sh
source "${ROOT}/scripts/lib-layout-vco.sh"
VCO="${ROOT}/.fetched/sg13g2-vco/layout/vco.gds"; G="${ROOT}/layout/top.gds"
# layout/gen_top.py's refusal on a VCO stream whose sha256 differs from reuse.lock.json.
REFUSAL='gen_top: .* sha256 [0-9a-f]{64} != pinned [0-9a-f]{64}; refusing'

# Preflight: the fixture builder and generators below run under `${PY} -I`, which excludes user
# site-packages, so a LAYOUT_PY that cannot import klayout there must fail here, naming itself,
# before it can degrade the negative controls (#282).
expect "klayout importable under ${PY} -I" ok "${PY}" -I -c 'import klayout.db'
expect "fetched VCO files verify" ok "${ROOT}/scripts/fetch-vco.sh" --verify
expect "regenerated geometry == committed provenance" ok "${PY}" "${ROOT}/layout/gen_integrated.py" --check
vco_subtree_check "placed VCO subtree == pinned stream" ok "${G}" "${VCO}"
expect "committed stream sha256 == provenance" ok bash -c \
  "[ \"\$(sha256sum '${G}' | cut -d' ' -f1)\" = \"\$(jq -r .output.sha256 '${ROOT}/layout/provenance.json')\" ]"
expect "attestation envelope passes" ok jq -e '.status=="pass" and .t1_item==2' "${ROOT}/manifests/layout.attest.json"

# T1 item 2's envelope pins the stream BYTES, not the geometry digest, so a timestamp-only rewrite
# of layout/top.gds invalidates the attestation while --check keeps passing (#257). Compare the
# stream on disk against the hash the envelope pins -- the file is what is attested.
PIN="$(jq -r '.provenance.input.content_hash' "${ROOT}/manifests/layout.attest.json" | sed 's/^sha256://')"
pin_check() { local f="$1" h
  [ -n "${PIN}" ] && [ "${PIN}" != "null" ] || { echo "pin-check: manifests/layout.attest.json has no provenance.input.content_hash; refusing"; return 1; }
  h="$(sha256sum "${f}" | cut -d' ' -f1)"
  [ "${h}" = "${PIN}" ] || { echo "pin-check: ${f} sha256 ${h} != attested ${PIN}; refusing"; return 1; }
  echo "pin-check: ${f} matches the attested stream ${PIN}"; }
expect "committed stream == attestation pin" ok pin_check "${G}"
expect "attestation pin == provenance output.sha256" ok bash -c \
  "[ \"${PIN}\" = \"\$(jq -r .output.sha256 '${ROOT}/layout/provenance.json')\" ]"

# #413: a stream bump (c1e1155) left every committed LVS envelope pinning the previous
# layout/top.gds, so `klt lvs --check` -- the input-freshness signal layout/lvs/README.md
# documents -- reported `drifted` on all four and stopped distinguishing "describes the shipped
# stream" from "describes an older one". The same rule the attestation pin check above states for
# manifests/layout.attest.json, stated for the LVS evidence tree: discover every committed
# *.lvs.json under layout/lvs/ whose recorded layout input IS the integrated GDS -- klt has
# recorded that input in both forms, a report-relative string ("../top.gds") and
# {"scope":"repo","path":"layout/top.gds"} -- and compare the report's
# environment.layout_sha256 with one digest of the actual file, naming file and both hashes on a
# drift. Discovery is by glob over the tree, so a newly committed report for the same input is
# covered the moment it lands. Nothing here re-runs a compare or touches the PDK: the check
# needs only the report bytes and the stream bytes (`klt lvs --check` stays the fuller probe).
LVS_STREAM_SHA="$(sha256sum "${G}" | cut -d' ' -f1)"
lvs_fresh_check() {
  "${PY}" -I "${ROOT}/scripts/lvs_fresh_check.py" "$@"
}
expect "integrated loop signals and supplies connect on separate conductors, with VCO ground on VSS" ok \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${G}"
expect "committed LVS envelopes pin the shipped stream" ok lvs_fresh_check "${ROOT}" "${LVS_STREAM_SHA}"
# The checker's own controls (#419) are the 14 synthetic two-report fixtures in
# scripts/test_lvs_fresh_check.py (#724): a stale or missing pin, and the malformed and empty
# envelopes, each refused by name. They need only this Python and a scratch directory, so the
# PDK-free PR harness runs the same file (scripts/ci-harness.sh); here they are one check, and a
# failure prints the case and the checker's own diagnostic. The scan above is the only place the
# shipped layout/lvs tree is read.
expect "LVS freshness fixtures: stale, missing and malformed reports refused by name (14 cases)" ok \
  "${PY}" -I "${ROOT}/scripts/test_lvs_fresh_check.py"

# layout/gen_integrated.py's digest() is billed as writer-independent, so a KLayout read->write->read
# of the committed stream -- a clip, a merge, a DRC-prep step, an exported sub-cell -- must digest to
# the recorded value. It did not before #263: digest() hashed per-layer records in ly.layer_indexes()
# order, which a re-save permutes, so comparing layout/top.gds against any re-saved copy reported a
# geometry mismatch that was not one. Three guards keep the case from passing vacuously: the round
# trip must actually permute the enumeration order, the committed stream must itself digest to the
# recorded value, and an inserted shape must still move the digest.
expect "geometry digest survives a KLayout round trip" ok \
  "${PY}" "${ROOT}/scripts/rt_test.py" "${ROOT}" "${G}" "${T}"

# The churn this guards against is the GDS timestamp fields and nothing else, so the fixture for it
# is a byte-level edit of the seconds in every BGNLIB/BGNSTR record -- same size, same geometry,
# different sha256. Re-saving the stream through KLayout is still NOT an equivalent fixture: it
# rewrites the whole stream (record layout, cell order, layer-index order), so it isolates nothing.
# What it no longer does is move the geometry digest -- since #263 digest() hashes layers in sorted
# (layer, datatype) order, and the round-trip case above is what holds that property.
expect "timestamp-churn fixture builds" ok "${PY}" -I "${ROOT}/scripts/gds_restamp.py" "${G}" "${T}/restamped.gds"

# --write must keep the attested bytes when the geometry is unchanged and replace them when it is
# not. Exercises layout/gen_integrated.py's publish_stream() on copies under ${T}; nothing in the
# checkout is written. Both halves carry a guard that fails if the fixture cannot discriminate.
expect "--write keeps attested bytes on churn, replaces them on a geometry change" ok \
  "${PY}" -I "${ROOT}/scripts/pub_test.py" "${ROOT}" "${G}" "${T}/restamped.gds" "${T}"

# No top-level route should enter the VCO keep-out on a forbidden layer.
expect "generate VCO forbidden-layer set" ok "${PY}" "${ROOT}/layout/gen_top.py" --out "${T}/b.gds" --forbidden-json "${T}/f.json"
expect "VCO keep-out clean" ok klt keepout-check "${G}" --forbidden "${T}/f.json" --margin 20 --cells vco

# Top metal vs the VCO's inductor exclusion markers (#361). keepout-check is blind to top metal by
# design: gen_top.py's FORBIDDEN_LAYERS stops at Metal5 because the tank routes VOP/VON are
# TopMetal1 and the VDDV strap is TopMetal2, so widening it would turn every tank route into a
# violation. The clearance of the top cell's OWN 126/0 and 134/0 shapes to the markers the VCO
# itself draws (27/0 IND, 148/0 NoRCX) is therefore asserted directly by scripts/indclear.py, which
# prints the minimum distance on each layer for the PASS line.
# The success line is the baseline the out-of-tree control below compares against (#373). It is
# initialised here so that control is still scored when this check fails: under set -u an unassigned
# BASE_CLEAR aborted the script there and dropped every later case and the tally (#378). Empty
# means "not measured", never "matches anything".
BASE_CLEAR=""
if d="$("${PY}" -I "${ROOT}/scripts/indclear.py" "${G}" 2>&1)"; then
  echo "PASS ${d}"; pass=$((pass+1)); BASE_CLEAR="${d}"
else
  echo "FAIL ${d}"; bad=$((bad+1))
fi

expect "router detours when only the wire width enters the keep-out" ok \
  "${PY}" -I "${ROOT}/scripts/router_keepout_test.py" --grazing-wire
# #37: a net's text goes on the metal its first wire leaves the base pin on, over a conductor.
expect "router stamps net texts on a conductor of their metal" ok \
  "${PY}" -I "${ROOT}/scripts/router_label_test.py"
# Force all candidate FB legs across the keep-out. Run --write with private output paths.
expect "NEG --write refuses FB when every candidate enters the keep-out" \
  'refuse:gen_integrated: FB: no legal route from lcpll_divider\.FB to lcpll_pfd\.FB .*VCO keep-out.*; refusing' \
  "${PY}" -I "${ROOT}/scripts/router_keepout_test.py" --blocked-feedback "${T}/trapped"
expect "blocked FB produced no integrated stream or provenance" ok \
  bash -c '[[ ! -e "$1/build/top.gds" && ! -e "$1/top.gds" && ! -e "$1/provenance.json" ]]' _ "${T}/trapped"

# negative controls. The fixture builder is guarded: a fixture that did not build is a harness
# failure, not a passing negative control (the script has no set -e; #282).
"${PY}" -I "${ROOT}/scripts/layout_top_fixtures.py" "${G}" "${T}" || { echo "FAIL fixture generation: negative-control streams did not build (see above)"; bad=$((bad+1)); }
# The conductor check must detect a VCTRL-to-ground short and independent opens at the two VCO pins.
expect "NEG VCTRL joined to VCO ground (and so VSS) refused" \
  "refuse:conductor-check: VCTRL shares conductor [0-9]+ with a net checked before it; refusing" \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${T}/vctrl_vss.gds"
expect "NEG cut VCO TopMetal2 tuning connection refused" \
  "refuse:conductor-check: VCTRL sits on 2 conductors, not one; refusing" \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${T}/vctrl_cut.gds"
expect "NEG cut VCO ground tie refused" \
  "refuse:conductor-check: VSS sits on [0-9]+ conductors, not one; refusing" \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${T}/vco_gnd_cut.gds"
# The two translated-label fixtures preserve all drawn shapes. The child's local label is
# at the VSS landing, while its physical position is the VCO ground pin. The VCO instance
# is also translated with an offsetting change to its cell frame.
expect "translated VCO ground label with intact tie connects" ok \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${T}/translated_ground.gds"
expect "NEG translated VCO ground label with cut tie refused" \
  "refuse:conductor-check: VSS sits on [0-9]+ conductors, not one; refusing" \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${T}/translated_ground_cut.gds"
# #665: a pin tower pad that reaches a neighbouring leg inside a routed cell joins two of that
# cell's nets. It is not a DRC violation and the pin probes still pass. The fixture is the pad the
# router drew at the prescaler's MC pin before it chose the pad per plane.
expect "NEG pin tower pad joining two prescaler nets refused" \
  "refuse:conductor-check: lcpll_prescaler conductors are joined at top level: .*MC .*; refusing" \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${T}/mc_tower_short.gds"
# #37: a `<metal>/25` text over no `<metal>/0` shape names no net (FB, PSP and VCP were stamped on
# Metal5 text above stacks that stop at Metal4, and named their nets only through the cells' own pin
# texts). The fixture moves the top cell's FB text into clear space and keeps every drawn shape.
expect "NEG top-level net text off its conductor refused" \
  "refuse:conductor-check: top-level text 'FB' at \([-0-9.]+, [-0-9.]+\) on [0-9]+/25 has no [0-9]+/0 conductor; refusing" \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${T}/fb_label_floating.gds"
# The runset attaches a text on the conductor's edge and not one database unit past it.
expect "top-level net text on its conductor's edge connects" ok \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${T}/psp_label_edge.gds"
expect "NEG top-level net text one database unit off its conductor refused" \
  "refuse:conductor-check: top-level text 'PSP' at \([-0-9.]+, [-0-9.]+\) on 50/25 has no 50/0 conductor; refusing" \
  "${PY}" -I "${ROOT}/scripts/check-top-connectivity.py" "${T}/psp_label_off.gds"
# Must carry klt's own violation status line (rc=3 detection), not merely exit non-zero: a missing
# input exits rc=1 with `file not found` and no status line, which bare `refuse` scored as a pass
# (#282). The status strings are klt's, not this repo's — re-measure if the klt pin moves.
vco_subtree_check "NEG edited VCO cell detected" "refuse:^status: different" "${T}/edited.gds" "${VCO}"
expect "NEG one extra keep-out intruder detected" 'refuse:^violations: 1$' \
  klt keepout-check "${T}/intr.gds" --forbidden "${T}/f.json" --margin 20 --cells vco
# #361: the clearance check must refuse both the intruding and the merely-touching TopMetal2
# fixtures with its own refusal text, not just a non-zero exit (the refuse:<ERE> rule, #234/#282).
expect "NEG TopMetal2 intruder into the IND markers refused" \
  "refuse:ind-clearance: top-cell top metal overlaps the IND markers \(27/0\) in [0-9]+ place\(s\); refusing" \
  "${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_intr.gds"
expect "NEG TopMetal2 touching a marker edge refused (zero clearance)" \
  "refuse:ind-clearance: minimum distance 0\.000 um to the IND markers \(27/0\) is under the [0-9.]+ um margin; refusing" \
  "${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_touch.gds"
# #369: each placement fixture must be refused with the checker's own placement diagnostic --
# the frame assumption the clearance comparison silently rests on, turned into a refusal before
# any distance is measured or reported.
expect "NEG translated VCO placement refused (markers would sit in the wrong frame)" \
  "refuse:ind-clearance: the 'vco' placement is r0 \*1 0,-50000, not the identity; the markers would be measured in the wrong frame; refusing" \
  "${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_shift.gds"
expect "NEG missing VCO placement refused" \
  "refuse:ind-clearance: the top cell does not directly instantiate 'vco'; the markers cannot be located; refusing" \
  "${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_missing.gds"
expect "NEG duplicate VCO placements refused" \
  "refuse:ind-clearance: the top cell directly places 'vco' 2 times \(r0 \*1 0,0; r0 \*1 281000,-185000\); exactly one placement is supported; refusing" \
  "${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_dup.gds"
expect "NEG two-element VCO array at an identity origin refused" \
  "refuse:ind-clearance: the 'vco' placement is a 2-element array \(r0 \*1 0,0\); a single-copy placement is supported; refusing" \
  "${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_array.gds"
expect "NEG rotated VCO placement refused (r90 at the origin)" \
  "refuse:ind-clearance: the 'vco' placement is r90 \*1 0,0, not the identity; the markers would be measured in the wrong frame; refusing" \
  "${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_rot.gds"
expect "NEG mirrored VCO placement refused (m0 at the origin)" \
  "refuse:ind-clearance: the 'vco' placement is m0 \*1 0,0, not the identity; the markers would be measured in the wrong frame; refusing" \
  "${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_mirror.gds"
# #373: the nested copy must be refused with the checker's own hierarchy diagnostic, naming the
# holder it is reached through, before any clearance is measured or reported.
expect "NEG nested VCO copy under a holder cell refused" \
  "refuse:ind-clearance: the top cell reaches 'vco' through 'nest_holder' \(placed r0 \*1 0,0\); a nested copy's markers are not measured; refusing" \
  "${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_nested.gds"
# ... and the scoping half of #373: a vco holder outside the lc_pll_top hierarchy leaves the
# measured result bit-for-bit unchanged.
d="$("${PY}" -I "${ROOT}/scripts/indclear.py" "${T}/ind_away.gds" 2>&1)"; rc=$?
if [ -z "${BASE_CLEAR}" ]; then
  echo "FAIL out-of-tree vco holder control: committed-stream ind-clearance baseline unavailable (not measured above)," \
    "so the result cannot be compared (rc=${rc}): ${d}"; bad=$((bad+1))
elif [ "${rc}" = 0 ] && [ "${d}" = "${BASE_CLEAR}" ]; then
  echo "PASS ${d} -- an out-of-tree vco holder leaves the result unchanged"; pass=$((pass+1))
else
  echo "FAIL an out-of-tree vco holder changed the result (rc=${rc}): ${d}"; bad=$((bad+1))
fi
mkdir -p "${T}/s/.fetched/sg13g2-vco/layout"; cp "${VCO}" "${T}/s/.fetched/sg13g2-vco/layout/vco.gds"
printf 'X' | dd of="${T}/s/.fetched/sg13g2-vco/layout/vco.gds" bs=1 seek=100 conv=notrunc 2>/dev/null
# Must carry gen_top.py's own sha256 refusal (reached through gen_integrated's build_base
# subprocess), not merely exit non-zero: see the expect() note above.
expect "NEG tampered stream: generator refuses" "refuse:${REFUSAL}" \
  "${PY}" "${ROOT}/layout/gen_integrated.py" --vco "${T}/s/.fetched/sg13g2-vco/layout/vco.gds" --check
# The ordering fix's own negative control: run the round-trip case against the pre-#263
# enumeration-order digest and it must refuse, with its own refusal text. Without this, removing
# the sort in layout/gen_integrated.py's digest() would be caught only by the positive case above,
# which a re-recorded provenance value would quietly re-satisfy.
expect "NEG enumeration-order digest fails the round trip" \
  "refuse:round-trip: the round-tripped stream digests to [0-9a-f]{64}, not the committed stream's [0-9a-f]{64}; refusing" \
  "${PY}" "${ROOT}/scripts/rt_test.py" "${ROOT}" "${G}" "${T}" --enumeration-order
# Metal1 pad-trim guard (#245). Drives gen_integrated.trim_pad over synthetic Metal1 so the guard
# is exercised in BOTH directions: it must stay quiet on a pad whose via survives the trim, and must
# report a pad cut back past its own Via1. A check that cannot fail is not a check (same reasoning as
# the refuse:<ERE> note above). Foreign Metal1 is placed NOT touching the pad, because metal that
# touches it is the pad's own landing polygon and trim_pad excludes it by construction.
expect "pad-trim guard discriminates" ok "${PY}" -I "${ROOT}/scripts/trimguard.py" "${ROOT}"

# The committed layout must carry the trim record and have no pad cut below its via (#245).
expect "committed layout records the pad trim" ok jq -e \
  '.metal1_pad_trim | .pads_total >= 1 and .pads_trimmed_below_via == 0
   and (.below_via | length) == 0 and .via_cover_margin_um > 0' \
  "${ROOT}/layout/provenance.json"

# The churned stream keeps the geometry digest (so --check still passes) but breaks the attestation
# pin, which is the whole trap in #257: the pin check must refuse it, with its own refusal text.
expect "NEG timestamp-churned stream fails the attestation pin" \
  "refuse:pin-check: .* sha256 [0-9a-f]{64} != attested [0-9a-f]{64}; refusing" \
  pin_check "${T}/restamped.gds"
expect_summary || exit 1
