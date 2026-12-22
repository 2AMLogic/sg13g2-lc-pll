#!/usr/bin/env bash
# Controls for scripts/check-lockdet-divergence.sh (DR-009) on a synthetic pinned/local pair under
# mktemp -d: the recorded divergence passes, and each way the local copy can drift from the pin is
# refused -- a second schematic edit, a symbol edit, a pin that already carries body=VSS (the
# local copy is then redundant) -- plus the wrong-arity usage. Needs bash only.
#   scripts/test-lockdet-divergence.sh
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CHECK="${ROOT}/scripts/check-lockdet-divergence.sh"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
bad=0
ok()   { echo "PASS $1"; }
fail() { echo "FAIL $1"; bad=1; }

pin_sch() {  # a pinned schematic: the RPU card with the given body, then another card
  cat <<EOF
C {sg13g2_pr/rhigh.sym} 1200 -400 0 0 {name=RPU model=rhigh body=$1 spiceprefix=X w=0.5u l=500u b=0 m=1}
C {sg13g2_pr/cap_cmim.sym} 1600 -400 0 0 {name=CW model=cap_cmim w=45u l=45u m=1 spiceprefix=X}
EOF
}
pin_sym() { printf 'VERSION 1.4.8\nC {lab_pin.sym}\n'; }

case_check() { # <label> <pin body> <sed applied to the local copy> <sed applied to the local symbol> <want: pass|refuse> <refusal text grep>
  local label="$1" pbody="$2" schsed="$3" symsed="$4" want="$5" msg="$6" out rc=0
  pin_sch "${pbody}" > "${T}/pin.sch"
  sed 's/name=RPU model=rhigh body=sub! /name=RPU model=rhigh body=VSS /' "${T}/pin.sch" | sed "${schsed:-}" > "${T}/loc.sch"
  pin_sym > "${T}/pin.sym"
  pin_sym | sed "${symsed:-}" > "${T}/loc.sym"
  out="$("${CHECK}" "${T}/pin.sch" "${T}/loc.sch" "${T}/pin.sym" "${T}/loc.sym" 2>&1)" || rc=$?
  if [ "${want}" = pass ]; then
    if [ "${rc}" = 0 ] && grep -q '^ok  lock_detector local divergence' <<<"${out}"; then ok "${label}"; else fail "${label}: rc=${rc}: ${out}"; fi
  else
    if [ "${rc}" = 1 ] && grep -qF -- "${msg}" <<<"${out}"; then ok "${label} -> refused"; else fail "${label}: rc=${rc}, want refusal naming '${msg}': ${out}"; fi
  fi
}

case_check "the recorded divergence (RPU body=sub! -> VSS, nothing else)" sub! '' '' pass ''
case_check "a second schematic edit (RPU l=500u -> 700u)" sub! 's/l=500u b=0 m=1}/l=700u b=0 m=1}/' '' refuse 'by more than the recorded RPU body=sub! -> body=VSS substitution'
case_check "an edited symbol" sub! '' 's/1.4.8/1.4.9/' refuse 'not byte-identical to the pinned symbol'
case_check "a pin that already puts the body on VSS (local copy redundant)" VSS '' '' refuse 'has 0 RPU card(s) with body=sub! (want 1)'
rc=0; out="$("${CHECK}" "${T}/pin.sch" "${T}/loc.sch" 2>&1)" || rc=$?
if [ "${rc}" = 2 ] && grep -q 'usage:' <<<"${out}"; then ok "wrong arity -> usage, exit 2"; else fail "wrong arity: rc=${rc}: ${out}"; fi

if [ "${bad}" = 0 ]; then echo "lockdet-divergence controls: 5 passed, 0 failed"; fi
exit "${bad}"
