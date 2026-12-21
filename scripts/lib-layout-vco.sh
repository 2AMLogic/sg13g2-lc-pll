# shellcheck shell=bash
# Sourced by the two layout harnesses that compare the VCO a layout places against the fetched stream
# (scripts/test-layout-vco.sh, scripts/test-layout-top.sh): the one definition of the VCO subtree clip-and-diff
# check. Each carried a private copy, so the #282 fix -- a control that must detect an edit may pass only on klt's
# own `status: different` line, never on bare `refuse` -- had to be made in both (#667). Both copies also discarded
# `klt clip`'s output, so a clip failure surfaced as the diff's `file not found`.
# Consumers: `git grep -ln 'source.*lib-layout-vco.sh' -- scripts`. Expects T (a scratch directory) and
# lib-expect.sh (expect, pass, bad) from the calling harness, which it does not source itself. Needs klt on PATH.
# Unit test (stub klt, no PDK, no stream): scripts/test-lib-layout-vco.sh.
#
#   vco_subtree_check <name> <ok|refuse|refuse:<ERE>> <stream> <reference stream>

# vco_subtree_check <name> <want> <stream> <reference stream>  -> one PASS/FAIL line, tally updated. Clips the
# `vco` cell's subtree (hierarchy preserved) out of each stream and scores `klt diff` of the two clips as <name>
# under <want>, expect()'s three expectations: `ok` for a subtree that must be the reference's,
# `refuse:^status: different` for a control that must differ. A clip that fails is <name>'s own failure, with klt's
# diagnostic beneath it, and the diff does not run: it is neither a detected edit nor an unchanged subtree, whatever
# clips an earlier call left in T. The status strings are klt's, not this repo's -- re-measure if the klt pin moves.
vco_subtree_check() {
  local name="$1" want="$2" stream="$3" reference="$4"
  local clip="${T}/vco_subtree.gds" refclip="${T}/vco_reference.gds" rc
  klt clip "${reference}" --cell vco -o "${refclip}" >"${T}/vco-clip.out" 2>&1; rc=$?
  [ "${rc}" = 0 ] || { vco_clip_failed "${name}" "the reference" "${reference}" "${rc}"; bad=$((bad+1)); return; }
  klt clip "${stream}" --cell vco -o "${clip}" >"${T}/vco-clip.out" 2>&1; rc=$?
  [ "${rc}" = 0 ] || { vco_clip_failed "${name}" "the stream under test" "${stream}" "${rc}"; bad=$((bad+1)); return; }
  expect "${name}" "${want}" klt diff "${clip}" "${refclip}"
}

# vco_clip_failed <name> <which> <stream> <rc>  -> the FAIL line for a clip of <stream> that exited <rc>, with
# klt clip's own output (vco_subtree_check leaves it in T/vco-clip.out) indented beneath it the way expect() shows
# a failed command's.
vco_clip_failed() {
  echo "FAIL ${1} (rc=${4}): klt clip of the 'vco' subtree in ${3} (${2}) failed; klt diff was not run"
  sed 's/^/    /' "${T}/vco-clip.out"
}
