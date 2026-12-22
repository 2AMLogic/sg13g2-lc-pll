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
#   scripts/run-pump-noise.sh attach <run dir> <job id>
#                                                   finish a run whose client was killed while the fleet had no capacity for
#                                                   its job (the id is in the run dir's klt-stderr.txt): re-attach, collect
#                                                   the report into the run dir, write the record under the run dir's own
#                                                   commit. Records are append-only.
#   scripts/run-pump-noise.sh resume <run dir>       finish a run a Spot reclaim interrupted (its report marks the lost
#                                                   shards resumable): klt sim --resume re-runs only those units, waiting
#                                                   for fleet capacity, then the record is written under the run dir's own
#                                                   commit. Records are append-only.
#   scripts/run-pump-noise.sh convert <inputs.json>=<run dir> [...] [--jitter-corner <id>]
#                                                   the real-corner DR-007 section 3 conversion (issue #524): #519's inputs
#                                                   files through the bench records, every corner, gated on the corner-id sets
#                                                   before anything is written (sim/pump-noise/convert_corners.py). Writes
#                                                   records/<id>-conversion/ and records/<id>-conversion.md; with
#                                                   --jitter-corner also runs scripts/run-jitter.sh on that corner's table
#                                                   (needs PYTHON with numpy). No PDK, klt, simulator or network.
#
# Environment: PDK_ROOT as for scripts/run-cp-dc.sh (scripts/lib-pdk.sh pin-checks the model libraries and the OSDI
#   the fleet is handed), KLT (default klt), PUMP_NOISE_BACKEND (default batch; `local` only on a host whose ngspice
#   loads the pinned psp103.osdi -- the dispatch workers' does not), PUMP_NOISE_CAPACITY_WAIT_S (default 600: how long
#   a refused launch is retried for fleet capacity; on expiry the run fails and is reported, never run locally),
#   RECORD_DIR (default sim/pump-noise/records), PYTHON (default python3; the grader needs no numpy).
# Exit 0 if `klt sim` ran and the grader passed every corner and the record was written; non-zero otherwise
# (a failing run still leaves its record, with the tripped checks named). `convert` exits 0 if every corner was
# converted and, when asked, the jitter record was written; a corner-id set mismatch writes nothing.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
die() { echo "run-pump-noise: error: $*" >&2; exit 1; }
MODE="${1:-}"; shift || true
case "${MODE}" in debug|grid1|grid2|report|attach|resume|convert) ;; *) die "usage: $0 debug|grid1|grid2 [--dry-run] | report <run dir> | attach <run dir> <job id> | resume <run dir> | convert <inputs.json>=<run dir> [...] [--jitter-corner <id>]" ;; esac
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
WAIT="${PUMP_NOISE_CAPACITY_WAIT_S:-600}"
KLT_BACKEND="${PUMP_NOISE_BACKEND:-batch}"
PY="${PYTHON:-python3}"
RECORD_TOOL=("${PY}" -I "${ROOT}/sim/pump-noise/pump_noise.py")
GEN=("${PY}" -I "${ROOT}/sim/pump-noise/gen_requests.py")
# The corner-run lifecycle (attach, resume, report and the debug / grid submissions below) is scripts/lib-klt-corners.sh.
KLT_BENCH="pump-noise"
source "${ROOT}/scripts/lib-klt-corners.sh"

# A helper that fails exits through set -e with its own status (the record tool's, when a corner fails).
if [ "${MODE}" = attach ]; then klt_corner_attach "$@"; exit 0; fi
if [ "${MODE}" = resume ]; then klt_corner_resume "$@"; exit 0; fi
if [ "${MODE}" = report ]; then klt_corner_report "$@"; exit 0; fi

if [ "${MODE}" = convert ]; then
  # The real-corner DR-007 section 3 conversion (issue #524): #519's inputs files through the bench records above.
  # Dispatch before the PDK checks below: committed reports only, no klt, simulator or network. The driver gates on
  # the corner-id sets (inputs file = bench record headings = report corners) before it creates anything.
  [ $# -ge 1 ] || die "usage: $0 convert <inputs.json>=<run dir> [<inputs.json>=<run dir> ...] [--jitter-corner <corner_id>]"
  source "${ROOT}/scripts/lib-record.sh"
  rec_dir pump-noise
  # Stamps sim scripts only, as run-jitter.sh does: the conversion reads sim/ and scripts/, no design/ file and no VCO pin.
  record_stamp sim scripts
  D="${REC_DIR}/${ID}-conversion"; [ ! -e "${D}" ] && [ ! -e "${D}.md" ] || die "${D} exists; records are append-only"
  ARGS=()   # every positional pair becomes the driver's --run; --jitter-corner passes through
  while [ $# -gt 0 ]; do
    if [ "${1}" = --jitter-corner ]; then
      [ $# -ge 2 ] || die "--jitter-corner needs a corner id"
      ARGS+=(--jitter-corner "$2"); shift 2
    else
      ARGS+=(--run "$1"); shift
    fi
  done
  set +e
  "${PY}" -I "${ROOT}/sim/pump-noise/convert_corners.py" --out-dir "${D}" --id "${ID}" --commit "${COMMIT}${DIRTY}" \
      --host "$(hostname)" --date "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --python "${PY}" "${ARGS[@]}"
  RC=$?
  set -e
  exit "${RC}"
fi

source "${ROOT}/scripts/lib-pdk.sh"
source "${ROOT}/scripts/lib-record.sh"
command -v "${KLT}" >/dev/null || die "klt not found; set KLT"
"${GEN[@]}" --check >/dev/null || die "sim/pump-noise/{pump_noise.cir,request-*.json} are stale against the generator (run: python3 -I sim/pump-noise/gen_requests.py)"
"${ROOT}/design/netlist.sh" --check cp >/dev/null 2>&1 || die "design/netlist/cp.spice is stale against design/cp.sch (run design/netlist.sh cp)"
rec_dir pump-noise
record_stamp
case "${MODE}" in
  debug) NAME="debug" ;;
  grid1) NAME="stage1" ;;
  grid2) NAME="stage2" ;;
esac
# The run directory is self-contained through scripts/lib-klt-corners.sh: the body and the request as the fleet
# saw them, the body's relative include re-anchored at the record directory (records/<id>-<name>/ is four levels
# below the repo root), and every .lib section the request names checked against the pinned library before
# anything is submitted (klt passes a bare section name through unchecked; a name the library does not define
# fails every corner on the fleet: records/20261201-005554-d6a274c-stage1.md).
klt_corner_launch "${NAME}" "${ROOT}/sim/pump-noise/pump_noise.cir" "${ROOT}/sim/pump-noise/request-${NAME}.json" \
    '\.include \.\./\.\./design/netlist/cp\.spice' "${ROOT}/design/netlist/cp.spice"
exit 0
