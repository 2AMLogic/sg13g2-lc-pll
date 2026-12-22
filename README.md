# sg13g2-lc-pll

An integer-N LC phase-locked loop on
[IHP SG13G2](https://github.com/IHP-GmbH/IHP-Open-PDK), a 130 nm SiGe BiCMOS
open PDK, built around the program's LC VCO,
[sg13g2-vco](https://github.com/2AMLogic/sg13g2-vco) — designed by AI agents
driving [klayout-tools](https://github.com/2AMLogic/klayout-tools) and the
open-source xschem + ngspice flow.

**Status: specification ratified (targets only); T1 evidence stands at 5 of 11
items `met`** — design sources, layout, DRC clean, testbenches shipped, repo
hygiene — per the verdict of record,
[`manifests/sg13g2-lc-pll.signoff.json`](manifests/sg13g2-lc-pll.signoff.json)
(`t1_met_count` / `t1_item_count`, read 2026-11-14; re-read the manifest rather
than trusting this sentence). The remaining six items are `unmet`: LVS clean,
full corner verification, Monte Carlo, post-layout verification,
characterization report, power delivery. **No spec row is met across the
C-grid**, and **every number in this repo is simulated, never measured.**

**Built agent-native.** Every specification, decision record, testbench, and
line of documentation here is produced by AI agents working from a ratified
spec and an append-only evidence trail — not human-authored work that agents
merely assisted with. Verification is the product: every claim traces to a
recorded result under PVT corners. Where the agents hit friction with the
open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction is
filed as a public issue against the tool itself, so the fix benefits everyone
using SG13G2, not just this repo.

## Why this block, on this PDK

`sg13g2-vco` is a free-running oscillator: a cross-coupled SiGe HBT pair on
an LC tank, tuned by a MOS varactor, ratified for a 4.5–5.5 GHz band. An
oscillator becomes a clock only when a loop locks it. This repo closes that
loop, and in doing so it puts an on-chip spiral inductor and its varactor
inside a larger layout, next to switching circuits.

That integration is the stress. The inductor is drawn in the PDK's thick
top metals; around it the loop adds a charge pump, a loop filter of large
capacitors, a divider, and digital switching, all of which couple into the
tank through the substrate and the supplies. Keep-out zones, guard rings,
fill rules around the inductor, and post-layout extraction of the whole
loop are where the tools will be tested. The other new circuit is the
**prescaler**: the first divider stage runs at the VCO frequency, several
times faster than anything the program's ring-oscillator PLLs divide, and it
loads a tank that `sg13g2-vco` grades without a buffer.

## Scope

- **In scope**: the phase-frequency detector, charge pump, loop filter,
  high-speed prescaler, programmable divider, lock detector, the VCO output
  buffer if one is needed, and the integrated layout with the VCO.
- **Not in scope**: the VCO itself. It is consumed from `sg13g2-vco` by a
  pinned reference. This repo specifies the interface to it — tuning
  window, load on the tank nodes, supply, phase-noise budget — and stops.
  A change the VCO needs is raised there, not patched here.
- **Same-PDK siblings**: `sg13g2-pll` designs a phase-frequency detector,
  charge pump, loop filter, and divider chain on this PDK around a ring
  oscillator. Its sub-blocks are candidates to adopt below the prescaler;
  the two PLLs are different blocks, not duplicates.

## Interface to sg13g2-vco (as ratified there, as targets)

| Item | sg13g2-vco's ratified target | What this loop must provide |
|---|---|---|
| Band | 4.5–5.5 GHz | a divide ratio covering the band from the chosen reference |
| Tuning | ≥ 15% across 0.0–3.3 V; Kvco graded over a 1.65–3.30 V control window | charge-pump output compliance across the control window |
| Core supply | 3.3 V ±10% | a supply plan that keeps loop noise off the core rail |
| Phase noise | ≤ −105 dBc/Hz at 1 MHz offset (target) | a loop bandwidth that suppresses the rest |
| Output | differential at the tank nodes, no output buffer in v1 | a buffer or prescaler input whose load is stated and graded |

These are `sg13g2-vco`'s targets, not measured values. If that repo's
spec changes, this table follows it.

## Target specification (ratified as targets by DR-001, issue #2; none measured)

Full rows, methods, corner sets and gates: [`spec/target-spec.md`](spec/target-spec.md).

| Parameter | Target | Fallback | Stretch |
|---|---|---|---|
| Output frequency | 5.0 GHz, within the VCO's ratified band | one fixed channel | full 4.5–5.5 GHz band |
| Reference input | 50 MHz | 100 MHz | 25 MHz |
| Division | integer-N, N = 100 (5.0 GHz / 50 MHz); P = 8/9 prescaler | fixed N | N = 90-110 (4.5-5.5 GHz); fractional-N out of scope |
| Loop bandwidth / phase margin | f_c 1 MHz (0.5-2.0), PM ≥ 45° | — | PM ≥ 60° |
| Integrated rms jitter (simulated) | ≤ 1 ps, 10 kHz–10 MHz | ≤ 2 ps | ≤ 0.5 ps |
| Reference spur | ≤ −50 dBc | ≤ −40 dBc | ≤ −60 dBc |
| Lock time | ≤ 20 µs | ≤ 50 µs | ≤ 10 µs |
| Power (loop, excluding the VCO core) | ≤ 20 mW | ≤ 30 mW | ≤ 10 mW |
| Signoff | DRC + LVS clean with the VCO in place, post-layout re-verified | — | — |

Maturity ladder: spec ratified → VCO interface agreed with `sg13g2-vco` →
prescaler simulated across PVT → loop simulated across PVT → integrated
layout DRC/LVS-clean → post-layout re-verification → shuttle seat → measured
silicon. **Current position: past spec ratification, with an integrated layout
committed and DRC `clean` on both the curated and native decks — for the
curated deck, clean for the layers it covers
([`layout/drc/README.md`](layout/drc/README.md) for the coverage it excludes) —
but no later rung is closed. LVS is `mismatch` (item 4 `unmet`) and full corner verification
has not run. Gate G2 is open: with the prescaler load attached the pinned VCO
simulates at 4.134-4.265 GHz, 0 of 90 converged corners inside the 4.5-5.5 GHz
band ([`sim/corner-verification/vco-prescaler-load/records/`](sim/corner-verification/vco-prescaler-load/records/)).**

## Pinned VCO and smoke run

`reuse.lock.json` pins `2AMLogic/sg13g2-vco` to a full commit with a sha256 per
consumed file (`fetched` mode: no VCO bytes are committed). One command fetches
and verifies them, then runs the VCO's own netlist once (typical corner, one
local `ngspice -b`) and writes a dated record under `sim/vco-smoke/records/`:

```bash
scripts/run-vco-smoke.sh     # prerequisites and pins: sim/vco-smoke/README.md, sim/pins.json
```

This is a toolchain and pin check, not a loop result.

## Reproduce the records

Every committed record has one command. All write a new dated file next to the old ones
(`sim/` is append-only); none is a corner grid, all are typical corner, nominal supply, simulated.
PDK/ngspice prerequisites and pins: [`sim/pins.json`](sim/pins.json) (an `ihp-sg13g2` install at
`PDK_ROOT`, `ngspice` via `NGSPICE`, `jq`, `curl` or `gh`, `klt` for the netlist drift check).

| Record | Command | Writes | Needs |
|---|---|---|---|
| VCO smoke run | `scripts/run-vco-smoke.sh` | `sim/vco-smoke/records/` | PDK, ngspice, openvaf-r, network |
| Charge-pump DC | `scripts/run-cp-dc.sh` | `sim/cp-dc/records/` | PDK, ngspice, `klt` |
| PFD phase sweep (50 MHz) | `scripts/run-pfd-sweep.sh` | `sim/pfd/records/` | PDK, ngspice, `klt`, network |
| Closed-loop lock time and spur (rows 10, 9) | `scripts/run-loop-tran.sh` | `sim/loop-tran/records/` | PDK, ngspice, `klt` |
| Loop power (row 11) | `scripts/run-loop-power.sh` | `sim/loop-power/records/` | PDK, ngspice, `klt` |
| Jitter, method L (row 8) | `scripts/run-jitter.sh` | `sim/jitter/records/` | python3, numpy, `jq` |
| Lock detector 50 MHz re-grade | `scripts/run-lock-detector.sh nominal\|closed\|grid1\|grid2\|resume <grid dir>` | `sim/lock-detector/records/` | PDK, ngspice, `klt` (batch fleet for the C-grid), network; `report <grid dir>`: none (replays the saved request + report) |
| Loop model (method L) | `python3 sim/loop-model/loop_model.py --out sim/loop-model/results/loop-model.json` | `sim/loop-model/results/loop-model.json` | python3, numpy |

Harness tests. The first group is PDK-free and runs in CI (`.github/workflows/harness.yml`, via
`scripts/ci-harness.sh`, which `npm test` also runs); the second needs the PDK and ngspice (or
xschem) and is **local-only**, never run by CI and never reported as passed there:

```bash
scripts/ci-harness.sh          # CI: test-fetch-vco.sh (both pins), loop-model pytest (needs numpy, pytest)
scripts/test-ngpin.sh          # local-only: ngspice pin check (PDK + ngspice)
scripts/test-cp-dc-negative.sh # local-only: skewed CP must be flagged (PDK + ngspice)
design/netlist.sh --check      # local-only: committed netlist matches the schematic (klt + xschem + PDK)
scripts/test-layout-cells.sh   # local-only: regenerate loop-block cells vs layout/cells.provenance.json (klt, Python with KLayout, resolvable PDK)
scripts/test-layout-vco.sh     # local-only: placed VCO layout checks (fetched VCO via scripts/fetch-vco.sh, klt, jq, Python with KLayout)
scripts/test-layout-top.sh     # local-only: integrated top layout checks (fetched VCO, klt, jq, Python with KLayout; a fresh run also needs the PDK to generate missing cells)
```

Testbenches (T1 item 9): the inventory is [`sim/testbench-inventory.json`](sim/testbench-inventory.json) (per-row
map: [`sim/testbench-inventory.md`](sim/testbench-inventory.md)); `scripts/run-benches.sh` is its one cold-start
command (about 15 minutes, scratch records, needs ngspice 47 and, for the jitter bench, numpy).

Repo hygiene (T1 item 10) is attested by `manifests/repo-hygiene.inventory.json` and the envelope
`manifests/repo-hygiene.attest.json`; see [`manifests/README.md`](manifests/README.md).

## Repo layout

```
spec/          ratified spec + decision records
design/        schematics / netlists (xschem)
sim/           pins (pins.json), VCO smoke run, testbenches + PVT corner results (ngspice)
scripts/       fetch-vco/-pll, run-vco-smoke/-cp-dc/-pfd-sweep, test-* harness tests, ci-harness.sh, lib-pdk/-ngpin
manifests/     block manifest, signoff verdict of record, repo-hygiene inventory + attestation
layout/        GDS + DRC/LVS reports (klayout-tools driven)
measurements/  silicon characterization (empty until tape-out)
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
