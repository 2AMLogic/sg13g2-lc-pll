#!/usr/bin/env bash
# Regression test for `scripts/drc_checks.py strip-svaricap` on the path #505 fixed (PR #510): a
# cell whose 63/0 layer holds SVaricap texts TOGETHER WITH other shapes. The pre-fix
# clear-and-reinsert was a use-after-free there -- a segfault on klayout 0.30.12, no output
# written -- but scripts/test-drc-svaricap-liveness.sh runs the strip on layout/top.gds, whose
# varactor cells carry only the label on 63/0. So that script passed before the fix, passes
# after it, and cannot catch a regression. This one builds synthetic streams with klayout.db
# (no klt, no PDK), runs the strip on each and asserts the exit status, the printed count and a
# shape-by-shape read-back of what it wrote:
#
#   1. Mixed cell. Three SVaricap texts on 63/0 next to an unrelated label, the near-misses
#      `SVaricapX`, `svaricap`, `SVaricap `, `SVaricap$1` and `SVARICAP` (the match is exact
#      string equality), a box and a polygon; the same string on 63/1 and on 62/0, and a box on
#      63/1. Exactly the three must go; everything else must come back as it went in.
#   2. No-match control. The same stream without the three labels -- which is also leg 1's
#      expected output, so this leg doubles as an idempotence check: count 0, stream unchanged.
#
# The fixture builder and read-back checker are scripts/strip_svaricap_check.py, a tracked file
# so scripts/test-py-compile.sh covers them (#560); this script is only the entry point.
#
#   scripts/test-drc-strip-svaricap.sh
#
# Needs a python with the `klayout` module (default .venv/bin/python, override with LAYOUT_PY).
# Without one it prints SKIP and exits 0, so it cannot fail in CI, which has no klayout -- and it
# is deliberately not in scripts/ci-harness.sh. Local-only, like the liveness script.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${LAYOUT_PY:-${ROOT}/.venv/bin/python}"
STRIP="${ROOT}/scripts/drc_checks.py"

if [ ! -x "${PY}" ] || ! "${PY}" -I -c 'import klayout.db' 2>/dev/null; then
  echo "SKIP scripts/test-drc-strip-svaricap.sh: no klayout module via ${PY} (set LAYOUT_PY)"
  exit 0
fi
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT

# Both legs: build each synthetic stream, strip it through the real CLI, read the result back.
"${PY}" -I "${ROOT}/scripts/strip_svaricap_check.py" "${STRIP}" "${T}"
