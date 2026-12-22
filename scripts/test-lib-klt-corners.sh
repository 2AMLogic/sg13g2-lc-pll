#!/usr/bin/env bash
# PDK-free test for scripts/lib-klt-corners.sh and its two drivers, in a mktemp -d scratch tree: no PDK, simulator,
# fleet or network.
#   scripts/test-lib-klt-corners.sh
#  1. Replay: every committed corner run directory under sim/pfd/records/ and sim/pump-noise/records/ through its
#     driver's `report`, on a scratch copy, with no simulation tooling on PATH. The record's heading names the run id
#     without its stage suffix, the replay has the committed record's shape (a debug run replays its full table), and
#     the exit status follows the committed grader verdict while the record is written either way (#544:
#     run-pump-noise.sh report kept the suffix in the heading and dropped the debug run's spectrum table).
#  2. Lifecycle, against a stub `klt` and a stub record tool: the run-directory name parsing, the .lib section
#     refusal, --dry-run, the no-report failure hint, launch staging, append-only, attach, resume and report.
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
bad=0
ok() { echo "ok   $*"; }
failed() { echo "FAIL $*"; bad=1; }

# ----------------------------------------------------------------------------------------------- 1. replay
# A PATH with none of the simulation tools: the replay must not invoke any of them.
BIN="${T}/bin"; mkdir -p "${BIN}"
for c in bash sh env python3 jq basename dirname sed date hostname cat head grep wc cp mkdir rm; do
  p="$(command -v "${c}" 2>/dev/null)" && ln -s "${p}" "${BIN}/${c}"
done

n_runs=0
for pair in "pfd:run-pfd-sweep.sh" "pump-noise:run-pump-noise.sh"; do
  bench="${pair%%:*}"; driver="${pair##*:}"
  for run in "${SRC}/sim/${bench}/records/"*-debug "${SRC}/sim/${bench}/records/"*-stage1 "${SRC}/sim/${bench}/records/"*-stage2; do
    [ -d "${run}" ] || continue
    name="$(basename "${run}")"; id="$(printf '%s\n' "${name}" | sed 's/-\(debug\|stage[12]\)$//')"
    n_runs=$((n_runs + 1))
    cp -r "${run}" "${T}/"
    env PATH="${BIN}" PDK_ROOT="${T}/no-such-pdk" KLT="${T}/no-such-klt" NGSPICE="${T}/no-such-ngspice" \
      bash "${SRC}/scripts/${driver}" report "${T}/${name}" > "${T}/replay.log" 2>&1
    rc=$?
    md="${T}/${name}.md"
    if grep -q '^\*\*Grader: PASS\.\*\*' "${run}.md" && ! grep -q '^\*\*Grader: FAIL' "${run}.md"; then want=0; else want=1; fi
    if [ "${rc}" -eq "${want}" ] && [ -s "${md}" ]; then
      if [ "${want}" = 0 ]; then ok "${name}: replayed with no PDK, klt, simulator or network (exit 0)"
      else ok "${name}: a failing run replays to exit ${rc} and still writes its record"; fi
    else
      failed "${name}: replay exit ${rc}, want ${want}; record $([ -s "${md}" ] && echo written || echo missing)"; sed -n '1,5p' "${T}/replay.log"
      continue
    fi
    heading="$(head -n 1 "${md}")"
    if printf '%s\n' "${heading}" | grep -Eq "^# [a-z-]+ run ${id}: " && ! printf '%s\n' "${heading}" | grep -Eq -- '-(debug|stage1|stage2):'; then
      ok "${name}: heading names the run id without its stage suffix"
    else
      failed "${name}: heading '${heading}'"
    fi
    got="$(wc -l < "${md}")"; want="$(wc -l < "${run}.md")"
    if [ "${got}" -eq "${want}" ] && [ "$(grep -c '^| ' "${md}")" -eq "$(grep -c '^| ' "${run}.md")" ]; then
      ok "${name}: ${got} lines and the committed record's tables (a debug run replays --tables full)"
    else
      failed "${name}: replay has ${got} lines, the committed record ${want}"
    fi
    if grep -q 'Commit\*\*: .unrecorded.' "${md}" && ! grep -Eq 'Commit\*\*: .[0-9a-f]{7}' "${md}"; then
      ok "${name}: a replay records its commit as unrecorded"
    else
      failed "${name}: the replay states a commit"
    fi
  done
done
[ "${n_runs}" -ge 7 ] && ok "${n_runs} committed corner runs replayed" || failed "expected the 7 committed corner runs, found ${n_runs}"

# Records are append-only: the scratch copy above now holds its replayed record, so a second replay must refuse.
env PATH="${BIN}" bash "${SRC}/scripts/run-pump-noise.sh" report "${T}/20261201-005417-7cdb079-debug" > "${T}/replay.log" 2>&1; rc=$?
if [ "${rc}" != 0 ] && grep -q "append-only" "${T}/replay.log"; then
  ok "pump-noise: a second replay onto an existing record is refused (append-only)"
else
  failed "pump-noise: second replay rc=${rc}"; sed -n '1,3p' "${T}/replay.log"
fi
# A run directory without its saved report is refused, and nothing is written.
mkdir -p "${T}/noreport/20261201-005417-7cdb079-debug"; cp "${SRC}/sim/pump-noise/records/20261201-005417-7cdb079-debug/request.json" "${T}/noreport/20261201-005417-7cdb079-debug/"
env PATH="${BIN}" bash "${SRC}/scripts/run-pump-noise.sh" report "${T}/noreport/20261201-005417-7cdb079-debug" > "${T}/replay.log" 2>&1; rc=$?
if [ "${rc}" != 0 ] && [ ! -e "${T}/noreport/20261201-005417-7cdb079-debug.md" ] && grep -q "is not a pump-noise run directory (no report.json.gz / request.json)" "${T}/replay.log"; then
  ok "pump-noise: a run directory without its report is refused, no record written"
else
  failed "pump-noise: report without a report.json.gz rc=${rc}"; sed -n '1,3p' "${T}/replay.log"
fi

# ----------------------------------------------------------------------------------------------- 2. lifecycle
# A scratch repo with the library under test, a stub lib-pdk.sh (no PDK: just MODELS and PDK_ROOT), a stub `klt`
# that logs its argv and brings a report home or not, and a stub record tool that logs its argv.
R="${T}/r"; mkdir -p "${R}/scripts" "${R}/bin" "${R}/models" "${R}/pdk" "${R}/sim/x/records" "${R}/design/netlist" "${R}/.fetched/sg13g2-pll/design/netlist"
cp "${SRC}/scripts/lib-klt-corners.sh" "${R}/scripts/"
stub_pdk() {   # the stub lib-pdk.sh: no PDK, just where the model libraries and the PDK root are
  cat > "${R}/scripts/lib-pdk.sh" <<'EOF'
MODELS="${ROOT}/models"
PDK_ROOT="${ROOT}/pdk"
EOF
}
stub_pdk
: > "${R}/design/netlist/cp.spice"; : > "${R}/.fetched/sg13g2-pll/design/netlist/pfd.spice"
printf '* stub corner library\n.lib mos_tt\n.endl mos_tt\n.lib mos_ss\n.endl mos_ss\n' > "${R}/models/cornerMOShv.lib"
printf '* stub other library\n.lib mos_ss\n.endl mos_ss\n' > "${R}/models/other.lib"
cat > "${R}/bin/klt" <<'EOF'
#!/usr/bin/env bash
# stub klt sim: logs its argv, answers --dry-run per STUB_DRY_STATUS, and otherwise brings a report home
# (STUB_KLT=ok) or fails with a batch error.
printf '%s\n' "$@" > "${STUB_KLT_LOG}"
report=""; prev=""
for a in "$@"; do
  if [ -n "${prev}" ]; then report="${a}"; prev=""; continue; fi
  [ "${a}" = --report-out ] && prev=1
done
case " $* " in
  *" --dry-run "*) printf '{"status": "%s", "unit_count": 3, "backend": "batch"}\n' "${STUB_DRY_STATUS:-valid}"; exit 0 ;;
esac
[ "${STUB_KLT:-ok}" = ok ] || { echo "batch_no_capacity: the fleet is full" >&2; exit 1; }
mkdir -p "${report%/*}"; printf '{"status": "pass"}\n' > "${report}"; echo "stub klt: ran" >&2
EOF
stub_record() {   # a record tool that logs its argv and writes the record at --out; exit ${1:-0}
  cat > "${R}/bin/stub-record" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$@" > "\${STUB_RECORD_LOG}"
out=""
while [ \$# -gt 0 ]; do [ "\$1" = --out ] && out="\$2"; shift; done
printf '# stub record\n' > "\${out}"
[ "${1:-0}" = 0 ] || echo "  a-corner: FAIL CORNER_ERROR" >&2
exit ${1:-0}
EOF
}
stub_record 0
chmod +x "${R}/bin/klt" "${R}/bin/stub-record"
cat > "${T}/call.sh" <<'EOF'
#!/usr/bin/env bash
# One lib-klt-corners.sh call the way a driver makes it: set -euo pipefail, ROOT = the scratch repo, die(), the stub
# klt and the stub record tool; ID, REC_DIR, DRY, MODELS and the stubs' behaviour come from the caller's environment.
set -euo pipefail
ROOT="${R}"
die() { echo "stub-driver: error: $*" >&2; exit 1; }
KLT="${R}/bin/klt"
RECORD_TOOL=("${R}/bin/stub-record")
KLT_BENCH="stub bench"
export STUB_KLT_LOG="${R}/klt-args.txt" STUB_RECORD_LOG="${R}/record-args.txt"
source "${SRC}/scripts/lib-klt-corners.sh"
"$@"
EOF

# call <name> [VAR=VALUE ...] <function> [args...] -> CALL_RC; stdout and stderr under ${T}/<name>.{out,err}; the
# stubs' argv logs start empty, so "klt was not called" is "no klt-args.txt".
call() {
  local name="$1"; shift
  local -a envs=()
  while [ $# -gt 0 ] && [[ "$1" == *=* ]]; do envs+=("$1"); shift; done
  rm -f "${R}/klt-args.txt" "${R}/record-args.txt"
  env R="${R}" SRC="${SRC}" ${envs[@]+"${envs[@]}"} bash "${T}/call.sh" "$@" > "${T}/${name}.out" 2> "${T}/${name}.err"
  CALL_RC=$?
}
after() { grep -A1 -Fx -- "$2" "${1}" 2>/dev/null | sed -n '2p'; }   # after <argv log> <flag> -> the value following <flag>
KARGS="${R}/klt-args.txt"; RARGS="${R}/record-args.txt"
REC="${R}/sim/x/records"
printf '.include ../../.fetched/sg13g2-pll/design/netlist/pfd.spice\n.include ../../design/netlist/cp.spice\n' > "${R}/sim/x/body.cir"
printf '.include ../../design/netlist/cp.spice\n' > "${R}/sim/x/body-one.cir"
jq -n '{netlist: "body.cir", models: {lib: "libs.tech/ngspice/models/cornerMOShv.lib"}, corners: {process: ["mos_tt", "mos_ss"]}}' > "${R}/sim/x/request-debug.json"
jq -n '{netlist: "body.cir", models: {lib: "libs.tech/ngspice/models/other.lib"}, corners: {process: [{name: "TYP", sections: ["mos_tt"]}]}}' > "${R}/sim/x/request-other.json"
jq -n '{netlist: "body.cir", corners: {process: ["tt"]}}' > "${R}/sim/x/request-bad.json"
LAUNCH=(klt_corner_launch debug "${R}/sim/x/body.cir" "${R}/sim/x/request-debug.json"
        '\.include \.\./\.\./\.fetched/sg13g2-pll/design/netlist/pfd\.spice' "${R}/.fetched/sg13g2-pll/design/netlist/pfd.spice"
        '\.include \.\./\.\./design/netlist/cp\.spice' "${R}/design/netlist/cp.spice")
L_ENV=(ID=20261201-012345-abc1234 REC_DIR="${REC}" MODELS="${R}/models" PDK_ROOT="${R}/pdk")

# ---- the run directory's name
for c in "20261201-012345-abc1234-debug debug" "20261201-012345-abc1234-stage1 1" "/x/y/20261201-012345-abc1234-stage2 2"; do
  call stage klt_corner_stage "${c%% *}"
  if [ "${CALL_RC}" = 0 ] && [ "$(cat "${T}/stage.out")" = "${c##* }" ]; then ok "klt_corner_stage ${c%% *} -> ${c##* }"
  else failed "klt_corner_stage ${c%% *} rc=${CALL_RC}: $(cat "${T}/stage.out" "${T}/stage.err")"; fi
done
call stage klt_corner_stage 20261201-012345-abc1234-grid1
if [ "${CALL_RC}" != 0 ] && grep -q "not a stub bench run directory name" "${T}/stage.err"; then ok "klt_corner_stage refuses a name without a stage"
else failed "klt_corner_stage accepted a grid name"; fi
for c in "20261201-012345-abc1234-debug 20261201-012345-abc1234" "/x/20261201-012346-beef123-dirty-stage1 20261201-012346-beef123-dirty" "20261201-012345-abc1234-stage2 20261201-012345-abc1234"; do
  call id klt_corner_id "${c%% *}"
  if [ "$(cat "${T}/id.out")" = "${c##* }" ]; then ok "klt_corner_id ${c%% *} -> ${c##* }"; else failed "klt_corner_id ${c%% *} -> $(cat "${T}/id.out")"; fi
done
for c in "20261201-012345-abc1234-debug abc1234" "20261201-012346-beef123-dirty-stage2 beef123-dirty"; do
  call commit klt_corner_commit "${c%% *}"
  if [ "${CALL_RC}" = 0 ] && [ "$(cat "${T}/commit.out")" = "${c##* }" ]; then ok "klt_corner_commit ${c%% *} -> ${c##* }"
  else failed "klt_corner_commit ${c%% *} rc=${CALL_RC}: $(cat "${T}/commit.out" "${T}/commit.err")"; fi
done
call commit klt_corner_commit not-a-run-dir-debug
if [ "${CALL_RC}" != 0 ] && grep -q "not a stub bench run directory name" "${T}/commit.err"; then ok "klt_corner_commit refuses a name without a commit stamp"
else failed "klt_corner_commit accepted a name without a commit stamp"; fi
for c in debug:full 1:summary 2:summary; do
  call tables klt_corner_tables "${c%%:*}"
  if [ "$(cat "${T}/tables.out")" = "${c##*:}" ]; then ok "klt_corner_tables ${c%%:*} -> ${c##*:}"; else failed "klt_corner_tables ${c%%:*} -> $(cat "${T}/tables.out")"; fi
done

# ---- the .lib section check against the pinned library
call sections MODELS="${R}/models" klt_corner_check_sections "${R}/sim/x/request-debug.json"
if [ "${CALL_RC}" = 0 ]; then ok "klt_corner_check_sections accepts the sections the library defines"
else failed "klt_corner_check_sections refused a good request: $(cat "${T}/sections.err")"; fi
call sections MODELS="${R}/models" klt_corner_check_sections "${R}/sim/x/request-bad.json"
if [ "${CALL_RC}" != 0 ] && grep -qF "cornerMOShv.lib defines no section 'tt': sim/x/request-bad.json names it" "${T}/sections.err"; then
  ok "klt_corner_check_sections refuses a section the library lacks, naming the library and the request"
else failed "klt_corner_check_sections: rc=${CALL_RC}: $(cat "${T}/sections.err")"; fi
call sections MODELS="${R}/models" klt_corner_check_sections "${R}/sim/x/request-other.json"
if [ "${CALL_RC}" != 0 ] && grep -qF "other.lib defines no section 'mos_tt': sim/x/request-other.json names it" "${T}/sections.err"; then
  ok "klt_corner_check_sections names the request's own .models.lib on error"
else failed "klt_corner_check_sections: rc=${CALL_RC}: $(cat "${T}/sections.err")"; fi
call missing MODELS="${R}/nowhere" klt_corner_check_sections "${R}/sim/x/request-debug.json"
if [ "${CALL_RC}" != 0 ] && grep -qF "model library ${R}/nowhere/cornerMOShv.lib not found under the pinned PDK" "${T}/missing.err"; then
  ok "klt_corner_check_sections refuses an absent model library"
else failed "klt_corner_check_sections: rc=${CALL_RC}: $(cat "${T}/missing.err")"; fi

# ---- launch: --dry-run
D="${REC}/20261201-012345-abc1234-debug"
call dry "${L_ENV[@]}" DRY=1 "${LAUNCH[@]}"
if [ "${CALL_RC}" = 0 ] && [ ! -e "${D}" ] && grep -qx -- --dry-run "${KARGS}" && [ "$(sed -n 1p "${KARGS}")" = sim ] && [ "$(sed -n 2p "${KARGS}")" = "${D}/request.json" ] \
  && [ "$(after "${KARGS}" --backend)" = batch ] && [ "$(after "${KARGS}" --wait-for-capacity)" = 600 ] && [ "$(after "${KARGS}" --report-out)" = "${D}/report.json.gz" ] \
  && [ "$(after "${KARGS}" -o)" = "${D}/out" ] && grep -q "dry run: valid, 3 unit(s), backend batch" "${T}/dry.out" \
  && grep -q "run dir: sim/x/records/20261201-012345-abc1234-debug" "${T}/dry.out" && [ ! -e "${RARGS}" ]; then
  ok "launch --dry-run: klt sim --dry-run on the batch backend with the wait, nothing recorded, run dir removed"
else
  failed "launch --dry-run rc=${CALL_RC}"; cat "${T}/dry.out" "${T}/dry.err" "${KARGS}" 2>/dev/null; ls -d "${D}" 2>/dev/null
fi
call dryrefused "${L_ENV[@]}" DRY=1 STUB_DRY_STATUS=invalid "${LAUNCH[@]}"
if [ "${CALL_RC}" != 0 ] && [ ! -e "${D}" ] && grep -q "klt sim --dry-run refused the request" "${T}/dryrefused.err" && grep -q '"status": "invalid"' "${T}/dryrefused.err"; then
  ok "launch --dry-run: a refused request dies with klt's answer, run dir removed"
else failed "launch --dry-run refused rc=${CALL_RC}"; cat "${T}/dryrefused.out" "${T}/dryrefused.err"; fi

# ---- launch: submit
call launch "${L_ENV[@]}" DRY=0 "${LAUNCH[@]}"
if [ "${CALL_RC}" = 0 ] && [ -s "${D}/report.json.gz" ] && ! grep -qx -- --dry-run "${KARGS}" && [ "$(after "${KARGS}" --backend)" = batch ] \
  && [ "$(after "${KARGS}" --wait-for-capacity)" = 600 ] && grep -q "klt sim exit 0; run dir sim/x/records/20261201-012345-abc1234-debug" "${T}/launch.out" \
  && grep -Fxq -- ".include ../../../../.fetched/sg13g2-pll/design/netlist/pfd.spice" "${D}/body.cir" \
  && grep -Fxq -- ".include ../../../../design/netlist/cp.spice" "${D}/body.cir" \
  && ! grep -Fxq -- ".include ../../design/netlist/cp.spice" "${D}/body.cir" && ! grep -Fxq -- ".include ../../.fetched/sg13g2-pll/design/netlist/pfd.spice" "${D}/body.cir" \
  && [ "$(jq -r .netlist "${D}/request.json")" = body.cir ] \
  && [ "$(jq -r '.corners.process | length' "${D}/request.json")" = 2 ] && [ -s "${D}/klt-stderr.txt" ]; then
  ok "launch: the run directory is self-contained (both includes re-anchored, request points at body.cir) and the submission waited for capacity"
else
  failed "launch rc=${CALL_RC}"; cat "${T}/launch.out" "${T}/launch.err" "${KARGS}" 2>/dev/null; cat "${D}/body.cir" 2>/dev/null
fi
if [ "${CALL_RC}" = 0 ] && [ "$(sed -n 1p "${RARGS}")" = record ] && [ "$(after "${RARGS}" --dir)" = "${D}" ] && [ "$(after "${RARGS}" --id)" = 20261201-012345-abc1234 ] \
  && [ "$(after "${RARGS}" --stage)" = debug ] && [ "$(after "${RARGS}" --tables)" = full ] && [ "$(after "${RARGS}" --commit)" = abc1234 ] \
  && [ "$(after "${RARGS}" --dir-rel)" = sim/x/records/20261201-012345-abc1234-debug ] && [ "$(after "${RARGS}" --out)" = "${D}.md" ] \
  && ! grep -qx -- --replay "${RARGS}" && [ -s "${D}.md" ] && [ -n "$(after "${RARGS}" --host)" ] && [ -n "$(after "${RARGS}" --date)" ]; then
  ok "launch: the record carries the stripped id, the stage's tables and the commit, no replay"
else
  failed "launch: record argv"; cat "${RARGS}" 2>/dev/null
fi
call again "${L_ENV[@]}" DRY=0 "${LAUNCH[@]}"
if [ "${CALL_RC}" != 0 ] && grep -q "exists; records are append-only" "${T}/again.err" && [ ! -e "${KARGS}" ]; then
  ok "launch: a second launch of the same run directory is refused (append-only), klt not called"
else failed "launch: second launch rc=${CALL_RC}: $(cat "${T}/again.err")"; fi

# A grid stage under a dirty stamp: summary tables, stage 1, the -dirty commit read back from the name.
D1="${REC}/20261201-012346-beef123-dirty-stage1"
call grid ID=20261201-012346-beef123-dirty REC_DIR="${REC}" MODELS="${R}/models" PDK_ROOT="${R}/pdk" DRY=0 \
    klt_corner_launch stage1 "${R}/sim/x/body.cir" "${R}/sim/x/request-debug.json" '\.include \.\./\.\./design/netlist/cp\.spice' "${R}/design/netlist/cp.spice"
if [ "${CALL_RC}" = 0 ] && [ "$(after "${RARGS}" --id)" = 20261201-012346-beef123-dirty ] && [ "$(after "${RARGS}" --stage)" = 1 ] \
  && [ "$(after "${RARGS}" --tables)" = summary ] && [ "$(after "${RARGS}" --commit)" = beef123-dirty ] && [ -s "${D1}.md" ]; then
  ok "launch stage1: summary tables, stage 1, the -dirty commit from the name"
else
  failed "launch stage1 rc=${CALL_RC}"; cat "${T}/grid.out" "${T}/grid.err" "${RARGS}" 2>/dev/null
fi

# A batch launch that brings no report home is reported, never run locally, with the recovery hints.
call noreport "${L_ENV[@]}" ID=20261201-012347-cafe123 DRY=0 STUB_KLT=noreport "${LAUNCH[@]}"
if [ "${CALL_RC}" = 1 ] && grep -q "klt sim produced no report (rc=1); see sim/x/records/20261201-012347-cafe123-debug/klt-stderr.txt" "${T}/noreport.err" \
  && grep -q "batch failure reported, NOT run locally" "${T}/noreport.err" \
  && grep -qF "resume sim/x/records/20261201-012347-cafe123-debug; a job still running -> " "${T}/noreport.err" \
  && grep -qF "attach sim/x/records/20261201-012347-cafe123-debug <job id>" "${T}/noreport.err" && [ ! -e "${REC}/20261201-012347-cafe123-debug.md" ]; then
  ok "launch batch: a missing report fails naming klt-stderr.txt, with the resume and attach hints, no record"
else failed "launch batch no-report rc=${CALL_RC}"; cat "${T}/noreport.err"; fi
# A local backend does not wait for capacity, and its failure names no fleet recovery.
call local ID=20261201-012348-cafe123 REC_DIR="${REC}" MODELS="${R}/models" PDK_ROOT="${R}/pdk" DRY=0 STUB_KLT=noreport KLT_BACKEND=local \
    klt_corner_launch debug "${R}/sim/x/body.cir" "${R}/sim/x/request-debug.json" '\.include \.\./\.\./design/netlist/cp\.spice' "${R}/design/netlist/cp.spice"
D2="${REC}/20261201-012348-cafe123-debug"
if [ "${CALL_RC}" = 1 ] && ! grep -qx -- --wait-for-capacity "${KARGS}" && [ "$(after "${KARGS}" --backend)" = local ] \
  && [ -s "${D2}/klt-stderr.txt" ] && grep -q "batch_no_capacity" "${D2}/klt-stderr.txt" && ! grep -q "resume" "${T}/local.err" && [ ! -e "${D2}.md" ]; then
  ok "launch local: no capacity wait; a missing report fails with no fleet hint, no record"
else failed "launch local rc=${CALL_RC}"; cat "${T}/local.out" "${T}/local.err" "${KARGS}" 2>/dev/null; fi

# The staging guards: an include the body no longer holds, and a section the library does not define, both before klt.
call unanchored ID=20261201-012349-abcd123 REC_DIR="${REC}" MODELS="${R}/models" PDK_ROOT="${R}/pdk" DRY=0 \
    klt_corner_launch debug "${R}/sim/x/body-one.cir" "${R}/sim/x/request-debug.json" \
    '\.include \.\./\.\./\.fetched/sg13g2-pll/design/netlist/pfd\.spice' "${R}/.fetched/sg13g2-pll/design/netlist/pfd.spice" \
    '\.include \.\./\.\./design/netlist/cp\.spice' "${R}/design/netlist/cp.spice"
if [ "${CALL_RC}" != 0 ] && grep -q "could not re-anchor the body's pfd.spice include" "${T}/unanchored.err" && [ ! -e "${KARGS}" ]; then
  ok "launch: a body that lost an include is refused before anything is submitted"
else failed "launch unanchored rc=${CALL_RC}: $(cat "${T}/unanchored.err")"; fi
call badsection ID=20261201-012350-abcd234 REC_DIR="${REC}" MODELS="${R}/models" PDK_ROOT="${R}/pdk" DRY=0 \
    klt_corner_launch debug "${R}/sim/x/body.cir" "${R}/sim/x/request-bad.json" '\.include \.\./\.\./design/netlist/cp\.spice' "${R}/design/netlist/cp.spice"
if [ "${CALL_RC}" != 0 ] && grep -qF "cornerMOShv.lib defines no section 'tt'" "${T}/badsection.err" && [ ! -e "${KARGS}" ]; then
  ok "launch: a request naming an undefined .lib section is refused before klt is called"
else failed "launch bad section rc=${CALL_RC}: $(cat "${T}/badsection.err")"; fi

# ---- attach / resume / report, from run directories built like the launch above leaves them
A="${REC}/20261201-020000-abc1234-debug"; mkdir -p "${A}"; cp "${D}/request.json" "${A}/"
call attach klt_corner_attach "${A}" job-42
if [ "${CALL_RC}" = 0 ] && [ "$(sed -n 1p "${KARGS}")" = sim ] && [ "$(sed -n 2p "${KARGS}")" = "${A}/request.json" ] && [ "$(after "${KARGS}" --attach)" = job-42 ] \
  && [ "$(after "${KARGS}" --backend)" = batch ] && ! grep -qx -- --wait-for-capacity "${KARGS}" && ! grep -qx -- --resume "${KARGS}" \
  && [ "$(after "${KARGS}" --report-out)" = "${A}/report.json.gz" ] && [ -s "${A}/report.json.gz" ] \
  && [ "$(after "${RARGS}" --id)" = 20261201-020000-abc1234 ] && [ "$(after "${RARGS}" --stage)" = debug ] && [ "$(after "${RARGS}" --tables)" = full ] \
  && [ "$(after "${RARGS}" --commit)" = abc1234 ] && ! grep -qx -- --replay "${RARGS}" && [ -s "${A}.md" ]; then
  ok "attach: klt sim --attach on batch, the record under the run directory's own commit"
else
  failed "attach rc=${CALL_RC}"; cat "${T}/attach.out" "${T}/attach.err" "${KARGS}" "${RARGS}" 2>/dev/null
fi
call attachagain klt_corner_attach "${A}" job-42
if [ "${CALL_RC}" != 0 ] && grep -qF "already holds a report; use: ${T}/call.sh report ${A}" "${T}/attachagain.err" && [ ! -e "${KARGS}" ]; then
  ok "attach: a run directory that already holds a report points at report, klt not called"
else failed "attach twice rc=${CALL_RC}: $(cat "${T}/attachagain.err")"; fi
B="${REC}/20261201-020001-abc1234-debug"; mkdir -p "${B}"; cp "${D}/request.json" "${B}/"
call attachnone STUB_KLT=noreport klt_corner_attach "${B}" job-43
if [ "${CALL_RC}" != 0 ] && grep -qF "klt sim --attach job-43 collected no report (rc=1); see ${B}/klt-stderr.txt" "${T}/attachnone.err" && [ ! -e "${B}.md" ]; then
  ok "attach: nothing collected is an error, no record"
else failed "attach none rc=${CALL_RC}: $(cat "${T}/attachnone.err")"; fi
mkdir -p "${T}/empty"
call attachbare klt_corner_attach "${T}/empty" job-44
if [ "${CALL_RC}" != 0 ] && grep -qF "${T}/empty holds no request.json" "${T}/attachbare.err"; then ok "attach: a directory without request.json is refused"
else failed "attach bare rc=${CALL_RC}: $(cat "${T}/attachbare.err")"; fi

U="${REC}/20261201-020002-abc1234-stage1"; mkdir -p "${U}/out"; cp "${D}/request.json" "${U}/"; echo '{}' > "${U}/out/batch-shards.json"
call resume klt_corner_resume "${U}"
if [ "${CALL_RC}" = 0 ] && grep -qx -- --resume "${KARGS}" && [ "$(after "${KARGS}" --wait-for-capacity)" = 600 ] && [ "$(after "${KARGS}" --backend)" = batch ] \
  && ! grep -qx -- --attach "${KARGS}" && grep -q "klt sim --resume exit 0; run dir sim/x/records/20261201-020002-abc1234-stage1" "${T}/resume.out" \
  && [ "$(after "${RARGS}" --id)" = 20261201-020002-abc1234 ] && [ "$(after "${RARGS}" --stage)" = 1 ] && [ "$(after "${RARGS}" --tables)" = summary ] \
  && [ "$(after "${RARGS}" --commit)" = abc1234 ] && [ -s "${U}.md" ]; then
  ok "resume: klt sim --resume waits for capacity, the record under the run directory's own commit"
else
  failed "resume rc=${CALL_RC}"; cat "${T}/resume.out" "${T}/resume.err" "${KARGS}" "${RARGS}" 2>/dev/null
fi
V="${REC}/20261201-020003-abc1234-stage1"; mkdir -p "${V}"; cp "${D}/request.json" "${V}/"
call resumenone klt_corner_resume "${V}"
if [ "${CALL_RC}" != 0 ] && grep -qF "holds neither a shard map nor a report: nothing to resume from" "${T}/resumenone.err" && [ ! -e "${KARGS}" ]; then
  ok "resume: nothing to resume from is refused before klt is called"
else failed "resume none rc=${CALL_RC}: $(cat "${T}/resumenone.err")"; fi

rm -f "${R}/scripts/lib-pdk.sh"   # report must not need the PDK even to be located
P="${REC}/20261201-020004-abc1234-debug"; mkdir -p "${P}"; cp "${D}/request.json" "${P}/"; printf '{"status": "pass"}\n' > "${P}/report.json.gz"
call report klt_corner_report "${P}"
if [ "${CALL_RC}" = 0 ] && grep -qx -- --replay "${RARGS}" && ! grep -qx -- --commit "${RARGS}" && [ "$(after "${RARGS}" --id)" = 20261201-020004-abc1234 ] \
  && [ "$(after "${RARGS}" --stage)" = debug ] && [ "$(after "${RARGS}" --tables)" = full ] && [ "$(after "${RARGS}" --dir-rel)" = sim/x/records/20261201-020004-abc1234-debug ] \
  && [ -s "${P}.md" ] && [ ! -e "${KARGS}" ]; then
  ok "report: --replay with no commit, the stripped id and the debug run's full tables, no klt, no PDK"
else
  failed "report rc=${CALL_RC}"; cat "${T}/report.out" "${T}/report.err" "${RARGS}" 2>/dev/null
fi
Q="${REC}/20261201-020005-abc1234-debug"; mkdir -p "${Q}"; cp "${D}/request.json" "${Q}/"
call reportbare klt_corner_report "${Q}"
if [ "${CALL_RC}" != 0 ] && grep -qF "is not a stub bench run directory (no report.json.gz / request.json)" "${T}/reportbare.err" && [ ! -e "${Q}.md" ]; then
  ok "report: a directory without its report is refused, no record"
else failed "report bare rc=${CALL_RC}: $(cat "${T}/reportbare.err")"; fi
X="${T}/x/not-a-run-dir"; mkdir -p "${X}"; cp "${D}/request.json" "${X}/"; printf '{"status": "pass"}\n' > "${X}/report.json.gz"
call reportbad klt_corner_report "${X}"
if [ "${CALL_RC}" != 0 ] && grep -qF "not a stub bench run directory name: not-a-run-dir" "${T}/reportbad.err" && [ ! -e "${X}.md" ]; then
  ok "report: a directory that is not a run directory's is refused, no record"
else failed "report bad name rc=${CALL_RC}: $(cat "${T}/reportbad.err")"; fi

# ---- the record tool's failure is the helper's, after the record is written
stub_record 1
call gradefail klt_corner_report "${P}"
if [ "${CALL_RC}" = 1 ] && grep -q "the replayed run does not pass the grader (record written if new)" "${T}/gradefail.err"; then
  ok "report: a failing grader is the exit status"
else failed "report grader fail rc=${CALL_RC}: $(cat "${T}/gradefail.err")"; fi
stub_pdk   # back for attach, which reaches the fleet
rm -f "${A}/report.json.gz" "${A}.md"
call attachfail klt_corner_attach "${A}" job-45
if [ "${CALL_RC}" = 1 ] && [ -s "${A}.md" ]; then ok "attach: the record tool's failure is the exit status, after the record"
else failed "attach grader fail rc=${CALL_RC}"; fi

exit "${bad}"
