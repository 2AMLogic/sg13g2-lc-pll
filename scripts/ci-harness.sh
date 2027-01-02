#!/usr/bin/env bash
# The PDK-free harness tests: the one command list CI (.github/workflows/harness.yml),
# `package.json` test and the repo-hygiene inventory (manifests/repo-hygiene.inventory.json)
# all run, so the three cannot drift apart. Needs bash, jq, curl or gh (network, for the
# two fetch tests), python3 with numpy and pytest.
#
#   scripts/ci-harness.sh
#
# Not run here (they need an ihp-sg13g2 install and ngspice; run them locally, see README
# "Reproduce the records"): scripts/test-ngpin.sh, scripts/test-cp-dc-negative.sh,
# design/netlist.sh --check (needs xschem).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
bash scripts/test-py-compile.sh
bash scripts/test-spec-index.sh
python3 -m pytest -q -p no:cacheprovider scripts/test_signoff_readme.py
python3 -m pytest -q -p no:cacheprovider scripts/test_jitter_t.py   # method T window count and driver exit status (stub klt; no fleet)
python3 -I scripts/layout_cells_check.py routing "${ROOT}"   # committed routing record per declared routed cell (#350; PDK-free)
python3 -I scripts/layout_cells_check.py bands "${ROOT}"   # the banded planner on a synthetic four-band cell (#665; PDK-free)
bash scripts/test-lib-expect.sh   # before its consumers: it decides whether their cases count
bash scripts/test-lib-layout-vco.sh   # the VCO subtree clip-and-diff check both layout harnesses score through, over a stub klt
python3 -m pytest -q -p no:cacheprovider scripts/test_lvs_replay.py scripts/test_check_top_lvs_residual.py scripts/test_lvs_fresh_check.py   # the last is stdlib unittest: scripts/test-layout-top.sh also runs it as a script
bash scripts/test-fetch-vco.sh 2AMLogic/sg13g2-vco fetch-vco.sh layout/vco.gds   # the GDS: its tamper refusal needs a complete import (#641)
bash scripts/test-fetch-vco.sh 2AMLogic/sg13g2-pll fetch-pll.sh design/pfd.sch
python3 scripts/gen_prescaler_vce_request.py --check
bash scripts/test-lib-record.sh
bash scripts/test-lib-klt-corners.sh
bash scripts/test-lock-detector-report.sh
bash scripts/test-run-lock-detector-resume.sh
bash scripts/test-lib-pdk.sh
python3 sim/prescaler-div89/gen_requests.py --check
python3 -I sim/prescaler-div89/cin_probe.py request --check
python3 -I sim/pump-noise/gen_requests.py --check
python3 -I sim/pfd/gen_pfd_corner_request.py --check
python3 -I sim/divider-elab/gen_corner_requests.py --check
bash scripts/test-osdi-preload.sh
bash scripts/test-sim-request-pdk.sh
PYTHON=python3 bash scripts/test-jitter-negative.sh
python3 -m pytest -q -p no:cacheprovider sim/test_corner_set.py sim/test_ngpin.py sim/test_record_util.py sim/cp-dc sim/loop-model sim/prescaler-g1 sim/prescaler-div89 sim/divider-elab sim/cp-mc sim/pump-noise sim/corner-verification/loop-power sim/corner-verification/vco-prescaler-load scripts/test_pfd_durations.py
