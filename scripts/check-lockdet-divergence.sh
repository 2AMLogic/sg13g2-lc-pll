#!/usr/bin/env bash
# Guard for the repo-local design/lock_detector.{sch,sym}, a recorded divergence from the pinned
# sg13g2-pll cell (spec/decision-records/DR-009-lock-detector-rpu-body-on-vss.md): RPU's body is
# on VSS, not the floating global sub!. The local pair shadows the fetched one on
# XSCHEM_LIBRARY_PATH (design/xschemrc), so nothing else may differ, and the divergence must
# survive a pin bump explicitly rather than silently. Passes only when the symbol is
# byte-identical to the pin's and the schematic equals the pin's after exactly the one recorded
# substitution; refuses when the pin no longer carries body=sub! (the local copy is then
# redundant) or has changed in any other way (the local copy must be re-derived).
#
#   scripts/check-lockdet-divergence.sh <pinned .sch> <local .sch> <pinned .sym> <local .sym>
#
# PDK-free and network-free; design/netlist.sh runs it on the repo's own four files after
# scripts/fetch-pll.sh has verified the pinned pair. Negative controls: scripts/test-lockdet-divergence.sh.
set -euo pipefail
[ "$#" = 4 ] || { echo "check-lockdet-divergence: usage: $0 <pinned .sch> <local .sch> <pinned .sym> <local .sym>" >&2; exit 2; }
P_SCH="$1" L_SCH="$2" P_SYM="$3" L_SYM="$4"
die() { echo "check-lockdet-divergence: error: $*" >&2; exit 1; }
for f in "${P_SCH}" "${L_SCH}" "${P_SYM}" "${L_SYM}"; do
  [ -f "${f}" ] || die "${f} is missing (run scripts/fetch-pll.sh and design/netlist.sh)"
done
cmp -s "${P_SYM}" "${L_SYM}" || die "${L_SYM} is not byte-identical to the pinned symbol ${P_SYM}: only the schematic may diverge (DR-009)"
n="$(grep -c 'name=RPU model=rhigh body=sub! ' "${P_SCH}" || true)"
[ "${n}" = 1 ] || die "${P_SCH} has ${n} RPU card(s) with body=sub! (want 1): the pin moved -- if it already puts RPU's body on VSS drop the local copy, otherwise re-derive the divergence (DR-009)"
if ! diff <(sed 's/name=RPU model=rhigh body=sub! /name=RPU model=rhigh body=VSS /' "${P_SCH}") "${L_SCH}" >/dev/null; then
  die "${L_SCH} differs from ${P_SCH} by more than the recorded RPU body=sub! -> body=VSS substitution: re-derive it from the pin (DR-009)"
fi
echo "ok  lock_detector local divergence: symbol identical, schematic differs only in RPU body=sub! -> VSS (DR-009)"
