#!/usr/bin/env bash
# Negative controls for scripts/run-jitter.sh. Needs numpy (PYTHON). Records go to a scratch dir, never to
# sim/jitter/records, and no input file is committed.
#   PYTHON=.venv/bin/python scripts/test-jitter-negative.sh
#
# Case 1 (broken filter): a throwaway copy of the loop filter with C2 = C1 (the shunt capacitor as large as
#   the series one: the loop loses its phase margin) must make the record say "MODEL GATE FAILED" in its
#   result line. With NOISE_INPUTS unset it must also write no <id>-noise-inputs.json, and must still name
#   who owes each of the three missing terms.
# Case 2 (in-band inputs stated, partial): with NOISE_INPUTS set to a scratch file outside the record dir,
#   supplying two of the three in-band terms, the record must name each supplied term, print its `source`
#   string and summary, state the file's sha256, and link a copy of the file written next to it; the third
#   term must still read as missing, attributed to what owes it alone (method T-div, #88, for the divider):
#   neither supplied term may be described as owed, so #252 and #253 must not appear. This is the check that
#   fails if a source is dropped from the record.
# Case 3 (in-band inputs stated, all three): the full-coverage branch must carry all three sources and must
#   not point at a "method block above" that the record does not contain.
# Case 4 (zero in-band terms): a NOISE_INPUTS file that parses but supplies no in-band term (the empty
#   object {}) must produce a record that still states the file's path, sha256 and copied link but makes no
#   promise of a listing below, and still names all three in-band terms as missing. Checks are ordered so a
#   failed run cannot be scored as a pass: exit status, then record and copy existence, then positive
#   checks, and the refute last.
# Case 5 (another operating point, #709): with LOOP_PARAMS set to a scratch file naming N = 50 and a 100 MHz
#   reference (the row 2 fallback at 5.0 GHz), the record must state those values and the source the file was
#   given where it used to type N = 100 and 50 MHz, state the file's sha256 and link the copy written next to
#   it, and still carry the row 5 gate failure (the committed filter was sized for N = 100). The default's
#   typed values must be gone from it.
# Case 6 (a refused operating point): a LOOP_PARAMS file with a field missing, or one that is not a finite
#   positive number, must stop the bench before any record is written and name the field.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
jq '.c2_f = .c1_f' "${ROOT}/sim/loop-model/loop-filter.json" > "${T}/bad-filter.json"
LOOP_FILTER="${T}/bad-filter.json" RECORD_DIR="${T}/rec" "${ROOT}/scripts/run-jitter.sh" >"${T}/log" 2>&1; rc=$?
[ "${rc}" = 0 ] || { echo "FAIL: bench did not run (rc=${rc})"; cat "${T}/log"; exit 1; }
rec="$(ls "${T}"/rec/*.md | head -1)"
if sed -n 3p "${rec}" | grep -q 'MODEL GATE FAILED'; then
  echo "PASS: the bench flags a loop filter that breaks the row 5 gate (C2 = C1)"
else
  echo "FAIL: the bench did not flag the broken filter"; sed -n 3p "${rec}" | cut -c1-300; exit 1
fi
if [ -z "$(ls "${T}"/rec/*-noise-inputs.json 2>/dev/null)" ]; then
  echo "PASS: with NOISE_INPUTS unset the run writes no -noise-inputs.json"
else
  echo "FAIL: a -noise-inputs.json was written for a run with no NOISE_INPUTS"; ls "${T}"/rec; exit 1
fi
if grep -qF -- 'R-REF-1 (DR-007 section 1, #252)' "${rec}" && grep -qF -- "#253's bench, #524's conversion" "${rec}" \
  && grep -qF -- 'method T-div (#88)' "${rec}"; then
  echo "PASS: with NOISE_INPUTS unset the record names who owes each of the three missing terms"
else
  echo "FAIL: the record does not name who owes each missing term"; sed -n 3p "${rec}" | cut -c1-600; exit 1
fi

# Cases 2 and 3 share these checks: `check <what> <literal that must be in the record under test>`.
fails=0
check() { grep -qF -- "$2" "${REC_UT}" || { echo "FAIL: $1 is not in the record"; fails=$((fails + 1)); }; }
refute() { grep -qF -- "$2" "${REC_UT}" && { echo "FAIL: $1 is still in the record"; fails=$((fails + 1)); }; }
copy_check() {  # the inputs file must sit next to the record, byte for byte
  [ -f "$2" ] && cmp -s "$1" "$2" && return 0
  echo "FAIL: the inputs file was not copied next to the record, or the copy differs"; fails=$((fails + 1))
}

# Case 2: two of the three in-band terms, from a file outside the record dir (the partial branch).
SRC_REF='scratch negative-control value, not a measurement: flat reference floor'
SRC_CP='scratch negative-control value, not a measurement: two-point PFD/CP table'
SRC_DIV='scratch negative-control value, not a measurement: flat divider/prescaler floor'
jq -n --arg sref "${SRC_REF}" --arg scp "${SRC_CP}" '{
  reference_x_N2: {ssb_dbc_per_hz: [[1000, -150.0]], source: $sref},
  pfd_cp_x_N2:    {ssb_dbc_per_hz: [[1000, -140.0], [10000000, -148.0]], source: $scp}
}' > "${T}/ni-partial.json"
NOISE_INPUTS="${T}/ni-partial.json" RECORD_DIR="${T}/rec2" "${ROOT}/scripts/run-jitter.sh" >"${T}/log2" 2>&1; rc=$?
[ "${rc}" = 0 ] || { echo "FAIL: bench did not run with a partial NOISE_INPUTS (rc=${rc})"; cat "${T}/log2"; exit 1; }
REC_UT="$(ls "${T}"/rec2/*.md | head -1)"
ID2="$(basename "${REC_UT}" .md)"
check "the supplied term reference_x_N2" 'reference_x_N2'
check "the supplied term pfd_cp_x_N2" 'pfd_cp_x_N2'
check "reference_x_N2's source string" "${SRC_REF}"
check "pfd_cp_x_N2's source string" "${SRC_CP}"
check "the summary of the flat reference input" 'flat floor at -150.0 dBc/Hz'
check "the summary of the two-point PFD/CP input" '2-point table over 1000-1e+07 Hz'
check "the sha256 of the inputs file" "$(sha256sum "${T}/ni-partial.json" | cut -d' ' -f1)"
check "a link to the copied inputs file" "(${ID2}-noise-inputs.json)"
check "the unsupplied divider_prescaler term, still named as missing" 'no input supplied: divider_prescaler'
check "the missing divider_prescaler term attributed to what owes it" '`divider_prescaler`: method N is withdrawn for it (DR-007 section 4); its term is method T-div (#88), not run'
refute "the supplied pfd_cp_x_N2 described as owed by #253" '#253'
refute "the supplied reference_x_N2 described as owed by #252" '#252'
refute "the fixed no-input sentence" 'Their inputs are owed by #252'
refute "the fixed method-N sentence" 'is owed and not run (#252, #253)'
copy_check "${T}/ni-partial.json" "${T}/rec2/${ID2}-noise-inputs.json"
if [ "${fails}" = 0 ]; then
  echo "PASS: a partial NOISE_INPUTS record states each supplied term with its source, and still names the missing one"
else
  echo "FAIL: ${fails} check(s) failed in case 2; record was:"; cat "${REC_UT}"; exit 1
fi

# Case 3: all three in-band terms, the branch whose result line claims full coverage.
jq -n --arg sref "${SRC_REF}" --arg scp "${SRC_CP}" --arg sdiv "${SRC_DIV}" '{
  reference_x_N2:    {ssb_dbc_per_hz: [[1000, -150.0]], source: $sref},
  pfd_cp_x_N2:       {ssb_dbc_per_hz: [[1000, -140.0], [10000000, -148.0]], source: $scp},
  divider_prescaler: {ssb_dbc_per_hz: [[1000, -145.0]], source: $sdiv}
}' > "${T}/ni-full.json"
NOISE_INPUTS="${T}/ni-full.json" RECORD_DIR="${T}/rec3" "${ROOT}/scripts/run-jitter.sh" >"${T}/log3" 2>&1; rc=$?
[ "${rc}" = 0 ] || { echo "FAIL: bench did not run with a full NOISE_INPUTS (rc=${rc})"; cat "${T}/log3"; exit 1; }
REC_UT="$(ls "${T}"/rec3/*.md | head -1)"
ID3="$(basename "${REC_UT}" .md)"
check "the full-coverage result line" 'All five spec section 4 terms have an input'
check "reference_x_N2's source string" "${SRC_REF}"
check "pfd_cp_x_N2's source string" "${SRC_CP}"
check "divider_prescaler's source string" "${SRC_DIV}"
check "the sha256 of the inputs file" "$(sha256sum "${T}/ni-full.json" | cut -d' ' -f1)"
check "a link to the copied inputs file" "(${ID3}-noise-inputs.json)"
refute "the dangling pointer at a method block the record does not contain" 'method block above'
copy_check "${T}/ni-full.json" "${T}/rec3/${ID3}-noise-inputs.json"
if [ "${fails}" = 0 ]; then
  echo "PASS: a full NOISE_INPUTS record states all three sources and points only at what it contains"
else
  echo "FAIL: ${fails} check(s) failed in case 3; record was:"; cat "${REC_UT}"; exit 1
fi

# Case 4: a NOISE_INPUTS that parses but supplies zero in-band terms: the record must state the file's
# provenance without promising a listing that does not exist, and must still name all three in-band terms
# as missing.
printf '%s' '{}' > "${T}/ni-empty.json"
NOISE_INPUTS="${T}/ni-empty.json" RECORD_DIR="${T}/rec4" "${ROOT}/scripts/run-jitter.sh" >"${T}/log4" 2>&1; rc=$?
[ "${rc}" = 0 ] || { echo "FAIL: bench did not run with an empty-object NOISE_INPUTS (rc=${rc})"; cat "${T}/log4"; exit 1; }
REC_UT="$(ls "${T}"/rec4/*.md | head -1)"
[ -s "${REC_UT}" ] || { echo "FAIL: no record file written in rec4"; ls "${T}"/rec4 2>/dev/null; cat "${T}/log4"; exit 1; }
ID4="$(basename "${REC_UT}" .md)"
copy_check "${T}/ni-empty.json" "${T}/rec4/${ID4}-noise-inputs.json"
check "the zero-term wording, with no dangling pointer" 'supplying none of the 3 in-band terms'
check "the sha256 of the inputs file" "$(sha256sum "${T}/ni-empty.json" | cut -d' ' -f1)"
check "a link to the copied inputs file" "(${ID4}-noise-inputs.json)"
check "all three in-band terms named as missing" 'no input supplied: reference_x_N2, pfd_cp_x_N2, divider_prescaler'
refute "the dangling promise of a listing below" 'each listed with its source below'
if [ "${fails}" = 0 ]; then
  echo "PASS: a zero-term NOISE_INPUTS record states its provenance without promising a listing that is not there"
else
  echo "FAIL: ${fails} check(s) failed in case 4; record was:"; cat "${REC_UT}"; exit 1
fi

# Case 5: the row 2 fallback operating point (N = 50, 100 MHz reference) from a scratch LOOP_PARAMS file.
SRC_FALLBACK='scratch negative-control value, not a spec citation: the 100 MHz reference at 5.0 GHz'
jq -n --arg s "${SRC_FALLBACK}" --arg x "scratch negative-control placeholder source" '{
  N: {value: 50, source: $s},
  f_ref_hz: {value: 100000000, source: $s},
  f_out_hz: {value: 5000000000, source: $s},
  f_c_target_hz: {value: 1000000, source: $x},
  f_c_band_hz: {value: [500000, 2000000], source: $x},
  pm_min_deg: {value: 45, source: $x},
  icp_design_a: {value: 0.0002, source: $x},
  icp_range_a: {value: [0.0001, 0.0004], source: $x},
  kvco_design_hz_per_v: {value: 480000000, source: $x},
  kvco_range_hz_per_v: {value: [381000000, 606000000], source: $x},
  kvco_grid_hz_per_v: {value: [381000000, 430000000, 480000000, 540000000, 606000000], source: $x},
  icp_grid_a: {value: [0.0001, 0.00015, 0.0002, 0.0003, 0.0004], source: $x}
}' > "${T}/params-fallback.json"
LOOP_PARAMS="${T}/params-fallback.json" RECORD_DIR="${T}/rec5" "${ROOT}/scripts/run-jitter.sh" >"${T}/log5" 2>&1; rc=$?
[ "${rc}" = 0 ] || { echo "FAIL: bench did not run with a LOOP_PARAMS file (rc=${rc})"; cat "${T}/log5"; exit 1; }
REC_UT="$(ls "${T}"/rec5/*.md | head -1)"
ID5="$(basename "${REC_UT}" .md)"
if sed -n 3p "${REC_UT}" | grep -q 'MODEL GATE FAILED'; then
  echo "PASS: at N = 50 the record carries the row 5 gate failure of the filter sized for N = 100"
else
  echo "FAIL: the record does not carry the gate failure at N = 50"; sed -n 3p "${REC_UT}" | cut -c1-300; exit 1
fi
fails=0
check "N = 50 as supplied" 'N = 50 ('
check "the 100 MHz reference as supplied" 'f_ref = 100 MHz ('
check "f_out at the fallback" 'f_out = 5 GHz ('
check "the source the fallback file was given" "${SRC_FALLBACK}"
check "the design point of the result line" 'I_cp 200 uA, N = 50); sigma_phi'
check "the design-point row of the table, evaluated at N = 50" '| 480 | 200 | 1.808 | 45.1 |'
check "the sha256 of the params file" "$(sha256sum "${T}/params-fallback.json" | cut -d' ' -f1)"
check "a link to the copied params file" "(${ID5}-loop-params.json)"
refute "the default's N = 100" 'N = 100'
refute "the default's 50 MHz reference" 'f_ref = 50 MHz'
copy_check "${T}/params-fallback.json" "${T}/rec5/${ID5}-loop-params.json"
if [ "${fails}" = 0 ]; then
  echo "PASS: a LOOP_PARAMS record states the operating point it was given, with its sources, not the default's"
else
  echo "FAIL: ${fails} check(s) failed in case 5; record was:"; cat "${REC_UT}"; exit 1
fi

# Case 6: a LOOP_PARAMS file the model refuses (a field missing; a value that is not a finite positive number).
jq 'del(.pm_min_deg)' "${T}/params-fallback.json" > "${T}/params-incomplete.json"
jq '.kvco_design_hz_per_v.value = 0' "${T}/params-fallback.json" > "${T}/params-zero.json"
for bad in incomplete:pm_min_deg zero:kvco_design_hz_per_v; do
  f="${bad%%:*}"; field="${bad##*:}"
  LOOP_PARAMS="${T}/params-${f}.json" RECORD_DIR="${T}/rec6-${f}" "${ROOT}/scripts/run-jitter.sh" >"${T}/log6-${f}" 2>&1; rc=$?
  [ "${rc}" != 0 ] || { echo "FAIL: the bench ran with a ${f} LOOP_PARAMS file"; cat "${T}/log6-${f}"; exit 1; }
  grep -q -- "${field}: " "${T}/log6-${f}" || { echo "FAIL: the refusal of the ${f} file does not name ${field}"; cat "${T}/log6-${f}"; exit 1; }
  # rec_dir has made the directory by then (before the model runs); it must hold no record.
  if [ -n "$(ls -A "${T}/rec6-${f}" 2>/dev/null)" ]; then
    echo "FAIL: files were written for a refused operating point (${f})"; ls -A "${T}/rec6-${f}"; exit 1
  fi
  article="a"; [ "${f}" = incomplete ] && article="an"
  echo "PASS: ${article} ${f} LOOP_PARAMS file is refused naming ${field}, before any record is written"
done
