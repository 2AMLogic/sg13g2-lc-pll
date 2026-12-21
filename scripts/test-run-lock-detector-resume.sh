#!/usr/bin/env bash
# PDK-free test for the batch path of scripts/run-lock-detector.sh (grid1|grid2 and resume), against a stub `klt`
# on PATH in a mktemp -d scratch repo: no PDK, ngspice, fleet or network (issue #548). The stub logs its argv and
# brings home whatever the test hands it, so the recovery path runs end to end on the committed stage-1 grid's own
# reports: its partial first-attempt report for a first submission, its complete report for --resume.
#   scripts/test-run-lock-detector-resume.sh
#  1. grid2 --dry-run validates the request only: no backend, no submit, no report, no record.
#  2. The grid submit carries --format json --report-out <dir>/report.json and --wait-for-capacity (LD_WAIT overrides
#     the default 600); a submission that brings a partial report home fails naming `$0 resume <dir>`, never a
#     hand-assembled klt line, writes no record and never runs locally.
#  3. resume <dir>: klt sim <dir>/request.json --backend batch --resume --format json --report-out <dir>/report.json
#     --wait-for-capacity ... -o <dir>/out on the saved, untouched request; the partial first attempt kept as
#     report-first-attempt.json.gz; every attempt in klt-stderr.txt; then the stage record as a complete grid's
#     (lead paragraph and results identical to the archived record, run history quoting the first attempt, cell
#     digests from the completed report even when resuming a legacy deck after DR-009).
#  4. resume refuses a directory without request.json, one with neither a shard map nor a report, one whose record
#     exists (append-only), and one whose report is already complete (naming `report <dir>`, which then writes the
#     record with no resume), before klt is called; a resume that brings nothing home fails, writes no record and
#     never runs locally.
#  5. Every simulating mode first runs `design/netlist.sh --check lock_detector` (the committed derived netlist of
#     the DR-009 local source): when that fails, nothing is submitted and the refusal names design/netlist.sh.
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
bad=0
ok() { echo "ok   $*"; }
failed() { echo "FAIL $*"; bad=1; }

# Fixtures: the newest complete stage-1 archive that kept its first-attempt report.
FIX=""
for g in "${SRC}/sim/lock-detector/records/"*-grid1; do
  if [ -d "${g}" ] && [ -f "${g}/report.json" ] && [ -f "${g}/report-first-attempt.json.gz" ] && [ -f "${g}.md" ]; then FIX="${g}"; fi
done
[ -n "${FIX}" ] || { echo "test-run-lock-detector-resume: no stage-1 archive with a first-attempt report under sim/lock-detector/records" >&2; exit 1; }
FIRST="${T}/first-attempt.json"; zcat "${FIX}/report-first-attempt.json.gz" > "${FIRST}"
FULL="${FIX}/report.json"
FIRST_NUMS="$(jq -r '"returned \(.passed) of \(.corner_count) corners"' "${FIRST}")"
FULL_NUMS="$(jq -r '"\(.passed) of \(.corner_count)"' "${FULL}")"

# A scratch repo holding the driver and what it sources, plus stubs for what it would need an installation for:
# lib-pdk.sh (a PDK root and model path, no pin check, no ngspice), fetch-pll.sh (no network), the pinned cells the
# record hashes, the pin file, and a git commit for the record stamp.
R="${T}/r"; mkdir -p "${R}/scripts" "${R}/bin" "${R}/design/netlist" "${R}/sim/lock-detector" "${R}/pdk" "${R}/.fetched/sg13g2-pll/design/netlist"
cp "${SRC}/scripts/run-lock-detector.sh" "${SRC}/scripts/lib-record.sh" "${SRC}/scripts/ld_tool.py" "${R}/scripts/"
cp "${SRC}/sim/corner_set.py" "${R}/sim/"; cp "${SRC}/sim/lock-detector/method.md" "${R}/sim/lock-detector/"
cat > "${R}/scripts/lib-pdk.sh" <<'EOF'
PDK_ROOT="${ROOT}/pdk"
MODELS="${PDK_ROOT}/ihp-sg13g2/libs.tech/ngspice/models"
# Grid submissions write the body directly into the request directory. Resume uses
# the saved request. Make any attempt to write nominal scratch files fail visibly.
mkdir "${WORK}/body.spice" "${WORK}/meas.txt"
EOF
printf '#!/usr/bin/env bash\nexit 0\n' > "${R}/scripts/fetch-pll.sh"; chmod +x "${R}/scripts/fetch-pll.sh"
: > "${R}/.fetched/sg13g2-pll/design/netlist/pfd.spice"
cp "${SRC}/design/netlist/lock_detector.spice" "${R}/design/netlist/lock_detector.spice"
# stub design/netlist.sh: logs its argv to $STUB_NETLIST_LOG, exits $STUB_NETLIST_RC (default 0)
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$@" > "${STUB_NETLIST_LOG:-/dev/null}"\nexit "${STUB_NETLIST_RC:-0}"\n' > "${R}/design/netlist.sh"; chmod +x "${R}/design/netlist.sh"
jq -n '{imports: [{from: "2AMLogic/sg13g2-pll", commit: "stub-pin"}]}' > "${R}/reuse.lock.json"
# stub klt: --version (for the record's provenance; not logged); `klt sim` logs its argv, one argument per line, to
# $STUB_KLT_LOG, answers --dry-run, and otherwise copies $STUB_REPORT to --report-out with $STUB_STDERR on stderr and
# exit $STUB_RC -- or, with STUB_REPORT empty, brings nothing home and fails.
cat > "${R}/bin/klt" <<'EOF'
#!/usr/bin/env bash
[ "${1:-}" = --version ] && { echo "klt-stub 0.0.0"; exit 0; }
printf '%s\n' "$@" > "${STUB_KLT_LOG}"
report=""; prev=""
for a in "$@"; do
  if [ -n "${prev}" ]; then report="${a}"; prev=""; continue; fi
  [ "${a}" = --report-out ] && prev=1
done
case " $* " in *" --dry-run "*) printf '{"status": "valid", "unit_count": 45, "backend": "batch"}\n'; exit 0 ;; esac
[ -n "${STUB_REPORT:-}" ] || { echo "klt sim: batch_no_capacity: the fleet is full" >&2; exit 1; }
cp "${STUB_REPORT}" "${report}"; echo "${STUB_STDERR}" >&2; exit "${STUB_RC}"
EOF
chmod +x "${R}/bin/klt"
git -C "${R}" init -q; git -C "${R}" config user.email t@t; git -C "${R}" config user.name t; git -C "${R}" add -A; git -C "${R}" commit -qm init

KARGS="${R}/klt-args.txt"
NARGS="${R}/netlist-args.txt"
# run <name> [VAR=VALUE ...] <driver args...> -> RUN_RC; stdout and stderr under ${T}/<name>.{out,err}. The stub's
# argv log starts empty, so "klt sim was not called" is "no klt-args.txt".
run() {
  local name="$1"; shift
  local -a envs=()
  while [ $# -gt 0 ] && [[ "$1" == *=* ]]; do envs+=("$1"); shift; done
  rm -f "${KARGS}" "${NARGS}"
  env PATH="${R}/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 STUB_KLT_LOG="${KARGS}" STUB_NETLIST_LOG="${NARGS}" ${envs[@]+"${envs[@]}"} \
    bash "${R}/scripts/run-lock-detector.sh" "$@" > "${T}/${name}.out" 2> "${T}/${name}.err"
  RUN_RC=$?
}
after() { grep -A1 -Fx -- "$2" "$1" 2>/dev/null | sed -n '2p'; }   # after <argv log> <flag> -> the value following <flag>
# grid_args <dir> <wait> <resume: yes|no> -> true when the klt sim argv is the batch path's: the saved request on the
# batch backend, a JSON report at <dir>/report.json, --wait-for-capacity <wait> and <dir>/out, no --dry-run, and
# --resume exactly when <resume> is yes; false (quietly) when klt was not called.
grid_args() {
  [ -s "${KARGS}" ] || return 1
  local d="$1" want_wait="$2"
  [ "$(sed -n 1p "${KARGS}")" = sim ] && [ "$(sed -n 2p "${KARGS}")" = "${d}/request.json" ] \
    && [ "$(after "${KARGS}" --backend)" = batch ] && [ "$(after "${KARGS}" --format)" = json ] \
    && [ "$(after "${KARGS}" --report-out)" = "${d}/report.json" ] && [ "$(after "${KARGS}" -o)" = "${d}/out" ] \
    && [ "$(after "${KARGS}" --wait-for-capacity)" = "${want_wait}" ] && ! grep -qx -- --dry-run "${KARGS}" || return 1
  if [ "$3" = yes ]; then
    grep -qx -- --resume "${KARGS}"
  else
    ! grep -qx -- --resume "${KARGS}" && [ -s "${d}/body.spice" ] && jq -e '.netlist == "body.spice"' "${d}/request.json" >/dev/null
  fi
}
SUBMIT_STDERR="klt sim: 1 of 9 batch job(s) were submitted but never launched; rerun with --resume and the same outdir"

# ---- usage names the mode
run usage
if [ "${RUN_RC}" != 0 ] && grep -qF "usage: ${R}/scripts/run-lock-detector.sh nominal|closed|grid1|grid2 [--dry-run] | resume <grid dir> | report <grid dir>" "${T}/usage.err"; then
  ok "usage names resume <grid dir>"
else failed "usage rc=${RUN_RC}: $(cat "${T}/usage.err")"; fi

# ---- 1. --dry-run: the request validated, nothing submitted (its own record directory, outside the stamp pathspec: the
# run id has second resolution, and a later grid2 below must not land in the same directory)
run dry RECORD_DIR="${R}/dry-records" grid2 --dry-run
DRYDIR=""; for g in "${R}/dry-records/"*-grid2; do [ -d "${g}" ] && DRYDIR="${g}"; done
if [ "${RUN_RC}" = 0 ] && [ -n "${DRYDIR}" ] && [ "$(sed -n 1p "${KARGS}")" = sim ] && [ "$(sed -n 2p "${KARGS}")" = "${DRYDIR}/request.json" ] \
  && [ "$(sed -n 3p "${KARGS}")" = --dry-run ] && [ "$(wc -l < "${KARGS}")" = 3 ] && grep -q '"status": "valid"' "${T}/dry.out" \
  && [ ! -e "${DRYDIR}/report.json" ] && [ ! -e "${DRYDIR}.md" ] && [ ! -e "${DRYDIR}/klt-stderr.txt" ]; then
  ok "grid2 --dry-run: klt sim --dry-run on the request alone; no backend, no report, no record"
else failed "grid2 --dry-run rc=${RUN_RC}"; cat "${T}/dry.out" "${T}/dry.err" "${KARGS}" 2>/dev/null; fi

# ---- 2. the submit: a first submission that brings a partial report home
run submit LD_WAIT=900 STUB_REPORT="${FIRST}" STUB_RC=1 STUB_STDERR="${SUBMIT_STDERR}" grid1
B_REL="$(sed -n 's/^klt sim exit [0-9]*; request and report under //p' "${T}/submit.out" | head -1)"; B="${R}/${B_REL}"
if [ "${RUN_RC}" = 1 ] && [ -n "${B_REL}" ] && [ -d "${B}" ] && grid_args "${B}" 900 no \
  && cmp -s "${FIRST}" "${B}/report.json" && grep -qF "${SUBMIT_STDERR}" "${B}/klt-stderr.txt" \
  && grep -qF "run-lock-detector: batch submit/run failed (rc=1); NOT falling back to local. See ${B_REL}/klt-stderr.txt; if it reports shards never launched, rerun with: ${R}/scripts/run-lock-detector.sh resume ${B_REL}" "${T}/submit.err" \
  && ! grep -q "rerun with: klt sim" "${T}/submit.err" && [ ! -e "${B}.md" ]; then
  ok "grid1 submit: batch backend, JSON report at <dir>/report.json, --wait-for-capacity LD_WAIT=900; a partial report fails naming resume, no record, not run locally"
else
  failed "grid1 submit rc=${RUN_RC}"; cat "${T}/submit.out" "${T}/submit.err" "${KARGS}" 2>/dev/null
fi
REQ_SHA="$(sha256sum "${B}/request.json" | cut -d' ' -f1)"

# ---- 3. resume: the saved request re-run with --resume, the first attempt kept, the stage record written
run resume STUB_REPORT="${FULL}" STUB_RC=0 STUB_STDERR="klt sim: stub resumed" resume "${B}"
if [ "${RUN_RC}" = 0 ] && grid_args "${B}" 600 yes && cmp -s "${FULL}" "${B}/report.json" \
  && [ "$(sha256sum "${B}/request.json" | cut -d' ' -f1)" = "${REQ_SHA}" ] && [ ! -e "${B}/report.json.gz" ] \
  && zcat "${B}/report-first-attempt.json.gz" | cmp -s - "${FIRST}" \
  && grep -qF "${SUBMIT_STDERR}" "${B}/klt-stderr.txt" && grep -qF "klt sim: stub resumed" "${B}/klt-stderr.txt" \
  && grep -qF "klt sim --resume exit 0; request and report under ${B_REL}" "${T}/resume.out"; then
  ok "resume: --backend batch --resume --format json --report-out <dir>/report.json --wait-for-capacity 600 -o <dir>/out; request untouched, first attempt kept, both attempts in klt-stderr.txt"
else
  failed "resume rc=${RUN_RC}"; cat "${T}/resume.out" "${T}/resume.err" "${KARGS}" 2>/dev/null; ls "${B}" 2>/dev/null
fi
# lead <record> -> the lead paragraph up to its request/report names (which name the run's own directory)
lead() { grep -F '**Simulated, not measured.**' "$1" | sed 's/; request `.*//'; }
B_ID="$(basename "${B}")"
if [ -f "${B}.md" ] && [ "$(lead "${FIX}.md")" = "$(lead "${B}.md")" ] \
  && grep -qF "request \`${B_ID}/request.json\`, report \`${B_ID}/report.json\`" "${B}.md" \
  && diff <(sed -n '/^## Results/,$p' "${FIX}.md") <(sed -n '/^## Results/,$p' "${B}.md") >/dev/null \
  && grep -qF "**Run history**: the first submission ${FIRST_NUMS}" "${B}.md" && grep -qF "completed with \`klt sim --backend batch --resume\`" "${B}.md" \
  && grep -q "^# lock-detector 50 MHz re-grade, C-grid stage 1: run " "${B}.md" && grep -qF "record: ${B_REL}.md" "${T}/resume.out"; then
  ok "resume: the stage record as a complete grid's (stage 1, its own request/report named, lead paragraph and results identical to the archived record, run history quoting the first attempt)"
else
  failed "resume: record missing or diverging from the archived one"; diff "${FIX}.md" "${B}.md" 2>&1 | head -20
fi

# Resume an actual pre-DR-009 request in the checkout with the corrected cell. Its completed report
# identifies the fetched cell, regardless of the current checkout's derived netlist.
LEGACY="${SRC}/sim/lock-detector/records/20261103-013402-7fb70bf-dirty-grid1"
L="${T}/legacy/$(basename "${LEGACY}")"; mkdir -p "${L}"
cp "${LEGACY}/request.json" "${LEGACY}/body.spice" "${L}/"
zcat "${LEGACY}/report-first-attempt.json.gz" > "${L}/report.json"
CURRENT_LD_SHA="$(sha256sum "${R}/design/netlist/lock_detector.spice" | cut -d' ' -f1)"
run legacy STUB_REPORT="${LEGACY}/report.json" STUB_RC=0 STUB_STDERR="klt sim: stub resumed" resume "${L}"
LEGACY_LD_SHA="$(jq -er '.environment.netlist_closure[] | select(.path == ".fetched/sg13g2-pll/design/netlist/lock_detector.spice") | .sha256' "${L}/report.json")"
LEGACY_PFD_SHA="$(jq -er '.environment.netlist_closure[] | select(.path == ".fetched/sg13g2-pll/design/netlist/pfd.spice") | .sha256' "${L}/report.json")"
if [ "${RUN_RC}" = 0 ] && grid_args "${L}" 600 yes && cmp -s "${LEGACY}/report.json" "${L}/report.json" \
  && cmp -s "${LEGACY}/body.spice" "${L}/body.spice" && cmp -s "${LEGACY}/request.json" "${L}/request.json" \
  && [ -n "${LEGACY_LD_SHA}" ] && [ "${CURRENT_LD_SHA}" != "${LEGACY_LD_SHA}" ] \
  && grep -qF "lock_detector.spice sha256 \`${LEGACY_LD_SHA}\`" "${L}.md" \
  && grep -qF "pfd.spice sha256 \`${LEGACY_PFD_SHA}\`" "${L}.md" \
  && ! grep -F '**Cells**' "${L}.md" | grep -Eq "${CURRENT_LD_SHA}|DR-009"; then
  ok "resume legacy grid: Cells digests from the completed report, saved deck and request untouched"
else
  failed "resume legacy grid: incorrect report provenance (rc=${RUN_RC})"; grep -F '**Cells**' "${L}.md" 2>/dev/null; cat "${T}/legacy.err"
fi

# ---- 4. refusals, each before klt is called
run again STUB_REPORT="${FULL}" STUB_RC=0 resume "${B}"
if [ "${RUN_RC}" != 0 ] && grep -qF "${B}.md exists; records are append-only" "${T}/again.err" && [ ! -e "${KARGS}" ] && cmp -s "${FULL}" "${B}/report.json"; then
  ok "resume: a grid whose record exists is refused (append-only), klt not called"
else failed "resume twice rc=${RUN_RC}: $(cat "${T}/again.err")"; fi
mkdir -p "${T}/empty"
run bare resume "${T}/empty"
if [ "${RUN_RC}" != 0 ] && grep -qF "${T}/empty holds no request.json" "${T}/bare.err" && [ ! -e "${KARGS}" ]; then
  ok "resume: a directory without request.json is refused"
else failed "resume without request.json rc=${RUN_RC}: $(cat "${T}/bare.err")"; fi
NOTHING="${T}/x/20261103-000000-abc1234-grid1"; mkdir -p "${NOTHING}"; cp "${B}/request.json" "${NOTHING}/"
run nothing resume "${NOTHING}"
if [ "${RUN_RC}" != 0 ] && grep -qF "${NOTHING} holds neither a shard map nor a report: nothing to resume from" "${T}/nothing.err" && [ ! -e "${KARGS}" ]; then
  ok "resume: nothing to resume from is refused"
else failed "resume nothing rc=${RUN_RC}: $(cat "${T}/nothing.err")"; fi

# A resume that brings nothing home: reported with the way back, no record, not run locally; the first attempt kept.
run submit2 STUB_REPORT="${FIRST}" STUB_RC=1 STUB_STDERR="${SUBMIT_STDERR}" grid2
G_REL="$(sed -n 's/^klt sim exit [0-9]*; request and report under //p' "${T}/submit2.out" | head -1)"; G="${R}/${G_REL}"
if [ "${RUN_RC}" = 1 ] && [ -n "${G_REL}" ] && grid_args "${G}" 600 no; then
  ok "grid2 submit: --wait-for-capacity defaults to 600"
else failed "grid2 submit rc=${RUN_RC}"; cat "${T}/submit2.out" "${T}/submit2.err" "${KARGS}" 2>/dev/null; fi
run nohome STUB_REPORT= STUB_RC=1 resume "${G}"
if [ "${RUN_RC}" = 1 ] && grid_args "${G}" 600 yes && cmp -s "${FIRST}" "${G}/report.json" && [ ! -e "${G}.md" ] \
  && zcat "${G}/report-first-attempt.json.gz" | cmp -s - "${FIRST}" \
  && grep -qF "run-lock-detector: klt sim --resume failed (rc=1); NOT falling back to local. See ${G_REL}/klt-stderr.txt" "${T}/nohome.err" \
  && grep -qF "rerun with: ${R}/scripts/run-lock-detector.sh resume ${G_REL}" "${T}/nohome.err" && grep -q "batch_no_capacity" "${G}/klt-stderr.txt"; then
  ok "resume that brings nothing home: fails naming resume again, the first attempt kept, no record, not run locally"
else failed "resume no-home rc=${RUN_RC}"; cat "${T}/nohome.out" "${T}/nohome.err" "${KARGS}" 2>/dev/null; fi

# A resume entered through the shard map alone (the first client stopped before collecting, so no report.json): the
# record must not claim "complete on the first submission".
SM="${T}/y/20261103-000000-abc1234-grid1"; mkdir -p "${SM}/out"; cp "${B}/request.json" "${SM}/"
echo '{"shards": []}' > "${SM}/out/batch-shards.json"; echo "klt sim: client stopped before collection" > "${SM}/klt-stderr.txt"
run shardmap STUB_REPORT="${FULL}" STUB_RC=0 STUB_STDERR="klt sim: stub resumed" resume "${SM}"
if [ "${RUN_RC}" = 0 ] && grid_args "${SM}" 600 yes && cmp -s "${FULL}" "${SM}/report.json" && [ -f "${SM}.md" ] \
  && [ ! -e "${SM}/report-first-attempt.json.gz" ] \
  && grep -qF "**Run history**: the first submission left no report" "${SM}.md" \
  && grep -qF "completed with \`klt sim --backend batch --resume\`" "${SM}.md" \
  && ! grep -qF "complete on the first submission" "${SM}.md"; then
  ok "resume from a shard map alone: the record's run history says the first submission left no report, not 'complete on the first submission'"
else failed "resume shard-map-only rc=${RUN_RC}"; cat "${T}/shardmap.out" "${T}/shardmap.err" 2>/dev/null; grep -F "Run history" "${SM}.md" 2>/dev/null; fi

# A resume on a grid that is already complete: a saved request, the complete passing report and no record (the
# submission succeeded and the wrapper died before writing the record, so no failure hint named `report`). Refused
# with that command before klt is called or any resume evidence is written, the directory left as found; the
# indicated `report` then writes the record, its run history "complete on the first submission" as no earlier attempt
# was recorded. The refusal stands with a first-attempt archive already present (a resume that died before its record).
DONE="${T}/z/20261103-000000-abc1234-grid1"; mkdir -p "${DONE}"; cp "${B}/request.json" "${DONE}/"
cp "${FULL}" "${DONE}/report.json"; echo "klt sim: stub first submission" > "${DONE}/klt-stderr.txt"
DONE_REQ_SHA="$(sha256sum "${DONE}/request.json" | cut -d' ' -f1)"; DONE_REP_SHA="$(sha256sum "${DONE}/report.json" | cut -d' ' -f1)"
run complete STUB_REPORT="${FULL}" STUB_RC=0 STUB_STDERR="klt sim: stub resumed" resume "${DONE}"
if [ "${RUN_RC}" != 0 ] \
  && grep -qF "run-lock-detector: error: ${DONE}/report.json is already a complete passing report (${FULL_NUMS} corners): nothing to resume. Write the missing record offline with: ${R}/scripts/run-lock-detector.sh report ${DONE}" "${T}/complete.err" \
  && [ ! -e "${KARGS}" ] && [ "$(sha256sum "${DONE}/request.json" | cut -d' ' -f1)" = "${DONE_REQ_SHA}" ] && [ "$(sha256sum "${DONE}/report.json" | cut -d' ' -f1)" = "${DONE_REP_SHA}" ] \
  && [ ! -e "${DONE}/report-first-attempt.json.gz" ] && [ ! -e "${DONE}/resumed-without-report" ] && [ ! -e "${DONE}.md" ] \
  && cmp -s <(echo "klt sim: stub first submission") "${DONE}/klt-stderr.txt"; then
  ok "resume on a complete passing report: refused naming report <dir>, klt not called, request, report and stderr log as found, no archive, marker or record"
else failed "resume on a complete report rc=${RUN_RC}"; cat "${T}/complete.out" "${T}/complete.err" "${KARGS}" 2>/dev/null; ls "${DONE}"; fi
run complete-report report "${DONE}"
if [ "${RUN_RC}" = 0 ] && [ -f "${DONE}.md" ] && grep -qF "**Run history**: complete on the first submission (no partial report)." "${DONE}.md" \
  && grep -qF "record: ${DONE}.md" "${T}/complete-report.out" && [ ! -e "${KARGS}" ]; then
  ok "report on that directory: the record written with run history 'complete on the first submission'"
else failed "report on a complete report rc=${RUN_RC}"; cat "${T}/complete-report.out" "${T}/complete-report.err" 2>/dev/null; grep -F "Run history" "${DONE}.md" 2>/dev/null; fi
DONE2="${T}/w/20261103-000000-abc1234-grid1"; mkdir -p "${DONE2}"
cp "${B}/request.json" "${B}/report.json" "${B}/report-first-attempt.json.gz" "${B}/klt-stderr.txt" "${DONE2}/"
run complete-archive STUB_REPORT="${FULL}" STUB_RC=0 STUB_STDERR="klt sim: stub resumed" resume "${DONE2}"
if [ "${RUN_RC}" != 0 ] \
  && grep -qF "${DONE2}/report.json is already a complete passing report (${FULL_NUMS} corners): nothing to resume. Write the missing record offline with: ${R}/scripts/run-lock-detector.sh report ${DONE2}" "${T}/complete-archive.err" \
  && [ ! -e "${KARGS}" ] && zcat "${DONE2}/report-first-attempt.json.gz" | cmp -s - "${FIRST}" && cmp -s "${B}/klt-stderr.txt" "${DONE2}/klt-stderr.txt" && [ ! -e "${DONE2}.md" ]; then
  ok "resume on a complete report with a first-attempt archive already present: still refused, the archive and stderr log untouched"
else failed "resume on a complete report with an archive rc=${RUN_RC}"; cat "${T}/complete-archive.out" "${T}/complete-archive.err" "${KARGS}" 2>/dev/null; fi

# ---- 5. the derived lock_detector netlist is checked first: a failing check refuses before klt is called
netlist_checked() { [ -s "${NARGS}" ] && [ "$(sed -n 1p "${NARGS}")" = --check ] && [ "$(sed -n 2p "${NARGS}")" = lock_detector ] && [ "$(wc -l < "${NARGS}")" = 2 ]; }
if netlist_checked; then ok "every simulating mode runs design/netlist.sh --check lock_detector before anything else"
else failed "design/netlist.sh --check lock_detector was not called: $(cat "${NARGS}" 2>/dev/null | tr '\n' ' ')"; fi
run stale STUB_NETLIST_RC=1 STUB_REPORT="${FULL}" STUB_RC=0 grid1
if [ "${RUN_RC}" != 0 ] && grep -qF "design/netlist/lock_detector.spice is stale against design/lock_detector.sch" "${T}/stale.err" \
  && grep -qF "run design/netlist.sh" "${T}/stale.err" && [ ! -e "${KARGS}" ]; then
  ok "a stale or off-record lock_detector netlist: refused naming design/netlist.sh, klt not called"
else failed "stale netlist rc=${RUN_RC}"; cat "${T}/stale.out" "${T}/stale.err" "${KARGS}" 2>/dev/null; ls "${R}/sim/lock-detector/records/" 2>/dev/null; fi

# Nothing reached the committed records.
if [ -z "$(git -C "${SRC}" status --porcelain -- sim/lock-detector/records)" ]; then ok "sim/lock-detector/records untouched"
else failed "sim/lock-detector/records was written"; fi

exit "${bad}"
