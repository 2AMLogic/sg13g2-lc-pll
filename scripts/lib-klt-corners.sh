# shellcheck shell=bash
# Sourced by the bench drivers that run one deck per corner on the Spot batch fleet through `klt sim` and
# write an append-only run directory plus record under sim/*/records/ (scripts/run-pfd-sweep.sh,
# scripts/run-pump-noise.sh): the one definition of the corner-run lifecycle. The two drivers carried
# private copies, and a fix that reached one did not reach the other (issue #544: 13c0aaa's resume mode
# and report replay stayed in the PFD driver, while the pump-noise replay kept the stage suffix in its
# heading and dropped the debug run's spectrum table).
# Consumers: `git grep -ln 'source.*lib-klt-corners.sh' -- scripts`. Expects ROOT and die() (as lib-pdk.sh
# does) and, from the driver: KLT (default klt), WAIT (seconds, default 600: how long a refused batch launch
# is retried for fleet capacity), KLT_BACKEND (default batch), KLT_BENCH (the bench's name, for messages) and
# RECORD_TOOL (the bench's record tool, as an array; its `record` subcommand writes the record).
#
# Run directory: records/<date>-<time>-<commit>[-dirty]-<name>/ with <name> debug | stage1 | stage2 (the id
# lib-record.sh stamps, plus the stage), holding request.json and body.cir as the fleet saw them, the report
# klt brought home (report.json.gz) and klt-stderr.txt. The record is its sibling records/<id>-<name>.md,
# written by RECORD_TOOL's `record` subcommand with --id <the directory's name without its stage suffix>,
# --stage and --tables derived from the same name (full tables for the debug run, summary for a grid stage)
# and --commit read back from the name; a replay, which has no commit to state, records it as unrecorded.
#
#   klt_corner_stage | id | commit | tables   the run directory's name, parsed
#   klt_corner_check_sections                 refuse a request whose .lib sections the model library lacks
#   klt_corner_launch                         stage the run directory, --dry-run or submit, write the record
#   klt_corner_attach | resume | report       finish or rebuild a run from its directory

KLT="${KLT:-klt}"
WAIT="${WAIT:-600}"
KLT_BACKEND="${KLT_BACKEND:-batch}"
KLT_BENCH="${KLT_BENCH:-corner}"
DRY="${DRY:-0}"

# klt_corner_stage <run dir name or path> -> prints the record's --stage (debug, 1, 2); die() on any other name
klt_corner_stage() {
  case "${1##*-}" in debug) echo debug ;; stage1) echo 1 ;; stage2) echo 2 ;; *) die "not a ${KLT_BENCH} run directory name: $1" ;; esac
}

# klt_corner_id <run dir name or path> -> prints the record's --id: the directory's name without its stage suffix
klt_corner_id() { local n="${1##*/}"; printf '%s\n' "${n}" | sed 's/-\(debug\|stage[12]\)$//'; }

# klt_corner_commit <run dir name or path> -> prints the commit the run directory was stamped with (COMMIT or
# COMMIT-dirty), read back from its name; die() on a name that is not a run directory's
klt_corner_commit() {
  local n="${1##*/}"
  [[ "${n}" =~ ^[0-9]{8}-[0-9]{6}-([0-9a-f]{7}(-dirty)?)-(debug|stage1|stage2)$ ]] || die "not a ${KLT_BENCH} run directory name: $1"
  echo "${BASH_REMATCH[1]}"
}

# klt_corner_tables <stage> -> prints the record's --tables: full for the debug run (one corner), summary for a grid stage
klt_corner_tables() { [ "$1" = debug ] && echo full || echo summary; }

# klt_corner_check_sections <request.json> -> die() unless every process section the request names is defined in the
# model library: klt passes a bare section name through to the .lib card without checking it against the library, so
# one the library does not define fails every corner on the fleet (sim/pump-noise/records/20261201-005554-d6a274c-stage1.md).
# The library is the request's .models.lib, else cornerMOShv.lib, under $MODELS (lib-pdk.sh).
klt_corner_check_sections() {
  local req="$1" lib sec
  lib="${MODELS}/$(basename "$(jq -r '.models.lib // "cornerMOShv.lib"' "${req}")")"
  [ -f "${lib}" ] || die "model library ${lib} not found under the pinned PDK"
  while IFS= read -r sec; do
    grep -qi "^\.lib ${sec}[[:space:]]*\$" "${lib}" || die "$(basename "${lib}") defines no section '${sec}': ${req#"${ROOT}/"} names it"
  done < <(jq -r '.corners.process[] | if type == "string" then . else .sections[] | if type == "string" then . else .section end end' "${req}")
}

# klt_sim_run <run dir> <klt sim arguments...> -> `klt sim <run dir>/request.json <arguments> --format json --report-out
# <run dir>/report.json.gz -o <run dir>/out`: stdout discarded, stderr appended to <run dir>/klt-stderr.txt (the run
# directory keeps every attempt). Sets RC to klt's exit status. PDK_ROOT must be in the exported environment.
# shellcheck disable=SC2034  # RC is read by the caller
klt_sim_run() {
  local d="$1"; shift
  set +e
  "${KLT}" sim "${d}/request.json" "$@" --format json --report-out "${d}/report.json.gz" -o "${d}/out" > /dev/null 2>> "${d}/klt-stderr.txt"
  RC=$?
  set -e
}

# klt_sim_collect <run dir> <klt sim mode arguments...> -> klt_sim_run against the batch backend, after lib-pdk.sh
# pin-checked the PDK the request's $PDK_ROOT paths must resolve to. attach and resume reach the fleet from a driver
# that has not sourced lib-pdk.sh (their `report` sibling must stay PDK-free), so the check is made here.
klt_sim_collect() {
  local d="$1"; shift
  command -v "${KLT}" >/dev/null || die "klt not found; set KLT"
  source "${ROOT}/scripts/lib-pdk.sh"
  export PDK_ROOT
  klt_sim_run "${d}" --backend batch "$@"
}

# klt_corner_record <run dir> [--replay] -> the run's record at <run dir>.md through RECORD_TOOL's `record`
# subcommand, everything the record states about the run read from the directory's name. Its exit status is
# the tool's (1 when a corner fails the grader).
klt_corner_record() {
  local d="$1" name stage
  local -a prov
  name="${d##*/}"
  # Stated with `|| return`: a caller that runs this in a `||` list (report) has set -e suspended inside it.
  stage="$(klt_corner_stage "${name}")" || return
  if [ "${2:-}" = --replay ]; then prov=(--replay); else prov=(--commit "$(klt_corner_commit "${name}")") || return; fi
  "${RECORD_TOOL[@]}" record --dir "${d}" --id "$(klt_corner_id "${name}")" --stage "${stage}" "${prov[@]}" \
      --host "$(hostname)" --date "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --dir-rel "${d#"${ROOT}/"}" \
      --tables "$(klt_corner_tables "${stage}")" --out "${d}.md"
}

# klt_corner_launch <name> <body.cir source> <request.json source> [<include regex> <target file>]... -> stage the run
# directory records/<ID>-<name>/ (after lib-record.sh's record_stamp and rec_dir; DRY=1 for --dry-run, else 0), self-contained:
# every body line matching an include regex (a relative `.include ../../...` the generator wrote) is re-anchored to its
# target file's path relative to the run directory (records/<id>-<name>/ is four levels below the repo root), and the
# request's .netlist points at body.cir. A request whose .lib sections the model library does not define is refused
# before anything is submitted. --dry-run: `klt sim --dry-run` only, the directory removed again, klt's exit status.
# Otherwise the request is submitted on KLT_BACKEND, with --wait-for-capacity WAIT when that is batch, and on a
# report the record is written (exit 0). Exit 1 when klt brought no report home: a batch failure is reported, never
# run locally.
klt_corner_launch() {
  local name="$1" body="$2" request="$3"; shift 3
  local d re target rel
  d="${REC_DIR}/${ID}-${name}"; [ ! -e "${d}" ] && [ ! -e "${d}.md" ] || die "${d} exists; records are append-only"
  mkdir -p "${d}"
  local -a sed_args=() rels=() targets=()
  while [ $# -ge 2 ]; do
    re="$1"; target="$2"; shift 2
    rel="$(realpath --relative-to="${d}" "${target}")"
    sed_args+=(-e "s|^${re}$|.include ${rel}|"); rels+=("${rel}"); targets+=("${target}")
  done
  [ $# -eq 0 ] || die "klt_corner_launch: an include regex without its target file: $1"
  sed "${sed_args[@]}" "${body}" > "${d}/body.cir"
  # Each include must have been re-anchored: a body that no longer holds the relative line the regex names would
  # otherwise go to the fleet including a path that resolves nowhere.
  for i in "${!rels[@]}"; do
    grep -Fxq -- ".include ${rels[$i]}" "${d}/body.cir" || die "could not re-anchor the body's $(basename "${targets[$i]}") include"
  done
  jq --arg body body.cir '.netlist = $body' "${request}" > "${d}/request.json"
  klt_corner_check_sections "${d}/request.json"
  export PDK_ROOT
  local -a common=(--backend "${KLT_BACKEND}")
  [ "${KLT_BACKEND}" = batch ] && common+=(--wait-for-capacity "${WAIT}")
  if [ "${DRY}" = 1 ]; then
    echo "run dir: ${d#"${ROOT}/"}"
    set +e
    "${KLT}" sim "${d}/request.json" "${common[@]}" --format json --report-out "${d}/report.json.gz" -o "${d}/out" --dry-run > "${d}/dry-run.json"; RC=$?
    set -e
    if [ "${RC}" -ne 0 ] || ! jq -e '.status == "valid"' "${d}/dry-run.json" > /dev/null; then
      cat "${d}/dry-run.json" >&2; rm -rf "${d}"; die "klt sim --dry-run refused the request (klt exit ${RC})"
    fi
    echo "dry run: valid, $(jq -r '.unit_count' "${d}/dry-run.json") unit(s), backend $(jq -r '.backend' "${d}/dry-run.json")"
    rm -rf "${d}"; return 0
  fi
  klt_sim_run "${d}" "${common[@]}"
  echo "klt sim exit ${RC}; run dir ${d#"${ROOT}/"}"
  if [ ! -s "${d}/report.json.gz" ]; then
    echo "${0##*/}: error: klt sim produced no report (rc=${RC}); see ${d#"${ROOT}/"}/klt-stderr.txt" >&2
    [ "${KLT_BACKEND}" = batch ] && echo "  batch failure reported, NOT run locally: a Spot-interrupted or lost shard -> $0 resume ${d#"${ROOT}/"}; a job still running -> $0 attach ${d#"${ROOT}/"} <job id>" >&2
    return 1
  fi
  klt_corner_record "${d}"
}

# klt_corner_attach <run dir> <job id | shard map> -> finish a run whose client was killed while its job kept running
# on the fleet (the id is in the run directory's klt-stderr.txt): re-attach, collect the report into the run
# directory, write the record under the run directory's own commit. Exit 1 when nothing came home.
klt_corner_attach() {
  local d job
  d="$(cd "${1:?run dir}" && pwd)"; job="${2:?job id or shard map}"
  [ -f "${d}/request.json" ] || die "${d} holds no request.json"
  [ ! -s "${d}/report.json.gz" ] || die "${d} already holds a report; use: $0 report ${d}"
  klt_sim_collect "${d}" --attach "${job}"
  [ -s "${d}/report.json.gz" ] || die "klt sim --attach ${job} collected no report (rc=${RC}); see ${d}/klt-stderr.txt"
  klt_corner_record "${d}"
}

# klt_corner_resume <run dir> -> finish a run a Spot reclaim interrupted (its report marks the lost shards resumable):
# `klt sim --resume` re-runs only those units, waiting for fleet capacity, then the record is written under the run
# directory's own commit. Exit 1 when nothing came home.
klt_corner_resume() {
  local d
  d="$(cd "${1:?run dir}" && pwd)"
  [ -f "${d}/request.json" ] || die "${d} holds no request.json"
  [ -s "${d}/out/batch-shards.json" ] || [ -s "${d}/report.json.gz" ] || die "${d} holds neither a shard map nor a report: nothing to resume from"
  klt_sim_collect "${d}" --resume --wait-for-capacity "${WAIT}"
  echo "klt sim --resume exit ${RC}; run dir ${d#"${ROOT}/"}"
  [ -s "${d}/report.json.gz" ] || die "klt sim --resume collected no report (rc=${RC}); see ${d}/klt-stderr.txt"
  klt_corner_record "${d}"
}

# klt_corner_report <run dir> -> rebuild a run's record from its saved request.json + report.json.gz alone: no PDK,
# klt, simulator or network, dispatched before the PDK checks. Provenance is the saved report alone: the record
# states its commit as unrecorded. Exit 1 when the replayed run does not pass the grader (the record is still written).
klt_corner_report() {
  local d
  d="$(cd "${1:?run dir}" && pwd)"
  [ -f "${d}/report.json.gz" ] && [ -f "${d}/request.json" ] || die "${d} is not a ${KLT_BENCH} run directory (no report.json.gz / request.json)"
  klt_corner_record "${d}" --replay || die "the replayed run does not pass the grader (record written if new)"
}
