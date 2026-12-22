#!/usr/bin/env bash
# PDK-free test of scripts/check_sim_request_pdk.py (#656): passes on this tree, and scores a scratch
# tree per request shape and PDK name. `klt sim --dry-run` reports the family alias valid and only the
# submit refuses it, so this guard is what stands between a committed request and that refusal.
#   scripts/test-sim-request-pdk.sh
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CK=(python3 -I "${SRC}/scripts/check_sim_request_pdk.py")
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
# shellcheck source=lib-expect.sh
source "${SRC}/scripts/lib-expect.sh"

expect "this tree passes" ok "${CK[@]}" --root "${SRC}"

mk() { mkdir -p "${T}/$1/sim/x"; }
# req <fixture> <path under sim/> <models JSON value | none>: a `klt sim` request body
req() {
  local body='{"netlist": "a.cir", "engine": "ngspice", "analysis": {"kind": "tran", "args": "1n"}}'
  [ "$3" = none ] || body='{"netlist": "a.cir", "engine": "ngspice", "models": '"$3"', "analysis": {"kind": "tran", "args": "1n"}}'
  mkdir -p "${T}/$1/sim/$(dirname "$2")"; printf '%s\n' "$body" > "${T}/$1/sim/$2"
}
VARIANT='{"pdk": "ihp-sg13g2"}'; ALIAS='{"pdk": "sg13g2"}'

mk good; req good x/a.request.json "$VARIANT"; req good x/deep/d/request-stage1.json "$VARIANT"; req good x/out/request.json "$VARIANT"
printf '{"_comment": "skeleton", "netlist": "a.cir", "engine": "ngspice", "models": {"pdk": "ihp-sg13g2"}, "corners": {}, "options": {}}\n' > "${T}/good/sim/x/b.skeleton.json"
expect "requests naming the variant pass, whatever the file is called" ok "${CK[@]}" --root "${T}/good"

mk alias; req alias x/a.request.json "$ALIAS"
expect "the family alias is refused, naming the live file" \
  "refuse:FAIL sim/x/a\.request\.json: models\.pdk is 'sg13g2', the PDK family alias" "${CK[@]}" --root "${T}/alias"

mk other; req other x/a.request.json '{"pdk": "gf180mcuC"}'
expect "another wrong variant is refused" \
  "refuse:FAIL sim/x/a\.request\.json: models\.pdk is \"gf180mcuC\" \(expected 'ihp-sg13g2'\)" "${CK[@]}" --root "${T}/other"

mk nomodel; req nomodel x/a.request.json '{}'; req nomodel x/b.request.json none
expect "a request whose models block has no pdk is refused" 'refuse:FAIL sim/x/a\.request\.json: models\.pdk is missing' \
  "${CK[@]}" --root "${T}/nomodel"
expect "a request with no models block is refused" 'refuse:FAIL sim/x/b\.request\.json: models\.pdk is missing' \
  "${CK[@]}" --root "${T}/nomodel"

mk shapes; req shapes x/request-stage1.json "$ALIAS"; req shapes x/out/request.json "$ALIAS"
printf '{"_comment": "skeleton", "netlist": "a.cir", "engine": "ngspice", "models": {"pdk": "sg13g2"}, "corners": {}, "options": {}}\n' > "${T}/shapes/sim/x/b.skeleton.json"
expect "request-stage1.json is a request" "refuse:FAIL sim/x/request-stage1\.json: models\.pdk is 'sg13g2'" "${CK[@]}" --root "${T}/shapes"
expect "request.json is a request" "refuse:FAIL sim/x/out/request\.json: models\.pdk is 'sg13g2'" "${CK[@]}" --root "${T}/shapes"
expect "a skeleton is scanned as a request template" "refuse:FAIL sim/x/b\.skeleton\.json: models\.pdk is 'sg13g2'" \
  "${CK[@]}" --root "${T}/shapes"

mk rec; req rec x/records/run/request.json "$ALIAS"; req rec x/records/20261103-020500-abc-speed-request.json "$ALIAS"
expect "records/ is not scanned" ok "${CK[@]}" --root "${T}/rec"

mk plain; printf '{"_comment": "pins", "pdk": {"release_tag": "v0.3.0"}, "osdi": {}}\n' > "${T}/plain/sim/pins.json"
printf '{"confidence": 0.95, "measurements": [{"name": "mm_v165_pct"}]}\n' > "${T}/plain/sim/x/limits.json"
expect "JSON that is not a request is not flagged" ok "${CK[@]}" --root "${T}/plain"

mk broken; printf '{"netlist": "a.cir",\n' > "${T}/broken/sim/x/a.request.json"
expect "a JSON file that does not parse fails closed" 'refuse:FAIL sim/x/a\.request\.json: not readable JSON' "${CK[@]}" --root "${T}/broken"

expect_summary || exit 1
