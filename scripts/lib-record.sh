# shellcheck shell=bash
# Sourced by the run-* bench drivers that write an append-only record under sim/*/records/: the one
# definition of the record's ID and commit stamp, the record directory, the unsubstituted-placeholder
# scan, the append-only record guard and the scratch .spiceinit.
# Consumers: `git grep -ln 'source.*lib-record.sh' -- scripts`. Expects ROOT and die() (as lib-pdk.sh does).
#
# "-dirty" means: the commit hash in a record does not describe the inputs, because tracked or untracked
# files under the stamp pathspec differ from HEAD. Records and negative-control outputs are excluded, so
# writing a record (or leaving a negative-control file) never marks the next one dirty.
#
# Stamp pathspec: every bench stamps RECORD_STAMP_PATHS (design sim scripts reuse.lock.json) except where it
# passes its own list, which must say why in the caller. Known differences:
#   run-jitter.sh        sim scripts only: method L reads sim/loop-model and the loop-filter json, no design/ file
#                        and no VCO pin (loop_model.py imports argparse/hashlib/json/math/sys/pathlib and numpy).
#   run-vco-smoke.sh     does not call record_stamp or rec_dir, so it sets its own ID and REC_DIR: no repo
#                        stamp, its record ID is the pinned VCO commit from reuse.lock.json, not HEAD, and it
#                        deliberately ignores RECORD_DIR.

RECORD_STAMP_PATHS=(design sim scripts reuse.lock.json)

# record_stamp [pathspec...]  -> sets COMMIT (7-char HEAD), DIRTY ("" or "-dirty") and ID (date-COMMITDIRTY).
# shellcheck disable=SC2034  # COMMIT, DIRTY and ID are read by the sourcing driver
record_stamp() {
  local -a paths=("$@")
  [ "${#paths[@]}" -gt 0 ] || paths=("${RECORD_STAMP_PATHS[@]}")
  COMMIT="$(git -C "${ROOT}" rev-parse --short=7 HEAD)"
  DIRTY=""
  [ -z "$(git -C "${ROOT}" status --porcelain -- "${paths[@]}" ':(exclude)sim/*/records/*' ':(exclude)sim/*/negative-control-*' 2>/dev/null)" ] || DIRTY="-dirty"
  ID="$(date -u +%Y%m%d-%H%M%S)-${COMMIT}${DIRTY}"
}

# rec_dir <bench>  -> sets REC_DIR to RECORD_DIR if set, else ROOT/sim/<bench>/records, and creates it.
# shellcheck disable=SC2034  # REC_DIR is read by the sourcing driver
rec_dir() {
  REC_DIR="${RECORD_DIR:-${ROOT}/sim/$1/records}"
  mkdir -p "${REC_DIR}"
}

# check_deck_placeholders <file>...  -> die() if any non-comment line still holds an @@PLACEHOLDER@@.
check_deck_placeholders() {
  local f
  for f in "$@"; do
    if grep -vE '^[[:space:]]*\*' "${f}" | grep -q '@@'; then die "unsubstituted placeholder left in $(basename "${f}")"; fi
  done
}

# assert_new_record <path>  -> die() if the record already exists; sim/*/records is append-only.
assert_new_record() { [ ! -e "$1" ] || die "$1 exists; records are append-only"; }

# write_spiceinit <dir>  -> the scratch .spiceinit every bench runs ngspice with.
write_spiceinit() { printf 'set ngbehavior=hsa\n' > "$1/.spiceinit"; }

# ignored_model_count <ngspice-log>  -> prints the number of "Unknown model type ... - ignored" lines (0 if none).
ignored_model_count() { grep -c 'Unknown model type .* - ignored' "$1" || true; }

# check_no_ignored_models <ngspice-log>  -> sets NG_IGNORED_MODELS and die()s when non-zero: a deck that
# ran with model cards ignored simulated a different device set than its netlist names, and must not write
# an append-only record. Call after the log is copied next to the record so the evidence survives the refusal.
# shellcheck disable=SC2034  # NG_IGNORED_MODELS is read by the sourcing driver
check_no_ignored_models() {
  NG_IGNORED_MODELS="$(ignored_model_count "$1")"
  [ "${NG_IGNORED_MODELS}" -eq 0 ] || die "ngspice ignored ${NG_IGNORED_MODELS} model card(s) ('Unknown model type ... ignored'); a half-loaded device set must not write a record (log kept at $1)"
}
