#!/usr/bin/env bash
# PDK-free test of scripts/check_osdi_preload.py (#456): passes on this tree, and fails on a
# scratch tree where an unlisted generator preloads psp103.osdi without psp103_nqs.osdi.
#   scripts/test-osdi-preload.sh
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CK=(python3 -I "${SRC}/scripts/check_osdi_preload.py")
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
# shellcheck source=lib-expect.sh
source "${SRC}/scripts/lib-expect.sh"

expect "this tree passes" ok "${CK[@]}" --root "${SRC}"

mk() { mkdir -p "${T}/$1/scripts" "${T}/$1/sim/g"; echo '{"exempt":{}}' > "${T}/$1/scripts/osdi-preload-allowlist.json"; }
OS='$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/'
mk neg; printf 'o = {"osdi_preload": ["%spsp103.osdi", "%sr3_cmc.osdi"]}\n' "${OS}" "${OS}" > "${T}/neg/sim/g/make_requests.py"
expect "negative: psp103-only generator fails" \
  'refuse:FAIL sim/g/make_requests\.py: preloads psp103\.osdi without psp103_nqs\.osdi' \
  "${CK[@]}" --root "${T}/neg"

mk pos; printf 'o = {"osdi_preload": ["%spsp103.osdi", "%spsp103_nqs.osdi"]}\n' "${OS}" "${OS}" > "${T}/pos/sim/g/make_requests.py"
expect "psp103 + psp103_nqs passes" ok "${CK[@]}" --root "${T}/pos"

mk rec; mkdir -p "${T}/rec/sim/g/records"; printf 'osdi_preload psp103.osdi\n' > "${T}/rec/sim/g/records/x.sh"
expect "records/ is not scanned" ok "${CK[@]}" --root "${T}/rec"

mk stale; echo '{"exempt":{"sim/g/gone.py":{"reason":"r","evidence":"e"}}}' > "${T}/stale/scripts/osdi-preload-allowlist.json"
expect "stale allowlist entry fails" \
  'refuse:FAIL stale allowlist entry sim/g/gone\.py: not a psp103-only generator any more or file gone' \
  "${CK[@]}" --root "${T}/stale"

expect_summary || exit 1
