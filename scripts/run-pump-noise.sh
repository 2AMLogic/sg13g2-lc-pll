#!/usr/bin/env bash
# Method-N charge-pump noise bench (DR-007 section 3, issue #253): the charge pump's short-circuit output
# current noise in its four steering states, units calibrated in every run, through `klt sim`. Writes a
# dated append-only record (a run directory plus its .md) under sim/pump-noise/records/.
#
#   scripts/run-pump-noise.sh debug [--dry-run]      ONE corner: mos_tt, 27 C, 3.300 V, V_ctrl = 2.0 V (the probe's
#                                                   point). The committed debug run that precedes any C-grid submission.
#   scripts/run-pump-noise.sh grid1|grid2 [--dry-run]  the C-grid request (stage 1: 30 corners; stage 2: 36) submitted with
#                                                   `klt sim --backend batch --wait-for-capacity 600`. Never run locally.
#   scripts/run-pump-noise.sh report <run dir>       rebuild a run's .md from its saved request.json + report alone: no
#                                                   PDK, klt, simulator or network. Records are append-only.
#
# Environment: PDK_ROOT as for scripts/run-cp-dc.sh (scripts/lib-pdk.sh pin-checks the model libraries and the OSDI
#   the fleet is handed), KLT (default klt), PUMP_NOISE_BACKEND (default batch; `local` only on a host whose ngspice
#   loads the pinned psp103.osdi -- the dispatch workers' does not), RECORD_DIR (default sim/pump-noise/records),
#   PYTHON (default python3; the grader needs no numpy).
# Exit 0 if `klt sim` ran and the grader passed every corner and the record was written; non-zero otherwise
# (a failing run still leaves its record, with the tripped checks named).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
die() { echo "run-pump-noise: error: $*" >&2; exit 1; }
MODE="${1:-}"; shift || true
case "${MODE}" in debug|grid1|grid2|report) ;; *) die "usage: $0 debug|grid1|grid2 [--dry-run] | report <run dir>" ;; esac
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
KLT="${KLT:-klt}"
BACKEND="${PUMP_NOISE_BACKEND:-batch}"
PY="${PYTHON:-python3}"
TOOL=("${PY}" -I "${ROOT}/sim/pump-noise/pump_noise.py")
GEN=("${PY}" -I "${ROOT}/sim/pump-noise/gen_requests.py")

if [ "${MODE}" = report ]; then
  # Replay: dispatch BEFORE the PDK checks below, so a completed run can be re-graded on a host with no
  # simulation installation. Provenance is the saved report alone; what it does not record reads unrecorded.
  D="$(cd "${1:?run dir}" && pwd)"
  NAME="$(basename "${D}")"; case "${NAME##*-}" in debug) STAGE=debug ;; stage1) STAGE=1 ;; stage2) STAGE=2 ;; *) die "not a pump-noise run directory name: ${NAME}" ;; esac
  [ -f "${D}/report.json.gz" ] && [ -f "${D}/request.json" ] || die "${D} is not a pump-noise run directory (no report.json.gz / request.json)"
  "${TOOL[@]}" record --dir "${D}" --id "${NAME}" --stage "${STAGE}" --replay \
      --dir-rel "${D#"${ROOT}/"}" --out "${D}.md" || die "the replayed run does not pass the grader (record written if new)"
  exit 0
fi

source "${ROOT}/scripts/lib-pdk.sh"
source "${ROOT}/scripts/lib-record.sh"
command -v "${KLT}" >/dev/null || die "klt not found; set KLT"
"${GEN[@]}" --check >/dev/null || die "sim/pump-noise/{pump_noise.cir,request-*.json} are stale against the generator (run: python3 -I sim/pump-noise/gen_requests.py)"
"${ROOT}/design/netlist.sh" --check cp >/dev/null 2>&1 || die "design/netlist/cp.spice is stale against design/cp.sch (run design/netlist.sh cp)"
rec_dir pump-noise
record_stamp
case "${MODE}" in
  debug) NAME="debug";  STAGE="debug" ;;
  grid1) NAME="stage1"; STAGE="1" ;;
  grid2) NAME="stage2"; STAGE="2" ;;
esac
D="${REC_DIR}/${ID}-${NAME}"; [ ! -e "${D}" ] && [ ! -e "${D}.md" ] || die "${D} exists; records are append-only"
mkdir -p "${D}"
# The run directory is self-contained: the body and the request as the fleet saw them. The body's relative
# include is re-anchored at the record directory (records/<id>-<name>/ is four levels below the repo root).
sed -e "s|^\.include \.\./\.\./design/netlist/cp\.spice$|.include $(realpath --relative-to="${D}" "${ROOT}/design/netlist/cp.spice")|" \
    "${ROOT}/sim/pump-noise/pump_noise.cir" > "${D}/body.cir"
grep -q '^\.include .*design/netlist/cp\.spice$' "${D}/body.cir" || die "could not re-anchor the body's cp.spice include"
jq --arg body body.cir '.netlist = $body' "${ROOT}/sim/pump-noise/request-${NAME}.json" > "${D}/request.json"
export PDK_ROOT
ARGS=("${D}/request.json" --backend "${BACKEND}" --format json --report-out "${D}/report.json.gz" -o "${D}/out")
[ "${BACKEND}" = batch ] && ARGS+=(--wait-for-capacity 600)
if [ "${DRY}" = 1 ]; then
  echo "run dir: ${D#"${ROOT}/"}"
  "${KLT}" sim "${ARGS[@]}" --dry-run > "${D}/dry-run.json"; RC=$?
  jq -e '.status == "valid"' "${D}/dry-run.json" >/dev/null || { cat "${D}/dry-run.json" >&2; rm -rf "${D}"; die "klt sim --dry-run refused the request"; }
  echo "dry run: valid, $(jq -r '.unit_count' "${D}/dry-run.json") unit(s), backend $(jq -r '.backend' "${D}/dry-run.json")"
  rm -rf "${D}"; exit "${RC}"
fi
set +e
"${KLT}" sim "${ARGS[@]}" > /dev/null 2> "${D}/klt-stderr.txt"
RC=$?
set -e
echo "klt sim exit ${RC}; run dir ${D#"${ROOT}/"}"
[ -s "${D}/report.json.gz" ] || { echo "run-pump-noise: error: klt sim produced no report (rc=${RC}); see ${D#"${ROOT}/"}/klt-stderr.txt" >&2
  [ "${BACKEND}" = batch ] && echo "  batch failure reported, NOT run locally; if stderr names a lost or interrupted shard: klt sim ${D#"${ROOT}/"}/request.json --backend batch --resume -o ${D#"${ROOT}/"}/out, then $0 report ${D#"${ROOT}/"}" >&2
  exit 1; }
"${TOOL[@]}" record --dir "${D}" --id "${ID}" --stage "${STAGE}" --commit "${COMMIT}${DIRTY}" --host "$(hostname)" \
    --date "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --dir-rel "${D#"${ROOT}/"}" \
    --tables "$([ "${MODE}" = debug ] && echo full || echo summary)" --out "${D}.md"
