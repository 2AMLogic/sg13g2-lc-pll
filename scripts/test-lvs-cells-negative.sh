#!/usr/bin/env bash
# Per-cell LVS negative control (#343): `klt lvs` reads `status: match` for the routed
# loop filter, charge pump, PFD, lock detector, prescaler and divider against their own .subckt references. A compare that
# cannot fail would not be evidence, so this control corrupts a scratch copy of each
# reference -- ONE device card gets one of its nets swapped for another net of the same
# subckt (a single-line edit; swapping two net NAMES token-for-token is not a control at
# all: it renames both sides of every connection and the comparer, which pairs top-level
# pins positionally, still matches) -- and the same request must flip to `mismatch`. The
# scratch copy lives in a mktemp dir and is never committed: nothing in design/netlist/ is
# touched, and the committed envelopes re-hash the uncorrupted files (klt lvs --check).
#
#   scripts/test-lvs-cells-negative.sh
#
# Needs klt carrying the per-cell subckt-call compare (klayout-tools#6960's diagnostics)
# and the repo's layout present. Like scripts/test-layout-cells.sh this does not run in
# .github/workflows/harness.yml (no PDK there); run it locally.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
pass=0; bad=0
ok()   { echo "PASS $1"; pass=$((pass+1)); }
fail() { echo "FAIL $1"; bad=$((bad+1)); }

negative() {  # <cell> <request (repo-relative)> <sed expr> <what>
  local cell="$1" request="${ROOT}/$2" expr="$3" what="$4"
  local swapped="${T}/${cell}.swap.spice" req="${T}/${cell}.negative.json" out="${T}/${cell}.lvs.json"
  shift 4  # optional klt arguments, shared by the positive and negative runs
  local netlist status rc=0
  klt lvs "${request}" "$@" --format json > "${out}" || rc=$?
  status="$(jq -er .status "${out}")"
  if [[ "${rc}" != 0 || "${status}" != match ]]; then
    fail "${cell}: original request returned ${status:-no envelope} (exit ${rc}), want match"
    return
  fi
  netlist="$(dirname "${request}")/$(jq -er .reference.netlist "${request}")"
  sed "${expr}" "${netlist}" > "${swapped}"
  local changed
  changed="$(diff "${netlist}" "${swapped}" | grep -c '^[<>]')"
  if [ "${changed}" = 0 ]; then
    fail "${cell}: '${expr}' changed nothing in ${netlist} (pattern drifted?)"
    return
  fi
  if [ "${changed}" != 2 ]; then   # one line replaced = one < and one > line
    fail "${cell}: '${expr}' rewrote $((changed / 2)) line(s) of ${netlist}, want exactly 1"
    return
  fi
  python3 - "${request}" "${swapped}" "${req}" <<'PY'
import json, os, sys
req, netlist, out = sys.argv[1:4]
d = os.path.dirname(req)
r = json.load(open(req))
# a scratch request outside the cell directory must carry absolute input paths: the
# committed request's relative layout path resolves against the request file's location
r["reference"]["netlist"] = netlist   # scratch absolute path: this envelope is never committed
lf = r["layout"]["file"]
if not os.path.isabs(lf):
    r["layout"]["file"] = os.path.abspath(os.path.join(d, lf))
json.dump(r, open(out, "w"), indent=2)
PY
  klt lvs "${req}" "$@" --format json > "${out}" || rc=$?
  status="$(jq -er .status "${out}")"
  if [[ "${rc}" == 3 && "${status}" == mismatch ]]; then
    ok "${cell}: original match; ${what} -> mismatch"
  else
    fail "${cell}: ${what} returned ${status:-no envelope} (exit ${rc}), want mismatch"
  fi
}

# XC2 from VIN to VCTRL: one capacitor of the input shunt moves onto the output net.
negative lcpll_loopfilter layout/lvs/cells/lcpll_loopfilter/request.json \
  's/^XC2 VIN VSS/XC2 VCTRL VSS/' \
  "XC2's VIN node moved to VCTRL"
# XIUP_N's gate from UP to DN: the UP leg's input nfet now follows the DN input.
negative lcpll_cp layout/lvs/cells/lcpll_cp/request.flatten.json \
  's/^XIUP_N UPB UP /XIUP_N UPB DN /' \
  "XIUP_N's gate moved from UP to DN"

# The PFD instantiates inv2x_hv once. Short its nMOS gate to its source.
negative lcpll_pfd layout/lvs/cells/lcpll_pfd/request.flatten.json \
  's/^XMN Y A VSS VSS sg13_hv_nmos w=4u /XMN Y VSS VSS VSS sg13_hv_nmos w=4u /' \
  "inv2x_hv XMN's gate moved from A to VSS"

# XRPU's body from VSS to VDD: the lock detector's rhigh pull-up keeps both its terminals and loses
# only its substrate net, so this case flips on the body terminal alone (DR-009; ignore_mos_bulk
# stays false in the committed request, the MOS bodies are compared, not waived).
negative lcpll_lockdet layout/lvs/cells/lcpll_lockdet/request.flatten.json \
  's/^XRPU VDD VWIN VSS rhigh/XRPU VDD VWIN VDD rhigh/' \
  "XRPU's body moved from VSS to VDD"

# Change the base of one npn13G2v in mc_conv. The native deck extracts HBTs.
negative lcpll_prescaler layout/lvs/cells/lcpll_prescaler/request.runset.json \
  's/^XQM1 MCN bm t VSS/XQM1 MCN vr t VSS/' \
  "mc_conv XQM1's base moved from bm to vr" \
  --deck-file "${PDK_ROOT:-${ROOT}/layout/build/pdk}/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs"

# Move the base of the divider's one npn13G2v (the cml2cmos tail source, four units in the layout)
# from IREF to the bias node. The native deck pairs it with the 654 MOS and nine passive devices.
negative lcpll_divider layout/lvs/cells/lcpll_divider/request.runset.json \
  's/^XQT tail IREF te VSS/XQT tail vb te VSS/' \
  "cml2cmos XQT's base moved from IREF to vb" \
  --deck-file "${PDK_ROOT:-${ROOT}/layout/build/pdk}/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs"

if [ "${bad}" = 0 ]; then echo "lvs cell negative controls: ${pass} passed, ${bad} failed"; fi
exit $((bad > 0))
