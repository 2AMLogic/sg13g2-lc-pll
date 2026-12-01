#!/usr/bin/env bash
# PFD phase-error sweep at 50 MHz: ONE ngspice transient (typical corner, nominal supply) with
# the phase error stepped inside the single deck; the adopted sg13g2-pll PFD drives this repo's
# charge pump held at 2.0 V. Reports per-cycle CP charge vs phase error, dead-zone width and
# monotonicity in a dated append-only record under sim/pfd/records/. This is the 50 MHz re-grade
# spec section 7 asks of the adopted PFD (dead zone and charge vs phase only; nothing else about
# the PFD is re-graded). The UP and DN pulse waveforms are saved beside the charge, and the record
# also states the DR-007 section 3 method-N inputs read from them: the charge-balance offset
# tau_0, I_eff = dQ/dtau there and the UP / DN / both / dumped durations (issue #519).
#
#   scripts/run-pfd-sweep.sh                         ONE local ngspice -b (typical, 2.0 V), the nominal record
#   scripts/run-pfd-sweep.sh corners debug|stage1|stage2 [--dry-run]
#                                                    the same deck per C-grid corner through `klt sim`, submitted
#                                                    --backend batch --wait-for-capacity 600 (never run locally):
#                                                    debug = mos_tt 27 C 3.3 V V_ctrl 2.0 V; stage1 = MOS x T at
#                                                    3.3 V, stage2 = SLOW/TYP/FAST x T x supply, each at V_ctrl
#                                                    {1.65, 2.0} V. Writes records/<id>-<name>/ and records/<id>-<name>.md
#   scripts/run-pfd-sweep.sh attach <run dir> <job id | shard map>
#                                                    finish a corners run whose client was killed: re-attach, collect
#                                                    the report into the run dir, write the record under its own commit
#   scripts/run-pfd-sweep.sh resume <run dir>        finish a corners run a Spot reclaim interrupted (its report marks the
#                                                    lost shards resumable): klt sim --resume re-runs only those units,
#                                                    then the record is written under the run dir's own commit
#   scripts/run-pfd-sweep.sh report <run dir>        rebuild a run's .md from its saved request + report alone
#
# Environment: PDK_ROOT, NGSPICE as for scripts/run-cp-dc.sh; KLT (default klt), PFD_CAPACITY_WAIT_S
# (default 600), RECORD_DIR (default sim/pfd/records), PYTHON (default python3; the readers need no numpy).
# Exit 0 if the run completed and the record was written (the verdict is in the record).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
die() { echo "run-pfd-sweep: error: $*" >&2; exit 1; }
PY="${PYTHON:-python3}"
KLT="${KLT:-klt}"
WAIT="${PFD_CAPACITY_WAIT_S:-600}"
GEN=("${PY}" -I "${ROOT}/sim/pfd/gen_pfd_corner_request.py")
BALANCE=("${PY}" -I "${ROOT}/sim/pfd/pfd_balance.py")
MODE="${1:-nominal}"; shift || true

stage_of() { case "${1##*-}" in debug) echo debug ;; stage1) echo 1 ;; stage2) echo 2 ;; *) die "not a pfd corner run directory name: $1" ;; esac; }

if [ "${MODE}" = attach ]; then
  D="$(cd "${1:?run dir}" && pwd)"; JOB="${2:?job id or shard map}"
  [ -f "${D}/request.json" ] || die "${D} holds no request.json"
  [ ! -s "${D}/report.json.gz" ] || die "${D} already holds a report; use: $0 report ${D}"
  command -v "${KLT}" >/dev/null || die "klt not found; set KLT"
  source "${ROOT}/scripts/lib-pdk.sh"; export PDK_ROOT
  set +e
  "${KLT}" sim "${D}/request.json" --backend batch --attach "${JOB}" --format json --report-out "${D}/report.json.gz" -o "${D}/out" > /dev/null 2>> "${D}/klt-stderr.txt"
  RC=$?
  set -e
  [ -s "${D}/report.json.gz" ] || die "klt sim --attach ${JOB} collected no report (rc=${RC}); see ${D}/klt-stderr.txt"
  "${BALANCE[@]}" record --dir "${D}" --id "$(basename "${D}" | sed 's/-\(debug\|stage[12]\)$//')" --stage "$(stage_of "$(basename "${D}")")" \
      --commit "$(basename "${D}" | sed -E 's/^[0-9]{8}-[0-9]{6}-([0-9a-f]{7}(-dirty)?)-.*/\1/')" --host "$(hostname)" \
      --date "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --dir-rel "${D#"${ROOT}/"}" --tables "$([ "$(stage_of "$(basename "${D}")")" = debug ] && echo full || echo summary)" --out "${D}.md"
  exit 0
fi

if [ "${MODE}" = resume ]; then
  D="$(cd "${1:?run dir}" && pwd)"
  [ -f "${D}/request.json" ] || die "${D} holds no request.json"
  [ -s "${D}/out/batch-shards.json" ] || [ -s "${D}/report.json.gz" ] || die "${D} holds neither a shard map nor a report: nothing to resume from"
  command -v "${KLT}" >/dev/null || die "klt not found; set KLT"
  source "${ROOT}/scripts/lib-pdk.sh"; export PDK_ROOT
  set +e
  "${KLT}" sim "${D}/request.json" --backend batch --resume --format json --report-out "${D}/report.json.gz" -o "${D}/out" --wait-for-capacity "${WAIT}" > /dev/null 2>> "${D}/klt-stderr.txt"
  RC=$?
  set -e
  echo "klt sim --resume exit ${RC}; run dir ${D#"${ROOT}/"}"
  [ -s "${D}/report.json.gz" ] || die "klt sim --resume collected no report (rc=${RC}); see ${D}/klt-stderr.txt"
  "${BALANCE[@]}" record --dir "${D}" --id "$(basename "${D}" | sed 's/-\(debug\|stage[12]\)$//')" --stage "$(stage_of "$(basename "${D}")")" \
      --commit "$(basename "${D}" | sed -E 's/^[0-9]{8}-[0-9]{6}-([0-9a-f]{7}(-dirty)?)-.*/\1/')" --host "$(hostname)" \
      --date "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --dir-rel "${D#"${ROOT}/"}" --tables "$([ "$(stage_of "$(basename "${D}")")" = debug ] && echo full || echo summary)" --out "${D}.md"
  exit 0
fi

if [ "${MODE}" = report ]; then
  D="$(cd "${1:?run dir}" && pwd)"
  NAME="$(basename "${D}")"; STAGE="$(stage_of "${NAME}")"
  [ -f "${D}/report.json.gz" ] && [ -f "${D}/request.json" ] || die "${D} is not a pfd corner run directory (no report.json.gz / request.json)"
  "${BALANCE[@]}" record --dir "${D}" --id "$(basename "${D}" | sed 's/-\(debug\|stage[12]\)$//')" --stage "${STAGE}" --replay --dir-rel "${D#"${ROOT}/"}" --tables "$([ "${STAGE}" = debug ] && echo full || echo summary)" --out "${D}.md" \
      || die "the replayed run does not pass the grader (record written if new)"
  exit 0
fi

source "${ROOT}/scripts/lib-pdk.sh"
source "${ROOT}/scripts/lib-record.sh"

"${ROOT}/scripts/fetch-pll.sh" >/dev/null || die "fetch/verify of the pinned sg13g2-pll PFD failed"
PFD_ADOPTED="${ROOT}/.fetched/sg13g2-pll/design/netlist/pfd.spice"
CP_NETLIST="${CP_NETLIST:-${ROOT}/design/netlist/cp.spice}"
"${ROOT}/design/netlist.sh" --check >/dev/null 2>&1 || die "design/netlist/cp.spice is stale against design/cp.sch (run design/netlist.sh)"
rec_dir pfd

if [ "${MODE}" = corners ]; then
  # The same deck per corner on the Spot batch fleet (issue #519). The run directory is self-contained: the
  # body and the request as the fleet saw them. The body's two relative includes are re-anchored at the
  # record directory (records/<id>-<name>/ is four levels below the repo root).
  case "${1:-}" in debug|stage1|stage2) NAME="${1}" ;; *) die "usage: $0 corners debug|stage1|stage2 [--dry-run]" ;; esac
  [ "${2:-}" = "--dry-run" ] && DRY=1 || { [ -z "${2:-}" ] || die "usage: $0 corners debug|stage1|stage2 [--dry-run]"; DRY=0; }
  command -v "${KLT}" >/dev/null || die "klt not found; set KLT"
  "${GEN[@]}" --check >/dev/null || die "sim/pfd/{pfd_balance.cir,request-*.json} are stale against the generator (run: python3 -I sim/pfd/gen_pfd_corner_request.py)"
  record_stamp
  D="${REC_DIR}/${ID}-${NAME}"; [ ! -e "${D}" ] && [ ! -e "${D}.md" ] || die "${D} exists; records are append-only"
  mkdir -p "${D}"
  sed -e "s|^\.include \.\./\.\./\.fetched/sg13g2-pll/design/netlist/pfd\.spice$|.include $(realpath --relative-to="${D}" "${PFD_ADOPTED}")|" \
      -e "s|^\.include \.\./\.\./design/netlist/cp\.spice$|.include $(realpath --relative-to="${D}" "${CP_NETLIST}")|" "${ROOT}/sim/pfd/pfd_balance.cir" > "${D}/body.cir"
  grep -q '^\.include .*sg13g2-pll/design/netlist/pfd\.spice$' "${D}/body.cir" || die "could not re-anchor the body's pfd.spice include"
  grep -q '^\.include .*design/netlist/cp\.spice$' "${D}/body.cir" || die "could not re-anchor the body's cp.spice include"
  jq --arg body body.cir '.netlist = $body' "${ROOT}/sim/pfd/request-${NAME}.json" > "${D}/request.json"
  # klt passes a bare process name through to the .lib card without checking it against the library
  # (sim/pump-noise/records/20261201-005554-d6a274c-stage1.md): every section is checked here first.
  while IFS= read -r sec; do
    grep -qi "^\.lib ${sec}[[:space:]]*\$" "${MODELS}/cornerMOShv.lib" || die "cornerMOShv.lib defines no section '${sec}': sim/pfd/request-${NAME}.json names it"
  done < <(jq -r '.corners.process[] | if type == "string" then . else .sections[] | if type == "string" then . else .section end end' "${D}/request.json")
  export PDK_ROOT
  ARGS=("${D}/request.json" --backend batch --format json --report-out "${D}/report.json.gz" -o "${D}/out" --wait-for-capacity "${WAIT}")
  if [ "${DRY}" = 1 ]; then
    "${KLT}" sim "${ARGS[@]}" --dry-run > "${D}/dry-run.json"; RC=$?
    jq -e '.status == "valid"' "${D}/dry-run.json" >/dev/null || { cat "${D}/dry-run.json" >&2; rm -rf "${D}"; die "klt sim --dry-run refused the request"; }
    echo "dry run: valid, $(jq -r '.unit_count' "${D}/dry-run.json") unit(s), backend $(jq -r '.backend' "${D}/dry-run.json")"; rm -rf "${D}"; exit "${RC}"
  fi
  set +e
  "${KLT}" sim "${ARGS[@]}" > /dev/null 2> "${D}/klt-stderr.txt"
  RC=$?
  set -e
  echo "klt sim exit ${RC}; run dir ${D#"${ROOT}/"}"
  [ -s "${D}/report.json.gz" ] || { echo "run-pfd-sweep: error: klt sim produced no report (rc=${RC}); see ${D#"${ROOT}/"}/klt-stderr.txt" >&2
    echo "  batch failure reported, NOT run locally: a Spot-interrupted or lost shard -> $0 resume ${D#"${ROOT}/"}; a job still running -> $0 attach ${D#"${ROOT}/"} <job id>" >&2; exit 1; }
  "${BALANCE[@]}" record --dir "${D}" --id "${ID}" --stage "$(stage_of "${NAME}")" --commit "${COMMIT}${DIRTY}" --host "$(hostname)" \
      --date "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --dir-rel "${D#"${ROOT}/"}" --tables "$([ "${NAME}" = debug ] && echo full || echo summary)" --out "${D}.md"
  exit 0
fi

[ "${MODE}" = nominal ] || die "usage: $0 [nominal] | corners debug|stage1|stage2 [--dry-run] | attach <run dir> <job id> | resume <run dir> | report <run dir>"
WORK="$(mktemp -d)"; trap 'rm -rf "${WORK}"' EXIT

T_PS=20000          # T_ref = 20 ns (50 MHz)
IREF_UA=20; ICP_NOM_UA=200

# ---- phase schedule (ps): 4 warm-up cycles at +1 ns, then the swept cycles, in increasing phi. The one
# definition is the corner generator's (sim/pfd/gen_pfd_corner_request.py schedule), so the nominal deck and
# the per-corner deck step the same phases.
"${GEN[@]}" schedule > "${WORK}/sched.txt"
NCYC="$(wc -l < "${WORK}/sched.txt")"
TSTOP_PS=$(( 20000 + NCYC*T_PS + 20000 ))
awk 'BEGIN{ printf "VFB fb 0 PWL(0 0\n" }
     { printf "+ %dp 0 %dp 3.3 %dp 3.3 %dp 0\n", $4, $4+100, $4+4900+100, $4+5000+100 }
     END{ printf "+ )\n" }' "${WORK}/sched.txt" > "${WORK}/fb.inc"

sed -e "s|@@MODELS_DIR@@|${MODELS}|g" -e "s|@@OSDI_PSP@@|${OSDI_PSP}|g" -e "s|@@OSDI_PSP_NQS@@|${OSDI_PSP_NQS}|g" -e "s|@@PFD_NETLIST@@|${PFD_ADOPTED}|g" \
    -e "s|@@CP_NETLIST@@|${CP_NETLIST}|g" -e "s|@@FB_FILE@@|${WORK}/fb.inc|g" -e "s|@@TSTOP@@|${TSTOP_PS}p|g" \
    -e "s|@@DATA_OUT@@|${WORK}/pfd.data|g" "${ROOT}/sim/pfd/pfd_sweep.spice.tmpl" > "${WORK}/pfd_sweep.spice"
check_deck_placeholders "${WORK}/pfd_sweep.spice"
write_spiceinit "${WORK}"

record_stamp
REC="${REC_DIR}/${ID}.md"
assert_new_record "${REC}"

START="$(date +%s)"
set +e
( cd "${WORK}" && HOME="${WORK}" "${NGSPICE}" -b pfd_sweep.spice ) > "${WORK}/ngspice.log" 2>&1
NG_RC=$?
set -e
ELAPSED=$(( $(date +%s) - START ))
cp "${WORK}/ngspice.log" "${REC_DIR}/${ID}-ngspice.txt"
[ -s "${WORK}/pfd.data" ] || { echo "run-pfd-sweep: ngspice produced no data (rc=${NG_RC}); see ${REC_DIR}/${ID}-ngspice.txt" >&2; exit 1; }
check_no_ignored_models "${REC_DIR}/${ID}-ngspice.txt"
NPTS_T="$(wc -l < "${WORK}/pfd.data")"

# ---- estimator: per-cycle charge = trapezoid integral of i(VO) over that cycle's window.
# Window k = [min(t_ref,t_fb)_k - 1 ns, same for k+1): it holds every pulse of cycle k and
# none of cycle k-1 (its tail ends <= 11.5 ns after its first edge, the next window opens ~19 ns after);
# the last window ends T_ref after its own start, so REF pulses after the schedule are not counted.
awk -v T="${T_PS}" -v tstop="${TSTOP_PS}" '
  NR==FNR { k=$1; phi[k]=$2; m=($3<$4?$3:$4)-1000; w[k]=m*1e-12; n=k+1; next }
  BEGIN { j=0 }
  { t=$1; i=$2
    if (have) { while (j+1<n && pt>=w[j+1]) j++
                wend = (j+1<n) ? w[j+1] : w[j]+T*1e-12
                if (pt>=w[0] && pt<wend) q[j]+=0.5*(i+pi)*(t-pt) }
    pt=t; pi=i; have=1 }
  END { for (k=4;k<n;k++) printf "%d %.1f %.4f\n", phi[k], q[k]*1e15, q[k]*1e15*1e-15/(T*1e-12)*1e6 }
' "${WORK}/sched.txt" "${WORK}/pfd.data" > "${WORK}/curve.txt"   # phi_ps  Q_fC  Iavg_uA
NSW="$(wc -l < "${WORK}/curve.txt")"
[ "${NSW}" -gt 300 ] || die "analysis produced ${NSW} points"

# ---- metrics (all in awk over curve.txt)
# slope/intercept: least squares over phi 3..8 ns (the linear region); zero crossing
#   (the zero crossing below, not this fit, is the static phase offset of the PFD + CP pair).
# dead zone: the longest run of >= 3 consecutive swept steps whose local slope dQ/dphi is below
#   10 % of the fitted slope (one or two flat steps are noise, not a dead zone), width = phi span
#   of that run; none -> 0 ps (resolution = the step, 10 ps near zero). Only meaningful if the
#   function check passes. zero crossing: first sign change of Q, linearly interpolated.
# monotonic: dQ between consecutive phase points; pass if no step is below -TOL_FC.
TOL_FC=0.5
FLAT_FRAC=0.1
METRICS="$(awk -v tol="${TOL_FC}" -v ff="${FLAT_FRAC}" '
  { p[NR]=$1; q[NR]=$2 }
  END { n=NR; worst=1e9; wi=2
        for (i=2;i<=n;i++) { d=q[i]-q[i-1]; if (d<worst) { worst=d; wi=i } }
        sx=sy=sxx=sxy=c=0
        for (i=1;i<=n;i++) if (p[i]>=3000 && p[i]<=8000) { sx+=p[i]; sy+=q[i]; sxx+=p[i]*p[i]; sxy+=p[i]*q[i]; c++ }
        slope=(c*sxy-sx*sy)/(c*sxx-sx*sx); icept=(sy-slope*sx)/c
        best=0; bs=0; be=0; rs=0
        for (i=2;i<=n;i++) {
          s=(q[i]-q[i-1])/(p[i]-p[i-1])
          if (slope>0 && s < ff*slope) { if (!rs) { rs=i-1; ns=0 } ns++; if (ns>=3 && p[i]-p[rs] > best) { best=p[i]-p[rs]; bs=p[rs]; be=p[i] } }
          else rs=0 }
        phi0="none"
        for (i=2;i<=n;i++) if (q[i-1]<0 && q[i]>=0) { phi0=sprintf("%.0f", p[i-1]+(0-q[i-1])*(p[i]-p[i-1])/(q[i]-q[i-1])); break }
        printf "%.3f %d %d %d %d %d %d %.4f %.3f %s\n", worst, p[wi-1], p[wi], (worst>=-tol), best, bs, be, slope, icept, phi0 }
' "${WORK}/curve.txt")"
read -r WORST P_A P_B MONO DZ_SPAN DZ_LO DZ_HI SLOPE ICEPT PHI0 <<<"${METRICS}"
Q_MIN="$(awk 'NR==1||$2<m{m=$2} END{printf "%.1f", m}' "${WORK}/curve.txt")"
Q_MAX="$(awk 'NR==1||$2>m{m=$2} END{printf "%.1f", m}' "${WORK}/curve.txt")"
Q_AT0="$(awk '$1==0{print $2}' "${WORK}/curve.txt")"
SLOPE_UA="$(awk -v s="${SLOPE}" 'BEGIN{printf "%.1f", s*1e-15/1e-12*1e6}')"   # fC/ps -> uA
# ---- DR-007 section 3 inputs from the saved UP / DN waveforms (sim/pfd/pfd_balance.py): tau_0 (the first
# sign change of Q, interpolated), I_eff by the central difference over its bracket, and the UP-only /
# DN-only / both-on / both-dumped durations at the bracketing cycles and interpolated to tau_0.
"${BALANCE[@]}" nominal --data "${WORK}/pfd.data" --curve "${WORK}/curve.txt" --vctrl-v 2.0 --out "${WORK}/balance.json" > "${WORK}/balance.txt" || { cat "${WORK}/balance.txt" >&2; die "the charge-balance readings failed their checks (see above)"; }
# (dead-zone text is set after the function check below)
[ "${MONO}" = 1 ] && MONO_TXT="PASS: no step of the curve decreases by more than ${TOL_FC} fC (worst step ${WORST} fC between phi = ${P_A} ps and ${P_B} ps)" \
                  || MONO_TXT="FAIL: worst non-monotone step ${WORST} fC between phi = ${P_A} ps and ${P_B} ps (tolerance ${TOL_FC} fC)"
# Function check: a tri-state PFD makes Q = I_cp x phi, so the 3-8 ns slope must be ~I_cp.
if awk -v s="${SLOPE_UA}" -v n="${ICP_NOM_UA}" 'BEGIN{exit !(s>=0.8*n && s<=1.2*n)}'; then
  FUNC_TXT="PASS: charge is proportional to phase (linear-region slope ${SLOPE_UA} uA vs I_cp,nom ${ICP_NOM_UA} uA, within +-20 %)"
else
  FUNC_TXT="FAIL: charge is not proportional to phase (linear-region slope ${SLOPE_UA} uA vs I_cp,nom ${ICP_NOM_UA} uA, outside +-20 %): this PFD does not act as a tri-state phase detector in this bench; the dead-zone and monotonicity lines below are not meaningful as a PFD grade"
fi
if [ "${FUNC_TXT%%:*}" != PASS ]; then
  DZ_TXT="not graded: the function check failed, so there is no charge-vs-phase curve to read a dead zone from"
  DZ_HEAD="dead zone not graded"
elif [ "${DZ_SPAN}" -gt 0 ]; then
  DZ_TXT="${DZ_SPAN} ps (flat from phi = ${DZ_LO} ps to ${DZ_HI} ps, local slope < ${FLAT_FRAC} x the fitted slope); phase step 10 ps for |phi| <= 1 ns, 50 ps to 3 ns, 250 ps beyond"
  DZ_HEAD="dead zone ${DZ_SPAN} ps"
else
  DZ_TXT="0 ps: no run of 3 or more steps of the swept curve has a local slope below ${FLAT_FRAC} x the fitted slope; resolution = the 10 ps phase step near the zero crossing (zero crossing at phi = ${PHI0} ps)"
  DZ_HEAD="dead zone 0 ps (step 10 ps)"
fi
[ "${MONO}" = 1 ] && MONO_HEAD="monotonic" || MONO_HEAD="NOT monotonic"

{
  echo "# pfd-sweep run ${ID}"
  echo
  echo "**PFD function check: ${FUNC_TXT}**"
  echo
  echo "**Result: ${DZ_HEAD}; charge-vs-phase ${MONO_HEAD}** over phi = -10 ns to +10 ns (T_ref/2 = 10 ns) at 50 MHz. Typical corner only; simulated, not measured."
  echo
  echo "- **Scope**: this is the 50 MHz re-grade of the adopted PFD that spec section 7 conditions its adoption on (gate G5), for dead zone and charge vs phase only. Typical corner (\`mos_tt\`), 27 C, nominal 3.3 V supply, one run. No corner grid, no jitter, no noise number, no spec row 7 grading."
  echo "- **PFD**: \`2AMLogic/sg13g2-pll@$(jq -r '.imports[] | select(.from=="2AMLogic/sg13g2-pll") | .commit' "${ROOT}/reuse.lock.json")\` \`design/netlist/pfd.spice\` (fetched mode, sha256-verified by \`scripts/fetch-pll.sh\`), sha256 \`$(sha256sum "${PFD_ADOPTED}" | cut -d' ' -f1)\`, simulated unmodified"
  echo "- **CP load**: \`${CP_NETLIST#"${ROOT}/"}\` sha256 \`$(sha256sum "${CP_NETLIST}" | cut -d' ' -f1)\` (checked against design/cp.sch), IREF = ${IREF_UA} uA, output held at 2.0 V by an ideal source"
  echo "- **Deck**: \`sim/pfd/pfd_sweep.spice.tmpl\` sha256 \`$(sha256sum "${ROOT}/sim/pfd/pfd_sweep.spice.tmpl" | cut -d' ' -f1)\`, placeholder substitution plus the generated FB source (${NCYC} cycles)"
  echo "- **PDK**: IHP-Open-PDK $(jq -r .pdk.release_tag "${PINS}") (model libraries hash-checked against \`sim/pins.json\`); PDK_ROOT \`${PDK_ROOT}\`; PSP103 OSDI sha256 \`$(jq -r .psp103.osdi_sha256 "${PINS}")\` (pinned)"
  echo "- **Simulator**: \`${NG_VER}\` (\`${NGSPICE}\`), one local \`ngspice -b\`, exit status ${NG_RC}, ${ELAPSED} s wall, ${NPTS_T} accepted time points; \`.tran 25p ${TSTOP_PS}p 0 25p\`; scratch \`.spiceinit\` = \`set ngbehavior=hsa\`"
  echo "- **Model cards**: ngspice log has ${NG_IGNORED_MODELS} 'Unknown model type ... ignored' line(s) (the run is refused otherwise)"
  echo "- **Pin check**: ${NG_PIN_STATUS}"
  echo "- **Commit**: \`${COMMIT}${DIRTY}\` of this repository"
  echo "- **Method**: REF is a fixed 50 MHz clock (T_ref = 20 ns, 100 ps edges). FB is a PWL source whose rising edge in cycle k is delayed by phi_k relative to REF's rising edge (phi > 0: FB lags, PFD pulses UP). The phase is stepped inside the one transient: 10 ps steps for |phi| <= 1 ns, 50 ps steps for 1-3 ns, 250 ps steps for 3 ns to 10 ns; ${NSW} swept cycles after 4 warm-up cycles at +1 ns (excluded). Inputs are never run at different frequencies, so the PFD never sees a cycle slip."
  echo "- **Estimator**: the CP output is held at 2.0 V; Q_k = integral of the current sourced into that node (trapezoid on ngspice's own time points) over cycle k's window, [first input edge of cycle k - 1 ns, the same for cycle k+1). Averaged CP current = Q_k / T_ref. The ideal sign is Q = +I_cp x phi (UP sources)."
  echo "- **Dead zone**: the longest run of 3 or more consecutive swept steps whose local slope dQ/dphi is below ${FLAT_FRAC} x the fitted linear-region slope (one or two flat steps are noise); width = the phi span of that run, 0 ps if no run qualifies. The phase step is 10 ps for |phi| <= 1 ns, so a dead zone narrower than 10 ps reads 0 ps. Result: ${DZ_TXT}."
  echo "- **Monotonicity**: Q_k compared with Q_(k-1) in increasing phi. ${MONO_TXT}."
  echo "- **Linear region** (phi 3 to 8 ns, least squares): slope ${SLOPE} fC/ps = ${SLOPE_UA} uA (the nominal I_cp is 200 uA), intercept ${ICEPT} fC, first zero crossing of Q (interpolated) at phi0 = ${PHI0} ps (the static phase offset of this PFD + CP pair; meaningful only when the function check passes). Charge range over the sweep: ${Q_MIN} fC to ${Q_MAX} fC; Q at phi = 0: ${Q_AT0} fC."
  echo "- **Charge balance (DR-007 section 3 inputs, issue #519)**: tau_0 = $(jq -r '.balance.tau0_ps | tostring | .[0:8]' "${WORK}/balance.json") ps, the first sign change of Q interpolated between the bracketing points phi = $(jq -r '.bracket.lo.phi_ps' "${WORK}/balance.json") ps (Q = $(awk -v c="$(jq -r '.bracket.lo.q_c' "${WORK}/balance.json")" 'BEGIN{printf "%.3f", c*1e15}') fC) and phi = $(jq -r '.bracket.hi.phi_ps' "${WORK}/balance.json") ps (Q = $(awk -v c="$(jq -r '.bracket.hi.q_c' "${WORK}/balance.json")" 'BEGIN{printf "%.3f", c*1e15}') fC). I_eff = dQ/dtau at tau_0 by the central difference over that bracket = $(awk -v a="$(jq -r '.balance.i_eff_a' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", a*1e6}') uA (not the design I_cp; DR-007 section 3). Durations at tau_0, linearly interpolated from the two bracketing cycles' UP and DN pulses at VDD/2 (each counts once, together one T_ref): both-on $(awk -v s="$(jq -r '.balance.dur.both_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') ps, UP-only $(awk -v s="$(jq -r '.balance.dur.up_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') ps, DN-only $(awk -v s="$(jq -r '.balance.dur.dn_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') ps, both-dumped $(awk -v s="$(jq -r '.balance.dur.off_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') ps; at the brackets: both-on $(awk -v s="$(jq -r '.bracket.lo.dur.both_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') / $(awk -v s="$(jq -r '.bracket.hi.dur.both_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') ps, UP-only $(awk -v s="$(jq -r '.bracket.lo.dur.up_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') / $(awk -v s="$(jq -r '.bracket.hi.dur.up_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') ps, DN-only $(awk -v s="$(jq -r '.bracket.lo.dur.dn_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') / $(awk -v s="$(jq -r '.bracket.hi.dur.dn_s' "${WORK}/balance.json")" 'BEGIN{printf "%.1f", s*1e12}') ps. Grader: $(jq -r 'if (.grader | length) == 0 then "PASS" else (.grader | join("; ")) end' "${WORK}/balance.json"). Method: \`sim/pfd/pfd_balance.py\` sha256 \`$(sha256sum "${ROOT}/sim/pfd/pfd_balance.py" | cut -d' ' -f1)\`; per-corner records over the C-grid: \`run-pfd-sweep.sh corners\`. Simulated, not measured; V_ctrl 2.0 V is a stated parameter, not the VCO's lock point."
  echo "- **Host**: $(hostname), $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo "| phi (ps) | Q (fC) | averaged I (uA) |"
  echo "|---|---|---|"
  awk '{ printf "| %s | %s | %s |\n", $1, $2, $3 }' "${WORK}/curve.txt"
  echo
  echo "ngspice log: [\`${ID}-ngspice.txt\`](${ID}-ngspice.txt)"
} > "${REC}"
echo "record: ${REC#"${ROOT}/"}"
echo "function check: ${FUNC_TXT%%:*}; ${DZ_HEAD}; ${MONO_HEAD} (worst step ${WORST} fC between ${P_A} and ${P_B} ps); slope ${SLOPE_UA} uA; ${ELAPSED}s"
