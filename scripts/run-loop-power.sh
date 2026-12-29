#!/usr/bin/env bash
# Spec row 11 (loop power, excluding the VCO core), the part that exists as circuits: the CML prescaler and
# the M/A divider at N = 100, driven by an ideal 5.0 GHz differential source; plus the PFD + charge pump
# supply current from the newest locked sim/loop-tran record when there is one. ONE local ngspice, nominal
# corner, 27 C, 3.3 V. Writes a dated append-only record under sim/loop-power/records/. Not a corner grid.
#
# Start-up: both rails, the reference and the drive common mode ramp from 0 V over 3 ns, the start-up of the
# stage-2 corner bench (sim/corner-verification/loop-power/loop_power_body.spice), so the nominal number and
# the corner grid's nominal point share one method. A powered DC start does not converge on the #97 divider
# (issue #731). The deck takes no separate powered `op` measurement. `tran` runs without `uic`, so ngspice still
# solves its initial operating point, with every source at its t = 0 value (rails and drive at 0 V).
#
#   scripts/run-loop-power.sh
#
# Environment: PDK_ROOT, NGSPICE (as in scripts/lib-pdk.sh); RECORD_DIR (default sim/loop-power/records);
#   TSTOP (default 120n), W0 (default 40n), both in ns with the `n` suffix: the supply current is averaged over
#   [W0, TSTOP]. Power is 3.3 V x mean current, which holds only once the rails are up: W0 < 3n is refused.
# Exit 0 if the run completed and the record was written (the verdict is in the record); non-zero if the
# PDK is not the pinned one, a netlist is stale, ngspice failed, or the data is incomplete.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
die() { echo "run-loop-power: error: $*" >&2; exit 1; }
TSTOP="${TSTOP:-120n}"; W0="${W0:-40n}"
[[ "${W0}" =~ ^[0-9]+(\.[0-9]+)?n$ && "${TSTOP}" =~ ^[0-9]+(\.[0-9]+)?n$ ]] || die "W0 and TSTOP must be given in ns, e.g. 40n (got W0=${W0}, TSTOP=${TSTOP})"
awk -v a="${W0%n}" -v b="${TSTOP%n}" 'BEGIN{exit !(a>=3 && b>a)}' || die "averaging window ${W0}-${TSTOP} must start at or after the 3n supply ramp and end after it starts"
source "${ROOT}/scripts/lib-pdk.sh"
source "${ROOT}/scripts/lib-record.sh"
"${ROOT}/design/netlist.sh" --check prescaler divider >/dev/null 2>&1 || die "design/netlist/{prescaler,divider}.spice is stale against the schematics (run design/netlist.sh)"
PRESC_NETLIST="${ROOT}/design/netlist/prescaler.spice"; DIV_NETLIST="${ROOT}/design/netlist/divider.spice"
rec_dir loop-power
WORK="$(mktemp -d)"; trap 'rm -rf "${WORK}"' EXIT
sed -e "s|@@MODELS_DIR@@|${MODELS}|g" -e "s|@@OSDI_PSP@@|${OSDI_PSP}|g" -e "s|@@OSDI_PSP_NQS@@|${OSDI_PSP_NQS}|g" -e "s|@@OSDI_R3@@|${OSDI_R3}|g" -e "s|@@PRESC_NETLIST@@|${PRESC_NETLIST}|g" \
    -e "s|@@DIV_NETLIST@@|${DIV_NETLIST}|g" -e "s|@@TSTOP@@|${TSTOP}|g" -e "s|@@W0@@|${W0}|g" -e "s|@@OUT_DIR@@|${WORK}|g" \
    "${ROOT}/sim/loop-power/loop_power.spice.tmpl" > "${WORK}/loop_power.spice"
check_deck_placeholders "${WORK}/loop_power.spice"
write_spiceinit "${WORK}"

record_stamp
REC="${REC_DIR}/${ID}.md"
LOG="${REC_DIR}/${ID}-ngspice.txt"
assert_new_record "${REC}"
assert_new_record "${LOG}"
T_START="$(date +%s)"
set +e
( cd "${WORK}" && HOME="${WORK}" "${NGSPICE}" -b loop_power.spice ) > "${WORK}/ngspice.log" 2>&1
NG_RC=$?
set -e
WALL=$(( $(date +%s) - T_START ))
cp "${WORK}/ngspice.log" "${LOG}"
(( NG_RC == 0 )) || die "ngspice exited ${NG_RC}; see ${LOG}"
check_no_ignored_models "${LOG}"
rail_current() {
  awk -v name="$1" '
    $1 == name && $2 == "=" && $3 ~ /^[-+]?[0-9]*[.]?[0-9]+([eE][-+]?[0-9]+)?$/ { print $3; exit }
  ' "${LOG}"
}
IP="$(rail_current ipavg)"; ID_="$(rail_current idavg)"
[ -n "${IP}" ] && [ -n "${ID_}" ] || die "missing averaged rail currents; see ${LOG}"

# Check complete FB periods and the partial periods at both ends of the power window.
read -r FB_N FB_T DIV_OK < <(awk -v start="${W0%n}e-9" -v stop="${TSTOP%n}e-9" '
  # wrdata uses 17 digits; allow for floating-point roundoff when comparing times.
  BEGIN {
    roundoff = stop * 1e-14
    min_period = 19.95e-9 - roundoff
    max_period = 20.05e-9 + roundoff
  }
  NR > 1 && prev_v < 1.65 && $2 >= 1.65 {
    crossing = prev_t + (1.65 - prev_v) * ($1 - prev_t) / ($2 - prev_v)
    if (crossing >= start && crossing <= stop) {
      if (++edges == 1) {
        first = crossing
      } else {
        period = crossing - last
        if (period < min_period || period > max_period) bad_period = 1
      }
      last = crossing
    }
  }
  { prev_v = $2; prev_t = $1 + 0 }
  END {
    if (!NR || !(prev_t >= stop - roundoff)) exit 1
    mean = edges > 1 ? (last - first) / (edges - 1) : 0
    covers_window = first - start <= max_period && stop - last <= max_period
    printf "%d %.17g %s\n", edges, mean, (edges >= 3 && !bad_period && covers_window ? "yes" : "no")
  }
' "${WORK}/fb.data") || die "FB trace did not reach TSTOP=${TSTOP}; see ${LOG}"
FB_MHZ="$(awk -v t="${FB_T}" 'BEGIN{ if (t>0) printf "%.2f", 1e-6/t; else print "NA" }')"
IPUA="$(awk -v i="${IP}" 'BEGIN{printf "%.1f", -i*1e6}')"; IDUA="$(awk -v i="${ID_}" 'BEGIN{printf "%.1f", -i*1e6}')"
# newest locked loop-tran record: PFD + CP + bias power
LT="$(ls -1 "${ROOT}"/sim/loop-tran/records/*.md 2>/dev/null | tail -1 || true)"
LT_P=""; if [ -n "${LT}" ]; then LT_P="$(grep -o 'bias (row 11 part, same window)\*\*: [0-9.]* uA mean from the 3.3 V rail = [0-9.]* uW' "${LT}" | grep -o '= [0-9.]* uW' | grep -o '[0-9.]*' || true)"; fi
# Round for display only after summing the measured currents and the bias power.
read -r PP PD LT_MW TOT < <(awk -v ip="${IP}" -v idiv="${ID_}" -v bias_uw="${LT_P:-0}" '
  BEGIN {
    prescaler = -ip * 3.3e3
    divider = -idiv * 3.3e3
    bias = bias_uw / 1000
    printf "%.2f %.2f %.2f %.2f\n", prescaler, divider, bias, prescaler + divider + bias
  }')
{
  echo "# loop-power run ${ID}"
  echo
  if [ "${DIV_OK}" = yes ]; then
    echo "**Result (simulated, nominal corner only, not measured; row 11 NOT graded; start-up: 3 ns ramp from 0 V, no powered DC operating point): prescaler ${PP} mW + M/A divider ${PD} mW at 5.0 GHz in, N = 100 divide confirmed (FB ${FB_MHZ} MHz, ${FB_N} edges in window)$([ -n "${LT_P}" ] && echo "; with PFD + CP + bias ${LT_MW} mW from \`$(basename "${LT}")\`: ${TOT} mW of the 20 mW budget, for the circuits that exist")."'**'
  else
    echo "**Result: N = 100 divide unconfirmed (mean FB ${FB_MHZ} MHz, ${FB_N} edges in window). The currents below cannot be used for row 11.**"
  fi
  echo
  echo "- **Scope**: nominal only: \`hbt_typ\`, \`mos_tt\`, \`cap_typ\`, \`res_typ\`, 27 C, 3.3 V. No corner grid. Spec row 11 is **not graded**: it is a C-grid row and its sum needs the lock detector, reference and clock buffering, which are **not in this bench** (listed as owed, not as zero: the lock detector has a schematic, \`design/lock_detector.sch\`, but is not simulated here; reference and clock buffering have none). Row 11 allocates prescaler <= 10 mW, CP + PFD + bias <= 2 mW, post-prescaler counters + lock detector <= 4 mW, reference and clock buffering <= 4 mW."
  echo "- **Netlists**: \`design/netlist/prescaler.spice\` sha256 \`$(sha256sum "${PRESC_NETLIST}" | cut -d' ' -f1)\`, \`design/netlist/divider.spice\` sha256 \`$(sha256sum "${DIV_NETLIST}" | cut -d' ' -f1)\`, both checked fresh against their schematics with \`design/netlist.sh --check\` before the run."
  echo "- **Deck**: \`sim/loop-power/loop_power.spice.tmpl\` sha256 \`$(sha256sum "${ROOT}/sim/loop-power/loop_power.spice.tmpl" | cut -d' ' -f1)\`, placeholder substitution only."
  echo "- **Stimulus**: ideal differential sine, 5.0 GHz, 0.4 Vpp differential (0.1 V amplitude per side, antiphase), common mode 3.3 V once ramped, zero source impedance (the VCO core is excluded by the row's definition). Division code N = 100 (M = 12, A = 4; P = 8/9, DR-005). Ideal 50 uA reference current into the shared IREF node, as in \`design/pll_top.sch\` (its source is **not** in the design: that bias generation is not counted and is not an owed zero either)."
  echo "- **Method (ramped transient average, no powered DC operating point)**: both rails, the 50 uA reference and the drive common mode ramp from 0 V over 3 ns, the start-up of \`sim/corner-verification/loop-power/loop_power_body.spice\` (the stage-2 corner bench), with no latch seeding. \`tran\` runs without \`uic\`, so ngspice solves an initial operating point with the sources at their t = 0 values (rails and drive at 0 V). \`tran 4p ${TSTOP} 0 4p\`; supply current of each rail averaged over ${W0}-${TSTOP} (\`meas ... avg\`), power = 3.3 V x |I|. The prescaler rail also carries the 50 uA reference. Division requires at least three FB rising edges at 1.65 V in the same window with every complete period within 19.95–20.05 ns and a crossing within 20.05 ns of each end of the window: a running 50 MHz output leaves at most one 20 ns period between either end and its nearest rising edge inside, so a longer gap is a missing edge, and the upper limit is the one applied to complete periods (${FB_N} edges, mean period $(awk -v t="${FB_T}" 'BEGIN{printf "%.2f", t*1e9}') ns). Window ${W0}-${TSTOP} is $(awk -v a="${FB_T}" -v w="${W0%n}" -v e="${TSTOP%n}" 'BEGIN{ if (a>0) printf "%.1f", (e-w)*1e-9/a; else print "NA"}') FB periods; the divide-by-2, /4/5 and counter chain is fully dynamic, so the average depends on the clock being present."
  echo "- **Powered DC operating point (no clock)**: not taken. The deck has no separate \`op\` measurement: the powered DC state of the #97 divider does not converge in ngspice 47 (\`singular matrix\` on two counter-flop slave nodes, then \`Dynamic gmin stepping failed\`; issue #731), which is why the start-up is the ramp above."
  echo "- **PFD + CP + bias**: $([ -n "${LT_P}" ] && echo "${LT_MW} mW taken from \`sim/loop-tran/records/$(basename "${LT}")\` (locked-state mean supply current of the real PFD/CP, 50 MHz, 200 uA I_cp, IREF 20 uA ideal), not re-simulated here." || echo "no locked loop-tran record found; not included.")"
  echo "- **PDK**: IHP-Open-PDK $(jq -r .pdk.release_tag "${PINS}") (model libraries hash-checked against \`sim/pins.json\`); PSP103 OSDI \`psp103.osdi\` sha256 \`$(jq -r .psp103.osdi_sha256 "${PINS}")\` (pinned)"
  echo "- **Simulator**: \`${NG_VER}\` (\`${NGSPICE}\`), one local \`ngspice -b\`, exit status ${NG_RC}, wall ${WALL} s, OMP_NUM_THREADS ${OMP_NUM_THREADS}; scratch \`.spiceinit\` = \`set ngbehavior=hsa\`"
  echo "- **Model cards**: ngspice log has ${NG_IGNORED_MODELS} 'Unknown model type ... ignored' line(s) (the run is refused otherwise)"
  echo "- **Pin check**: ${NG_PIN_STATUS}"
  echo "- **Commit**: \`${COMMIT}${DIRTY}\` of this repository"
  echo "- **Host**: $(hostname), $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo "| block | supply current (uA) | power at 3.3 V (mW) | row 11 allocation (mW) |"
  echo "|---|---|---|---|"
  echo "| prescaler (+ 50 uA reference) | ${IPUA} | ${PP} | <= 10 |"
  echo "| M/A divider (CML-to-CMOS, M and A counters, FB flop) | ${IDUA} | ${PD} | <= 4 with the lock detector |"
  echo "| PFD + CP + bias | $([ -n "${LT_P}" ] && echo "-" || echo NA) | ${LT_MW} | <= 2 |"
  echo "| lock detector, reference and clock buffering | not simulated in this bench | not counted | <= 4 + share of <= 4 |"
  echo "| **sum of the above** | | ${TOT} | <= 20 |"
  echo
  echo "ngspice log: [\`${ID}-ngspice.txt\`](${ID}-ngspice.txt)"
} > "${REC}"
echo "record: ${REC#"${ROOT}/"}"
echo "divide_ok: ${DIV_OK}  prescaler ${PP} mW  divider ${PD} mW"
