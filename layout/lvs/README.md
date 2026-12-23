# layout/lvs: T1 item 4 (LVS) attempt

**Item 4 remains `unmet`.** On stream `847801e8…`, the native subcircuit-call comparison pairs
1,032 of 1,033 devices, 510 of 513 nets and nine pins at the top level. Both top-level reports
return `mismatch`. The four remaining errors have one cause: the runset reads the VCO's mirrored
inductor `L1` with its terminals reversed. Five port-name findings are hidden behind it: four are
pin texts of the loop cells and the VCO joining the top-level net names, one is the VCO's own
inductor text. Every top-level net text sits on a conductor of its metal. All six loop cells match
their own subcircuit. [What is left](#net-texts-and-the-port-names-37-2026-12-23)

**DRC state changed after the runs below were written.** `layout/drc/top.drc.json` went
`status: clean` in PR #248 (commit `28cbf88`, 2026-11-13); the dated run sections below keep their
findings as history and say so in the past tense. Item 4 is unaffected and stays `unmet`.

## Inputs

- `build_reference.py` -> `top.reference.spice`: `design/netlist/pll_top.spice` (item 1) plus a `vco`
  subckt made from the device cards of the pinned `sg13g2-vco@bbed39f` `design/vco.spice` (the
  pinned file is a testbench whose `.subckt vco` header is commented out; the header names the commit from
  `reuse.lock.json`). Cards are verbatim except
  node `0` -> port `VSS`; port order follows the `XVCO VCTRL VOP VON VDDV VSS vco` call. Nothing is resized.
- `request.json`: curated-deck request, `layout/top.gds` (`lc_pll_top`) vs `top.reference.spice` (`pll_top`).
- `request.runset.json` (raw cards) and `request.runset.subckt.json` (`form: subckt-call`): `engine: klayout-runset`
  requests for the PDK `sg13g2.lvs`. Both bind the pinned VCO's three model-less resistors (`RTE`, `RREF`, `RRE`) with
  `reference.ideal_passives`; the model and geometry are the pinned VCO's own
  ([lengths](#what-the-top-level-mismatch-consists-of-37-2026-12-23)).

## Refresh the committed LVS reports

After changing `layout/top.gds`, run the replay command from the repository root.
Preview the request directories, tool arguments and final report paths with
`python3 scripts/lvs_replay.py --dry-run`. It lists all 14 per-cell comparisons
and both native top-level comparisons. The curated top-level `request.json` is
a separate diagnostic.

```sh
python3 scripts/lvs_replay.py --cell-klt "$CELL_KLT" --top-klt "$TOP_KLT"
```

Set `CELL_KLT` and `TOP_KLT` to the executables to use. For stream `847801e8…`,
the recorded builds are `0.9.3.dev5517+g9fff520e45e2` with Python KLayout
0.30.13 for the charge pump, both loop-filter requests and the curated divider and prescaler requests,
`0.10.10.dev246+gee6e74a21e78` with Python KLayout 0.30.14 for the PFD, lock detector and the native
prescaler and divider requests, and `0.10.11.dev458+gecca3f18db03` for the top level. Native comparisons use KLayout 0.30.12. To reproduce the mixed
per-cell builds in one replay, supply a `CELL_KLT` executable that dispatches to the
newer build in the `lcpll_pfd` and `lcpll_lockdet` directories and for the prescaler and divider
`request.runset.json` and their corresponding `--check`. Other cell requests use the older build. The command also uses these executables for the freshness checks.
Each option defaults to `klt` on PATH.

The loop filter's `request.runset.json` belongs to the older build, unlike the other two native cell
requests, and its verdict depends on that. On stream `847801e8…` with the same runset (`e01bcb1e…`),
`0.9.3.dev5517` returns `mismatch` (13 errors, 0 devices paired), the committed report, and
`0.10.10.dev246` returns `match` (5 of 5 devices). Moving this report to the newer build is a verdict
change to record as such, not a refresh.

The five native comparisons use
`layout/build/pdk/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs`.
Point `layout/build/pdk` at the IHP-Open-PDK v0.3.0 install as shown below,
or pass `--deck-file PATH`.

The command stages every report, checks its comparison verdict and stream hash,
and runs `klt lvs --check` with the same executable from the request directory.
A `mismatch` with exit 3 completes a comparison. The replay replaces the reports
only after all comparisons and input checks succeed.

## Result (2026-11-12, `klt 0.9.2.dev868+g937ab1c98ca5`, single local runs)

| Run | Outcome |
|---|---|
| `klt lvs layout/lvs/request.json` (curated `sg13g2`, `form: subckt-call`) | exit 1 before compare: `subcircuits 'inductor', 'sg13_hv_svaricap' are not known devices for the requested deck`. `device_map` only maps onto curated classes, none exist for these. |
| `engine: klayout-runset`, PDK `sg13g2.lvs`, `form: subckt-call` | same conversion error (curated device list consulted for the runset engine too). |
| `engine: klayout-runset`, no `form` (xschem `X` cards passed raw) | runset aborts: `Can't find a schematic counterpart for the top cell lc_pll_top - use 'same_circuit'`; `klt lvs` has no way to pair `lc_pll_top` with `pll_top`. |

So the inductor, varactor and `npn13G2v` recognition question the issue names is not reached:
no `device_census` or `coverage.declared_not_recognized` was produced. `power_connectivity` is
`unchecked` for any non-gate-level reference (its `expected_nets` option is refused otherwise).

## Re-run 2026-11-13 (`klt 0.9.2.dev879+gd0673a77ebba`, includes klayout-tools PR 5404)

| Run | Outcome |
|---|---|
| `klt lvs layout/lvs/request.json` (curated `sg13g2`, `form: subckt-call`) | unchanged: exit 1, `inductor` / `sg13_hv_svaricap` not known devices for the curated deck. |
| `engine: klayout-runset`, PDK `sg13g2.lvs` as `deck_file`, no `form`, `lc_pll_top` vs `pll_top` | past the earlier errors: the compare runs, then `klt` raises `ValueError: invalid coverage: checked: work identity must be a nonempty string` in `_build_coverage` (`lvs_runset.py`) and writes no envelope. Filed as `2AMLogic/klayout-tools#5407`. |

Still no `device_census`, no `coverage.declared_not_recognized`, no `power_connectivity` verdict, so
`npn13G2v` recognition remains unobserved. Item 4 stays `unmet`; `layout/drc/top.drc.json` was still
`violations` at the time of this run, so a `match` would not have been expected even without the
crash (DRC went `clean` later, in PR #248 — see the note at the top). The runset request used
absolute paths in a scratch file (`/tmp`) and is not committed; a committed runset request is added
once the tool produces an envelope.

## Not done

- No hand-written plain-element reference in the runset's dialect: that is a second, unreviewed
  netlist, and a `match` against it would not be evidence about the item-1 netlist.
- Routing is still placement-level at the top level (`gen_integrated.py` wires block to block, and the
  four placement-only cells are unrouted inside), so a `match` would not be expected even with the
  tool gap closed. The two routed cells (#343) change this only for the `lcpll_cp` and
  `lcpll_loopfilter` internals, which a per-cell compare covers (last section). DRC is no longer part
  of that reason: `layout/drc/top.drc.json` is `clean` as of PR #248.
- `manifests/sg13g2-lc-pll.signoff.json` is not touched.

Re-run once `klayout-tools#5407` lands; then commit the envelope as `top.lvs.json` and check it with
`klt lvs --check layout/lvs/top.lvs.json`.

## Run 2026-11-13 (`klt 0.9.2.dev883+gd109c11dce60`, klayout 0.30.13): first envelope, `status: mismatch`

Committed: `request.runset.json` (relative paths) and `top.lvs.json` (the envelope).
Reproduce from this directory with
`klt lvs request.runset.json --deck-file <PDK>/libs.tech/klayout/tech/lvs/sg13g2.lvs --format json -o top.lvs.json`
(single local run; the PDK `sg13g2.lvs` runset, `engine: klayout-runset`, deck sha256 `e01bcb1e...`).
`klt lvs --check top.lvs.json`, run from `layout/lvs/`, exits 0: that re-hashes the inputs only and is
**not** an LVS verdict. The LVS verdict is `status: mismatch`.

| Field | Value |
|---|---|
| `status` | `mismatch` (1787 net, 677 device, 16 pin errors; 0 nets / devices / pins matched) |
| `power_connectivity` | `unchecked`: the runset's extracted netlist has no instance-level power pins. This is "does not apply", not "verified". |
| layout `device_census` | `sg13_hv_nmos` 391, `npn13G2v` 137, `rppd` 85, `sg13_hv_svaricap` 32, `cap_cmim` 20, `rhigh` 6, `inductor` 2, `ptap1` 1 |
| reference `device_census` | empty (3 top-level devices, 2 pins) |
| `coverage.checked` | `cap_cmim, inductor, npn13G2v, ptap1, rhigh, rppd, sg13_hv_nmos, sg13_hv_svaricap` |
| `declared_not_recognized` | 35 deck classes absent from this layout (e.g. `npn13G2`, `npn13G2l`, `inductor3`, `ntap1`, `sg13_hv_pmos`) |

Reading it:

- **`npn13G2v` is recognized** on the layout side (137 devices, in `coverage.checked`), as are the
  inductor and the HV varactor. Recognition is no longer the blocker the issue feared.
- **The compare itself is not meaningful yet.** The reference top (`pll_top`) reaches the runset as
  3 subcircuit-call cards (`XPFD`, `XCP`, ...), not primitive devices, so nothing can pair with the
  1782-net flat layout extraction. The 0-matched counts say the two sides were not on the same footing,
  not that 674 devices are individually wrong. How the compare treats the VCO (flat vs black box):
  flat on the layout side, unexpanded on the reference side.
- The ~1.1 MB envelope is committed as evidence of this state, not as a pass. Item 4 stays `unmet`;
  `manifests/sg13g2-lc-pll.signoff.json` is not touched. `layout/drc/top.drc.json` was also still
  `violations` at the time of this run (it went `clean` later, in PR #248 — see the note at the top).
- Needed next (not done here; a hand-flattened reference would be a second, unreviewed netlist):
  a runset-compatible path for a hierarchical subcircuit-call reference. Tracked upstream as `2AMLogic/klayout-tools#5406` (open).

## Per-cell compares (#343, `klt 0.9.3.dev2575+g6bd18bbc8637`, klayout 0.30.12)

Committed under `cells/<cell>/` (request + envelope; `klt lvs --check` re-hashes them). The layout is
the committed `layout/top.gds` with `top` set to the cell, the reference is the cell's own `.subckt` in
`design/netlist/` (`form: subckt-call`; nothing hand-written). **No cell is matched; item 4 stays `unmet` with #37.**
*(Superseded for both routed cells on 2026-12-21: each reads `match` — see "Charge pump routed; both
routed cells match" at the end of this file. Item 4 is unchanged.)*

| Cell | Engine | Status | Reading |
|---|---|---|---|
| `lcpll_loopfilter` (routed) | curated `sg13g2` | `mismatch` | equal 16 / 16 devices (14 `cap_cmim`, 2 `rppd`), 0 paired; layout has a `vsubs` net/pin the converted reference lacks, reference classes upper-case |
| `lcpll_loopfilter` (routed) | `klayout-runset` | `mismatch` | layout 4 devices vs reference 2 (`m=12` multiplier vs drawn units), 0 paired |
| `lcpll_cp` (placement only) | curated `sg13g2` | `mismatch` | 63 flat layout devices vs 4 reference devices in `cp_bias`/`cp_leg_*`/`cp_dumpbuf` hierarchy (`topology.hierarchy_mismatch`); unrouted, so no match expected |

Tool gaps filed generically: `2AMLogic/klayout-tools#6960` (subckt-call reference pairs 0 devices), `#6961`
(gen-compose router cannot wire the charge pump). The curated envelopes carry no `device_census` field and no
`coverage` block in this klt, so the `sg13_hv_pmos` census question stays open for the charge pump; the
`device_classes` list does include `pfet`. The swapped-net negative control is not run: it needs a `match`
baseline to flip, and neither cell has one. It becomes meaningful once the two issues above are fixed.

## Per-cell compares, all six cells (#346, `klt 0.9.3.dev2575+g6bd18bbc8637`, klayout 0.30.12)

The four remaining cells get the #343 treatment: committed request + envelope under `cells/<cell>/`, layout =
committed `layout/top.gds` with `top` set to the cell, reference = the cell's own `.subckt` (`form: subckt-call`,
nothing hand-written). These envelopes pin the `layout/top.gds` stream `90fecb47...`, which is what `main` held when they were produced
(the five #346 routing trials, four remaining cells plus a charge-pump repeat, all came back partial and none
shipped; the loop filter is separate, shipped fully routed 4/4). `main` has since moved to `60ad1ed0...`
(#344, `c1e1155`, supply / external-pin / divider tie-off routing), so on this head `klt lvs --check` reports
`environment.layout_sha256` drift for all seven #346 envelopes and for #347's `lcpll_cp` envelope, which is cited
rather than re-run. This is provenance staleness, not changed readings: the `lcpll_pfd` and `lcpll_lockdet`
requests were re-run against `60ad1ed0...` and gave byte-identical verdicts, device/net counts and category
counts (the top-level routing sits above these cells); the other cells' readings were not re-run. Refreshing the
envelopes is tracked in #413. The charge pump's flatten retry below is new evidence. **Every cell
mismatches; item 4 stays `unmet` with #37 and the swapped-net negative control stays pending everywhere (it needs a
`match` baseline to flip; none exists).**

| Cell | Engine | Status | Reading |
|---|---|---|---|
| `lcpll_pfd` (placement only) | curated `sg13g2` | `mismatch` | 66 layout devices (33 `nfet`, 33 `pfet`), 0 paired, 0 of 201/14 nets matched; flat layout vs 6-circuit reference hierarchy (`EDGEDET`, `SRLATCH`, … appear as reference circuits); 2 `device.body_unverified` (tap conductors unlabelled — the cell is unrouted) |
| `lcpll_pfd` | curated + `flatten_reference` | no envelope | exits 1: `top cell/subcircuit 'pfd' not found in reference netlist` — the flatten path only selects the file's first `.subckt` (`pll_top`), `2AMLogic/klayout-tools#6988`; `request.flatten.json` is committed so the diagnostic reproduces |
| `lcpll_lockdet` (placement only) | curated `sg13g2` | `mismatch` | 40 layout devices (19 `nfet`, 18 `pfet`, 2 `cap_cmim`, 1 `rhigh`), 0 paired, 0 of 120/11 nets matched; hierarchy mismatch + `device.placeholder_value` on 2 reference `CAP_CMIM` instances and 1 `RHIGH` instance |
| `lcpll_lockdet` | curated + `flatten_reference` | no envelope | same #6988 failure (`'lock_detector' not found`) |
| `lcpll_divider` (placement only) | curated `sg13g2` | `mismatch` | 617 layout devices (304 `nfet`, 304 `pfet`, 1 `rppd`, 5 `rhigh`, 3 `cap_cmim`) vs 0 paired, 0 of 1846/19 nets matched; the 4 HBT units drawn by the generator are **not** a curated-deck device class (absent from `device_classes`), so they are invisible to this engine; 1 unresolved reference `NPN13G2V` call |
| `lcpll_divider` | curated + `flatten_reference` | `mismatch` | reference flattens to 617 devices — census equal — but 0 pair: 1234 `device.unmatched`, 2130 `net.unmatched` (unrouted layout), 3 nets / 26 pins matched; envelope committed as `<cell>.flatten.lvs.json` |
| `lcpll_prescaler` (placement only) | curated `sg13g2` | `mismatch` | 80 layout `rppd` (the 129 HBT units are not a curated-deck class — prescaler HBT recognition is **not observed** by this engine, matching the #343 note that the curated envelopes carry no `device_census`/`coverage`); 29 reference `NPN13G2V` calls unresolved (`reference.unresolved_subckt_call`); `device.placeholder_value` applies to 24 reference `RPPD` instances; 0 devices paired |
| `lcpll_prescaler` | curated + `flatten_reference` | `mismatch` | census 80 / 80 `rppd` and the compare engages — 25 devices, 52 nets, 12 pins matched — then `net.split` 110 / `net.merged` 54 (the layout is unrouted, so extracted connectivity cannot agree); envelope committed |
| `lcpll_cp` | curated + `flatten_reference` | `mismatch` | census 63 / 63 devices (the #347 flat-vs-hierarchy asymmetry gone), 0 paired: 63 `device.unmatched`, 212 `net.unmatched`; envelope committed beside #347's plain curated envelope |

What the flatten retries establish: the `topology.hierarchy_mismatch` note's own recommendation (`options.flatten_reference:
true`) is the right shape — divider and charge pump reach an equal device census with it — but no device pairs yet
(#6960 pairing still applies), it cannot even be requested for `pfd`/`lock_detector` whose reference subckt is not the
first of `pll_top.spice` (#6988), and a placement-only layout can at best half-match (prescaler: splits/merges on
unrouted nets). Fields this klt does not emit for these envelopes: `device_census`, `coverage` (only the `klayout-runset` top-level envelope, the committed `top.lvs.json`, carries both; replaying
the curated top-level request exits 1 during conversion on `inductor` and `sg13_hv_svaricap`, so no curated top-level envelope
exists, and the curated per-cell envelopes do not carry them) — the HBT recognition statements above rest on
`device_classes` + `device_parameter_coverage` + the unresolved-call counts, not a census.

Reproduce (needs `klt`, the KLayout Python module and an IHP-SG13G2 PDK; the committed requests use relative paths, so run
from each `cells/<cell>/` directory): `klt lvs request.json --format json -o <cell>.lvs.json`
and `klt lvs request.flatten.json --format json -o <cell>.flatten.lvs.json`. `klt lvs --check` re-hashes the
inputs and currently reports `environment.layout_sha256` drift (`90fecb47...` recorded, `60ad1ed0...` on this head)
for all seven #346 envelopes; it is an input-freshness check, not a verdict.

## Re-run after the duplicate port-label fix (#349, 2026-11-23, `klt 0.9.3.dev3910+g8703ad519ff7`, klayout 0.30.12)

`layout/cells/common.py` no longer keeps `gen-compose`'s own net labels on a routed cell, so the
loop filter carries exactly one label per port at the recorded `port_labels` site (it carried two
per port; the router's copies sat on 10/25 and 30/25). `layout/top.gds` was regenerated on top of
`main` after the #344/#345/#346 merges (`sha256:4b8e6867...`, was `c897060c...` on `main`) and the
three per-cell envelopes above were re-run against it — same commands, same requests, from each
cell's directory. Counts below are measured from `mismatches[]` / `counts` in the committed
envelopes, compared with `main`'s copies:

| Cell | Engine | Status | Change vs `main` |
|---|---|---|---|
| `lcpll_loopfilter` | curated `sg13g2` | `mismatch` | none beyond the input hash (same 16 / 16 devices, 0 paired, `mismatch_count` 31) |
| `lcpll_loopfilter` | `klayout-runset` | `mismatch` | `mismatch_count` 21 -> 18; `counts.pins.layout` 3 -> **0**; `pin.unmatched` 6 -> 3 (the 3 layout-side warnings gone, the 3 reference-side entries remain); `counts.nets` unchanged (layout 5, reference 4, matched 0) and `net.unmatched` unchanged at 9 — three layout nets lost their names (`VIN`/`VCTRL`/`VSS` -> anonymous `$n`), none was added or removed |
| `lcpll_cp` | curated `sg13g2` | `mismatch` | none beyond the input hash |

No net was added or removed: the whole `21 -> 18` delta is the three layout-side pin warnings
disappearing because the runset now recognises no layout pin at all.

**The routed loop filter now presents zero layout pins to the PDK runset.** `counts.pins.layout`
fell 3 -> 0 and all three reference pins (`VCTRL`/`VIN`/`VSS`) remain unmatched, so this is *further*
from an eventual `match`, even though `mismatch_count` fell. Mechanism, inferred from the
before/after pair (the runset deck was not read): the pins the runset recognised came from the
router's texts on the label purposes 10/25 and 30/25 (no-rule label layers, `layout/drc/README.md`);
the surviving stamp writes text on drawing purposes (`126/0` / `67/0` / `8/0`, per `port_labels`),
which the runset evidently does not read as pin text. "One label per port" as implemented is
therefore a label the PDK LVS runset cannot use. This matters beyond #349: item 4 / #37 needs layout
pins to match, and #346 routes the other cells onto the same stamp path. Tracked in #416.

Still no match and no new claim: item 4 stays `unmet` with #37, and the tool gaps (#6960, #6961) are
unchanged. The re-run does show the duplication was not extraction-neutral, contrary to the issue's
"believed benign" impact note.

## Envelope refresh 2026-11-23 (#413, `klt 0.9.3.dev3934+g049acce7a82b`, klayout 0.30.12)

Every committed envelope whose layout input is the integrated `layout/top.gds` is now pinned to the
stream on `main` after #349: `sha256:4b8e6867...`, the same bytes `manifests/layout.attest.json` pins. Before this
refresh (on `main` at `ce39102`) the eleven envelopes pinned three different earlier streams (`90fecb47...` for seven cell
reports, `5e184029...` for `top.lvs.json`; the three loop-filter / charge-pump reports re-run by #349 already pinned
`4b8e6867...`), so
`klt lvs --check` reported `[DRIFTED] environment.layout_sha256` -- provenance staleness, not wrong verdicts.
The eight stale requests (seven cell reports plus top) were re-run once each from their directories (same requests, same commands as above;
`top.lvs.json` with `--deck-file <PDK>/libs.tech/klayout/tech/lvs/sg13g2.lvs`, deck `sha256:e01bcb1e...`, unchanged).
The three #349 envelopes were not re-run: they already record `4b8e6867...`.

| Report | Status | vs the previous envelope |
|---|---|---|
| `top.lvs.json` | `mismatch` | layout side moved with the stream (previous committed run at `ce39102` -> now): nets 1782 -> 1746, devices 674 -> 666, pins 14 -> 19 (layout-side `counts`), still 0 matched; `mismatch_count` 2480 -> 2441. Layout device census: `npn13G2v` 137 -> 139, `rppd` 85 -> 86, `cap_cmim` 20 -> 9 (three classes moved; the 2026-11-13 section's `rppd` 85 / `cap_cmim` 20 are the older values). These are layout-side `counts`, not the error counts the 2026-11-13 section quotes (there 1787 / 677 / 16; the current error-count figures, `category_counts`, are 1751 / 669 / 21). Reference-side pairing limitation (#5406) unchanged. |
| `cells/lcpll_pfd/lcpll_pfd.lvs.json`, `lcpll_lockdet.lvs.json`, `lcpll_divider.lvs.json`, `lcpll_divider.flatten.lvs.json`, `lcpll_prescaler.lvs.json`, `lcpll_prescaler.flatten.lvs.json`, `lcpll_cp.flatten.lvs.json` | `mismatch` | status, `counts` (nets / devices / pins) and `mismatch_count` identical to the previous envelope on all seven. The re-run used a newer `klt` (`0.9.3.dev2575+g6bd18bbc8637` -> `0.9.3.dev3934+g049acce7a82b`), so each of the seven also gained tool-version diagnostics: `device_classes` gained `inductor`; `ignored_layers`, `pin_set_difference` (`deck_synthesized_layout_pins: ["vsubs"]`), `sg13g2_passive_pairing` (`insufficient_evidence`), `mismatches_omitted` (`false`) and `warnings` (top cell has no text on the deck's pin label layers; looks like the already-tracked #416) went from `null` to populated. `lcpll_prescaler.flatten.lvs.json` additionally changed `mismatches` and `net_correspondence` (auto-generated net names). This is tool-version drift, not stream drift. |
| `cells/lcpll_loopfilter/lcpll_loopfilter.lvs.json`, `.runset.lvs.json`, `cells/lcpll_cp/lcpll_cp.lvs.json` | `mismatch` | not re-run; see the #349 section below (already on `4b8e6867...`) |

No verdict changed and item 4 stays `unmet`. The earlier statement in the #346 section that these envelopes pin
`90fecb47...` describes the state when they were produced; this section supersedes it for the pins.
The refreshed `top.lvs.json` records its layout input in the repo-scope form
(`{"scope":"repo","path":"layout/top.gds"}`) instead of the report-relative `../top.gds` string the 2026-11-13
envelope carried.

`scripts/test-layout-top.sh` now enforces the pin (#413): it discovers every committed `*.lvs.json` under
`layout/lvs/` whose recorded layout input is the integrated GDS -- either path form -- and refuses when a
report's `environment.layout_sha256` is stale or missing, naming the file and both hashes, so the next
stream bump fails the layout test at the commit that causes it instead of silently stranding the evidence.
The string-form negative control compares against the unmodified tree's own count, so adding an envelope
does not break it.

## Re-run after moving stamped cell port labels to `/25` (#416, 2026-11-23, `klt 0.9.3.dev4116+ga9885c2c7fa3`, klayout 0.30.12)

Both the PDK LVS runset (`sg13g2.lvs`: `rule_decks/layers_definitions.lvs` +
`general_connections.lvs:57-63`) and `klt`'s curated `sg13g2` `EXTRACTION_DECK.metal_labels` attach
metal pin/net text exclusively from datatype `25` (`8/25`, `10/25`, `30/25`, `50/25`, `67/25`,
`126/25`, `134/25`) and ignore drawing-purpose `*/0` text. `layout/cells/common.py` now maps every
cell's `.subckt` port terminal from `<layer>/0` onto `<layer>/25` (uniformly across routed and
placement-only cells, failing with `PlanError` on any unmapped layer), still stamping strictly one
direct text shape per port. `layout/top.gds` was regenerated (`sha256:1c49ad5d...`, was
`4b8e6867...` on `main`), and all eleven committed `*.lvs.json` envelopes pinning `layout/top.gds`
were re-run from their directories and verified with `klt lvs --check`:

| Report | Engine | Status | Change vs `main` (`4b8e6867...`) |
|---|---|---|---|
| `cells/lcpll_loopfilter/lcpll_loopfilter.runset.lvs.json` | `klayout-runset` (`sg13g2.lvs`) | `mismatch` | **`counts.pins.layout` `0 -> 3`** (matches `counts.pins.reference == 3`); layout nets recover their port names (`VCTRL`, `VIN`, `VSS`, leaving only internal `$1` and `$4` anonymous); `mismatch_count` `18 -> 21` (`pin.unmatched` `3 -> 6`: the 3 layout-side pin entries reappear alongside the 3 reference-side entries, with the runset's own compare grading each pin pair `Match`, while device/net mismatch keeps circuit pairing at 0) |
| `cells/lcpll_loopfilter/lcpll_loopfilter.lvs.json`, `cells/lcpll_cp/{lcpll_cp,lcpll_cp.flatten}.lvs.json`, `cells/lcpll_divider/{lcpll_divider,lcpll_divider.flatten}.lvs.json`, `cells/lcpll_lockdet/lcpll_lockdet.lvs.json`, `cells/lcpll_pfd/lcpll_pfd.lvs.json`, `cells/lcpll_prescaler/{lcpll_prescaler,lcpll_prescaler.flatten}.lvs.json` (9 reports) | curated `sg13g2` | `mismatch` | `counts` (nets / devices / pins), `mismatch_count` and `category_counts` unchanged on all nine; **`warnings` cleared (`[... has no text on the deck's pin label layers. Text is drawn on .../0 ...]` -> `[]`)** on all nine |
| `top.lvs.json` | `klayout-runset` (`sg13g2.lvs`) | `mismatch` | `counts.nets` (`1746 / 5 / 0`) and `counts.devices` (`666 / 3 / 0`) unchanged; `counts.pins.layout` `19 -> 20` (`pin.unmatched` `21 -> 22`, `mismatch_count` `2441 -> 2442`): the `PSP` route (`lcpll_prescaler.OUTP` -> `lcpll_divider.INP`), whose top-level `67/25` label sat over a Metal4-only segment, is now named `'INP,OUTP'` by its `/25` cell port labels, and existing routed islands pick up their connected cell port names (`VSS` -> `'A0,A1,M0,M1,VSS'`, `VDD` -> `'A2,M2,M3,VDD'`, `VCP` -> `'VCP,VIN,VOUT'`, etc.) |

No LVS verdict moved to `match`; item 4 stays `unmet` with #37 and `2AMLogic/klayout-tools#6960` / `#6961`.

## Re-run after klayout-tools#5406 (#37, 2026-11-24, `klt 0.9.3.dev5460+g4f5feb9e7fc4`, klayout 0.30.12)

`2AMLogic/klayout-tools#5406` (native-reader conversion of SG13G2 RF calls) is closed. The runset
request now sets `reference.form: "subckt-call"` (`request.runset.subckt.json`, committed; same layout,
same item-1-derived `top.reference.spice`, nothing hand-flattened). Single local run, PDK `sg13g2.lvs` as
`--deck-file`, envelope committed as `top.subckt.lvs.json` (`klt lvs` exit 3 = `mismatch`):

`klt lvs request.runset.subckt.json --deck-file <PDK>/libs.tech/klayout/tech/lvs/sg13g2.lvs --format json -o top.subckt.lvs.json`

| Field | Value |
|---|---|
| `status` | **`mismatch`**: 0 nets / 0 devices / 0 pins matched; `device.unmatched` 1518, `net.unmatched` 2202, `pin.unmatched` 28 |
| `power_connectivity` | `unchecked` (runset extraction carries no instance-level power pins): "does not apply", not "verified" |
| counts | layout 1746 nets / 666 devices / 20 pins; reference 456 nets / 852 devices / 8 pins |
| layout `device_census` | `sg13_hv_nmos` 391, `npn13G2v` 139, `rppd` 86, `rhigh` 6, `cap_cmim` 9, `sg13_hv_svaricap` 32, `inductor` 2, `ptap1` 1 |
| reference `device_census` | `nfet` 365, `pfet` 363, `RPPD` 81, `SG13_HV_SVARICAP` 32, `RHIGH` 6, `CAP_CMIM` 9, `INDUCTOR` 2; **no bipolar class** although `top.reference.spice` has 34 `npn13G2v` calls |

Reading it:

- Progress vs `top.lvs.json`: the reference now expands to devices (852, was 3 unresolved `X` calls), the
  inductor and HV varactor appear on both sides, and `lc_pll_top` pairs with `pll_top`.
- **`npn13G2v` recognition is observed only on the layout side (139).** The reference census carries no
  bipolar class and no dropped/unresolved entry, so the HBT compare is not covered. Not claimed as recognised.
- Reference MOS appear as generic `nfet`/`pfet` and the layout side as `sg13_hv_nmos` (no layout PMOS class
  is extracted), so nothing can pair; whether that is class mapping or the layout is not separated here.
  Tool-side question filed generically as `2AMLogic/klayout-tools#7836`.
- Not a verdict on the routing: several cells are still placement-level (sections above), so a `match`
  would not be expected even with the tool gap closed.
- VCO treatment: flat on both sides in this run (the reference `vco` subckt is expanded by the reader).
- The swapped-net negative control is not run: it needs a `match` baseline to flip.

`klt lvs --check top.subckt.lvs.json` (from this directory) exited 0 and printed `status: match` on that snapshot; `top.subckt.lvs.json` has since been replaced by the post-`#7836` re-run below.

## Re-run after klayout-tools#7836 (#37, 2026-11-24, `klt 0.9.3.dev5517+g9fff520e45e2`, klayout 0.30.12)

`2AMLogic/klayout-tools#7836` (PR #7841: native `Q`/`M` cards for SG13G2 bipolar and MOS calls under `klayout-runset`) is closed and included in `klt 0.9.3.dev5517+g9fff520e45e2`. Same `request.runset.subckt.json`, the `layout/top.gds` regenerated after the pSD fix (#454; `abf1a394...`, the shipped stream and the pin in the committed envelope), same item-1-derived `top.reference.spice` (`c2b55917...`), same PDK `sg13g2.lvs` (`e01bcb1e...`), nothing hand-flattened or hand-mapped. Single local run, envelope committed as `top.subckt.lvs.json` (`klt lvs` exit 3 = `mismatch`):

`klt lvs request.runset.subckt.json --deck-file <PDK>/libs.tech/klayout/tech/lvs/sg13g2.lvs --format json -o top.subckt.lvs.json`

| Field | Value |
|---|---|
| `status` | **`mismatch`**: 1 net (`TAIL` / `VCO_TAIL`), 2 devices, 1 pin matched; `mismatch_count` 5433, `error_count` 5406 (`device.property` 2, `device.unmatched` 2016, `net.unmatched` 3388, `pin.unmatched` 27 warnings) |
| `power_connectivity` | `unchecked` (runset extraction carries no instance-level power pins): "does not apply", not "verified" |
| `counts` | layout 2903 nets / 1049 devices / 20 pins; reference 493 nets / 975 devices / 9 pins |
| layout `device_census` | `sg13_hv_nmos` 391, `sg13_hv_pmos` 383, `npn13G2v` 139, `rppd` 86, `rhigh` 6, `cap_cmim` 9, `sg13_hv_svaricap` 32, `inductor` 2, `ptap1` 1 |
| reference `device_census` | `sg13_hv_nmos` 365, `sg13_hv_pmos` 363, `NPN13G2V` 121, `RPPD` 83, `SG13_HV_SVARICAP` 32, `CAP_CMIM` 9, `RHIGH` 6, `INDUCTOR` 2 (`reference_source: null`, plus `unnamed_device_instances: 3` for `VCO.RE` / `VCO.REF` / `VCO.TE`) |
| `declared_not_recognized` | 34 deck classes absent from both sides (`sg13_hv_pmos` is in `coverage.checked` and in `recognized_device_classes` on both sides) |

Reading it (separating tool gaps from layout and upstream gaps):

- **`npn13G2v` is now recognized on both sides and actively pairs across case, with an 18-unit census gap fully accounted for.** The 34 `npn13G2v` cards across `top.reference.spice` subcircuit definitions expand to **121** instances (`NPN13G2V: 121`, converted as `Q<n> C B E S npn13G2v le=<El>u we=120n m=<Nx>` per `sg13g2_pr/npn13G2v.sym`) whose emitter multiplicities sum to **137** (`sum(Nx) = 137`). Two HBTs match (`139 - 137 = 2` layout unmatched deficit, `121 - 119 = 2` reference unmatched deficit). The matched devices are `VCO.XQ3` (tail current source) and `VCO.XQ4` (diode-connected bias reference), reported by KLayout's `each_device_pair` as `527 / VCO.XQ3 / Match` and `529 / VCO.XQ4 / Match`; the cross-coupled pair `VCO.XQ1` and `VCO.XQ2` is *not* matched and is listed as `device.unmatched`. The `TAIL` / `VCO_TAIL` net match is a separate result (1 net matched), so the oscillator's cross-coupled core did not pair in this run. The 139 vs 121 difference is **16** uncombined multi-emitter unit cells (`gen_cells.py` draws `Nx=<n>` as `n` unit HBTs; while `lcpll_prescaler` and `lcpll_divider` remain placement-only, parallel unit emitters are unconnected so `BJTDeviceCombiner` cannot collapse 137 units into 121 devices) plus **2** portless dummy HBTs refilling the prescaler's split-input slots (`layout/cells.provenance.json` `input_pair_split`).
- **Remaining `klayout-tools` gaps (`2AMLogic/klayout-tools#7855`, `#7856`):**
  1. `cap_cmim` `X` calls still fall through generic `convert_reference_netlist` (`C... cap_cmim A=... P=...` with `w`/`l` stripped), so `DeviceCustomMIM` sets parameter 0 (`w`) to `0.0` and `sg13g2.lvs`'s `min_caps(1e-18)` purges all 9 reference `CAP_CMIM` before `compare` (`984 - 9 = 975` in `counts.devices.reference`; 0 reference `CAP_CMIM` in `mismatches`).
  2. `rppd`/`rhigh` 3-terminal `X` calls convert with a positional `0` *before* the model (`R... n1 n2 sub 0 rppd ...`), which `sg13g2.lvs`'s `CustomReader` parses as `n1=n2, n2=sub, sub="0"` (shifting `n1` into the instance prefix).
  3. `_attach_reference_source` and `_unresolved_reference_calls` re-read `reference_converted.sp` with plain `NetlistSpiceReader` (no `CustomReader`), failing on valueless `C`/`L` cards and leaving `device_census.reference_source: null` (which fails closed in `klt signoff`) and silencing `reference.unresolved_subckt_call` (`#7855`).
  4. Two paired `sg13_hv_nmos` devices (`314` / `LD.XOR.N4.XMN1`, `338` / `LD.DW.I1.XMN`) have identical primary parameters (`L=0.5, W=2.0, rfmode=0.0`) on both sides yet are reported as `device.property` because `_device_findings` classifies any non-matching two-sided device pair as `device.property` (`#7856`).
- **Layout and upstream gaps in this block (not tool bugs in `klt lvs`):**
  1. **Five of six loop cells are placement-only (unrouted) on this stream:** `lcpll_cp`, `lcpll_pfd`, `lcpll_lockdet`, `lcpll_divider` and `lcpll_prescaler` remain unrouted (`#343`/`#346`, `2AMLogic/klayout-tools#6961`; `lcpll_cp` is routed since the 2026-12-21 #343 pass, last section), which also prevents parallel MOS/HBT combination (`sg13_hv_nmos` 391 uncombined layout units vs 365 simplified reference devices).
  2. **Pinned VCO (`sg13g2-vco@17e49a8`):** VCO ground pin `0` is unrouted at the top level (`2AMLogic/sg13g2-vco#427`), and `design/vco.spice` carries 3 ideal SPICE resistors (`RRE`, `RREF`, `RTE` -> 3 `unnamed_device_instances` on reference) where `vco.gds` draws 3 `rppd` (`86 - 83 = 3`).
  3. **CI pin:** `.github/workflows/signoff.yml` pins `klayout-tools==0.9.1` (latest PyPI/GitHub release is `v0.9.2`, 2026-11-15; bridge release tracked in `2AMLogic/klayout-tools#6897`), which already contains the `#4309` runset allowlist fix (its allowlist lists the `sha256:e01bcb1e...` digest for IHP v0.3.0), but predates `#7841` (native `Q`/`M` cards for bipolar/MOS), the feature missing from CI.
- VCO treatment: flat on both sides. Swapped-net negative control: still not run (needs a `match` baseline to flip).

`klt lvs --check top.subckt.lvs.json` (run from `layout/lvs/`) re-hashes inputs only (`environment.layout_sha256`, `environment.reference_sha256`, `provenance.runset.content_hash`); the LVS verdict remains `status: mismatch`. The envelope records an absolute deck path and `--check` re-reads that deck, so on a host without it `--check` exits 4 (seen in review). The envelope now committed is the post-#454 run (`layout_sha256` `abf1a394...`); the replay steps are in the #454 section below. Item 4 stays `unmet`; `manifests/sg13g2-lc-pll.signoff.json` is not touched.

## High-voltage pMOS extraction after the pSD implant fix (#454)

With `klt 0.9.3.dev5517+g9fff520e45e2`, the native runset extracts 383
`sg13_hv_pmos` devices on the layout side (previously zero) and reports 363 on
the reference side. In the regenerated stream, `Activ & NWell & pSD`
(`1/0 & 31/0 & 14/0`) has 33 merged regions in the PFD, 28 in the charge pump,
18 in the lock detector and 304 in the divider. The runset compare still reports
`mismatch`. T1 item 4 remains open under #37.

To replay the native deck paths in the refreshed DRC and LVS envelopes, point
`layout/build/pdk` at the IHP-Open-PDK v0.3.0 install containing `ihp-sg13g2/`.
Run these commands from the repository root with `PDK_ROOT` set to that install.

```sh
mkdir -p layout/build
ln -s "$PDK_ROOT" layout/build/pdk  # once per checkout
klt drc --check layout/drc/top.crosscheck.json
(cd layout/lvs && klt lvs --check top.subckt.lvs.json)
```

## Charge pump routed; both routed cells match (#343, 2026-12-21, `klt 0.9.3.dev5517+g9fff520e45e2`, klayout 0.30.13)

`lcpll_cp` is routed intra-cell (`layout/README.md`) and `layout/top.gds` moved to `sha256:0abf2a03…`
(was `abf1a394…`). Every committed envelope under `layout/lvs/` was re-run on that stream from its own
directory with the commands recorded above; `klt lvs --check` exits 0 on each of them (`[OK]` on
`environment.layout_sha256`, `environment.reference_sha256` and the deck or runset hash).

| Envelope | Request | Status | Counts (layout / reference / matched) |
|---|---|---|---|
| `cells/lcpll_cp/lcpll_cp.flatten.lvs.json` | `request.flatten.json` — curated `sg13g2`, `options.flatten_reference: true` | **`match`** | devices 63 / 63 / 63 (`nfet` 35, `pfet` 28), nets 18 / 18 / 18, pins 6 / 6 / 6 |
| `cells/lcpll_cp/lcpll_cp.lvs.json` | `request.json` — curated, hierarchical reference | `mismatch` | devices 63 / 4 / 0, nets 18 / 12 / 0, pins 6 / 6 / 0 |
| `cells/lcpll_loopfilter/lcpll_loopfilter.lvs.json` | `request.json` — curated `sg13g2` | **`match`** | devices 16 / 16 / 16 (14 `cap_cmim`, 2 `rppd`), nets 4 / 4 / 4, pins 3 / 3 / 3 |
| `cells/lcpll_loopfilter/lcpll_loopfilter.runset.lvs.json` | `request.runset.json` — `klayout-runset`, PDK `sg13g2.lvs` | `mismatch` | devices 5 / 2 / 0 (census `rppd` 2, `cap_cmim` 3 vs `RPPD` 2, `CAP_CMIM` 3), nets 4 / 4 / 0, pins 3 / 3 / 0 |

On the integrated stream the native runset names `INN,OUTN,PSN` and `A0,A1,M0,M1,VSS`
as separate nets. The metal-and-via probe in `scripts/check-top-connectivity.py` also
checks PSP and VCP. Top-level LVS still reports `DN,FB` on one conductor. Both names
also shared a conductor in the base layout at `9183811` (#37).

Reading the two matches:

- **How the compare treats `cp`'s hierarchy** (`cp_bias`, `cp_leg_p`, `cp_leg_n`, `cp_dumpbuf`). The
  layout side extracts one flat circuit of 63 devices, so the hierarchical reference cannot pair: the
  hierarchical request reads `topology.hierarchy_mismatch` (5 reference circuits against 1 layout
  circuit, 4 reference devices at the top level). The committed `request.flatten.json` sets
  `options.flatten_reference: true`: `klt lvs` itself substitutes every subcircuit call in place and
  the compare then pairs all 63 devices. The flattening is machine-recorded as
  `category_counts.topology.flattened: 1`. No netlist is written or edited by hand.
- **The `sg13_hv_pmos` census question the issue raised is answered.** The charge pump's
  `device_parameter_coverage` reads `nfet` 35 / 35 and `pfet` 28 / 28 (layout / reference), `W` and
  `L` compared on every MOS; `sg13g2_passive_pairing` is `all_devices_paired` and `body_verification`
  is `verified` (63 inspected, 0 findings), so the `nfet` ring ties and the `pfet` n-well ties hold.
  The curated engine emits no `device_census` key (only the runset engine does);
  `device_parameter_coverage` is its per-class layout-versus-reference count.
- **What a `match` does not compare** is machine-recorded in `category_counts` and the per-device
  records, not in `warnings[]` (empty in both envelopes): the loop filter's passive values are
  placeholder-excluded on the reference side (`device.placeholder_value: 2`,
  `device.geometry_not_compared: 2`), so its 16 devices pair on topology; MOS `AS`/`AD`/`PS`/`PD` are
  secondary parameters KLayout does not compare.
- **The runset engine on the loop filter** still mismatches: its device census is not on the same
  footing as the curated engine's (multiplier cards against drawn units). The curated envelope is the
  per-cell verdict; the runset envelope is committed as the record of that reading.
- **Swapped-net negative controls.** `scripts/test-lvs-cells-negative.sh` first requires a live
  `match` with the original reference, using `request.flatten.json` for the charge pump and
  `request.json` for the loop filter. Changing only the `XIUP_N` gate from `UP` to `DN` or the
  `XC2` node from `VIN` to `VCTRL` produced `mismatch` in the respective scratch comparison.

The placement-only cells were re-run on the same stream and still read `mismatch`, as in the sections
above: `lcpll_divider` (667 layout devices after its cell was regenerated from the current
`divider.spice`, 617 before; 0 paired either way), `lcpll_pfd` (66, 0 paired), `lcpll_lockdet` (40, 0
paired), `lcpll_prescaler` (80, 25 paired under `flatten_reference`, as before). Top level:
`top.subckt.lvs.json` is `mismatch` with 14 nets, 25 devices and 3 pins matched (1 / 2 / 1 on the
previous stream) out of 2878 / 1059 / 21 layout and 493 / 975 / 9 reference; `top.lvs.json` is
`mismatch` with nothing matched, its layout census now `sg13_hv_nmos` 394 (was 391) and
`sg13_hv_pmos` 390 (was 383). Item 4 stays `unmet` with #37: these are per-cell compares against
per-cell references, not the integrated-top compare.

## Re-run on klt 0.10.10 with the VCO resistors bound (#37, 2026-12-21, `klt 0.10.10.dev164+g4807f4dd4b42`, klayout 0.30.12)

Same stream (`layout/top.gds` `0abf2a03…`), same item-1-derived `top.reference.spice` (`c2b55917…`), same PDK
`sg13g2.lvs` (`e01bcb1e…`); nothing hand-flattened or hand-edited. Single local runs from this directory with the
committed requests:

```
klt lvs request.runset.subckt.json --deck-file ../build/pdk/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs --format json -o top.subckt.lvs.json
klt lvs request.runset.json --deck-file ../build/pdk/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs --format json -o top.lvs.json
```

**What changed in the requests.** This `klt` stops before the compare (exit 1, no envelope) on the three model-less
resistors of the pinned VCO netlist (`RTE`, `RREF`, `RRE` in circuit `vco`): `missing PDK model; use rppd, rhigh or
rsil with w, l and an explicit substrate node`. Both runset requests now bind them with `reference.ideal_passives`
to `rppd`, `w=1.0u`, `l=7.468u / 79.048u / 15.206u`, substrate `VSS`. None of that is chosen here: it is the pinned
VCO's own schematic-to-layout map, `.fetched/sg13g2-vco/layout/vco_manifest.json` (`device_map[]` ->
`SG13_dev/rppd`, `devices.rppd_{rte,rref,rre}.params`, `resistor_sizing`). `klt` rewrites only the runset's
temporary input; the reference file is unchanged (`reference_sha256` `c2b55917…` as before) and the envelope
echoes the binding as `reference_conversion.ideal_passives`. The subckt-call request also declares
`options.power_connectivity.expected_nets` for `VDD`, `VDDV` and `VSS`, which earlier `klt` builds refused for
this reference form.

| Field | `top.subckt.lvs.json` before (klt 0.9.3) | now |
|---|---|---|
| `status` | `mismatch` | **`mismatch`** |
| matched nets / devices / pins | 14 / 25 / 3 | **17 / 68 / 5** |
| counts, layout / reference | nets 2878 / 493, devices 1059 / 975, pins 21 / 9 | nets 2878 / 493, devices 1059 / **984**, pins 21 / 9 |
| `mismatch_count`, `error_count` | 5341, 5317 | 5251, 5231 |
| `category_error_counts` | `device.property` 1, `device.unmatched` 1982, `net.unmatched` 3334 | `device.connectivity` 1, `device.unmatched` 1905, `net.unmatched` 3325 |
| `pin.unmatched` (warnings) | 24 | 20 |
| reference `RPPD` (layout 86) | 83 | **86** |
| `device_census.reference_source` | `null` | populated |
| `coverage.skipped` | 34 deck classes and `<unnamed>` | 34 deck classes |
| `power_connectivity` | `unchecked` | `unchecked` |

`top.lvs.json` (raw cards, no `form`) keeps its verdict and counts (0 matched, 164
`reference.unresolved_subckt_call`); its three resistors now read as `RPPD` (`reference_source` `{RES: 3}` ->
`{RPPD: 3}`, reference census `{}` -> `{RPPD: 3}`) and its `<unnamed>` skip is gone. It stays the record of the
raw-card route, which `top.subckt.lvs.json` supersedes.

Reading it:

- **The three tool gaps listed under #7836 read as fixed.** `CAP_CMIM` 9 / 9 and `RPPD` 86 / 86 agree on both
  sides, `reference_source` is populated, the `<unnamed>` skip is gone, and the one equal-parameter device pair
  the comparer joins differently is now `device.connectivity` (`373` / `PFD.LU.NQ.XMN1`), not `device.property`
  (`2AMLogic/klayout-tools#7855`, `#7856` are closed).
- **`npn13G2v` and the VCO.** 38 of the VCO's 41 reference devices pair: `XQ1`-`XQ4`, all 32 `SG13_HV_SVARICAP`,
  `L2` and `RREF` (before: `XQ3` and `XQ4` only). Unmatched: `VCO.TE` and `VCO.RE` (`RPPD`), whose lower terminal
  is the VCO ground pin `0`, a net the layout keeps to itself (`layout/README.md`: not routed at the top level)
  while `build_reference.py` maps node `0` to the port `VSS`; and `VCO.L1` (`INDUCTOR`), on `VOP`, the one tank
  node whose paired nets differ in connectivity. The census gap is unchanged: layout 139 vs reference 121, the
  18 units being 16 uncombined multi-emitter units and 2 portless dummies (section above). The compare treats the
  VCO flat on both sides; the pinned `vco` subckt is expanded by the reader.
- **Everything else unmatched on the reference side is in the four placement-only cells**: `DIV` 612, `PS` 195,
  `PFD` 65, `LD` 40 (915 of 984 devices); no charge-pump or loop-filter device is unmatched there. Routing them
  is #665. The layout side has 75 more unmatched devices than the reference side (990 vs 915): 29
  `sg13_hv_nmos`, 27 `sg13_hv_pmos`, 18 `npn13G2v` and 1 `ptap1` (the guard-ring tap, which has no reference
  device). A multiplier card is one reference device against the units drawn for it (the charge pump's `m=` cards
  alone account for 40), and parallel and multi-emitter units combine only once their terminals are wired.
- **Pins.** 5 of 9 reference pins match; `FB`, `IREFPS`, `LOCK` and `REF` do not. 16 layout pins are layout-only:
  `0`, `RE`, `TE`, `NBIAS`, `TAIL`, `UP`, `MC`, `REF`, `LOCK`, `DN,FB`, `VIN,VOUT`, `INP,OUTP`, `IREF,IREFPS`,
  `INN,OUTN,PSN`, `INP,LB,OUTP,VOP`, `INN,LB,OUTN,VON`. One conductor still carries both `DN` and `FB`, which
  the reference keeps apart (`XPFD REF FB UP DN`, `XDIV ... MC FB`): a top-level connection that a `match`
  needs removed.
- `power_connectivity` stays `unchecked` with the nets declared: the runset's flat extraction carries no
  instance-level power pins, so this is "does not apply", not "verified".
- `klt lvs --check` exits 0 on both envelopes from this directory (`[OK]` on the layout, reference and runset
  hashes, no tool-version drift). It re-hashes inputs and prints `status: match` for that consistency only; the
  LVS verdict is `status: mismatch`.

Still not a `match`, so the top-level swapped-net negative control is still not run (it needs a `match` baseline to
flip). Item 4 stays `unmet`; `manifests/sg13g2-lc-pll.signoff.json` is not touched. What a `match` still needs:
the four cells routed (#665), the `DN` / `FB` conductor separated, and a top-level tie of the VCO ground pin `0`
(its exposure upstream, `2AMLogic/sg13g2-vco#427`, is not in the pinned `17e49a8`).

## VCO pin bump and ground tie (#670, 2026-12-21, top level `klt 0.10.10.dev175+g9d5339f659a0`, klayout 0.30.12)

`reuse.lock.json` moved the VCO to `sg13g2-vco@bbed39f`, whose stream exposes its ground `0` as a TopMetal2
landing, and `layout/gen_integrated.py` ties that landing to the `VSS` landing (`layout/README.md`).
`layout/top.gds` is `sha256:3828d127…` (was `0abf2a03…`). Every committed envelope under `layout/lvs/` was re-run
on it from its own directory with the commands recorded above: the two top-level requests with the host `klt`
(the `0.10.10` line of the previous section), the ten cell requests with the recorded build
`0.9.3.dev5517+g9fff520e45e2` (klayout 0.30.13). `scripts/lvs_fresh_check.py` reports all 12 pinning `3828d127…`.

**The reference moved with the layout, for two reasons.** `top.reference.spice` is `build_reference.py`'s output, so
its header now names `bbed39f` (the commit is read from the lock, no longer hardcoded). And the committed file had
not been rebuilt since `e660442` replaced the divider's M/A counters, so the rebuild also brought the `divider`
cards up to the current item-1 netlist: reference `sg13_hv_nmos` 365 -> 391, `sg13_hv_pmos` 363 -> 386, nets 493 ->
514, devices 984 -> 1033. Every earlier top-level section above therefore compared against a reference that
pre-dated that netlist change; not addressed here beyond rebuilding it.

| `top.subckt.lvs.json` | `0abf2a03…`, committed reference (previous section) | `3828d127…`, control: previous reference body | `3828d127…`, committed reference |
|---|---|---|---|
| `status` | `mismatch` | `mismatch` | **`mismatch`** |
| nets layout / reference / matched | 2878 / 493 / 17 | 2877 / 493 / 17 | 2877 / 514 / 17 |
| devices layout / reference / matched | 1059 / 984 / 68 | 1058 / 984 / **70** | 1058 / 1033 / **70** |
| pins layout / reference / matched | 21 / 9 / 5 | **20** / 9 / 5 | **20** / 9 / 5 |
| `mismatch_count` | 5251 | 5244 | 5314 |
| `device.unmatched`, `net.unmatched` | 1905, 3325 | 1900, 3324 | 1949, 3345 |
| layout-only pins | 16, starting with `0` | 15 | 15 |

The control column is a one-off scratch run of the same request against the committed reference with only its
header changed (`c2b55917…` body); it is not committed. It isolates the layout: the right-hand column differs from
it only through the reference's divider cards.

**What the tie changed, read from the envelope.**

- **`VCO.TE` and `VCO.RE` pair.** Both leave `device.unmatched` (reference side), and the layout loses the net
  `0` and its pin: layout nets 2878 -> 2877, layout pins 21 -> 20, the `pin '0' of circuit 'lc_pll_top' is present
  only on the layout side` warning is gone. The conductor check in `scripts/check-top-connectivity.py` shows the
  VCO's TopMetal2 `0` landing on the `VSS` conductor.
- **The layout census loses its one `ptap1`** (1059 -> 1058 devices, `coverage.checked` no longer lists `ptap1`).
  Before the tie that device was an unmatched layout device with no reference counterpart, on the top-level guard
  ring. The runset deck was not read; the tie is the only layout change that touches it, the ring's net now also
  carrying the VCO's `0` text.
- **Still `mismatch`, and still not a verdict on the tie's neighbours.** Nets `RE` / `VCO.RE` and `TE` / `VCO.TE`
  stay "paired but their connectivity differs", as before: other devices on those nets do not pair
  (`VCO.L1` is still the one VCO device without a counterpart). `VCO.XQ1`-`XQ4`, the 32 `SG13_HV_SVARICAP`,
  `L2` and `RREF` pair as in the previous section. Everything else unmatched on the reference side is in the
  four placement-only cells (#665), now counted against the rebuilt divider cards; `power_connectivity` stays
  `unchecked` ("does not apply", not "verified").

`top.lvs.json` (raw cards) keeps its verdict and its 164 `reference.unresolved_subckt_call`; its layout side
moves with the stream (2877 nets, 1058 devices, 20 pins, still 0 matched).

**Per-cell envelopes.** `status`, `counts`, `mismatch_count` and category counts are identical to the previous
envelope for all ten: `lcpll_cp.flatten` and `lcpll_loopfilter` (`curated sg13g2`) are `match`, the other eight
`mismatch`, with the readings recorded in the sections above. Only the pinned stream and the producer line moved.

Item 4 stays `unmet`; `manifests/sg13g2-lc-pll.signoff.json` is regenerated for items 2 and 3 only. What a `match`
still needs: the four cells routed (#665), the `DN` / `FB` conductor separated, and the VCO-internal pairs around
`TE` / `RE`.

## PFD and lock-detector channel routing (#665, 2026-12-21)

At #665 all 14 LVS envelopes referred to stream `3115dce032c65298c39fc21c6f940d05ec0225bf27cde3abbd1718ac4d1d2fea`.
From each cell directory, `klt lvs request.flatten.json --format json -o <cell>.flatten.lvs.json`
selects the named subcircuit in the committed `design/netlist/pll_top.spice`. The generator and
curated comparison used `klt 0.9.3.dev5517+g9fff520e45e2`, Python KLayout 0.30.13 and IHP Open PDK
v0.3.0 (`5cccb161`). Counts below are layout / reference / paired.

| Flattened reference | Verdict | Devices | Nets | Pins |
|---|---|---|---|---|
| `pfd` | match | 66 / 66 / 66 | 37 / 37 / 37 | 6 / 6 / 6 |
| `lock_detector` | mismatch | 40 / 40 / 39 | 23 / 24 / 20 | 5 / 5 / 5 |

The PFD pairs 33 nMOS and 33 pMOS. The lock detector pairs all 19 nMOS, 18 pMOS and two
`cap_cmim`. Both comparisons verify the MOS bodies and compare W and L. Diffusion areas and
perimeters are secondary parameters. The lock-detector passive comparison excludes placeholder
C/R values and secondary capacitor A/P and resistor L/W/A/P. The hierarchical requests for
these two cells still return `mismatch`. The PFD negative control moves the gate of the single
4 µm `XMN` in `inv2x_hv` from A to VSS in a scratch copy. The same request then returns `mismatch`.

The lock-detector envelope reports `device.unmatched` for `PU` and `net.merged` for `SUB!`.
Running `klt extract layout/top.gds --top lcpll_lockdet --deck sg13g2` gives the 500 × 0.5 µm
`rhigh` a VSS bulk. Its schematic card reads `XRPU VDD VWIN sub! rhigh`. The p-substrate is shared
with the nMOS VSS taps, so wiring a separate tap island cannot give the resistor an independent body.
The authoritative SG13G2 source needs a substrate-net decision before a matching comparison and a
positive-to-negative control can be recorded. The SG13CMOS5L sibling corrected this terminal in
its schematic. [SG13G2 dependency](https://github.com/2AMLogic/sg13g2-lc-pll/issues/677) · [Sibling source correction](https://github.com/2AMLogic/sg13g2-pll/pull/138)

The charge-pump flattened comparison and the loop-filter curated comparison still match, with
63 and 16 paired devices respectively. All three matching requests turn to mismatches in
`scripts/test-lvs-cells-negative.sh`. The loop-filter native runset still mismatches. The divider
and prescaler remain placement-only, with zero and 25 devices paired in their flattened curated
comparisons. Those comparisons omit HBT extraction.

Both top-level requests ran with `klt 0.10.10.dev175+g9d5339f659a0` and native KLayout 0.30.12.
`top.subckt.lvs.json` records 1058 / 1033 / 175 devices, 2620 / 514 / 70 nets and 21 / 9 / 8 pins.
The preceding stream paired 70 devices, 17 nets and five pins. The raw-card runset pairs zero.
Every envelope passed `klt lvs --check` from its report directory.

## Lock-detector resistor body resolved (#677, 2026-12-21, DR-009)

The corrected reference and regenerated layout now agree. The shipped stream is
`layout/top.gds` `313a9f3f…`. The nMOS rings already tie the substrate to VSS, so regeneration
removes the redundant `lcpll_lockdet_subtap` ring and route. `design/netlist/pll_top.spice` was
regenerated through `design/netlist.sh` (`klt netlist`) from the repo-local `design/lock_detector.sch`, the
pinned cell with one recorded change, `RPU`'s body on `VSS` instead of the floating `sub!`
([`DR-009`](../../spec/decision-records/DR-009-lock-detector-rpu-body-on-vss.md)); its `lock_detector` card is
now `XRPU VDD VWIN VSS rhigh w=0.5u l=500u m=1 b=0`, and no other card changed. `top.reference.spice` was
rebuilt by `build_reference.py` (the same three lines move). All fourteen envelopes were replayed
from their committed requests by `scripts/lvs_replay.py` with the producer builds listed above.
The six envelopes below use `klt 0.10.10.dev246+gee6e74a21e78`, KLayout module 0.30.14 for the curated
compares and native KLayout 0.30.12 for the runset ones. Counts are layout / reference / paired.

| Envelope | Verdict | Devices | Nets | Pins | Reading |
|---|---|---|---|---|---|
| `cells/lcpll_lockdet/lcpll_lockdet.flatten.lvs.json` | **match** | 40 / 40 / 40 | 23 / 23 / 23 | 5 / 5 / 5 | was `mismatch`, 39 / 20 paired with `device.unmatched` on `PU` and `net.merged` on `SUB!` |
| `cells/lcpll_lockdet/lcpll_lockdet.lvs.json` | `mismatch` | 40 / 3 / 0 | 23 / 10 / 0 | 5 / 5 / 0 | hierarchical reference against the flat cell, as for `pfd` and `cp`; unchanged reading |
| `cells/lcpll_pfd/lcpll_pfd.flatten.lvs.json` | match | 66 / 66 / 66 | 37 / 37 / 37 | 6 / 6 / 6 | unchanged reading |
| `cells/lcpll_pfd/lcpll_pfd.lvs.json` | `mismatch` | 66 / 0 / 0 | 37 / 14 / 0 | 6 / 6 / 0 | unchanged reading |
| `top.subckt.lvs.json` | `mismatch` | 1058 / 1033 / 176 | 2620 / 513 / 71 | 21 / 9 / 8 | was 175 / 70 paired of 514 reference nets: one device and one net more pair, and the reference has one net fewer, which is `SUB!` leaving it |
| `top.lvs.json` | `mismatch` | 1058 / 3 / 0 | 2620 / 5 / 0 | 21 / 2 / 0 | unchanged reading |

The lock detector now pairs all 19 nMOS, 18 pMOS, both MIM capacitors and the `rhigh`. **Body checks are
retained, not waived**: `options.ignore_mos_bulk` is `false`, `body_verification` is `verified` (37 MOS bodies
inspected, no finding) and `sg13g2_passive_pairing` is `all_devices_paired`, where it read
`insufficient_evidence` before. The `net_correspondence` pairs layout net `$12` with `VWIN`
(`$40.b` / `PU.b`) and VSS with VSS, including the resistor body (`$40.w` / `PU.w`).
The envelope holds no `SUB!`. The six remaining
`mismatches` are warnings that say what a `match` does not compare: placeholder C and R values, secondary
capacitor A/P and resistor L/W/A/P, the reference `RPPD` class with no layout device, and the flattening.

**Swapped-net control.** `scripts/test-lvs-cells-negative.sh` gained the lock-detector case, and the control now
runs for this cell because its baseline matches. With only `XRPU`'s body moved from `VSS` to `VDD` in a scratch
copy of the reference, the same `request.flatten.json` returns `mismatch`: 39 of 40 devices and 20 of 23 nets
paired, `device.unmatched` on `PU` (layout `$40`, `rhigh`) and a `topology` error on `VWIN`
with structural id `PU.b`. The resistor's two terminals are unchanged in that copy, so the compare flips on the body terminal
alone. The loop-filter, charge-pump and PFD cases still flip; 4 of 4 pass.

**Freshness.** All 14 committed envelopes pin the shipped stream and their current reference files.
All 14 pass `klt lvs --check` with the same tool that produced each report. The eight reports for the
charge pump, divider, loop filter and prescaler use their preceding producer build
(`0.9.3.dev5517+g9fff520e45e2`), so only the stream digest changed in those envelopes.
All 14 preserve their previous corrected-reference verdicts, counts and error counts. The top-level
reports and the flattened lock-detector report have changed internal layout identifiers after the
layout regeneration. The four negative controls were also re-run with the newer build.

Item 4 stays `unmet` with #37: the per-cell lock-detector compare is now a `match`, and the integrated-top
compare still is not.

## Prescaler native comparison (#665, 2026-12-22)

From `layout/lvs/cells/lcpll_prescaler`, the following request compares the cell in the shipped
stream with `prescaler` from `design/netlist/prescaler.spice` (`add4d3b3…`).

```sh
klt lvs request.runset.json --deck-file ../../../build/pdk/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs \
  --format json -o lcpll_prescaler.runset.lvs.json
klt lvs --check lcpll_prescaler.runset.lvs.json
```

The IHP Open PDK v0.3.0 runset (KLayout 0.30.12, klt `0.10.10.dev246+gee6e74a21e78`)
returns **match** in strict top-port mode. Both sides have 116 `npn13G2v` and 80 `rppd`
after runset simplification. All 196 devices, 141 nets and eight pins pair. The layout draws
129 active unit HBTs including the two tank-input singletons. The comparison uses the stock
runset with no device or parameter exclusions supplied in the request. The envelope contains
a class census but no per-parameter coverage report. The separate instance-level power check
reports `unchecked`. [Native LVS envelope](cells/lcpll_prescaler/lcpll_prescaler.runset.lvs.json)

In the routed trial with the two physical dummy HBTs, all 196 reference devices paired, but the
runset found two extra devices, their six floating terminal nets and different connectivity on
VSS. Keeping the slots vacant removes that discrepancy. Changing only the base of `mc_conv.XQM1`
from `bm` to `vr` returns `mismatch` in the swapped-net control. The four earlier controls also pass.

The curated requests still return `mismatch`. With `flatten_reference`, that engine pairs
80/80 resistors, 108/141 nets and 8/8 pins. It lacks HBT extraction. All 15 committed LVS
envelopes were replayed and freshness-checked against stream `b6575b6f…`.

## Divider native comparison (#665, 2026-12-22)

From `layout/lvs/cells/lcpll_divider`, the following request compares the cell in the shipped
stream with `divider` from `design/netlist/divider.spice` (`f3ff0cd8…`), unmodified.

```sh
klt lvs request.runset.json --deck-file ../../../build/pdk/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs \
  --format json -o lcpll_divider.runset.lvs.json
klt lvs --check lcpll_divider.runset.lvs.json
```

The IHP Open PDK v0.3.0 runset (KLayout 0.30.12, klt `0.10.10.dev246+gee6e74a21e78`)
returns **match** in strict top-port mode. All 664 devices, 311 nets and 14 pins pair. Both
sides have 327 `sg13_hv_nmos`, 327 `sg13_hv_pmos`, one `npn13G2v`, one `rppd`, five `rhigh` and
three `cap_cmim` after runset simplification: the layout's four HBT units combine into the
reference's `Nx=4` device, and 329 drawn MOS units per flavour combine to 327. The comparison
uses the stock runset with no device or parameter exclusions supplied in the request. The
envelope contains a class census and reports every passive paired, but no per-parameter coverage
report. The separate instance-level power check reports `unchecked`.
[Native LVS envelope](cells/lcpll_divider/lcpll_divider.runset.lvs.json)

Changing only the base of `cml2cmos.XQT` from `IREF` to `vb` returns `mismatch` in the
swapped-net control. The five earlier controls also pass.

The curated requests still return `mismatch`. With `flatten_reference`, that engine now pairs
667/667 devices, 311/311 nets and 14/14 pins and reports eight findings: the HBT call it cannot
resolve, three passive values it does not compare and their placeholders, and the flattening
note. Before routing it paired no device.

**Top level.** The native subcircuit-call comparison returns `mismatch` with 20 findings: seven
errors, twelve warnings for pins the layout labels and the reference does not export, and one
known-limitation note. It pairs 1,032 of 1,033 devices and 507 of 513 nets. The errors are the
VCO inductor `VCO.L1`, whose extracted `w`, `s` and `d` differ from the reference, and six nets
paired with different connectivity: `VSS`, `VOP`, `VDDV` and the VCO's `NBIAS`, `RE` and `TE`.
The note names the runset's terminal order on a mirrored `inductor2`. No error is left on a loop
cell. The cause of the `NBIAS`, `RE` and `TE` differences was not investigated here. The raw-card
top-level request still pairs nothing (1,741 findings). Item 4 stays `unmet` (#37).

On the first integrated stream with the routed divider, which is not committed, the same
comparison had 25 findings. Three were errors on `MC`: `DIV.A.S1.BQ.XMN`, `DIV.A.S1.BQ.XMP` and
`PS.89.MC.XRIN` paired with different connectivity, and the layout had one net fewer than the
reference. A top-level tower pad joined `MC` to the prescaler's `bm` node; the stream had carried
it since the prescaler was integrated. [Cause and fix](../README.md#divider-routing-and-integration-665-2026-12-22)

All 16 committed LVS envelopes were replayed and freshness-checked against stream `d52b2dce…`.

## What the top-level mismatch consists of (#37, 2026-12-23)

Same stream `d52b2dce…`, reference `e8ef6fad…` and runset `e01bcb1e…` as the divider section above, on
klt `0.10.11.dev458+gecca3f18db03` with KLayout 0.30.12. That klt reproduces the seven errors on the
unchanged request, so the drop to four comes from the request.

**Three errors were a wrong length in the requests.** `NBIAS`, `RE` and `TE` each touch one of the
VCO resistors the requests bind with `ideal_passives`. The requests used the lengths the VCO asked its
PCell for. The VCO draws on the 5 nm grid, and its own LVS reference uses the gridded lengths
(`sg13g2-vco@bbed39f`, `layout/PROVENANCE.md`, transformation T4).

| Resistor | Bound before | On the 5 nm grid, bound now | Extracted |
|---|---|---|---|
| `RTE` | 7.468 µm | 7.47 µm | 7.47 µm |
| `RREF` | 79.048 µm | 79.05 µm | 79.05 µm |
| `RRE` | 15.206 µm | 15.205 µm | 15.205 µm |

The report did not name the resistors. klt counts a pair that differs only in a parameter as matched
and shows errors on its nets instead (`2AMLogic/klayout-tools#10564`).

**The other four errors are `VCO.L1` and the nets on it**, `VSS`, `VOP` and `VDDV`. The runset orders an
inductor's two terminals by x position. `L1` is the mirrored spiral, so its terminals read reversed
however it is wired; its `w`, `s` and `d` are inside the runset's 5 % tolerance. The runset's
`run_mode=deep` was tried in a scratch run and does not help: `L1` stays reversed, and the `vco` cell
then fails by itself because its ground is tied only at the top level.

**Five port-name errors come next.** The runset checks top-level port names only after everything else
matches, so the committed report does not show them. A scratch reference with `L1`'s terminals exchanged
pairs all 1,033 devices, 513 nets and nine pins, and then fails on:

| Layout net | Reference port | Where the extra names come from |
|---|---|---|
| `0,A0,A1,M0,M1,VSS` | `VSS` | the VCO's ground label; the divider's strapped inputs |
| `A2,M2,M3,VDD` | `VDD` | the divider's strapped inputs |
| `IREF,IREFCP` | `IREFCP` | the charge pump's `IREF` pin |
| `IREF,IREFPS` | `IREFPS` | the prescaler's and divider's `IREF` pins |
| `LA,VDD,VDDV` | `VDDV` | the VCO's inductor and supply labels |

The runset flattens the layout, so a cell's own pin labels join the top-level net names. The per-cell
comparisons take their port names from those same labels in the same stream, so the labels cannot
simply be dropped. No fix was tried here.

**That scratch run is not item-4 evidence.** A comparison with a changed input is diagnostic only
(operator ruling, `2AMLogic/klayout-tools#6914`), and `sg13g2-vco#162` rules that port-name findings
of this kind are not waived. Item 4 stays `unmet`. It needs:

- a runset or VCO release in which `L1` compares in order. The VCO has the same open problem on its own
  layout (`2AMLogic/sg13g2-vco#62`);
- the port names above resolved without losing the per-cell matches.

`python3 scripts/check_top_lvs_residual.py` reproduces all of this. It checks the bound lengths against the
pinned VCO manifest, that the committed report fails on `L1` alone, that the scratch run leaves exactly the
five port names, and that exchanging `UP` and `DN` at the charge pump is caught. It passes 4 of 4 on this
stream. It needs the PDK, so CI does not run it.

The script takes the runset from `--deck-file PATH`, or from `layout/build/pdk` without the flag, and
needs no link when the flag is given. It refuses a runset whose sha256 is not the one
`top.subckt.lvs.json` records, before any comparison. That digest covers `sg13g2.lvs` alone: klt does not
record the `rule_decks/` files the runset includes, so the script cannot check them. A bound length must
carry its micrometre suffix (`7.47u`); a bare `7.47` is metres in SPICE and fails the length check.
`scripts/test_check_top_lvs_residual.py` covers these input checks over a stub klt, and CI runs it.

`top.lvs.json` (raw cards) was regenerated with the same lengths and still pairs nothing.
`power_connectivity` reads `unchecked` in both reports: it does not apply to this extraction and is not
a verification. The 14 per-cell envelopes are unchanged.

## VCTRL on TopMetal2 (#37, 2026-12-23)

All 16 comparisons were replayed and freshness-checked on stream `09df94ba…` after moving
VCTRL to the VCO's TopMetal2 landing. All six loop cells still match in their respective
comparisons. The top-level subcircuit-call run counts 121 `npn13G2v` devices on each side.
It pairs 1,032 of 1,033 devices, 510 of 513 nets and all nine reference pins. The four errors
are on `VCO.L1`, `VSS`, `VOP` and `VDDV`. Both top-level envelopes report `mismatch` and
`power_connectivity.status: unchecked`.

The residual diagnostic again exposed all five strict port-name findings when it exchanged
the inductor terminals in a scratch reference. It also detected the independent UP/DN swap.
The committed comparison uses the original reference. Item 4 remains `unmet`.

## Net texts and the port names (#37, 2026-12-23)

Stream `847801e8…` (was `09df94ba…`) moves four top-level net texts from Metal5 text to Metal4
text: `DN`, `FB`, `PSP` and `VCP`. No polygon, route or placement changed. All 18 route records
reproduce, and 17 now name their `label_layer`. The other, `VCO_GND`, is a second strap of `VSS` and
stamps no text.

**Why the texts moved.** `Router.star` stamped every signal net's text on `67/25` at its base pin.
A signal star's base stack rises only to the metal its first leg leaves on, and that is Metal4
when the first segment is vertical. For `FB`, `PSP` and `VCP` it was, so the text sat over no
Metal5. The runset attaches a `<metal>/25` text to `<metal>/0` shapes at its point, so those three
texts named nothing: the `FB` net was named only by the pin texts of the PFD and the divider, and
the `PSP` and `VCP` nets carried no top-level name at all (`INP|OUTP`, `VIN|VOUT` in the previous
report). `DN`'s text attached through a later leg's Metal5 pad.

**The fix.** The text goes on the metal of the first leg's first segment (`layout/gen_integrated.py`,
`Router.star`), and the generator refuses a stream in which a top-level text has no conductor of
its own metal under it. `scripts/check-top-connectivity.py` applies the same rule to the committed
stream, `scripts/test-layout-top.sh` refuses a stream whose `FB` text was moved off its metal, and
`scripts/router_label_test.py` covers both first-segment directions on a small layout
([layout/README.md](../README.md#net-texts-on-their-routes-metal-37-2026-12-23)).

Both guards use the runset's rule exactly: a text on the conductor's edge attaches, and one database
unit past it does not. With the `PSP` text moved to each place in a scratch stream, the runset reads
the net as `INP|OUTP|PSP` on the edge and `INP|OUTP` one unit past it. `scripts/test-layout-top.sh`
accepts the first stream and refuses the second.

**Effect on the compare.** The as-shipped comparison keeps its counts: 1,032 of 1,033 devices, 510
of 513 nets and nine pins, with four errors on `VCO.L1`, `VSS`, `VOP` and `VDDV`. The `PSP` net now
reads `INP|OUTP|PSP` and `VCP` reads `VCP|VIN|VOUT`. The committed report still fails on `VCO.L1`
alone. `power_connectivity` is `unchecked` in both top-level reports, as before.

**What the five port names are.** `scripts/check_top_lvs_residual.py` passes 5 of 5 on this stream.
Its new comparison runs the request with `L1` exchanged in a scratch reference on a scratch stream
that lacks its sub-cells' net-naming texts:

```sh
.venv/bin/python scripts/top_text_scope_stream.py layout/top.gds /tmp/top-text-scope.gds
python3 scripts/check_top_lvs_residual.py --top-text-stream /tmp/top-text-scope.gds
```

`top_text_scope_stream.py` erases the 56 texts the sub-cells draw on the runset's net-naming text
layers (43 on `8/25`, 8 on `126/25`, 3 on `134/25`, 1 on `10/25`, 1 on `30/25`). It keeps the
inductor's `LA` and `LB` texts, which the runset reads to find an inductor's two ports. On that
stream every device, net and pin pairs and one port name is left, `LA,VDDV` against `VDDV`.

| Layout net | Reference port | What joins the name | Fixed by |
|---|---|---|---|
| `0,A0,A1,M0,M1,VSS` | `VSS` | the VCO's ground text and the divider's strapped-input pin texts | a top-only label scope in the runset engine |
| `A2,M2,M3,VDD` | `VDD` | the divider's strapped-input pin texts | same |
| `IREF,IREFCP` | `IREFCP` | the charge pump's `IREF` pin text | same |
| `IREF,IREFPS` | `IREFPS` | the prescaler's and the divider's `IREF` pin texts | same |
| `LA,VDD,VDDV` | `VDDV` | the VCO's inductor text and supply text | 2AMLogic/sg13g2-vco#62 |

The loop cells' pin texts stay in the stream: the per-cell comparisons take their port names from
them, and the VCO is used unmodified. The first four findings therefore need the runset engine to
read only the top cell's labels. The inline engine has that (`layout.label_scope: "top"`,
2AMLogic/klayout-tools#9298); the runset engine does not, filed as 2AMLogic/klayout-tools#10608.

**The scratch comparison is not item-4 evidence** (operator ruling, 2AMLogic/klayout-tools#6914).
Item 4 stays `unmet` and needs three things outside this repository: a runset in which `L1`
compares in order (2AMLogic/sg13g2-vco#62), a top-only label scope for the runset engine
(2AMLogic/klayout-tools#10608), and the VCO's inductor text off the net names
(2AMLogic/sg13g2-vco#62).

All 16 comparisons were replayed on this stream with the builds listed under
[Refresh the committed LVS reports](#refresh-the-committed-lvs-reports) and freshness-checked. Every
status and error count is the previous stream's. Both DRC engines and the supply ERC were re-run on it: [DRC](../drc/README.md#net-texts-on-metal4-37-2026-12-23).
