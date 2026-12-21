#!/usr/bin/env bash
# Lock-detector 50 MHz re-grade (spec section 7, gate G5): the pinned sg13g2-pll PFD drives the
# adopted lock_detector at REF = 50 MHz, 3.3 V -- design/netlist/lock_detector.spice, derived by
# design/netlist.sh from the repo-local design/lock_detector.sch (DR-009: the pinned cell with
# RPU's body on VSS, not sub!; nothing else differs) -- and writes a dated append-only record under
# sim/lock-detector/records/.
#
#   scripts/run-lock-detector.sh nominal        ONE local ngspice transient (mos_tt/cap_typ/res_typ, 27 C, 3.3 V)
#   scripts/run-lock-detector.sh closed PHI_PS V0 TSTOP_US
#                                               ONE closed-loop transient (nothing held): fixed phase error PHI_PS,
#                                               VWIN starting at V0 (.ic on xld.vwin, uic); spot check of the held-VWIN model
#   scripts/run-lock-detector.sh grid1|grid2    write the klt sim C-grid request (stage 1: 45 points at 3.3 V;
#                                               stage 2: 18 supply sub-corners) and submit it with
#                                               `klt sim --backend batch`, waiting for fleet capacity
#                                               (--wait-for-capacity LD_WAIT). A failed submit is reported and
#                                               exits non-zero: it is NEVER run locally.
#   scripts/run-lock-detector.sh grid1 --dry-run   validate the request only
#   scripts/run-lock-detector.sh resume <grid dir>
#                                               finish a grid a Spot reclaim interrupted (its report marks the lost
#                                               shards resumable): klt sim --resume re-runs only those units, waiting
#                                               for fleet capacity, then the stage record is written as for a complete
#                                               grid, with provenance from the completed report. Run it from the
#                                               checkout that submitted. NEVER run locally.
#                                               Refused, naming `report <grid dir>`, when the saved report is
#                                               already complete: then only the record is missing.
#   scripts/run-lock-detector.sh report <grid dir>
#                                               rebuild a completed grid's stage record from its saved
#                                               request.json + report.json alone: no PDK, ngspice, fetch
#                                               or network. Provenance comes from the saved report;
#                                               fields it does not record are marked unrecorded.
#                                               Records are append-only: replay onto a scratch copy.
#
# Environment: PDK_ROOT, NGSPICE as for scripts/run-cp-dc.sh (report needs none of them); LD_WAIT (default 600: how long
#   a launch the fleet refused for capacity is retried, on the grid submit and on resume; on expiry the run fails and is
#   reported, never run locally); RECORD_DIR (default sim/lock-detector/records).
# Method (the same words go in every record): sim/lock-detector/README.md.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
die() { echo "run-lock-detector: error: $*" >&2; exit 1; }
MODE="${1:-}"; shift || true
case "${MODE}" in nominal|closed|grid1|grid2|resume|report) ;; *) die "usage: $0 nominal|closed|grid1|grid2 [--dry-run] | resume <grid dir> | report <grid dir>" ;; esac
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
WAIT="${LD_WAIT:-600}"
TOOL=(python3 -I "${ROOT}/scripts/ld_tool.py")
WORK="$(mktemp -d)"; trap 'rm -rf "${WORK}"' EXIT
source "${ROOT}/scripts/lib-record.sh"   # record IDs, rec_dir, the append-only guard: no PDK or simulator

# write_grid_record <grid dir> <stage> [replay]: the stage record from request.json + report.json
# (also: `report <grid dir>`). Provenance describes whoever ran the simulations: for a fresh grid
# run (replay arg empty) that is this machine; for a resume or replay it is the completed report,
# with missing fields marked unrecorded rather than read off this machine.
write_grid_record() {
  local D="$1" STG="$2" REPLAY="${3:-}" REC_ID PFD LD KLT ENG PROV
  REC_ID="$(basename "${D}")"
  jq -e '.status == "pass"' "${D}/report.json" >/dev/null || die "${D}/report.json is not a complete passing report"
  "${TOOL[@]}" summary "${D}/report.json" "${WORK}/grid.md"
  if [ "${REPLAY}" = replay ]; then
    # The PFD's digest: the closure entry named .../pfd.spice. Newer klt reports record the gitignored
    # .fetched/ include as an `external` entry with no path, so fall back to the single such entry's digest
    # when it equals the reuse.lock.json pin for design/netlist/pfd.spice; else unrecorded. Prints
    # <digest or unrecorded> TAB <how it was read>.
    PFD_READ="$(jq -r --slurpfile lock "${ROOT}/reuse.lock.json" '
      ([.environment.netlist_closure[]? | select((.path // "") | endswith("/pfd.spice"))][0].sha256) as $named
      | ([$lock[0].imports[] | select(.from == "2AMLogic/sg13g2-pll") | (.files // [])[] | select(.upstream == "design/netlist/pfd.spice") | .sha256][0]) as $pin
      | if $named != null then [$named, ""] else
          ([.environment.netlist_closure[]? | select(.scope == "external" and .path == null)]
           | if length == 1 and .[0].sha256 == $pin then [.[0].sha256, "; read off the single external closure entry of the report (no path: the gitignored .fetched/ include), which equals the reuse.lock.json pin for design/netlist/pfd.spice"] else ["unrecorded", ""] end)
        end | @tsv' "${D}/report.json")"
    PFD="${PFD_READ%%$'\t'*}"; PFD_NOTE="${PFD_READ#*$'\t'}"
    LD="$(jq -r '[.environment.netlist_closure[]? | select((.path // "") | endswith("/lock_detector.spice"))][0].sha256 // "unrecorded"' "${D}/report.json")"
    KLT="$(jq -r '.environment.remote.fleet[0].client_klt_version // .environment.remote.fleet[0].runner_klt_version // .provenance.klt_version // "unrecorded"' "${D}/report.json")"
    ENG="$(jq -r '.environment.engine_version // ""' "${D}/report.json")"
    [ -n "${ENG}" ] && ENG="ngspice-${ENG}" || ENG=unrecorded
    PROV="- **Cells**: \`2AMLogic/sg13g2-pll\` pfd.spice sha256 \`${PFD}\`${PFD_NOTE}, lock_detector.spice sha256 \`${LD}\`, digests as recorded in \`report.json\` (the sg13g2-pll pin and the repo commit are not recorded in the saved report, so the digests cannot be checked against the upstream pin from the saved evidence alone). Generator \`scripts/ld_tool.py\` sha256 \`$(sha256sum "${ROOT}/scripts/ld_tool.py" | cut -d' ' -f1)\` (this rebuild). klt ${KLT}, engine ${ENG}; each is as recorded in \`report.json\`, or unrecorded where the saved report omits it. Rebuilt from the saved request and report on $(hostname), $(date -u +%Y-%m-%dT%H:%M:%SZ)."
  else
    PROV="${LD_SRC}. Commit \`${COMMIT}${DIRTY}\`; generator \`scripts/ld_tool.py\` sha256 \`$(sha256sum "${ROOT}/scripts/ld_tool.py" | cut -d' ' -f1)\`. klt $(klt --version 2>&1 | head -1), $(jq -r .environment.engine_version "${D}/report.json" | sed 's/^/ngspice-/'). Host $(hostname), $(date -u +%Y-%m-%dT%H:%M:%SZ)."
  fi
  assert_new_record "${D}.md"
  {
    echo "# lock-detector 50 MHz re-grade, C-grid stage ${STG}: run ${REC_ID#*-}"
    echo
    echo "**Simulated, not measured.** $(jq -r .corner_count "${D}/report.json") corners through \`klt sim --backend batch\` ($(jq -r '.environment.remote.job_id // "sharded batch jobs, see report.json"' "${D}/report.json" 2>/dev/null)); request \`${REC_ID}/request.json\`, report \`${REC_ID}/report.json\`. Stage 1 = MOS {tt,ss,ff,sf,fs} x MIM {typ,bcs,wcs} x T {-40,27,125} at 3.3 V; stage 2 = {2.97, 3.63} V x {SLOW,TYP,FAST} x T (spec Corner set). The HBT axis is omitted: the lock_detector and PFD contain no HBT, so it cannot move any number here. The poly-resistor (rhigh) corner is paired by name with the MIM corner (res_typ/cap_typ, res_bcs/cap_bcs, res_wcs/cap_wcs); the spec does not define a resistor axis, and the unpaired crossings (e.g. fast R with slow C) are not run."
    echo
    echo "${PROV}"
    if [ -f "${D}/report-first-attempt.json.gz" ]; then
      echo "- **Run history**: the first submission returned $(zcat "${D}/report-first-attempt.json.gz" | jq -r .passed) of $(zcat "${D}/report-first-attempt.json.gz" | jq -r .corner_count) corners (the rest \`lost_shard\`: shard jobs submitted but never launched, a klt/fleet capacity effect); the same request was completed with \`klt sim --backend batch --resume\` on the same outdir. Nothing was run locally. \`report.json\` is the merged complete report, \`report-first-attempt.json\` the partial one."
    elif [ -f "${D}/resumed-without-report" ]; then
      echo "- **Run history**: the first submission left no report (its client stopped before collection, see \`klt-stderr.txt\`: shard jobs were submitted, recorded in \`out/batch-shards.json\`, but not all were collected); the same request was completed with \`klt sim --backend batch --resume\` on the same outdir. Nothing was run locally. \`report.json\` is the merged complete report; there is no partial first-attempt report to archive."
    else echo "- **Run history**: complete on the first submission (no partial report)."; fi
    echo
    cat "${ROOT}/sim/lock-detector/method.md"
    echo
    echo "## Results (per corner; phase columns are |phi| where the net current at the named VWIN trip is zero)"
    echo
    cat "${WORK}/grid.md"
  } > "${D}.md"
  echo "record: ${D#"${ROOT}/"}.md"
}

if [ "${MODE}" = report ]; then
  # Replay: dispatch BEFORE the PDK checks, the pinned fetch and the deck generation below, so a
  # completed batch grid can be re-graded on a host with no simulation installation.
  RD="$(cd "${1:?grid dir}" && pwd)"
  write_grid_record "${RD}" "$(basename "${RD}" | sed 's/.*grid//')" replay
  exit 0
fi

# ---- everything below prepares or launches a simulation: PDK checks, pinned fetch, deck generation.
source "${ROOT}/scripts/lib-pdk.sh"
"${ROOT}/scripts/fetch-pll.sh" >/dev/null || die "fetch/verify of the pinned sg13g2-pll files failed"
# The lock_detector the decks include is a committed derived netlist: refuse a stale one (the check also
# runs fetch-pll.sh and scripts/check-lockdet-divergence.sh on the repo-local source, DR-009).
"${ROOT}/design/netlist.sh" --check lock_detector >/dev/null 2>&1 || die "design/netlist/lock_detector.spice is stale against design/lock_detector.sch, or the local copy is not the recorded DR-009 divergence of the pin (run design/netlist.sh)"
rec_dir lock-detector

record_stamp
PLL_PIN="$(jq -r '.imports[] | select(.from=="2AMLogic/sg13g2-pll") | .commit' "${ROOT}/reuse.lock.json")"
PFD_SHA="$(sha256sum "${ROOT}/.fetched/sg13g2-pll/design/netlist/pfd.spice" | cut -d' ' -f1)"
LD_SHA="$(sha256sum "${ROOT}/design/netlist/lock_detector.spice" | cut -d' ' -f1)"
LD_SRC="- **Cells**: PFD \`2AMLogic/sg13g2-pll@${PLL_PIN}\` \`design/netlist/pfd.spice\` sha256 \`${PFD_SHA}\`, fetched and sha256-verified by \`scripts/fetch-pll.sh\`, simulated unmodified; lock_detector \`design/netlist/lock_detector.spice\` sha256 \`${LD_SHA}\`, derived by \`design/netlist.sh\` (\`--check\` passes) from the repo-local \`design/lock_detector.sch\`: the pinned cell with RPU's body on VSS instead of the floating \`sub!\` (DR-009), every other parameter the pin's -- \`scripts/check-lockdet-divergence.sh\` holds the local copy to that one substitution"

if [ "${MODE}" = closed ]; then
  PHI="${1:?PHI_PS}"; V0="${2:?V0}"; TUS="${3:?TSTOP_US}"
  REC="${REC_DIR}/${ID}-closed-phi${PHI}-v0${V0}.md"; assert_new_record "${REC}"
  {
    echo ".lib ${MODELS}/cornerMOShv.lib mos_tt"; echo ".lib ${MODELS}/cornerCAP.lib cap_typ"; echo ".lib ${MODELS}/cornerRES.lib res_typ"
    echo ".option scale=1 temp=27"; echo "VDD vdd 0 3.3"
    echo "VREF ref 0 PULSE(0 3.3 20n 100p 100p 4.9n 20n)"
    echo "VFB fb 0 PULSE(0 3.3 $((20000+PHI))p 100p 100p 4.9n 20n)"
    echo ".include ${ROOT}/.fetched/sg13g2-pll/design/netlist/pfd.spice"; echo ".include ${ROOT}/design/netlist/lock_detector.spice"
    echo "XPFD ref fb up dn vdd 0 pfd"; echo "XLD up dn lock vdd 0 lock_detector"
    echo ".options reltol=1e-3 abstol=1e-10 vntol=1e-5 chgtol=1e-14"
    echo ".ic v(xld.vwin)=${V0}"
    echo ".control"; echo "pre_osdi ${OSDI_PSP}"; echo "pre_osdi ${OSDI_R3}"
    echo "tran 100p ${TUS}u 0 100p uic"
    echo "let n = 1"
    echo "while n <= 10"
    echo "  let tt = n * ${TUS}u / 10"
    echo "  meas tran vw FIND v(xld.vwin) AT=\$&tt"
    echo "  meas tran lk FIND v(lock) AT=\$&tt"
    echo "  let n = n + 1"
    echo "end"
    echo ".endc"; echo ".end"
  } > "${WORK}/closed.spice"
  write_spiceinit "${WORK}"
  START="$(date +%s)"; set +e
  ( cd "${WORK}" && HOME="${WORK}" nice "${NGSPICE}" -b closed.spice ) > "${WORK}/closed.log" 2>&1
  NG_RC=$?; set -e; ELAPSED=$(( $(date +%s) - START ))
  cp "${WORK}/closed.log" "${REC_DIR}/${ID}-closed-phi${PHI}-v0${V0}-ngspice.txt"
  {
    echo "# lock-detector closed-loop spot check: phi = ${PHI} ps, VWIN(0) = ${V0} V, ${TUS} us: run ${ID}"
    echo
    echo "**Simulated, not measured.** Nominal corner (mos_tt/cap_typ/res_typ, 27 C, 3.3 V). Nothing is held: the pinned PFD drives the adopted lock_detector (\`design/netlist/lock_detector.spice\` sha256 \`${LD_SHA}\`, the DR-009 source: RPU's body on VSS) with a fixed phase error; \`.ic v(xld.vwin)=${V0}\`, \`tran 100p ${TUS}u 0 100p uic\`. VWIN and LOCK are sampled by \`meas FIND ... AT\` at 10 evenly spaced times (t = TSTOP/10 ... TSTOP; AT=0 is out of the measure interval). ${NG_VER}, exit ${NG_RC}, ${ELAPSED} s wall, commit \`${COMMIT}${DIRTY}\`, host $(hostname)."
    echo
    echo "| t (us) | VWIN (V) | LOCK (V) |"; echo "|---|---|---|"
    grep -E '^(vw|lk) +=' "${WORK}/closed.log" | awk '{v=$3} /^vw/ {w=v; i++; next} /^lk/ {printf "| %.2f | %s | %s |\n", i*'"${TUS}"'/10, w, v}'
    echo
    echo "ngspice log: [\`${ID}-closed-phi${PHI}-v0${V0}-ngspice.txt\`](${ID}-closed-phi${PHI}-v0${V0}-ngspice.txt)"
  } > "${REC}"
  echo "record: ${REC#"${ROOT}/"}"; sed -n '/^| t/,$p' "${REC}"
  exit 0
fi

if [ "${MODE}" = nominal ]; then
  REC="${REC_DIR}/${ID}-nominal.md"; assert_new_record "${REC}"
  TSTOP_PS="$("${TOOL[@]}" body "${WORK}/body.spice" --meas "${WORK}/meas.txt")"
  {
    echo ".lib ${MODELS}/cornerMOShv.lib mos_tt"
    echo ".lib ${MODELS}/cornerCAP.lib cap_typ"
    echo ".lib ${MODELS}/cornerRES.lib res_typ"
    echo ".option scale=1 temp=27"
    sed -e "s|^\.include \.fetched/|.include ${ROOT}/.fetched/|" -e "s|^\.include design/|.include ${ROOT}/design/|" "${WORK}/body.spice"
    cat "${WORK}/meas.txt"
    echo ".control"
    echo "pre_osdi ${OSDI_PSP}"
    echo "pre_osdi ${OSDI_R3}"
    echo "tran 50p ${TSTOP_PS}p 0 50p"
    echo ".endc"
    echo ".end"
  } > "${WORK}/ld.spice"
  write_spiceinit "${WORK}"
  START="$(date +%s)"; set +e
  ( cd "${WORK}" && HOME="${WORK}" nice "${NGSPICE}" -b ld.spice ) > "${WORK}/ngspice.log" 2>&1
  NG_RC=$?; set -e
  ELAPSED=$(( $(date +%s) - START ))
  cp "${WORK}/ngspice.log" "${REC_DIR}/${ID}-nominal-ngspice.txt"
  # .meas results: "name = value" lines
  awk '/^[a-z_0-9]+ += +[-+0-9.eE]+/ { v[$1]=$3 } END { printf "{"; n=0; for (k in v) { printf "%s\"%s\": %s", (n++?",":""), k, v[k] } printf "}\n" }' "${WORK}/ngspice.log" > "${WORK}/values.json"
  [ "$(jq 'length' "${WORK}/values.json")" -gt 100 ] || die "ngspice produced too few measurements (rc=${NG_RC}); see ${REC_DIR}/${ID}-nominal-ngspice.txt"
  "${TOOL[@]}" analyze "${WORK}/values.json" "${WORK}/tables.md" "${WORK}/summary.json"
  {
    echo "# lock-detector 50 MHz re-grade, nominal corner: run ${ID}"
    echo
    echo "**Simulated, not measured.** One corner (\`mos_tt\`/\`cap_typ\`/\`res_typ\`, 27 C, 3.3 V), held-VWIN method (below); the C-grid is separate."
    echo
    echo "${LD_SRC}"
    echo "- **PDK**: IHP-Open-PDK $(jq -r .pdk.release_tag "${PINS}") (model libraries hash-checked against \`sim/pins.json\`); PSP103 and r3_cmc OSDI hash-checked; resistor corner \`res_typ\` / capacitor corner \`cap_typ\` / MOS \`mos_tt\`"
    echo "- **Simulator**: \`${NG_VER}\`, one local \`ngspice -b\` (OMP_NUM_THREADS=${OMP_NUM_THREADS}), exit ${NG_RC}, ${ELAPSED} s wall; \`.tran 50p ${TSTOP_PS}p 0 50p\`; ${NG_PIN_STATUS}"
    echo "- **Commit**: \`${COMMIT}${DIRTY}\`; generator \`scripts/ld_tool.py\` sha256 \`$(sha256sum "${ROOT}/scripts/ld_tool.py" | cut -d' ' -f1)\`"
    echo "- **Host**: $(hostname), $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo
    cat "${ROOT}/sim/lock-detector/method.md"
    echo
    cat "${WORK}/tables.md"
    echo
    echo "ngspice log: [\`${ID}-nominal-ngspice.txt\`](${ID}-nominal-ngspice.txt)"
  } > "${REC}"
  echo "record: ${REC#"${ROOT}/"}"; cat "${WORK}/summary.json"; echo
  exit 0
fi

# ---- resume: finish a grid the fleet did not complete (shards submitted but never launched, klt-stderr.txt says so).
# The saved request goes back to the fleet with `klt sim --resume`, which re-runs only the units never launched and
# waits for capacity; the partial first attempt is kept beside the merged report for the record's run history, and
# the stage record is then written as for a complete grid. NEVER run locally. Needs the PDK checks and the pinned
# fetch above (klt stages the model inputs), not a new deck: the request is the saved one. The record
# uses the completed report's cell provenance because the saved request can predate the current netlists.
if [ "${MODE}" = resume ]; then
  REQDIR="$(cd "${1:?grid dir}" && pwd)"
  [ -f "${REQDIR}/request.json" ] || die "${REQDIR} holds no request.json"
  [ ! -e "${REQDIR}.md" ] || die "${REQDIR}.md exists; records are append-only (the grid is complete: use $0 report)"
  [ -s "${REQDIR}/out/batch-shards.json" ] || [ -s "${REQDIR}/report.json" ] || die "${REQDIR} holds neither a shard map nor a report: nothing to resume from"
  # A report that already passes with every corner home: the grid is complete and only its record is missing (the
  # submission succeeded and the wrapper died before the record). A resume would re-submit a finished grid and,
  # archiving the complete report as "the first attempt", write a run history that misreports it: the record is
  # rebuilt offline instead. Checked whether or not an earlier attempt was archived; both counts must be numeric,
  # since two absent fields compare equal in jq.
  if jq -e '.status == "pass" and (.passed | type) == "number" and .passed == .corner_count' "${REQDIR}/report.json" >/dev/null 2>&1; then
    die "${REQDIR}/report.json is already a complete passing report ($(jq -r .passed "${REQDIR}/report.json") of $(jq -r .corner_count "${REQDIR}/report.json") corners): nothing to resume. Write the missing record offline with: $0 report ${REQDIR#"${ROOT}/"}"
  fi
  if [ -s "${REQDIR}/report.json" ] && [ ! -e "${REQDIR}/report-first-attempt.json.gz" ]; then
    gzip -c "${REQDIR}/report.json" > "${REQDIR}/report-first-attempt.json.gz"
  fi
  # No partial report and no archive: the first submission's client stopped before collecting. Mark the resume so the
  # record's run history says so rather than "complete on the first submission".
  if [ ! -s "${REQDIR}/report.json" ] && [ ! -e "${REQDIR}/report-first-attempt.json.gz" ]; then : > "${REQDIR}/resumed-without-report"; fi
  export PDK_ROOT
  set +e
  klt sim "${REQDIR}/request.json" --backend batch --resume --format json --report-out "${REQDIR}/report.json" --wait-for-capacity "${WAIT}" -o "${REQDIR}/out" > /dev/null 2>> "${REQDIR}/klt-stderr.txt"
  RC=$?; set -e
  echo "klt sim --resume exit ${RC}; request and report under ${REQDIR#"${ROOT}/"}"
  [ "${RC}" = 0 ] || { echo "run-lock-detector: klt sim --resume failed (rc=${RC}); NOT falling back to local. See ${REQDIR#"${ROOT}/"}/klt-stderr.txt; once the fleet has capacity, rerun with: $0 resume ${REQDIR#"${ROOT}/"}" >&2; exit "${RC}"; }
  write_grid_record "${REQDIR}" "$(basename "${REQDIR}" | sed 's/.*grid//')" replay
  exit 0
fi

# ---- C-grid through klt sim (batch). Never falls back to local.
STAGE="${MODE#grid}"
REQDIR="${REC_DIR}/${ID}-grid${STAGE}"; mkdir -p "${REQDIR}"
"${TOOL[@]}" body "${REQDIR}/body.spice" >/dev/null
sed -i -e 's|^\.include \.fetched/|.include ../../../../.fetched/|' -e 's|^\.include design/|.include ../../../../design/|' "${REQDIR}/body.spice"
"${TOOL[@]}" request --stage "${STAGE}" --body body.spice "${REQDIR}/request.json"
export PDK_ROOT
if [ "${DRY}" = 1 ]; then klt sim "${REQDIR}/request.json" --dry-run; exit $?; fi
set +e
klt sim "${REQDIR}/request.json" --backend batch --format json --report-out "${REQDIR}/report.json" --wait-for-capacity "${WAIT}" -o "${REQDIR}/out" > /dev/null 2> "${REQDIR}/klt-stderr.txt"
RC=$?; set -e
echo "klt sim exit ${RC}; request and report under ${REQDIR#"${ROOT}/"}"
[ "${RC}" = 0 ] || { echo "run-lock-detector: batch submit/run failed (rc=${RC}); NOT falling back to local. See ${REQDIR#"${ROOT}/"}/klt-stderr.txt; if it reports shards never launched, rerun with: $0 resume ${REQDIR#"${ROOT}/"}" >&2; exit "${RC}"; }
write_grid_record "${REQDIR}" "${STAGE}"
