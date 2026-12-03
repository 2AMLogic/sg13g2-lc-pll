#!/usr/bin/env bash
# Negative controls for the pump-noise bench (sim/pump-noise/pump_noise.py grader and converter, issue #253),
# in the manner of scripts/test-jitter-negative.sh. Every wrong input must make the grader (or the converter)
# exit non-zero AND name the check that tripped, so a pass cannot come from the wrong reason. Checks are
# ordered: the run itself must succeed first (a simulation that failed is not a caught fault), then the exit
# status, then the named check, then the refutes.
#
#   PUMP_NOISE_BACKEND=batch scripts/test-pump-noise-negative.sh     # default: the two wrong decks go to the fleet
#   PUMP_NOISE_BACKEND=local scripts/test-pump-noise-negative.sh     # only where the local ngspice loads psp103.osdi
#
# Case 1  wrong deck: UP/DN polarity reversed in the copy labelled 'UP only'        -> LEG_UP_LEVEL (+ RESIDUAL_CONSISTENT)
# Case 2  wrong deck: both legs dumped in the copy labelled 'both asserted'         -> BOTH_STATE_LIVE, and the DC checks
#          alone do not see it (the residual of a dumped copy is as small as a balanced one's)
# Case 3  calibration with the wrong units (every reading squared, as `set sqrnoise` would) -> CALIBRATION_UNITS
# Case 4  calibration at the wrong temperature (the corner relabelled 125 C)        -> CALIBRATION_TEMPERATURE
# Case 5  no I_eff / duration record for the corner                                -> the converter reports it MISSING, never 0
#         (write nothing)
# Cases 3-5 need no simulator: they run on the committed debug record's report (PUMP_NOISE_REPORT overrides).
# Scratch lives under mktemp -d; nothing is written into sim/pump-noise/records. Needs klt, jq, python3 and
# (cases 1-2) the pinned PDK at PDK_ROOT.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "# scripts/test-pump-noise-negative.sh, $(date -u +%Y-%m-%dT%H:%M:%SZ), commit $(git -C "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" rev-parse --short=7 HEAD)$(git -C "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" status --porcelain -- design sim scripts reuse.lock.json ':(exclude)sim/*/records/*' ':(exclude)sim/*/negative-control-*' | grep -q . && echo -dirty || true), wrong decks on backend ${PUMP_NOISE_BACKEND:-batch}"
die() { echo "test-pump-noise-negative: error: $*" >&2; exit 1; }
command -v klt >/dev/null || die "klt not found"
command -v jq >/dev/null || die "jq is required"
PY="${PYTHON:-python3}"
BACKEND="${PUMP_NOISE_BACKEND:-batch}"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
TOOL=("${PY}" -I "${ROOT}/sim/pump-noise/pump_noise.py")

# run_wrong_deck <case label> <fault> -> prints the grader output; fails the script unless klt sim ran to a report.
run_wrong_deck() {
  local label="$1" fault="$2" D="${T}/${2}" rc
  "${PY}" -I "${ROOT}/sim/pump-noise/gen_requests.py" --negative "${fault}" --out-dir "${D}" >/dev/null \
    || die "gen_requests.py wrote no negative body for ${fault}"
  [ -f "${D}/body.cir" ] && [ -f "${D}/request.json" ] || die "no negative body / request for ${fault}"
  grep -q 'NEGATIVE CONTROL' "${D}/request.json" || die "the negative request for ${fault} is not labelled as one"
  export PDK_ROOT="${PDK_ROOT:-${HOME}/share/pdk}"
  local args=("${D}/request.json" --backend "${BACKEND}" --format json --report-out "${D}/report.json.gz" -o "${D}/out")
  [ "${BACKEND}" = batch ] && args+=(--wait-for-capacity 600)
  klt sim "${args[@]}" >/dev/null 2>"${D}/klt-stderr.txt"; rc=$?
  [ -s "${D}/report.json.gz" ] || { echo "FAIL: ${label}: klt sim produced no report (rc=${rc}, backend ${BACKEND}); the wrong deck did not run, so nothing was caught"; tail -5 "${D}/klt-stderr.txt"; exit 1; }
  echo "      (wrong deck run on ${BACKEND}: fleet job $(zcat "${D}/report.json.gz" | jq -r '.environment.remote.job_id // "n/a"'), klt status $(zcat "${D}/report.json.gz" | jq -r '.status'))"
  "${TOOL[@]}" grade --report "${D}/report.json.gz" --request "${D}/request.json" 2>&1
}

# expect_fail <label> <grader output> <rc> <code that must be named> [codes that must NOT be named...]
expect_fail() {
  local label="$1" out="$2" rc="$3" want="$4"; shift 4
  [ "${rc}" != 0 ] || { echo "FAIL: ${label}: the grader passed"; echo "${out}"; exit 1; }
  grep -q -- "${want}" <<<"${out}" || { echo "FAIL: ${label}: the grader exited ${rc} but did not name ${want}"; echo "${out}"; exit 1; }
  local code
  for code in "$@"; do
    grep -q -- "${code}" <<<"${out}" && { echo "FAIL: ${label}: tripped ${code}, which belongs to another fault (pass for the wrong reason)"; echo "${out}"; exit 1; }
  done
  echo "PASS: ${label}: the grader names ${want}"
  grep -- '^      (wrong deck run' <<<"${out}" || true
}

# ---- Case 1: UP/DN polarity reversed in the 'UP only' copy
out="$(run_wrong_deck "case 1, polarity reversed" polarity)"; rc=$?
expect_fail "case 1, UP/DN polarity reversed in the 'UP only' copy" "${out}" "${rc}" LEG_UP_LEVEL CALIBRATION_UNITS CALIBRATION_TEMPERATURE CALIBRATION_MISMATCH CORNER_ERROR BOTH_STATE_LIVE
grep -q 'RESIDUAL_CONSISTENT' <<<"${out}" && echo "      (it also trips RESIDUAL_CONSISTENT, as it must: the both-asserted net no longer equals the single-leg sum)"

# ---- Case 2: both legs dumped in the 'both asserted' copy
out="$(run_wrong_deck "case 2, both-asserted copy dumped" dumped)"; rc=$?
expect_fail "case 2, both legs dumped in the 'both asserted' copy" "${out}" "${rc}" BOTH_STATE_LIVE LEG_UP_LEVEL LEG_DN_LEVEL OFF_STATE_DUMPED RESIDUAL_CONSISTENT CALIBRATION_UNITS CALIBRATION_TEMPERATURE CALIBRATION_MISMATCH CORNER_ERROR
echo "      (the DC checks pass on it: a residual that is merely small does not establish the steering state; the spectrum does)"

# ---- Cases 3-5: the committed debug record's report
REPORT="${PUMP_NOISE_REPORT:-$(ls -1 "${ROOT}"/sim/pump-noise/records/*-debug/report.json.gz 2>/dev/null | tail -1)}"
[ -n "${REPORT}" ] && [ -f "${REPORT}" ] || die "no committed debug report under sim/pump-noise/records/*-debug/ (set PUMP_NOISE_REPORT)"
CORNER="$(jq -r '.corners[0].corner_id' <(zcat "${REPORT}"))"
out="$("${TOOL[@]}" grade --report "${REPORT}" 2>&1)"; rc=$?
[ "${rc}" = 0 ] || { echo "FAIL: the committed debug report itself does not pass the grader (rc=${rc}); the controls below prove nothing"; echo "${out}"; exit 1; }

# Case 3: every calibration reading squared
zcat "${REPORT}" | jq -c '.corners[].measurements |= map(if (.name | startswith("cal_n")) then .value = (.value * .value) else . end)' | gzip > "${T}/units.json.gz"
out="$("${TOOL[@]}" grade --report "${T}/units.json.gz" 2>&1)"; rc=$?
expect_fail "case 3, calibration with the wrong units (readings squared)" "${out}" "${rc}" CALIBRATION_UNITS CALIBRATION_TEMPERATURE LEG_UP_LEVEL BOTH_STATE_LIVE

# Case 4: the corner relabelled 125 C with 27 C readings
zcat "${REPORT}" | jq -c '.corners[].temperature_c = 125' | gzip > "${T}/temp.json.gz"
out="$("${TOOL[@]}" grade --report "${T}/temp.json.gz" 2>&1)"; rc=$?
expect_fail "case 4, calibration at the wrong temperature (corner relabelled 125 C)" "${out}" "${rc}" CALIBRATION_TEMPERATURE CALIBRATION_UNITS LEG_UP_LEVEL BOTH_STATE_LIVE

# Case 5: no I_eff / duration record for the corner -> missing, never 0; nothing written
jq -n --arg other "not-the-corner" '{t_ref_s: 20e-9, corners: [{corner_id: $other, vctrl_v: 2.0,
      i_eff: {value_a: 183e-6, source: "scratch negative-control value, not a record"},
      durations: {both_s: 3e-10, up_s: 0.0, dn_s: 1e-10, off_s: 1.96e-8, source: "scratch negative-control value, not a record"}}]}' > "${T}/inputs.json"
rm -f "${T}/ni.json"
out="$("${TOOL[@]}" convert --report "${REPORT}" --inputs "${T}/inputs.json" --corner "${CORNER}" --bench-source "scratch" --out "${T}/ni.json" 2>&1)"; rc=$?
[ "${rc}" != 0 ] && grep -q 'MISSING, not 0' <<<"${out}" && [ ! -e "${T}/ni.json" ] \
  && echo "PASS: case 5, a corner with no I_eff / duration record is reported missing, never 0, and no input file is written" \
  || { echo "FAIL: case 5: rc=${rc}, output file written: $([ -e "${T}/ni.json" ] && echo yes || echo no)"; echo "${out}"; exit 1; }
echo "test-pump-noise-negative: all 5 controls caught for the named reason"
