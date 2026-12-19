#!/usr/bin/env bash
# Divider elaboration (five N codes, one ramp-started transient), a relaxed-clock count check (two codes, one transient) and a SPEED check
# at the prescaler output rates 625 / 687.5 MHz (issue #61; N = 100 plus A = 0 / A = 7 at M = 12): FIVE local ngspice runs, run one
# after another, nominal corner only (issue #155: the real chains and the ideal-clock control counters are separate decks, as they
# get no common operating point). Writes an append-only record under sim/divider-elab/records/.
# The count check shows the counter LOGIC divides as N = 8M + A (P = 8/9) at a 100 MHz clock. Both checks are graded by
# scripts/divider_speed_counts.py against the expected N (issue #236: one window rule, one grader), and the script exits
# nonzero (after writing the record) if either the count check or the speed check does not divide as expected.
# Start-up (issue #643): divider_elab, divider_speed and divider_speedA ramp VDD, the IREF bias, the input common mode and the
# logic-high tie from 0 V over 3 ns before the clock starts (as sim/divider-elab/divider_corner.cir), so the transient begins
# at the trivial all-zero operating point instead of a DC solve of the biased chain; their first full FB window is start-up and
# is reported, not graded (RAMPED). divider_tran and divider_speedC keep their settled DC start and are graded on every full
# window. A transient counts only if ngspice did not abort it, no model card was ignored, and its data reaches the stop time
# with a finite time/voltage pair per expected signal in every row (REACHED); nothing is graded before all five did.
#   scripts/run-divider-elab.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KEEP_WORK=0
die() { echo "run-divider-elab: error: $*" >&2; KEEP_WORK=1; exit 1; }   # the logs in WORK explain the refusal: keep them
source "${ROOT}/scripts/lib-pdk.sh"
source "${ROOT}/scripts/lib-record.sh"
"${ROOT}/design/netlist.sh" --check divider >/dev/null 2>&1 || die "design/netlist/divider.spice is stale (run design/netlist.sh)"
rec_dir divider-elab
WORK="$(mktemp -d)"; trap '[ "${KEEP_WORK}" = 1 ] || rm -rf "${WORK}"' EXIT
write_spiceinit "${WORK}"
NET="${ROOT}/design/netlist/divider.spice"
GRADER="${ROOT}/scripts/divider_speed_counts.py"
for k in elab tran speed speedC speedA; do
  sed -e "s|@@MODELS_DIR@@|${MODELS}|g" -e "s|@@DIV_NETLIST@@|${NET}|g" -e "s|@@OSDI_PSP@@|${OSDI_PSP}|g" -e "s|@@OSDI_PSP_NQS@@|${OSDI_PSP_NQS}|g" -e "s|@@OSDI_R3@@|${OSDI_R3}|g" -e "s|@@OUT_DIR@@|${WORK}|g" \
    "${ROOT}/sim/divider-elab/divider_${k}.spice.tmpl" > "${WORK}/divider_${k}.spice"
  check_deck_placeholders "${WORK}/divider_${k}.spice"
done
record_stamp
REC="${REC_DIR}/${ID}.md"
assert_new_record "${REC}"
RUNTIMES=""; REACHED=(); REACHED_TXT=""
run_deck() {
  local name=$1 data=$2 stop=$3 signals=$4 failure=$5
  local t0 t1 verdict log="${WORK}/${name}.log"
  t0="$(date +%s)"
  ( cd "${WORK}" && HOME="${WORK}" "${NGSPICE}" -b "divider_${name}.spice" ) > "${log}" 2>&1 || die "${failure}; see ${log}"
  t1="$(date +%s)"; RUNTIMES="${RUNTIMES}${RUNTIMES:+, }\`divider_${name}\` $((t1 - t0)) s"
  grep -qE 'simulation\(s\) aborted|Timestep too small|Transient op failed|could not be simulated' "${log}" && die "divider_${name}: ngspice stopped the transient before ${stop} (see ${log})"
  check_no_ignored_models "${log}"
  verdict="$(python3 -I "${GRADER}" "${WORK}/${data}" REACHED "${stop}" "${signals}")" || die "divider_${name} did not run to ${stop} with complete finite data: ${verdict:-no data} (see ${log})"
  REACHED+=("${verdict}"); REACHED_TXT="${REACHED_TXT:+${REACHED_TXT}; }${verdict}"
}
# Expected time/voltage pairs per row, in the order of each deck's wrdata card.
run_deck elab elab.data 33n 10 "elaboration run failed"
run_deck tran div.data 640n 5 "transient run failed"
run_deck speed speed.data 150n 6 "speed run failed"
run_deck speedC speedC.data 150n 6 "ideal-clock control speed run failed"
run_deck speedA speedA.data 150n 12 "A-code speed run failed"
SPEED_RC=0; SPEED="$(python3 -I "${GRADER}" "${WORK}/speed.data" "${WORK}/speedC.data" RAMPED)" || SPEED_RC=$?
[ -n "${SPEED}" ] || die "speed check produced no output"
SPEEDA_RC=0; SPEEDA="$(python3 -I "${GRADER}" "${WORK}/speedA.data" A RAMPED)" || SPEEDA_RC=$?
[ -n "${SPEEDA}" ] || die "A-code speed check produced no output"
[ "${SPEEDA_RC}" -eq 0 ] || SPEED_RC=1
COUNT_RC=0; COUNTS="$(python3 -I "${GRADER}" "${WORK}/div.data" COUNT)" || COUNT_RC=$?
[ -n "${COUNTS}" ] || die "count check produced no output"
{
  for k in elab tran speed speedC speedA; do
    echo "===== divider_${k}.log"
    grep -vE 'Reference value' "${WORK}/$k.log"
    echo
  done
  echo "===== transient completion (scripts/divider_speed_counts.py REACHED)"
  printf '%s\n' "${REACHED[@]}"
} > "${REC_DIR}/${ID}-ngspice.txt"
{
  echo "# divider elaboration and count check ${ID}"
  echo
  echo "- **Netlist**: \`design/netlist/divider.spice\` sha256 \`$(sha256sum "${NET}" | cut -d' ' -f1)\`, checked fresh against \`design/divider.sch\` before the run"
  echo "- **Simulator**: \`${NG_VER}\`, five local \`ngspice -b\` runs, one at a time; PDK model libraries hash-checked against \`sim/pins.json\`; corners \`hbt_typ\`, \`mos_tt\`, \`cap_typ\`, 27 C, 3.3 V. **Nominal only: no corner grid.**"
  echo "- **Run time** (wall clock, per deck, shared host): ${RUNTIMES}."
  echo "- **Start-up** (issue #643): \`divider_elab\`, \`divider_speed\` and \`divider_speedA\` are ramp-started as \`sim/divider-elab/divider_corner.cir\`: VDD, the IREF bias, the input common mode and the logic-high tie \`one\` rise together from 0 V over 3 ns (\`.param tr=3n\`), the sine starts at the end of the ramp, and the transient's initial operating point is the trivial all-zero one (the \`Initial Transient Solution\` table of each log, companion file below). Their first full \`FB\` window is start-up: reported with its N, not graded. \`divider_tran\` and \`divider_speedC\` are unchanged: final-value sources from t = 0, a DC operating point found by gmin stepping, every full window graded. Before this change the three ramp-started decks solved a DC operating point as well, and it was not a settled logic state: the five-instance elaboration deck had none (gmin and source stepping all fail, every node NaN), and in \`divider_speed\` the AC-coupled converter's output latch sat at its metastable level (\`CK\` 1.53 V), so \`FB\` rose 0.79 ns into the transient, before any counter reload."
  echo "- **Transient completion**: every deck ran to its stop time with finite data and no ignored model card, checked by \`scripts/divider_speed_counts.py REACHED\` before any grading: ${REACHED_TXT}."
  echo "- **Elaboration** (3 ns ramp, then 30 ns at a 100 MHz clock; one deck, five codes tied): N = 100 (M=12, A=4), 90 (11,2), 110 (13,6), and A = 0 (N = 96) and A = 7 (N = 103) at M = 12 all parse and run; \`elab.data\` holds \`CK\` and \`MC\` of each. Elaboration only."
  echo "- **Count check method** (transient 640 ns, 100 MHz clock, ideal sources; settled DC start): input 0.4 Vpp differential at 3.18 V common mode; the clock is the converter output \`xd100.ck\`. A window is the interval between consecutive rising \`FB\` edges; clocks are rising \`CK\` edges in it, MC-high clocks are those where MC was high 0.3 ns before the edge; N = 8 x clocks + MC-high (prescaler P = 8/9, issue #158). Graded (issue #236) by the same \`scripts/divider_speed_counts.py\` as the speed check below: pass = at least 3 rising \`FB\` edges and N = the expected 100 (M=12, A=4) / 90 (M=11, A=2) on every full window."
  echo
  echo "| code | FB window (ns) | CK cycles | MC-high cycles | N | expected N |"
  echo "|---|---|---|---|---|---|"
  echo "${COUNTS}" | awk '{printf "| %s | %s | %s | %s | %s | %s |\n",$1,$2,$3,$4,$5,$6}'
  echo
  if [ "${COUNT_RC}" -eq 0 ]; then echo "- **Count verdict**: PASS (simulated, nominal corner)."; else echo "- **Count verdict**: FAIL, the counter logic does not divide to the expected N at the relaxed 100 MHz clock (simulated, nominal corner, not measured). The bench exited nonzero."; fi
  echo
  echo "- **Speed check method** (transient 150 ns, nominal corner, ngspice, N = 100): the real chain (\`cml2cmos\` + counters) fed by an ideal 0.4 Vpp differential sine at 3.18 V common mode (deck \`divider_speed\`), and, as a bisect control in its own deck (\`divider_speedC\`, issue #155; the two halves get no common operating point, issue #153), the same counters fed by an ideal 0..3.3 V clock (converter bypassed), each at 625 MHz (5.0 GHz / 8) and 687.5 MHz (5.5 GHz / 8); plus the real chain at M = 12 with A = 0 (expect N = 96) and A = 7 (expect N = 103) at both rates. N = 8 x clocks + MC-high per full \`FB\` window, as in the count check. Grading rule per deck: the real chain is ramp-started, so its first full window is start-up (its observed N is in the \`first full window N\` column, not graded) and pass = at least 4 rising \`FB\` edges and the expected N on every later full window (at least two). The ideal-clock control keeps its settled start: pass = at least 3 rising \`FB\` edges and the expected N on every full window. The first \`FB\` rise is measured from t = 0: the start of the ramp for the real chain, the start of the clock for the control."
  echo
  echo "| case | FB rising edges | CK cycles (last window) | MC-high cycles | N | expected N | first full window N (start-up, not graded) | first FB rise (ns) |"
  echo "|---|---|---|---|---|---|---|---|"
  { echo "${SPEED}"; echo "${SPEEDA}"; } | awk '{printf "| %s | %s | %s | %s | %s | %s | %s | %s |\n",$1,$2,$3,$4,$5,$6,$7,$8}'
  echo
  if [ "${SPEED_RC}" -eq 0 ]; then echo "- **Speed verdict**: PASS (simulated, nominal corner)."; else echo "- **Speed verdict**: FAIL, the divider does not divide as expected at the prescaler output rate (simulated, nominal corner, not measured). The bench exited nonzero."; fi
  echo "- **Not covered**: the real prescaler driving the converter, other codes' behaviour (only 100 and 90 are counted; the code-to-N map for all of 90-110 is checked at netlist level by sim/prescaler-div89/test_divider_code.py, arithmetic on the tie, not a simulation), any corner other than nominal (including at speed), noise. Simulated, not measured."
} > "${REC}"
echo "wrote ${REC#"${ROOT}/"}"
[ "${SPEED_RC}" -eq 0 ] || echo "run-divider-elab: SPEED CHECK FAILED (see ${REC#"${ROOT}/"})" >&2
[ "${COUNT_RC}" -eq 0 ] || echo "run-divider-elab: COUNT CHECK FAILED (see ${REC#"${ROOT}/"})" >&2
[ "${SPEED_RC}" -eq 0 ] && [ "${COUNT_RC}" -eq 0 ] || exit 1
