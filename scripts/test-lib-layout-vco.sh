#!/usr/bin/env bash
# PDK-free, klt-free unit test for scripts/lib-layout-vco.sh: the VCO subtree clip-and-diff check that
# scripts/test-layout-vco.sh and scripts/test-layout-top.sh both score through (#667). A stub `klt` on PATH
# stands in for the tool over text files standing in for streams, and logs every call, so the test can tell a
# comparison that ran from one the helper refused to start. Its own counters are tpass/tbad, so they cannot be
# confused with the pass/bad the library under test owns through lib-expect.sh.
#   scripts/test-lib-layout-vco.sh
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
tpass=0; tbad=0
ok() { echo "ok   $*"; tpass=$((tpass+1)); }
failed() { echo "FAIL $*"; tbad=$((tbad+1)); }

# The stub klt: `clip` copies its input to -o (the "vco subtree") and prints a summary, unless the input's path
# matches STUB_CLIP_FAIL or does not exist; `diff` compares the two clips byte-for-byte with klt's own statuses
# (0 equivalent, 3 different), or with STUB_DIFF_BROKEN fails the way klt does on an unreadable input: rc=1 and no
# status line. Every call is appended to STUB_KLT_LOG.
mkdir -p "${T}/bin"
cat > "${T}/bin/klt" <<'EOF'
#!/usr/bin/env bash
log() { printf '%s\n' "$*" >> "${STUB_KLT_LOG}"; }
case "${1}" in
  clip)
    file="${2}" out=""; shift 2
    while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; shift; done
    log "clip ${file}"
    case "${file}" in ${STUB_CLIP_FAIL:-}) echo "stub-klt clip: refused ${file}" >&2; exit 1 ;; esac
    [ -f "${file}" ] || { echo "stub-klt clip: file not found: ${file}" >&2; exit 1; }
    cp "${file}" "${out}" && echo "stub-klt clip: wrote ${out}" ;;
  diff)
    log "diff ${2} ${3}"
    for f in "${2}" "${3}"; do
      [ -f "${f}" ] || { echo "stub-klt diff: file not found: ${f}" >&2; exit 1; }
    done
    [ -z "${STUB_DIFF_BROKEN:-}" ] || { echo "stub-klt diff: file not found: ${3}" >&2; exit 1; }
    cmp -s "${2}" "${3}" && { echo "status: equivalent (byte-identical)"; exit 0; }
    echo "status: different"; exit 3 ;;
  *) echo "stub-klt: unsupported: $*" >&2; exit 2 ;;
esac
EOF
chmod +x "${T}/bin/klt"
export PATH="${T}/bin:${PATH}"

# Text files stand in for streams: the pinned reference, a placed copy carrying the same subtree, and an edited one.
P="${T}/pinned.gds"; Q="${T}/placed.gds"; E="${T}/edited.gds"
printf 'vco subtree: the pinned stream\n' > "${P}"
cp "${P}" "${Q}"
printf 'vco subtree: one shape inserted\n' > "${E}"

# One call the way a layout harness makes it: lib-expect.sh first, then the library under test, with T the scratch
# directory the harness owns and nothing else -- a helper that needed more would abort here under set -u.
cat > "${T}/call.sh" <<'EOF'
#!/usr/bin/env bash
set -uo pipefail
# shellcheck source=lib-expect.sh
source "${SRC}/scripts/lib-expect.sh"
# shellcheck source=lib-layout-vco.sh
source "${SRC}/scripts/lib-layout-vco.sh"
"$@"
echo "tally ${pass} ${bad}"
EOF

# run <desc> <PASS|FAIL> [VAR=VALUE ...] -- <vco_subtree_check args...>  -> scores the verdict line and the tally
# (one case either way) and leaves the call for the checks below: V its verdict line, BODY the lines under it, LAST
# the stub's last call. The scratch directory ${T}/c is deliberately NOT reset between calls: every clip-failure
# case below runs over the pair of clips the previous case left there, which is the false-pass shape -- a helper
# that diffed a stale pair after a failed clip would score the previous comparison again.
run() {
  local desc="$1" exp="$2"; shift 2
  local -a envs=()
  while [ "${1}" != -- ]; do envs+=("$1"); shift; done
  shift
  local out want_tally="tally 0 1"
  [ "${exp}" != PASS ] || want_tally="tally 1 0"
  mkdir -p "${T}/c"; : > "${T}/klt.log"
  out="$(env T="${T}/c" SRC="${SRC}" STUB_KLT_LOG="${T}/klt.log" ${envs[@]+"${envs[@]}"} bash "${T}/call.sh" "$@" 2>&1)"
  V="$(head -n 1 <<<"${out}")"; BODY="$(head -n -1 <<<"${out}" | tail -n +2)"; LAST="$(tail -n 1 "${T}/klt.log")"
  case "${V}" in PASS\ *) GOT=PASS ;; FAIL\ *) GOT=FAIL ;; *) GOT=unrecognised ;; esac
  if [ "${GOT}" = "${exp}" ] && [ "$(tail -n 1 <<<"${out}")" = "${want_tally}" ]; then
    ok "${desc}"
  else
    failed "${desc}: verdict '${V}' ($(tail -n 1 <<<"${out}")), want ${exp} ${want_tally}"; printf '%s\n' "${BODY}" | sed 's/^/    /'
  fi
}
# has <desc> <text>   the last call's output carries <text>
has() { if grep -qF -- "$2" <<<"${V}"$'\n'"${BODY}"; then ok "$1"; else failed "$1: '${2}' is not in:"; printf '%s\n' "${V}" "${BODY}" | sed 's/^/    /'; fi; }
# last <desc> <call>  <call> is the stub's last call, so nothing ran after it
last() { if [ "${LAST}" = "$2" ]; then ok "$1"; else failed "$1: last klt call '${LAST}', want '$2'"; fi; }
# quiet <desc>        the last call printed a verdict and nothing under it (klt clip's summary is discarded)
quiet() { if [ -z "${BODY}" ] && [ "${GOT}" != unrecognised ]; then ok "$1"; else failed "$1: unexpected or no output:"; printf '%s\n' "${V}" "${BODY}" | sed 's/^/    /'; fi; }

OK='ok'; EDIT='refuse:^status: different'
run "ok: the unchanged subtree passes"                       PASS -- vco_subtree_check "c" "${OK}" "${Q}" "${P}"
quiet "ok: nothing but the verdict is printed"
run "ok: a changed subtree fails on klt's own status"        FAIL -- vco_subtree_check "c" "${OK}" "${E}" "${P}"
has "ok: klt's difference is shown" "status: different"
run "refuse:<ERE>: the edited subtree is detected"           PASS -- vco_subtree_check "c" "${EDIT}" "${E}" "${P}"
run "refuse:<ERE>: an unchanged subtree is not a detection"  FAIL -- vco_subtree_check "c" "${EDIT}" "${Q}" "${P}"
run "refuse:<ERE>: a diff that fails without a status line is not a detection" FAIL STUB_DIFF_BROKEN=1 -- \
  vco_subtree_check "c" "${EDIT}" "${E}" "${P}"

# A failed clip is the case's own failure: named as the clip's, with klt's diagnostic beneath it, and no diff
# follows. The scratch directory still holds the previous case's clips, a DIFFERENT pair here, so a helper that
# diffed them would report a detected edit that never happened.
run "clip of the edited stream fails under refuse:<ERE>: not a detected edit" FAIL "STUB_CLIP_FAIL=*edited.gds" -- \
  vco_subtree_check "NEG edited" "${EDIT}" "${E}" "${P}"
has "  its FAIL line names the clip and the stream" "FAIL NEG edited (rc=1): klt clip of the 'vco' subtree in ${E} (the stream under test) failed; klt diff was not run"
has "  klt's own clip diagnostic is shown" "stub-klt clip: refused ${E}"
last "  klt diff did not run" "clip ${E}"
run "a missing stream fails the same way" FAIL -- vco_subtree_check "NEG edited" "${EDIT}" "${T}/none.gds" "${P}"
has "  klt's file-not-found is shown" "stub-klt clip: file not found: ${T}/none.gds"

# ... and over an EQUIVALENT pair, which a stale diff would score as the unchanged subtree: a false pass.
run "ok: the unchanged subtree passes (leaves an equivalent pair behind)" PASS -- vco_subtree_check "c" "${OK}" "${Q}" "${P}"
run "clip of the placed stream fails under ok: not a pass over the stale pair" FAIL "STUB_CLIP_FAIL=*placed.gds" -- \
  vco_subtree_check "placed" "${OK}" "${Q}" "${P}"
has "  its FAIL line names the clip and the stream" "FAIL placed (rc=1): klt clip of the 'vco' subtree in ${Q} (the stream under test) failed; klt diff was not run"
last "  klt diff did not run" "clip ${Q}"
run "clip of the reference fails: the comparison is not scored" FAIL "STUB_CLIP_FAIL=*pinned.gds" -- \
  vco_subtree_check "NEG edited" "${EDIT}" "${E}" "${P}"
has "  its FAIL line names the reference" "klt clip of the 'vco' subtree in ${P} (the reference) failed; klt diff was not run"
last "  klt diff did not run" "clip ${P}"

echo "${tpass} passed, ${tbad} failed"
[ "${tbad}" = 0 ] || exit 1
