#!/usr/bin/env bash
# Spec row 8 jitter bench, method L (spec section 4): runs the linear phase-domain model (sim/loop-model) at the
# design point and across the Kvco range, and writes a dated append-only record that carries every section 4
# method field next to the number. No ngspice, no PDK: method L is arithmetic. The method T transient-noise
# cross-check is NOT run here and the record says why. Row 8 is NOT graded.
#
#   scripts/run-jitter.sh
#
# Environment: PYTHON (default python3; needs numpy), RECORD_DIR (default sim/jitter/records),
#   LOOP_FILTER (default sim/loop-model/loop-filter.json; a different file is recorded by path and sha256),
#   LOOP_PARAMS (optional: the model's operating-point file, sim/loop-model/loop_model.py --params; the record
#   states its path and sha256, copies the file next to itself as <id>-loop-params.json, and states every value
#   and source below from the model's own method block). With no LOOP_PARAMS the operating point is the model's
#   default, and the record still states it the same way: nothing about it is typed in here.
#   NOISE_INPUTS (optional: the in-band SSB phase-noise tables referred to the PFD input; the record states its
#   path and sha256, copies the file next to itself as <id>-noise-inputs.json so a file from outside this
#   repository still carries its tables, and lists each supplied term's one-line summary and source, read back
#   from the model's own method block). With no NOISE_INPUTS the reference, PFD/CP and divider/prescaler terms
#   have no input: the model reports them as missing, never as zero, and this record says which ones and who
#   owes them.
# Exit 0 if the model ran and the record was written; non-zero if numpy is missing or the model failed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
die() { echo "run-jitter: error: $*" >&2; exit 1; }
source "${ROOT}/scripts/lib-record.sh"
PY="${PYTHON:-python3}"
"${PY}" -c 'import numpy' 2>/dev/null || die "${PY} has no numpy (the method-L model needs it): use a venv, e.g. python3 -m venv .venv && .venv/bin/pip install numpy, then PYTHON=.venv/bin/python scripts/run-jitter.sh"
command -v jq >/dev/null || die "jq is required"
LOOP_FILTER="${LOOP_FILTER:-${ROOT}/sim/loop-model/loop-filter.json}"
[ -f "${LOOP_FILTER}" ] || die "${LOOP_FILTER} not found"
NOISE_INPUTS="${NOISE_INPUTS:-}"
NI_ARGS=()
if [ -n "${NOISE_INPUTS}" ]; then
  [ -f "${NOISE_INPUTS}" ] || die "${NOISE_INPUTS} not found"
  NI_ARGS=(--noise-inputs "${NOISE_INPUTS}")
fi
LOOP_PARAMS="${LOOP_PARAMS:-}"
P_ARGS=()
if [ -n "${LOOP_PARAMS}" ]; then
  [ -f "${LOOP_PARAMS}" ] || die "${LOOP_PARAMS} not found"
  P_ARGS=(--params "${LOOP_PARAMS}")
fi
rec_dir jitter
WORK="$(mktemp -d)"; trap 'rm -rf "${WORK}"' EXIT
set +e
"${PY}" -I "${ROOT}/sim/loop-model/loop_model.py" --filter "${LOOP_FILTER}" ${P_ARGS+"${P_ARGS[@]}"} ${NI_ARGS+"${NI_ARGS[@]}"} --out "${WORK}/lm.json" > "${WORK}/lm.txt" 2>&1
RC=$?
set -e
[ -s "${WORK}/lm.json" ] || { cat "${WORK}/lm.txt" >&2; die "the model produced no result"; }
record_stamp sim scripts
REC="${REC_DIR}/${ID}.md"
assert_new_record "${REC}"
cp "${WORK}/lm.txt" "${REC_DIR}/${ID}-model.txt"
if [ -n "${LOOP_PARAMS}" ]; then
  cp "${LOOP_PARAMS}" "${REC_DIR}/${ID}-loop-params.json"
fi
# The operating point this record states is read back from the model's own method block (method.inputs: the
# value it used and the source it was given), never typed in here, so a record made at another operating point
# states that point and its sources.
IN='.method.inputs'
op_val() { jq -r "${IN}.$1" "${WORK}/lm.json"; }
op_src() { jq -r --arg k "$1" "${IN}[\$k].source" "${WORK}/lm.json"; }
N="$(op_val 'N.value')"
F_REF="$(op_val 'f_ref_hz.value/1e6*1000|round/1000')"
F_OUT="$(op_val 'f_out_hz.value/1e9*1000|round/1000')"
KVCO="$(op_val 'kvco_design_hz_per_v.value + 0')"
ICP="$(op_val 'icp_design_a.value + 0')"
KVCO_M="$(op_val 'kvco_design_hz_per_v.value/1e6*100|round/100')"
ICP_U="$(op_val 'icp_design_a.value*1e6*100|round/100')"
FC_LO="$(op_val 'f_c_band_hz.value[0]/1e6 + 0')"
FC_HI="$(op_val 'f_c_band_hz.value[1]/1e6 + 0')"
PM_MIN="$(op_val 'pm_min_deg.value + 0')"
case "${N}${F_REF}${F_OUT}${KVCO}${ICP}${KVCO_M}${ICP_U}${FC_LO}${FC_HI}${PM_MIN}" in
  *[!0-9.eE+-]*) die "the model's method block does not state its operating point as numbers" ;;
esac
# The design point and the I_cp = design rows are selected on the operating point's own values.
jpt() { jq -r --argjson kvco "${KVCO}" --argjson icp "${ICP}" "$1" "${WORK}/lm.json"; }
P='.points[] | select(.kvco_hz_per_v==$kvco and .icp_a==$icp)'
PICP='.points[] | select(.icp_a==$icp)'
# The in-band inputs are stated, not merely named. The file is copied next to the record so a path outside
# this repository still carries its tables, and each supplied term's one-line summary and `source` are read
# back from the model's own method block (never re-parsed from the input file, so the record states what the
# model actually used). Only the in-band terms carry an `ssb_dbc_per_hz` table, which is what selects them.
NI_LINES=""; NI_NTERMS=0
if [ -n "${NOISE_INPUTS}" ]; then
  cp "${NOISE_INPUTS}" "${REC_DIR}/${ID}-noise-inputs.json"
  NI_FILTER='.method.inputs | to_entries | map(select(.value | has("ssb_dbc_per_hz")))'
  NI_NTERMS="$(jq -r "${NI_FILTER} | length" "${WORK}/lm.json")"
  NI_LINES="$(jq -r "${NI_FILTER}"' | .[] | "  - `\(.key)`: \(.value.value); source: \(.value.source)"' "${WORK}/lm.json")"
  NI_PAREN="(supplying none of the 3 in-band terms)"
  [ "${NI_NTERMS}" = 0 ] || NI_PAREN="(supplying ${NI_NTERMS} of the 3 in-band terms, each listed with its source below)"
  NI_DESC="in-band noise inputs \`${NOISE_INPUTS#"${ROOT}/"}\` sha256 \`$(sha256sum "${NOISE_INPUTS}" | cut -d' ' -f1)\`, copied next to this record as [\`${ID}-noise-inputs.json\`](${ID}-noise-inputs.json) ${NI_PAREN}"
else
  NI_DESC="in-band noise inputs: **no file supplied** (\`NOISE_INPUTS\` unset)"
fi
if [ -n "${LOOP_PARAMS}" ]; then
  OP_DESC="operating point from \`${LOOP_PARAMS#"${ROOT}/"}\` sha256 \`$(sha256sum "${LOOP_PARAMS}" | cut -d' ' -f1)\`, copied next to this record as [\`${ID}-loop-params.json\`](${ID}-loop-params.json); each value with the source it was given, as the model's method block states them"
else
  OP_DESC="operating point: the model's default (\`LOOP_PARAMS\` unset), each value with its source as the model's method block states them"
fi
# sigma_phi comes from the model's own total, NOT from summing the per-term map: jq `add` skips a
# null (a term with no input) silently, so a sum over that map cannot signal completeness.
JIT_PS="$(jpt "${P} | .jitter_rms_s*1e12*1000|round/1000")"
SP="$(jpt "${P} | .sigma_phi_rad*1000*100|round/100")"
MISSING="$(jq -r '.method.missing_terms | join(", ")' "${WORK}/lm.json")"
NMISS="$(jq -r '.method.missing_terms | length' "${WORK}/lm.json")"
LABEL="$(jpt "${P} | .jitter_label")"
FC="$(jpt "${P} | .f_c_hz/1e6*1000|round/1000")"
PM="$(jpt "${P} | .pm_deg*10|round/10")"
if [ "${NMISS}" = 0 ]; then
  PARTIAL_TAG=""; PARTIAL_COL=""
  COVERAGE="All five spec section 4 terms have an input: the two computed here are under **Inputs** below, and each supplied in-band term is listed with its \`source\` under **In-band noise inputs supplied** below, its full table in the copied \`${ID}-noise-inputs.json\`."
  METHOD_N_NOTE="The in-band terms were supplied from the \`NOISE_INPUTS\` file above; whether that file's numbers come from an ngspice \`.noise\` run (method N) is stated in each term's own \`source\` field, listed above, not here."
else
  PARTIAL_TAG="PARTIAL, "; PARTIAL_COL=" partial"
  # Who owes each missing term's input, taken from the model's own missing_terms so a term that was supplied
  # is never described as owed. Method N (ngspice `.noise`) is kept for the charge pump alone (DR-007 section 3):
  # section 4 withdraws it for the divider, whose term is method T-div, and R-REF-1's mask (section 1) was
  # never a method-N number. A term with no entry here falls back to "no owing issue recorded".
  owed_by() {  # owed_by <term>: one clause, without the term's name
    case "$1" in
      reference_x_N2)
        echo "its requirement is stated as the mask R-REF-1 (DR-007 section 1, #252), which \`sim/jitter/r-ref-1.json\` supplies as a worst-case input; what is still owed is a chosen reference source, for which no owing issue is recorded" ;;
      pfd_cp_x_N2)
        echo "the charge pump alone is on record (#253's bench, #524's conversion under \`sim/pump-noise/records/\`) and was not supplied to this run; the PFD's own edge jitter is method T (DR-007 section 3, #88), not run" ;;
      divider_prescaler)
        echo "method N is withdrawn for it (DR-007 section 4); its term is method T-div (#88), not run" ;;
      *) echo "no owing issue recorded" ;;
    esac
  }
  OWED=""
  for t in $(jq -r '.method.missing_terms[]' "${WORK}/lm.json"); do OWED="${OWED} \`${t}\`: $(owed_by "${t}")."; done
  COVERAGE="**${NMISS} of the five spec section 4 terms have no input supplied: ${MISSING}.** The model reports each of them as \`null\` (missing), never as zero, so this number is a floor over the terms that do have an input, not an estimate of the loop's jitter. Their inputs are owed as follows.${OWED}"
  if [ "${NI_NTERMS}" = 0 ]; then
    METHOD_N_NOTE="Method N (ngspice \`.noise\`) contributes nothing to this run, no in-band input having been supplied; what each missing term is owed by is stated in the result line."
  else
    COVERAGE="${COVERAGE} The in-band terms that do have an input are listed with their \`source\` under **In-band noise inputs supplied** below."
    METHOD_N_NOTE="Method N (ngspice \`.noise\`) enters this run only through the in-band inputs listed above, each with its own \`source\`; what each missing term is owed by is stated in the result line."
  fi
fi
{
  echo "# jitter run ${ID}"
  echo
  GATE=""; [ "${RC}" = 0 ] || GATE="MODEL GATE FAILED (exit ${RC}: a design-range point is outside f_c ${FC_LO}-${FC_HI} MHz or PM < ${PM_MIN} deg; this filter does not meet spec row 5 at this operating point). "
  echo "**${GATE}Result (method L, ${PARTIAL_TAG}simulated by a model, not measured; row 8 NOT graded): ${JIT_PS} ps rms integrated 10 kHz-10 MHz at the design point (Kvco ${KVCO_M} MHz/V, I_cp ${ICP_U} uA, N = ${N}); sigma_phi = ${SP} mrad; f_c ${FC} MHz, PM ${PM} deg.** ${COVERAGE} The VCO term is that block's *target* 1/f^2 line, not a measurement. Spec row 8 is <= 1.0 ps."
  echo
  echo "- **Method (spec section 4, primary)**: L, the linear phase-domain model of a type-II third-order charge-pump PLL, L(s) = I_cp Kvco Z(s)/(N s), Z = (R1-C1 || C2) then the unloaded R3-C3 pole. First-order: no in-loop peaking beyond L(s), no sampling-time effects, no charge-pump nonlinearity, no supply or substrate coupling into the tank."
  echo "- **Inputs, each with its source**: N = ${N} ($(op_src N)), f_ref = ${F_REF} MHz ($(op_src f_ref_hz)), f_out = ${F_OUT} GHz ($(op_src f_out_hz)); loop filter \`${LOOP_FILTER#"${ROOT}/"}\` sha256 \`$(sha256sum "${LOOP_FILTER}" | cut -d' ' -f1)\`; I_cp = ${ICP_U} uA ($(op_src icp_design_a)); Kvco = ${KVCO_M} MHz/V ($(op_src kvco_design_hz_per_v)); VCO phase noise = the 1/f^2 line through -105 dBc/Hz at 1 MHz, a **target** from \`sg13g2-vco\` row 4 whose method is open there, **not measured**; R1 thermal noise 4kT R1 at 300.15 K; ${OP_DESC}; ${NI_DESC}."
  if [ -n "${NI_LINES}" ]; then
    echo "- **In-band noise inputs supplied, each with its source** (read from the model's method block, not re-parsed from the file; each table in full in [\`${ID}-noise-inputs.json\`](${ID}-noise-inputs.json), the copy of the file named above):"
    echo "${NI_LINES}"
  fi
  echo "- **Estimator**: integrate L(f) over 10 kHz-10 MHz on a log grid, 30 points per decade, trapezoid on log f; sigma_phi^2 = 2 integral L(f) df; sigma_t = sigma_phi/(2 pi f_out). Deterministic given its inputs: no run length, no window, no variance."
  echo "- **Method T cross-check (window >= 100 us, >= 8 windows): NOT RUN.** Reason: it needs a locked ${F_OUT} GHz loop with noise sources. The closed-loop bench (\`sim/loop-tran\`) uses a noiseless behavioural VCO and divider, and an ngspice transient-noise run of >= 800 us of a ${F_OUT} GHz loop is gate G6 (unresolved). ${METHOD_N_NOTE}"
  echo "- **Completeness (the model's own label, not this script's wording)**: ${LABEL}"
  echo "- **Corners**: the design point only; the C-grid is graded later through \`klt sim\`. The Kvco range is covered in the table below at I_cp = ${ICP_U} uA."
  echo "- **Model**: \`sim/loop-model/loop_model.py\` sha256 \`$(sha256sum "${ROOT}/sim/loop-model/loop_model.py" | cut -d' ' -f1)\`, run with Python $("${PY}" -c 'import sys;print(sys.version.split()[0])') and numpy $("${PY}" -c 'import numpy;print(numpy.__version__)'); exit status ${RC} (non-zero means the model's own f_c / PM gate flagged a design-range point; full output in [\`${ID}-model.txt\`](${ID}-model.txt))."
  echo "- **Commit**: \`${COMMIT}${DIRTY}\` of this repository"
  echo "- **Host**: $(hostname), $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo "| Kvco (MHz/V) | I_cp (uA) | f_c (MHz) | PM (deg) | jitter, method L${PARTIAL_COL} (ps rms) |"
  echo "|---|---|---|---|---|"
  jpt "${PICP} | \"| \\(.kvco_hz_per_v/1e6) | \\(.icp_a*1e6) | \\(.f_c_hz/1e6*1000|round/1000) | \\(.pm_deg*10|round/10) | \\(.jitter_rms_s*1e12*1000|round/1000) |\""
  echo
  echo "Per-term sigma_phi^2 at the design point (rad^2), a term with no input printed as missing (never 0): $(jpt "${P} | .sigma_phi_sq_rad2_by_term | to_entries | map(\"\(.key) = \(if .value == null then \"MISSING (no input)\" else (.value|tostring) end)\") | join(\"; \")")"
} > "${REC}"
echo "record: ${REC#"${ROOT}/"}"
echo "jitter (${LABEL}): ${JIT_PS} ps"
