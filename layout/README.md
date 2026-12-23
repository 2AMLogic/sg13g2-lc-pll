# layout

Layout for the LC PLL. `gen_top.py` draws the scaffold `lc_pll_top`: the pinned `sg13g2-vco`
stream placed unmodified at the origin, plus an inductor keep-out marker, an outer
substrate guard ring and metal filler. Loop-block cells are drawn by `gen_cells.py` (below),
and `gen_integrated.py` places them under the VCO and routes the integrated top
(`layout/top.gds`, "Integrated top (#35)" below).

Sign-off state of that stream: DRC is clean on both engines and item 3 reads `met`, clean for
the layers the deck covers — "DRC of the integrated top" below for the verdict and the coverage
it excludes, [`layout/drc/README.md`](drc/README.md) for the run log;
LVS reaches a `mismatch` ([`layout/lvs/README.md`](lvs/README.md), item 4 `unmet`); PEX has not
been run (#41).

## Regenerate

```
scripts/fetch-vco.sh                                   # pinned VCO files, sha256-verified
uv venv .venv && uv pip install --python .venv/bin/python klayout==0.30.12
.venv/bin/python layout/gen_top.py                     # -> layout/build/lc_pll_top.gds (gitignored)
scripts/test-layout-vco.sh                             # byte-match + checks + negative controls
```

The generator refuses a VCO stream whose sha256 differs from `reuse.lock.json`.
`test-layout-vco.sh` is not in `scripts/ci-harness.sh` (needs the `klayout` module and the
fetch); run it locally.

## What is drawn (um, VCO bbox = `[-305.13,-106.03,305.13,290.26]`)

| Item | Where | Layers |
|---|---|---|
| keep-out | VCO bbox + 20 um; nothing forbidden drawn by the top cell inside; `NoMetFiller` marker covers it | 160/0 |
| guard ring | inner edge VCO bbox + 25 um, 1 um wide, one closed annulus | Activ 1/0, pSD 14/0, Cont 6/0, Metal1 8/0 |
| fill | 4 um squares, 8 um pitch, 40 um band outside the ring | Metal1-5 filler x/22 |

The inductor's own exclusion markers (27/0, x/23, 148/0) are part of the VCO cell and untouched.
Layer numbers: `$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/sg13g2.lyp` and `sg13g2.map`
(IHP-Open-PDK, the release pinned in `sim/pins.json`). The 20 um margin is a design choice
(the VCO's own inductor-to-core gap is 16 um), not a PDK number.

## G8 record (2026-11-03, `klt 0.8.1.dev1163+g340768ea5492`)

- `klt keepout-check --forbidden <Activ,GatPoly,Cont,pSD,Metal1-5,Metal1-5 filler> --margin 20 --cells vco`: clean, 0 violations.
- `klt ring-check --layers '[[1,0]]' --ignore-enclosed` on the ring window: continuous, 0 violations.
- Both fail on injected faults (see `scripts/test-layout-vco.sh`). `keepout-check` guards the
  VCO *bounding box* (it does not read the inductor markers), so it checks the margin around
  the whole VCO, not the spiral footprint alone. `klayout-tools#3849` is the tracker for G8;
  spec Q5 is not edited here.
- Top metal is outside `keepout-check`'s forbidden set **by design**: the tank routes VOP/VON are
  TopMetal1 (126/0) and the `VDDV` strap is TopMetal2 (134/0), so widening `FORBIDDEN_LAYERS`
  would flag every tank route. That clearance is asserted separately (#361):
  `scripts/test-layout-top.sh` requires the top cell's own top metal to keep ≥ 5 um (touching
  refuses) from the VCO's 27/0 `IND` / 148/0 `NoRCX` markers. Measured minimum on the current
  `layout/top.gds` (Euclidean, top-cell top metal vs the merged marker regions): 23.00 um, set
  by the VOP/VON TopMetal1 route edges at y = -23 um against the markers' y = 0 edge; the VDDV
  strap clears the markers' chamfered inner ends by ~73 um.

## Not done / caveats

- The guard ring is tied to `VSS` at its south arm (#344: stack at -160 um, `provenance.json`
  `supply_route_method.guard_ring_tie`); the ring's own substrate-tie verdict is the ERC record
  below, and the `klt erc` tie check grades it `skipped-degenerate` (Cont-on-pSD is not
  distinguishable from device contacts by layers alone).
- Fill is a placeholder; density sign-off is DRC work (#36).
- This section describes `gen_top.py`'s scaffold alone: no DRC, LVS or PEX is run by it. The
  integrated top is the stream that has been checked — see the frame above for where.

## Loop-block cells (#58)

```
.venv/bin/python layout/gen_cells.py --write           # -> layout/build/cells/*.gds + layout/cells.provenance.json
scripts/test-layout-cells.sh                           # regenerate, compare with provenance, pin-vs-port check
```

One table row per block in `layout/cells/routing_contract.py` (`TABLE`, which `gen_cells.py` builds from; `divider`, `charge_pump`, `loop_filter`, `pfd`,
`lock_detector`: cell name, `.subckt`, netlist file), plus `layout/cells/prescaler.py` (its tank-loading input group
is placed first), on shared `cells/common.py`: flatten the `.subckt`, group identical (class, W, L) devices
(`m=` expanded to units), draw each group with `klt gen mos_array|res_array|cap_array|bjt_array`, place groups with
`klt gen-compose` (explicit Metal2/Metal3 routes in all six cells), and put one text label per `.subckt` port on a drawn
terminal of that net — stamped on the SG13G2 metal text purpose `<layer>/25` (`8/25`, `67/25`, `126/25` across
these six cells), which both the PDK `sg13g2.lvs` runset and `klt`'s curated `sg13g2` `EXTRACTION_DECK.metal_labels`
read as pin/net text (#416; drawing-purpose `*/0` texts are ignored by `sg13g2.lvs`). `layout/cells.provenance.json` holds the cell list, area (bbox), generator command, klt
version, netlist sha256 and a geometry digest; `gen_cells.py --check` fails on any difference.
The digest hashes merged polygons plus label text/position per layer, in sorted `(layer, datatype)`
order rather than KLayout's layer-enumeration order, so it is stable across a re-save of the stream
(#263). It is defined once, as `cells/common.py` `digest(ly, cell)`, and both `gen_cells.py` and
`gen_integrated.py` call it (#308 consolidated the two copies, which had diverged on label positions:
label positions are hashed with the instance transform applied, so a label hashes where the digest
target cell's reader sees it).

**PFD / lock detector: adopted by method, not by stream.** `sg13g2-pll@e71ff61` has no PFD- or
lock-detector-specific layout, only `layout/bin/pll_layout.py`, a generic netlist-to-`klt gen` planner for
its own ring-oscillator netlists. Its method is reused here (attributed in `cells/common.py`) on this repo's
`pfd` and `lock_detector` subckts. The PFD uses the pinned source (`reuse.lock.json`), and the lock detector
uses the same source with the recorded RPU body correction ([DR-009](../spec/decision-records/DR-009-lock-detector-rpu-body-on-vss.md)).
No upstream layout file exists to hash-pin.

**Pin check.** `klt interface-check` pairs the labels of two placed blocks, so it cannot compare one cell to
its `.subckt`; `scripts/test-layout-cells.sh` counts each cell's own labels per port name against the port
list, the SG13G2 `*/25` metal text purpose, and the recorded `port_labels` site, with drop/rename/duplicate and
drawing-purpose (`/0`) negative controls (a set-based name compare let the routed cell's two labels per port
through in #349, and stamping on `*/0` hid port pins from `sg13g2.lvs` in #416). It is not in
`scripts/ci-harness.sh` (needs `klayout`, a PDK and klt).

**Routing record check (#350).** A cell declared `ROUTE=True` (`layout/cells/routing_contract.py`, the table
`gen_cells.py` builds from) must carry complete routing evidence: `routing.status == "routed"` and
`unrouted_nets == []`. One predicate backs both checks. `scripts/layout_cells_check.py routing` reads the
committed `layout/cells.provenance.json` against the declaration in `scripts/ci-harness.sh` (PDK-free): a
declared cell whose record or `routing` field is missing, whose status is not `routed`, or whose `unrouted_nets`
is missing or non-empty fails naming the cell, and a doctored copy of each defect is a negative control.
`gen_cells.py --check` applies the same rule to the fresh records of the selected `--blocks`, so a recorded pass
cannot mask a partial fresh route whose geometry digest still matches. `build_block` tolerates `gen-compose`'s
partial-success exit (3) only for a requested route, which it records as `partial`; on a placement-only cell,
which carries no `connectivity[]`, exit 3 is a failure. `layout_cells_check.py fresh` covers both on a stubbed klt
(klayout, no PDK) in `scripts/test-layout-cells.sh`. Placement-only cells carry no routing record.

**Planner groundwork for the HBT cells (#665).** `layout/cells/routing.py` routes a `bjt_array` block on a track grid (`hbt_grid`):
the PDK `npn13G2V` stacks B, E and C on one column, so a pin leaves along its stub-end row to a Metal3 column beside its unit and
the rows between unit rows are Metal2 tracks; the emitter plate the PDK cell draws on Metal2 is read from the group's GDS and put on
the model as an obstacle on the emitter's net (`common._hbt_obstacles`). For routing, compose accesses each active
emitter at its reported centre on that plate, using the PDK's existing Via1 connection to Metal1. Bases and collectors
keep their reported Metal1 ports. `scripts/layout_cells_check.py emitters` routes a PDK-generated 1 × 2 array and
checks that both plates form one Metal2 conductor with no added Via1 cuts.

On a PDK-generated 2 × 12 array with the `hbt` test's net assignments, the planner emits 49 legs. Compose still
lists 9 of 17 multi-pin nets as unrouted. Its remaining leg diagnostics report plane changes crossing the block
or conflicting with previously routed metal. This larger array remains part of the routing work in #665.

A port blocked by a neighboring landing can turn at its centre. The planner emits the centre as a waypoint so the pinned
`gen-compose` draws the turn at the physical pin. `scripts/layout_cells_check.py endpoints` renders a turned departure and
arrival and checks the Metal2 and Metal3 against the planned rectangles and the 0.21 µm clearance. For stacked blocks,
the maze accepts a landing only when its Metal3 column clears the rise to the trunk region. In-block links can detour
above the block, and the between-block trunk allocator skips occupied detour tracks. The planner checks each rectangle
of a leg against nearby metal individually (the original prescaler timing fell from 1104 s to 64 s).
`scripts/layout_cells_check.py hbt` exercises the stacked-block escape and 25 overlapping trunks.

`gen_cells.py --check` reproduces the four routed cells with the recorded klt. The prescaler and divider were placement-only at this stage.
In a prescaler trial with `ROUTE=True` and `res_rows=1` (2026-12-22, `klt 0.9.3.dev5517+g9fff520e45e2`, KLayout 0.30.13,
IHP Open PDK v0.3.0), base `bfc1a3f` left 39 between-block legs across 35 nets undrawn. Many of the preplanned escapes
chose the same HBT-array tracks. The original fallback at `22a67d1` reduced that to five undrawn legs across five nets.
The revised fallback tries fresh pairs ahead of the untried old pairs, retries after rip-up, and tracks each leg's
escape paths independently. The same trial then planned every between-block leg in about 40 s.

In that scratch trial, `klt gen-compose` returned exit 3 and reported 128 of 138 nets routed. The ten undrawn nets were
`X89.XS1.XM.t`, `reref`, and `d1`, `d2`, `f1`, and `f2` under each of `X89.XS1.XEF` and `X89.XS2.XEF`.
Completing the route, per-cell LVS with HBT coverage, and regenerating the integrated stream remain open under #665.

**The compose refusal is closed; the cell is not yet DRC-clean.** The ten legs above all leave an HBT emitter, and
gen-compose refused each on its block-crossing guard: the escape's run inside the array exceeded the emitter port's
edge margin (its distance to the block edge the port faces), or crossed the half of the block behind the port. B, E and C
share a column, so an emitter can only leave sideways. `common._hbt_routing_cell` now declares the array's own bbox as
the block's one navigable region (same toolchain, base `c1f3e24`, 2026-12-22): the PDK HBT draws nothing on Metal3 and
on Metal2 only the emitter plates, which stay obstacles in the rectangle model, and gen-compose already exempts the
same-block legs of that array. The same trial then composes 138 of 138 nets in about 35 s (cell 466.5 x 165.7 um,
77282.0 um2). `scripts/layout_cells_check.py emitters` pins the declaration and refuses the generator's empty list.

Standalone `klt drc` on that cell (`lcpll_prescaler.gds --deck sg13g2 --engine both --pdk sg13g2`) was **not** clean:
7 curated violations (`metal2.space.1` 2, `via2.width.1` 4, `via2.space.1` 1; native 9: `M2.b` 4, `V2.a` 4, `V2.b` 1).
Five were via ladders of one leg landing closer than the Via2 minimum space: 0.11 um and 0.29 um apart at resistor
terminals, and one 0.29 um from the pin's own via stack. `routing._leg` now spaces a leg's ladders in a cell with emitter
plates. Two ladders closer than a landing pad's pitch lose their detour onto the other plane. Near an endpoint,
`_tidy_ladders` slides the ladder along the adjacent segment, up to its stub end or next waypoint. It takes the
first 0.005 um grid point that clears both pins, or keeps the ladder in place if the segment has none.
If the rectangle model rejects the spaced leg, the planner retries the original route. The same trial still
composes 138 of 138 nets (about 35 s). `scripts/layout_cells_check.py
hbt` pins the spacing. The cell's standalone DRC is now 2 curated (`metal2.space.1` 1, `metal3.width.1` 1; native 3:
`M2.b` 2 at one site, `M3.a` 1), in two kinds the planner does not model:
- a net's Metal2 leg runs beside its own emitter plate with a gap under 0.21 um: 0.205 um below the plate of the input
  singleton. `_Metal.free()` exempts a net's own metal from spacing, so the planner does not see the notch. Binding the
  plate for its own net in `free()` alone is not enough: the maze tests each segment and not the landing pads a plane
  change draws, and the same trial then fails with `Q10_E (X89.XMCL.d1): no leg covers this pin`.
- two legs of one net touch edge to edge over 0.15 um (a Metal3 rise's landing pad and the next leg's run out of the same
  pin): the model lets a net's own metal overlap freely, and so narrow an overlap is a neck.

These trials preceded the routed prescaler and divider recorded below.

**Generator reproducibility (measured 2026-11-25, `main` base `f17acf6` after PR #424 and PR #455).**
`layout/gen_cells.py --blocks lcpll_pfd --check` with the same source, KLayout Python `0.30.13` and
`~/share/pdk/ihp-sg13g2` (IHP Open PDK `v0.3.0`, extracted without `.git`; all 9 SPICE model libraries match
`sim/pins.json`); only the `klt` build changes:

| klt build | PFD area (um2) | Geometry SHA-256 | `--check` exit |
|---|---:|---|---:|
| `0.9.3.dev5517+g9fff520e45e2` (recorded in `cells.provenance.json`) | 1333.0 | `4b07c50b7746bb2882c983b27c6d8d0edf5cf01974ec7bd4b9929b89691f8304` | 0 |
| `0.9.1` (signoff CI pin) | 1240.3 | `c60518ac9137e0361fa10028edfb5cfbb34f09221498e234745a2d4e4567a7e1` | 1 |
| `0.9.3.dev5563+g7f4c9a014afd` (dispatch host) | 1333.0 | `4b07c50b7746bb2882c983b27c6d8d0edf5cf01974ec7bd4b9929b89691f8304` | 0 |

Shape-level difference: `lcpll_pfd` in `layout/top.gds` hashes to the `4b07c50b…` row, and against the `0.9.1`
regeneration its recursively merged Metal1 polygons (layer `8/0`) have an XOR area of `110,069,600` dbu^2
(`110.0696` um2), while `pSD` (`14/0`) is `376,881,600` dbu^2 vs `0` (`klayout-tools#5231` pSD substrate tap ring).
The `klt` build alone moves the cell on this PDK; the other five cells were not compared here, and #436 tracks the
pin vs re-stamp decision. To repeat this historical placement-only comparison, use a checkout at `f17acf6` (`PDK_ROOT` at the extracted `v0.3.0` parent directory, default `~/share/pdk`):

```bash
out=$(mktemp -d)
KLT_CMD="uvx --with klayout==0.30.13 --from git+https://github.com/2AMLogic/klayout-tools@9fff520e45e2aeefa6af5261bb509248493f2215 klt" \
  uv run --no-project --with klayout==0.30.13 python layout/gen_cells.py --blocks lcpll_pfd --out "$out/recorded" --check   # recorded build
KLT_CMD="uvx --with klayout==0.30.13 --from klayout-tools==0.9.1 klt" \
  uv run --no-project --with klayout==0.30.13 python layout/gen_cells.py --blocks lcpll_pfd --out "$out/release" --check    # signoff pin
```

`--check` prints the recorded and running klt builds and the PDK root and version reported by the running klt before
generating cells. An unavailable probe is reported as unknown. Each mismatch names the cell and field and shows the
recorded and current values. Geometry digest and area mismatches also compare the klt builds. A mismatch in any checked
field exits 1. Matching fields pass even when the klt builds differ.

**Tool pin (historic workaround).** The HBT (`bjt_array`, klayout-tools#4850 -> #4855) and sub-0.42 um MOS (`dogbone_terminals`,
#4851 -> #4854) fixes first landed in an earlier provenance's klt (`klt 0.9.2.dev420+gf186e14125ed`;
`layout/cells.provenance.json` records the current generator build). An older klt refuses the HBT groups and the generator fails; use
`uvx --from git+https://github.com/2AMLogic/klayout-tools@f94eaa6c00f267e3b58031e6ddaeab0507d2cd9d klt` via `KLT_CMD`
(a throwaway env). That pin is only the historic minimum klt able to draw the HBT and sub-0.42 um MOS cells, not the build that
reproduces the committed geometry (see "Generator reproducibility" above). `npn13G2v Nx=<n>` is drawn as n unit PDK HBT cells (an approximation of the multi-emitter device).

**Devices drawn (2026-11-10).** Every device of the six blocks is drawn (0 `undrawn_devices`) and every `.subckt`
port is labelled (`scripts/test-layout-cells.sh`: no KNOWN-GAP). The ideal `R` cards were replaced by `rppd`/`rhigh`
in the netlists (#164, PR #169), so the resistors are drawn with `klt gen res_array` at the netlist W/L
(prescaler 209 units, divider 621, in total with HBTs, MOS and caps).

**Tank loading and cell verification**

- The prescaler's INP/INN tank-load capacitance is NOT extracted: the 2.1 fF budget is unverified until PEX on
  the integrated loop (#41). Since #345 the two input devices are split into singleton arrays 240 um apart, one under
  each tank pin. The two vacated array slots are empty in the routed cell.
- The following routing and LVS records describe the shipped cells. The PFD and lock-detector
  requests and reports record the single-row planner output, the divider's the banded planner
  output. [Routing evidence](routing/cells/)

  | Cell | Intra-cell routing | Per-cell `klt lvs` (curated `sg13g2` unless named) |
  |---|---|---|
  | `lcpll_loopfilter` | **routed** (#343): `layout/cells/routing.py` plans one explicit leg per connection and `klt gen-compose` draws them on the metal2/metal3 plane pair, 4 of 4 nets; no MOS, so a `guard_ring` substrate-tie island on `VSS` covers the `rppd` bodies; the two `rppd` are folded onto 2 rows | **`match`** (16 of 16 devices — 14 `cap_cmim`, 2 `rppd` — 4 of 4 nets, 3 of 3 pins; passive values are placeholder-excluded, see `layout/lvs/README.md`) |
  | `lcpll_cp` | **routed** (#343, 2026-12-21; the #346 trial with the automatic router left 11 of 18 nets unrouted): same explicit-leg plan, 18 of 18 nets, `nfet` rings on `VSS` and `pfet` rings / n-wells on `VDD` | **`match`** against the flattened reference (`request.flatten.json`, `options.flatten_reference`): 63 of 63 devices — `nfet` 35, `pfet` 28 — 18 of 18 nets, 6 of 6 pins. The hierarchical request stays `mismatch` (`topology.hierarchy_mismatch`) |
  | `lcpll_pfd` | Routed 37/37 nets | **`match`** against flattened `pfd`, 66/66 devices, 37/37 nets and 6/6 pins |
  | `lcpll_lockdet` | Routed 23/23 nets, using the existing VSS tap rings | **`match`** against flattened `lock_detector`, 40/40 devices, 23/23 nets and 5/5 pins (#677). |
  | `lcpll_divider` | Routed 309/309 nets in 15 bands, plus the two single-pin nets INP and INN | **`match`** with the native PDK runset, 664/664 devices, 311/311 nets and 14/14 pins |
  | `lcpll_prescaler` | Routed 138/138 nets, plus the three single-pin nets INP, INN and MC | **`match`** with the native PDK runset, 196/196 devices, 141/141 nets and 8/8 pins |

  All six routed cells pass a single-device swapped-net control. The prescaler ties its resistor
  bodies through its VSS substrate contact. Areas are bounding
  boxes. The loop-filter cell is 166407 um2: the schematic's `cap_cmim` units (12 x 70.9 um square) are drawn as
  specified and dominate it.

## Integrated top (#35)

```
.venv/bin/python layout/gen_integrated.py --write      # -> layout/provenance.json (+ layout/top.gds if the geometry moved)
scripts/test-layout-top.sh                             # reproducibility, attestation pin, VCO byte-match, keep-out record, top-metal clearance, negatives
```

`gen_integrated.py` runs `gen_top.py` (VCO + keep-out + ring + fill), places the six `gen_cells.py` cells below the VCO,
routes the inter-block signal nets and writes `layout/top.gds`. The prescaler sits against the guard ring (the closest
placement a clean DRC allows) with its two input devices split one under each tank pin (#345; the candidates and the
floor are recorded in [`tank-floorplan-2026-11-20.md`](tank-floorplan-2026-11-20.md)). `layout/provenance.json` holds the generator chain, input
hashes (VCO stream, cells provenance, generators), the output sha256 and geometry digest, placements, per-net route
paths and lengths, collisions, the tank-node estimate and the Metal1 pad-trim record (`metal1_pad_trim`). GDS bytes
carry writer state, so reproducibility is checked on the geometry digest (`--check`), not the file hash. The digest is
writer-independent in both directions: it ignores the byte layout of the stream, and since #263 it also ignores the
layer-enumeration order, so a stream that has merely been re-saved (a clip, a merge, a DRC-prep step) digests to the
same value. T1 item 2 is cited by `manifests/layout.attest.json` (`klt signoff --attest 2 --input layout/top.gds`),
which pins the stream sha256.

**`--write` is geometry-aware, so it is safe to re-run (#257).** KLayout stamps wall-clock time into the GDS
`BGNLIB`/`BGNSTR` records, so regenerating an unchanged design still produces different bytes -- and those bytes are what
the item 2 attestation pins. `--write` therefore writes the fresh stream to `layout/build/top.gds`, compares its geometry
digest against the digest of `layout/top.gds` as it sits on disk, and replaces the committed stream only when the two
differ. Always re-run it after editing a generator: `layout/provenance.json` is rewritten either way (the input hashes
legitimately change), and the attested bytes are left alone unless the geometry actually moved. Each run says which
happened, and `klayout_module` keeps describing whichever module wrote the stream now on disk.

After a run that reports `geometry changed -- replaced`, the attestation pin is stale and must be re-stamped:

```
klt signoff --attest 2 --input layout/top.gds          # refresh manifests/layout.attest.json
```

`scripts/restamp-attest.sh` covers items 1, 9 and 10 only, not item 2. The hash also appears in
`manifests/sg13g2-lc-pll.json` (`evidence.2`/`evidence.3`), `manifests/sg13g2-lc-pll.signoff.json` and the item 3 DRC
evidence (`layout/drc/top.drc.json`, `layout/drc/top.crosscheck.json`), so all of those have to be refreshed with it.
`scripts/test-layout-top.sh` fails until they agree: it checks `layout/top.gds` against the hash
`manifests/layout.attest.json` pins, which the geometry digest (`--check`) cannot see.

**Routing (placement-level, not signoff; DRC/LVS/PEX are #36/#37/#41).** VOP and VON run on TopMetal1 (2 µm). VCTRL runs on
TopMetal2 (4 µm). Other inter-block signals use Metal5 horizontally and Metal4 vertically (1 µm). Every route polygon is checked against
foreign geometry on its layer. Supplies and external pins (#344): `VDD` and `VSS` are 1 um Metal4/Metal5 stars from
labelled south-edge landings (y = -515 um) to every block supply port, the divider's M0-M3/A0-A2 tie-offs
(XDIV in `design/netlist/pll_top.spice`: M0 M1 M2 M3 = VSS VSS VDD VDD, A0 A1 A2 = VSS VSS VDD) and -- VSS only --
the guard ring; `VDDV` is its own branch (spec section 5): one 4 um TopMetal2 strap from its labelled landing to the
VCO's TopMetal2 VDD bar, never joined on-chip to `VDD` (TopMetal2/TopVia1/2 are outside the keep-out's forbidden set,
so it crosses legally); `REF`, `IREFCP` and `LOCK` are stubs from labelled landings to their block pins. A supply leg's
collision check excludes shapes the generator drew for the same net and obstacle polygons carrying that net's own label
(net evidence, not assertion); cell internals stay counted. The VCO ground is tied too (since #670): one
4 um TopMetal2 strap (`routes.VCO_GND`, 672 um, 0 collisions) from the `VSS` landing -- whose tower now rises to
TopMetal2 -- to the VCO's TopMetal2 `0` landing at (66, -104) um, on a fixed path 20 um below the landings and up
into the pin from the south. Nothing is left unrouted (`provenance.json` `not_routed` is empty).

**Return paths (spec section 5, honest state).** One drawn `VSS` reaches every block, the tie-offs and the guard ring:
the loop-filter ground, the VCO tank ground (on the same return since #670) and the digital return currents are **not yet separated** -- the
quiet-vs-digital return split section 5 asks for needs its own floorplan decision (recorded for #38); `VDDV` isolation
is drawn (own strap, own landing, never joined to `VDD` on-chip).

**First ERC run on the supplies (#344; item 11 evidence base for #38).** `layout/erc/supply-spec.json` declares the
full SG13G2 metal stack (labels read only from the pin purposes 8/25 and 67/25; the VCO cell's internal 134/25 `VDD`
text is deliberately outside the label scope -- the island it names is the `VDDV` branch, and the VCO's own naming
must not be read as a VDD-VDDV tie), the six named nets and the guard-ring substrate tie. Result
(`klt erc layout/top.gds layout/erc/supply-spec.json --top lc_pll_top --format json > layout/erc/top.erc.json`,
2026-11-21, `klt 0.9.3.dev2575`; re-run 2026-11-23 on the #416 stream `sha256:1c49ad5d…` with `klt 0.9.3.dev4116`,
now actively reading cell port stamps on `8/25` and `67/25` alongside the top-level landings, same verdict): **`erc_status: clean_partial`, 0 findings -- all six nets resolve to exactly their
declared 1 island** (a first draft's REF route was a real `erc.multiply_driven_net` REF x VSS through the PFD west-pin
column; it is fixed by forced-approach routing, see `FINAL_HORIZONTAL`/`FINAL_VERTICAL` in the generator). Skipped and
disclosed, not passed: the guard-ring tie is `degenerate_tap_declaration` (Cont-on-pSD cannot be told from device
contacts by layers alone), three tie classes are disclosed unexpressible (loop-block NWell taps wait on #343's pfet
rings; cell-internal pSD rings are untied inside placement-only cells; the VCO substrate tie waits on
sg13g2-vco#427), and `erc.supply_short` (substrate continuity between supplies) is inapplicable for the same degenerate
tap declaration -- the report's own entry names `missing: ["a non-degenerate ties[] tap entry"]`, reason
`substrate_isolation_undecidable`. The `--pdk` deck is what leaves the antenna half `not_checked`
(`missing_antenna_pdk`, per the issue's command). Item 11 is **not** claimed from this: it also
needs item 4's LVS supply pairing (#37).

**Results to read before relying on this layout**
- **Tank-node budget is not met, and no floorplan of the pinned VCO meets it.** Geometric estimate (method in `provenance.json`
  `tank_node_estimate`: isolated TopMetal1 wire over substrate, magic `extract.tech` area/perimeter caps, no coupling, not
  extracted): VOP 110.8 um = 9.5 fF, VON 102.8 um = 8.9 fF, differential route 9.19 fF + 1.837 fF device load = 11.0 fF
  against the 2.1 fF budget (spec §1, I6). The 2026-11-20 floorplan iteration (#345,
  [`tank-floorplan-2026-11-20.md`](tank-floorplan-2026-11-20.md)) took the routes from 850/612 um to the geometric floor --
  the prescaler's two input devices split one under each tank pin, held at the closest clean placement to the guard ring --
  and records why the floor is the floor: the pins are 74-82 um inside the bbox, and even pins at the bbox edge cannot meet
  the budget because crossing the 20 um keep-out margin is already 1.72 fF per side. Closing it needs the pin exposure
  requested in sg13g2-vco#420 plus the buffer of spec §6 Q1 (a `spec/` decision, not layout work). PEX delta is #41. Treat
  I6 as open; the spec is not edited here.
- **VCO keep-out.** The loop filter connects to the VCO's TopMetal2 VCTRL landing at (−66, −104) µm.
  The only layer transition is TopVia2 at the loop filter. The integration check requires zero intrusions
  on the forbidden layers within the VCO bounding box and its 20 µm margin. It checks top-metal
  clearance to the VCO's IND and NoRCX markers separately.
- **Route collisions.** The generator records 138 overlapping polygons, including
  routed-cell pin towers landing on existing metal. `scripts/check-top-connectivity.py` traces the
  actual metal and vias. PSN, PSP, VCP, VSS (including VCO ground), VCTRL, REF, FB, UP, DN,
  LOCK and VDD each reach their checked endpoints on a separate conductor.
- **Via1 coverage after Metal1 trimming.** The generator subtracts Metal1 within 0.18 um of a
  foreign polygon, then compares the surviving pad with the Via1 cut drawn by the stack.
  `provenance.json` records each uncovered cut's center and area under `metal1_pad_trim.below_via`.
  Standard 0.70 um square pads have a worst-case trim margin of 0.075 um (`via_cover_margin_um`).
  Routed-cell pads extend north of the cut, so their short side can expose Via1 at the same trim
  distance. `scripts/trimguard.py` exercises both pad geometries.
- Placeholder fill near placed geometry is removed (952 squares; signal routes, supply routes *and* the prescaler cell,
  which the #345 floorplan moved up into the fill band, where native `M1Fil.c`/`M2Fil.c` want
  0.42 um filler-to-metal); density sign-off is #36.
- CI pin: `.github/workflows/signoff.yml` moved to `klayout-tools==0.9.1` (#304, 2026-11-15), which still
  grades item 2 `met` from the attest envelope (measured at both pins). The earlier reason for holding
  the bump here — "moving the pin to 0.9.1 grades item 1 `stale_evidence` (3 met -> 1)" — did not
  reproduce at the released 0.9.1: item 1 grades `met` and item 9 is the only status mover (measured,
  #304 curation).

## DRC of the integrated top (#36, T1 item 3) — item 3 `met`, clean for covered layers

```
klt drc layout/drc/request.json --format json > layout/drc/top.drc.json   # exit 0 = clean
klt drc --check layout/drc/top.drc.json                                   # re-hash: match
scripts/test-drc-svaricap-liveness.sh                                     # 4 checks, incl. the negative control
```

Current state, run 2026-11-13, `klt 0.9.2.dev964+g02db14ecf46b`, klayout 0.30.13 (klt warns the
build was tested on 0.30.12), PDK `ihp-sg13g2` `fetched:0.3.0`, input `layout/top.gds`
`sha256:92b05723…` (the geometry attested for item 2, byte-identical to the stream the earlier
runs used — **no layout changed**), curated deck `sha256:cf6dfead…`, native deck
`ihp-sg13g2.drc` `sha256:0620b737…`, single local runs, `--engine both`:

| Engine | Result |
|---|---|
| native (`ihp-sg13g2.drc`) | **0 violations, `status: clean`**, 590/590 declared rule categories asserted (`--expect-rule-categories-file layout/drc/native_rule_categories.txt`; `coverage_assertion.satisfied: true`). Carries **no** layer coverage: for an externally-run deck klt leaves `coverage.deck_layers`, `layers_checked`, `layers_in_stream_without_rules`, `rules_skipped` and `deck_scope` empty. |
| curated (`sg13g2`) | **0 violations, `status: clean`**, 63 rules checked. The 64 `nwell.enclosing.pactiv.1` findings the earlier runs recorded (see the run log) are gone because klt now models PDK `NW.c`'s `SVaricap` carve-out (klayout-tools#5442), not because the stream, the rule thresholds or a waiver changed. |

**Coverage, verbatim from the cited report** — "clean" here means **clean for covered layers**:

- `coverage.rules_skipped` = `[]`.
- `coverage.unchecked_rules` = one entry, `NW.b1` (31/0): net-aware PWell width between NWell
  regions of different nets (1.80 um) has no net-aware spacing check in this engine, so only the
  geometric `nwell.space.1` (0.62 um) ran. **A rule in scope that did not run.**
- `coverage.deck_scope` = `['Act','Cnt','Gat','M1','M2','M3','M4','M5','MIM','NW','TM1','TM2','TV1','TV2','V1','V2','V3','V4','pSD','x']` — the only DRM chapters this deck transcribes at all.
- `coverage.unmodeled_rules` = 14 rules the deck declares but does not model: `LU.a`, `LU.c`,
  `LU.c1`, `LU.d`, `LU.d1` (latch-up, other than the `LU.b` tap spacing) and `Pad.a1`, `Pad.aR`,
  `Pad.bR`, `Pad.d`, `Pad.d1R`, `Pad.dR`, `Pad.gR`, `Pad.jR`, `Pad.kR`. **Declared in scope,
  never evaluated.**
- `coverage.voltage_domain_warnings` names the `ThickGateOx` (44/0, '-HV') domain: the deck
  applies the general-case '-LV' thresholds regardless of it (e.g. the `Gat.a1`/`Gat.a2`
  channel-length-specific GatPoly widths, not transcribed).
- `coverage.layers_in_stream_without_rules` is **non-empty**: 39 layers, `1/23, 5/23, 8/2, 8/22,
  8/23, 8/25, 10/2, 10/22, 10/23, 10/25, 26/0, 27/0, 27/2, 27/25, 28/0, 30/22, 30/23, 30/25, 40/0,
  44/0, 46/21, 50/22, 50/23, 51/0, 52/0, 67/22, 67/23, 67/25, 111/0, 126/2, 126/23, 126/25, 128/0,
  129/0, 134/23, 134/25, 148/0, 156/0, 160/0` — drawn in this stream with no rule behind them
  (was 41; `32/0` and `63/0` left the list because the new recogniser reads them).

**The clean verdict is label-gated, not a silenced rule** (`scripts/test-drc-svaricap-liveness.sh`).
A deck change that stopped checking P+ Activ altogether would produce a byte-identical-looking
`clean`, so the discriminating evidence is the negative control: delete the **2** `SVaricap` texts
on `63/0` from a scratch copy of `layout/top.gds` — geometry untouched — and the same **64**
`nwell.enclosing.pactiv.1` findings come back, with no other rule firing. The rule's own
`description` in `klt drc --list-rules` now names the carve-out. The script also fails on klt
`0.9.1` (the current PyPI release, which predates the fix) with exactly those two legs red, which
is what makes it a control rather than a tautology.

**Item 3 is `met`, citing the curated report** (`manifests/sg13g2-lc-pll.signoff.json`, T1 met
4 -> 5; `klt signoff` grades item 3 on `status` alone and reports the `coverage` block above, which
is why the disclosure here is claimant-enforced). Nothing was waived, and no stream, deck or
threshold was edited. Two things this claim does **not** say: the native engine's zero carries no
layer-coverage fields at all, so it cannot substitute for the curated citation; and `NW.b1` plus
the 39 rule-free layers are outside what either engine measured.

**The cited report is reproducible only from a git commit, not a release.** No PyPI
`klayout-tools` carries the `SVaricap` carve-out yet (latest is `0.9.1`, 2026-11-05; the fix merged
2026-11-13), so the report's `provenance.deck.released` is `false` and the reproduction spec is the
`provenance.klt_reinstall_spec` git pin, as it was for the earlier dev-build runs. The signoff
**grader** pin graded this report as committed: `klayout-tools==0.8.0` at the time, item 3 `met` and the
committed record byte-reproducing (the 0.9.1 bump was held back for the reason recorded above, which
did not reproduce at the released 0.9.1). The pin has since moved to `klayout-tools==0.9.1` (#304,
2026-11-15); item 3 still grades `met` there.

**One manifest correction came with this.** `manifests/sg13g2-lc-pll.json`'s item 3
`content_hash` pinned the **report file's** sha256; `klt signoff` compares that pin against the
envelope's `provenance.input.content_hash` (the layout stream), so the entry had always been a
`stale_evidence` pin — masked while `status: violations` failed the check first. It now pins
`sha256:92b05723…`, the same stream hash item 2 pins.

**G8 keep-out is unchanged and still not clean**: `klt keepout-check` (margin 20 um, `--cells vco`),
`status: violated`, 3 violations, all the VCTRL pin-access stack recorded under "Integrated top
(#35)" (sg13g2-vco#314). It is not part of item 3's verdict. `layout/top.gds` has not been through
LVS (#37) or PEX (#41).

**Full run history** — seven dated runs between 2026-11-10 and 2026-11-13, the native rule-category
derivation, and the tool-friction filings — is in [`layout/drc/README.md`](drc/README.md), beside
the reports. The LVS counterpart is [`layout/lvs/README.md`](lvs/README.md).

## Regeneration after the `cml_dff_latch` resize (#187)

`design/cml_dff.sch` instantiates `cml_dff_latch` (RL1/RL2 `rppd` 1u x 8.0u, #182/#189). Re-run 2026-11-10,
`klt 0.9.2.dev422+g1560fe3aac8d`, klayout 0.30.12 (venv), against `main` @ `42d74d3`; no generator code changed.

- `gen_cells.py --write`: only `lcpll_prescaler` changed. Its `rppd` 1.0 um groups are now 8 units at L = 8.0 um
  (`cml_dff` RL1/RL2) plus 43 units at L = 9.05 um (the `cml_latch` loads of `div2_cml_ls`, which keep 9.05 um; was 51 at
  9.05). Area 27316.5 -> 23027.5 um2 (bbox 529.39 -> 446.27 um wide). `lcpll_divider` has no `cml_dff` in its netlist
  (`grep cml_dff design/netlist/divider.spice` = 0) and its geometry is unchanged; its provenance only picks up the new
  netlist hash and klt version, as do the other cells.
- `gen_integrated.py --write`: `layout/top.gds` (sha256 `b05b0bcb…`) and `provenance.json` regenerated. Placements and
  route paths are unchanged (VOP 850.105 um, VON 611.845 um, collisions 13), so the tank-load geometric estimate
  (73.16 / 52.66 fF, not extracted, against 2.1 fF) is unchanged and still not within budget. PEX stays #41.
- Pins re-stamped to the new stream: `manifests/layout.attest.json` (`klt signoff --attest 2`), `layout/drc/top.drc.json`
  (re-run, 783 violations, see the DRC section), `manifests/sg13g2-lc-pll.json` and the signoff record
  (`klayout-tools==0.8.0`, as CI was then). The integrated-top DRC/LVS closure itself stays #36/#37.
- Standalone `lcpll_prescaler` (`klt drc`, curated `sg13g2`, `lcpll_prescaler.gds` sha256 `c3f83edc…`): **0 violations**, 19 rules
  checked (Activ/Cont/GatPoly/pSD/Metal1-2/Via1), 43 skipped because their layers (Metal3-5 etc.) are not in the cell; this is clean for
  the checked layers only. It disagrees with the integrated top, which reports ~576 violations under `lcpll_prescaler` (mostly HBT
  `npn13G2V`) from the same device geometry; the cause is not established here (#36).
- Standalone `lcpll_prescaler` `klt lvs` (reference `prescaler`, `form: subckt-call`): **mismatch** (29 `reference.unresolved_subckt_call`,
  14 `topology`, 1 `topology.hierarchy_mismatch`, 1 `device.geometry_not_compared`, 1 `device.placeholder_value`). Expected for a
  placement-only cell with no routing (#35 routes only the integrated top); not a pass and not claimed as one. Other cells were not re-run
  (their geometry did not change).

## Digest re-baseline for the layer-order fix (#263)

Both `digest()` functions hashed their per-layer records in `ly.layer_indexes()` enumeration order, which a
GDS writer does not preserve, so a digest billed as writer-independent moved for a stream whose geometry was
untouched. They now hash in sorted `(layer, datatype)` order. That changes the recorded digest values and
nothing else. Re-baselined 2026-11-14 against `main` @ `da3c610`, `klt 0.9.2.dev1019+g8907ca2d3a87`,
klayout 0.30.13 (venv).

- `layout/top.gds` is **byte-identical**: `gen_integrated.py --write` reported `geometry unchanged -- kept
  ... (attested bytes preserved)`, so `output.sha256` (`92b05723…`) and `manifests/layout.attest.json` are
  untouched and item 2 needs no re-stamp.
- `layout/provenance.json`: `output.geometry_sha256` `38796010…` -> `6abc97d6…`, plus the two input pins that
  follow from the edited files (`inputs.gen_integrated.sha256`, `inputs.cells_provenance.sha256`). The same
  stream round-tripped through KLayout digested to `22b1852d…` before the fix and to `6abc97d6…` after it.
- `layout/cells.provenance.json`: the six per-cell `geometry_sha256` values. `area_um2`, `netlist_sha256`,
  `device_units`, `klt` and `pdk` are unchanged — the host's klt is newer than the recorded
  `0.9.2.dev887+gec7400b7d8e5`, so the `klt` field it rewrote was reverted rather than committed as drift.
- The geometry behind the new cell digests was checked against the attested stream, not assumed: for all six
  cells the per-layer merged-polygon and label record set of the regenerated cell is identical to that of the
  same cell inside the committed `layout/top.gds`. On this host `gen_cells.py --check` mismatched four of the
  six committed digests *before* the fix, with every other field matching — the bug on `main`, not drift.

## Charge-pump routing and per-cell LVS matches (#343, 2026-12-21)

Redo of PR #404 on current `main` (closed stale on 2026-12-20 after conflicting with regenerated
evidence). Its layout changes are re-landed here with the review finding on the planner fixed.

**Layout changed.** `lcpll_cp` joins `lcpll_loopfilter` as a routed cell, and the loop filter is
re-routed by the same planner: `layout/cells/routing.py` plans one explicit leg per connection (Metal3
column chains, Metal2 strips and between-block trunks, plane changes at via ladders) against a
rectangle model that keeps same-layer spacing to every other net before the router sees the request,
and `klt gen-compose` draws exactly those legs. Routed cells give `mos_array` a 2.0 um interior channel
(`ROUTE_INTERIOR_CHANNEL_UM`) and 10 um group gaps (`ROUTE_GROUP_SPACING_UM`) so the 0.46 um S-G-D
terminal pitch can hold the via-pad fan-out. The charge pump is 18 of 18 nets routed, `nfet` rings on
`VSS`, `pfet` rings and n-wells on `VDD`, area 2332.3 -> 11002.9 um2; the loop filter is 4 of 4 nets,
area 133686.0 -> 166407.4 um2. `lcpll_lockdet` moves 65 um east (`PLACE`, x -250 -> -185) to clear
the wider cell. Each endpoint uses its own cell's pad geometry. On the UP star, both legs use a
0.70 µm square Metal2 pad at the PFD, and the charge-pump endpoint uses a 0.42 × 0.84 µm pad.
The charge pump's VSS approach runs horizontally to clear VOUT on the same column. PSN enters
the divider from the east on Metal5 to clear both the M0 ground tie and the INP tower.

- **Planner fix from the #404 review.** `finish()` returns a `(net, None)` entry for every between-block
  leg no end pair could draw, so `plan()` names the net and `build_block` refuses the cell; #404 dropped
  such a leg silently. With the guard live the charge pump failed to plan: `UPB`'s leg out of the input
  pair has six end pairs and lost its two escape strips to legs drawn earlier in net order that had
  dozens of other ways out. Legs are now drawn most constrained first (fewest end pairs).
  `scripts/layout_cells_check.py legs` pins both halves and fails on the #404 planner.
- **The regeneration also refreshed the placement-only cells from their current netlists** — staleness
  that pre-existed on `main`, not an intent of this change. With the recorded klt build,
  `gen_cells.py --check` at `9183811` mismatched `lcpll_divider` (geometry, area 18795.7 -> 16086.7 um2,
  621 -> 671 units) and the `netlist_sha256` of `lcpll_pfd` and `lcpll_lockdet`: `design/netlist/
  divider.spice` and `pll_top.spice` changed on 2026-11-30 and 2026-12-05 after the last cell
  regeneration (2026-11-25). The divider drawn in `layout/top.gds` now follows the current netlist.
- `scripts/test-layout-cells.sh`: OK (45 PASS). `scripts/test-layout-top.sh`: 46 passed, 0 failed.
  `scripts/test-lvs-cells-negative.sh`: 2 passed, 0 failed.
- `layout/cells.provenance.json`, `layout/provenance.json` and `layout/top.gds` (sha256 `0abf2a03…`,
  was `abf1a394…`) regenerated with the recorded klt build `0.9.3.dev5517+g9fff520e45e2`.
  The conductor check verifies continuity from prescaler OUTN to divider INN, OUTP to INP,
  charge-pump VOUT to loop-filter VIN, and the VSS landing to divider M0 and charge-pump VSS.
  All four are separate conductors.
- Pins re-stamped to the new stream: `manifests/layout.attest.json` (`klt signoff --attest 2`),
  `layout/drc/top.drc.json`, `layout/drc/top.crosscheck.json`, `layout/erc/top.erc.json`, every LVS
  envelope under `layout/lvs/`, `manifests/sg13g2-lc-pll.json` (`evidence.2` / `evidence.3`) and the
  signoff record (`klayout-tools==0.9.1`): items 2 and 3 `met`, item 4 `unmet`.
- Per-cell LVS: both routed cells read `status: match` (`lvs/README.md` for the envelopes, the
  `flatten_reference` treatment of `cp`'s hierarchy, the `pfet` census answer and the swapped-net
  negative controls).

## VCO pin bump and ground tie (#670, 2026-12-21)

**Pin.** `reuse.lock.json` moves `2AMLogic/sg13g2-vco` from `17e49a8` to `bbed39febdbf36854b7246c527c8da043912d09b`
(upstream `main`, 2026-12-17; after the ground-pin commit `c044f5bb`, sg13g2-vco#427, and the pin commits
`54b72f8c` / `e71a0a62`). Each consumed file was re-hashed at that commit: `layout/vco.gds` `937e5b16…` -> `0f859c95…`,
`layout/vco_manifest.json` `dbfd64b9…` -> `11d4dbf4…`; `design/vco.spice`, `design/vco.sch` and the inductor model are
unchanged, so no simulation input moved (`sim/vco-smoke/records/20261221-bbed39f-ngspice47-noopiter.md`). The stream is
placed unmodified; `scripts/test-layout-top.sh` still clips the `vco` subtree out of `layout/top.gds` and diffs it against
the fetched stream.

**Layout.** `gen_integrated.py` ties the VCO ground: a 4 um TopMetal2 strap from the `VSS` landing (its tower now rises to
TopMetal2) to the VCO's TopMetal2 `0` landing at (66, -104) um. The path is fixed, not searched: the VDDV strap at x = 0
splits TopMetal2 below the VCO in two, so the strap runs 20 um below the landings and climbs into the pin from the south
(672 um, 0 collisions, `routes.VCO_GND`). The pinned stream now labels `0`, `VCTRL`, `OUTP` and `OUTN` twice each, and
`pins()` keeps the first label per name in layer order -- which the new stream permutes (`VCTRL` resolves to its TopMetal2
pin, not its Metal3 one). The generator therefore takes `0` on TopMetal2 and `VCTRL` on Metal3 by layer (`VCO_PIN_LAYER`);
`OUTP`/`OUTN` keep their core pads, so VOP/VON (110.775 / 102.775 um, 9.53 / 8.85 fF estimated) are unchanged. VCTRL
keeps the path it had before the bump, fixed in the generator: on the new stream the least-collision search ties that path
with one that runs VCTRL's Metal5 leg over the loop filter's VSS cap plate, which a metal-only probe showed joining VCTRL
to VSS -- a short its overlap count reads the same as a same-net pad (3 either way). `scripts/check-top-connectivity.py`
now requires the VCO's TopMetal2 `0` to sit on the VSS conductor and VCTRL on a conductor of its own, with two fixtures
in `scripts/layout_top_fixtures.py` (VCTRL joined to the VCO ground; the tie cut) that it must refuse.

**Toolchain and regeneration.** The six loop cells were rebuilt with the recorded build
(`KLT_CMD=uvx … @9fff520e45e2 klt`, `klt 0.9.3.dev5517+g9fff520e45e2`, KLayout Python 0.30.13, PDK `ihp-sg13g2`
`fetched:0.3.0`): `layout/gen_cells.py --check` exits 0, so the cells inside the new stream are the committed ones and the
stream moved only for the VCO and the tie. `gen_integrated.py --write` replaced `layout/top.gds`:
sha256 `3828d127…` (was `0abf2a03…`), geometry digest `3aae9db4…`; `--check` passes. Evidence re-pinned to it:
`manifests/layout.attest.json`, `manifests/sg13g2-lc-pll.json` (`evidence.2`/`evidence.3`), the signoff record
(`klayout-tools==0.9.1`), `layout/drc/*`, `layout/erc/top.erc.json` and all 12 LVS envelopes (`scripts/lvs_fresh_check.py`:
12 reports pin the shipped stream). Items 2 and 3 stay `met`, item 4 `unmet`.

- **Keep-out**: `klt keepout-check` (margin 20, `--cells vco`) still reports exactly 3 intrusions, the VCTRL stack
  (Metal3 and Metal4 pads at (0, -57) um, the Metal5 leg from the keep-out edge), same count and shapes as on `0abf2a03…`;
  the tie adds none. Top-metal clearance to the IND/NoRCX markers: 23.00 um (`scripts/indclear.py`), unchanged.
- **DRC** (`klt 0.9.3.dev5517`, klayout 0.30.13, decks unchanged from the previous run): curated **clean**, 0 violations,
  68 rules; native **clean**, 0 violations, 590/590 rule categories asserted. Coverage unchanged (clean for covered
  layers). Run log: [`drc/README.md`](drc/README.md).
- **ERC** (same build, `layout/erc/supply-spec.json` with its VCO tie disclosure corrected): `erc_status: clean_partial`,
  0 findings, 1/1 island on all six nets. The `0` text the VCO carries on `8/25` produces no finding. The tie itself is not
  declared to the ERC (`vco_substrate_tie` stays in the disclosed undeclared classes): that is #38's.
- **LVS** (`top.subckt.lvs.json`, `klt 0.10.10.dev175`): still `mismatch`; `VCO.TE` and `VCO.RE` now pair (70 devices
  matched, was 68) and the layout pin `0` is gone (20 layout pins, was 21). Details and the reference-netlist change it
  rides on: [`lvs/README.md`](lvs/README.md).
- **Smoke**: `scripts/run-vco-smoke.sh` wrote
  [`20261221-100810-bbed39f.md`](../sim/vco-smoke/records/20261221-100810-bbed39f.md), `DOES NOT OSCILLATE / run failed`
  on the pinned `ngspice-47` -- the step-start operating-point regression of #567, as on the old pin
  (`20261018-024845-17e49a8.md`). The same bench with its documented `.option noopiter gminsteps=20` returns
  4.2133 / 4.1968 / 3.7971 GHz, identical to the `ngspice-46` record for `17e49a8`
  ([note](../sim/vco-smoke/records/20261221-bbed39f-ngspice47-noopiter.md)).

## PFD and lock-detector routing (#665, 2026-12-21)

Both cells place each MOS array in one row. The source and drain stubs face away from the gate,
giving each terminal a Metal3 column to a horizontal Metal2 track shared by its net. The planner
checks full leg geometry and refuses a blocked escape. The arrays keep the 2 µm interior channel
and the groups keep the 10 µm gap. The resistor occupies a separate shelf above the lock detector.
The west ring port connects each MOS body and provides a supply landing clear of the gate column.

The PFD occupies 12,579 µm² and sits at (−440, −175) µm above the charge pump. The lock detector
occupies 42,391.3 µm² at (−185, −550) µm south of the loop filter. The prescaler tank pins are
240 µm apart. VOP and VON measure 110.775 µm and 102.775 µm. The inductor clearance is 23.00 µm.
The keep-out check identifies the three previously recorded VCTRL intrusions.

The integrated stream at #665, `3115dce0…`, passed curated DRC and native DRC (zero violations, 590/590 native
rule categories). ERC reports `clean_partial` with one island per declared net and zero findings.
The signoff grader records items 2 and 3 as `met` and item 4 as `unmet`. The PFD matches its
design reference. At #665 the lock-detector resistor body and the two HBT cells remained open. [LVS evidence](lvs/README.md)

## Lock-detector RPU body on VSS (#677, DR-009)

The nMOS tap rings already connect the corrected `pll_top.spice` resistor substrate to VSS. Regenerating with `klt 0.9.3.dev5517+g9fff520e45e2`,
KLayout Python 0.30.13 and IHP Open PDK v0.3.0 removes `lcpll_lockdet_subtap` and its route.
The lock detector occupies 40,879.5 µm² and retains all 40 device units and 23/23 routed nets.
The PFD geometry and the other four loop-cell geometries are identical to #665. Both PFD and
lock-detector provenance now pin `pll_top.spice` sha256 `f8c34e6b…`.

`layout/gen_cells.py --blocks lcpll_pfd,lcpll_lockdet --check` and `layout/gen_integrated.py --check`
pass after regeneration. The shipped stream is `313a9f3f…` (geometry `fa8eaa62…`), with the same top-level
placements and routes. `scripts/test-layout-top.sh` passes all 50 checks, including
the pinned VCO subtree, integrated connectivity, three recorded VCTRL keep-out intrusions and
23.00 µm inductor clearance. Curated and native DRC are clean. ERC is `clean_partial` with zero
findings and all six declared nets one island each. All 14 LVS envelopes were replayed with their
recorded tools, and the lock detector matches 40/40 devices with body checks retained.
Items 2 and 3 remain met and the signoff record remains 5/11 T1 items met.
[DRC evidence](drc/README.md) · [LVS evidence](lvs/README.md)

## Prescaler routing and integration (#665, 2026-12-22)

The explicit-leg planner connects all 138 multi-pin nets. The two tank inputs and MC each have a
single labelled terminal. An emitter can leave along the centre of its Metal2 plate. Where a Metal3
rise meets an existing wire of the same net over less than 0.2 µm, the planner can extend the rise
around the bend before dropping to Metal2. These changes clear the input emitter notch and the
0.15 µm Metal3 neck reproduced on the previous trial.

The 3 × 43 placement grid keeps the 127 active array HBTs at their assigned sites. The two split
tank-input HBTs sit in separate singletons 240 µm apart. The composer receives empty space at the
two spare sites. With physical dummies present, native LVS found two extra HBTs and six floating
terminal nets. With the slots empty, native LVS matches the unmodified reference. [Per-cell comparison](lvs/README.md#prescaler-native-comparison-665-2026-12-22)

The cell occupies 77,282 µm². The loop filter, external landings and lock detector moved 65 µm south
to clear its trunks. A Metal4 approach to the prescaler VSS contact clears both input towers.
Each tower uses the full Metal5 enclosure around TopVia1. VOP and VON measure 110.775 and
102.775 µm respectively. The integrated keep-out check reports the three recorded VCTRL intrusions
and the minimum top-metal clearance to the inductor markers measures 23.00 µm.

Stream `b6575b6f…` passes both DRC engines. ERC reports `clean_partial`, zero findings and one
island on each of six declared nets. Signoff grades items 2 and 3 as `met` and item 4 as `unmet`.
The divider was the remaining placement-only cell at this stage. [Divider routing](#divider-routing-and-integration-665-2026-12-22)

## Divider routing and integration (#665, 2026-12-22)

**Cell.** The block planner that routes the other cells fails on the divider after 11 s: `no free
path joins XA.D4 pins U208_S and U297_D` inside the 5 µm pFET array. The divider has 658 MOS
units, and one row of them would be about 2.5 mm long. `routing.banded_plan` therefore plans it
without a search. The MOS groups are cut into single-row arrays of at most 12 units, in netlist
order, and stacked in bands 220 µm wide. Each terminal rises on its own Metal3 column to its
net's Metal2 track in the channel above its band. A net takes one track in each band where it has
pins, and tracks are packed left-edge. A net with pins in several bands joins its tracks on one
Metal3 riser east of the blocks. The four HBT units form one row, with their base and emitter
columns offset 0.84 µm west and east of the stacked terminals.

The request has 66 arrays in 15 bands. `klt gen-compose` draws 1,750 legs for 309 multi-pin nets
over 2,059 pins, 113.9 mm of wire in total, and reports every net routed. `INP` and `INN` each
have one labelled terminal. The cell measures 244.91 × 422.31 µm, 103,427.9 µm²; the
placement-only cell was 16,086.7 µm². Generation takes about five minutes, most of it in
`gen-compose`. Standalone, the cell passes the curated and the native DRC deck with zero
violations. Tools: klt `0.9.3.dev5517+g9fff520e45e2`, Python KLayout 0.30.13, IHP Open PDK
v0.3.0. The other five cells regenerate to their recorded digests.
[Per-cell comparison](lvs/README.md#divider-native-comparison-665-2026-12-22)

**Placement.** The divider moved from (445, -310) to (455, -560), unrotated. At the old origin
the taller cell reached y = 112 beside the VCO, and the router used in #665 ran `MC` and legs
of the `VDD` and `VSS` stars through the keep-out. The keep-out check counted
13 intruding shapes against the three recorded ones. At the new origin the cell's top edge is at
y = -137.69, below the keep-out's edge at -126.03, and 10 µm east of the loop filter. The check
counts the three recorded `VCTRL` intrusions again. A mirrored placement, which would put the
divider's inputs next to the prescaler's outputs, was tried and rejected: the router then joined
`UP` and `DN`, and the conductor check refused the stream.

The divider's inputs are on its south band, so `PSP` and `PSN` are longer than before: 522.78 and
534.69 µm against 214.37 and 226.68 µm. `PSP` leaves the prescaler through the shelf between the
prescaler and the loop filter and drops to `INP` over the divider; unconstrained, the router
dropped it on Metal4 across the whole loop filter. These two routes carry the prescaler output,
and their loading is not extracted (#41). `VOP` and `VON` are unchanged at 110.775 and
102.775 µm, and the minimum top-metal clearance to the inductor markers is still 23.00 µm.

**A short the top-level comparison found.** On the first integrated stream with the routed
divider (not committed), the native top-level comparison fell from 3,642 mismatches to 25, and
three of them were on `MC`: the divider's output
inverter and the prescaler's `XRIN` paired with different connectivity. The cause was in the
stream since the prescaler was integrated. The router's tower pad at a routed-cell pin is one pad
taller toward +y. The prescaler is placed mirrored, so at its `MC` pin the pad pointed at the
cell's -y, where the cell planner runs another net's Metal2 track 0.21 µm from the pin's own pad.
The pad overlapped the track and joined `MC` to the prescaler's `bm` node. An overlap is not a DRC
violation, and the conductor check probed only named pins. The router now keeps the cell's own
square pad on a routing plane where the tall pad would come within 0.21 µm of metal that does not
touch the pin; that changes one pad, the Metal2 pad at `lcpll_prescaler.MC` (`square_pin_pads`
in `layout/provenance.json`).
`scripts/check-top-connectivity.py` now also refuses a stream in which top-level metal joins two
conductors of one loop cell, other than the divider's modulus ties and the two tank nodes. It
refuses the previous stream `b6575b6f…` and a fixture that redraws the old pad.

**Evidence.** Stream `d52b2dce…` passes both DRC engines with zero violations. ERC reports
`clean_partial`, zero findings and one island on each of six declared nets. Signoff grades
items 2 and 3 as `met` and item 4 as `unmet`. The router counts 141 overlaps: 140 with polygons
that contain the leg's endpoint pin, and the Metal5 one at the VCO's `VCTRL` access that earlier
streams also carry. That count cannot tell a pin's own pad from a neighbour's leg; the conductor
check above does.

### Divider placement and the VCO keep-out (#701, 2026-12-23)

Keep the divider at **R0 (455, −560) µm**. Both alternatives shortened the prescaler output
routes, but each joined two nets. The table gives centreline lengths from the generator and
results from `klt keepout-check` and `scripts/check-top-connectivity.py` on each trial stream.

| Divider transform and origin (µm) | PSP (µm) | PSN (µm) | Keep-out intrusions | Conductor check |
|---|---:|---:|---:|---|
| R0 (455, −560), shipped | 522.78 | 534.69 | 3 | Pass |
| R0 (445, −310), old origin | 262.78 | 294.69 | 3 | VDD and VSS short |
| M0 (455, −137.69), inputs on the north side | 285.69 | 297.60 | 3 | UP and DN short |

At the old origin the previous router produced 13 keep-out intrusions. The guard redirects
the offending legs. In the mirrored trial, the long Metal5 legs of UP and DN overlap on the
PFD pin row. Forcing UP's lock-detector leg back onto its shipped path led to an UP–FB short.
The conductor check distinguishes these failures from overlaps with a pin's own pad.
To repeat a placement, run `python layout/gen_integrated.py --divider-origin M0,455,-137.69`
(substitute the transform and coordinates from the table) and check `layout/build/top.gds`.
The loading of PSP and PSN awaits extraction in #41.

The router checks the drawn widths, bend pads, endpoint stacks and landing towers against the
VCO bounding box plus 20 µm on the forbidden layers from `gen_top.py`. A leg with a VCO pin
can reach the pin. The three recorded intrusions belong to VCTRL on Metal3, Metal4 and Metal5.
The `--write` negative control in `scripts/test-layout-top.sh` puts the two FB pins outside
opposite edges of the box, beyond the router's detour range. It requires a named FB refusal
and checks that the generator wrote neither an integrated stream nor provenance.

Regeneration at the shipped placement reproduced geometry digest `0ac4c1dd…` and preserved
the attested stream `d52b2dce…`. VOP and VON follow their recorded paths of 110.775 and
102.775 µm. On that stream the curated and native DRC decks each reported zero violations,
the native coverage check found all 590 expected rule categories, and all 16 committed LVS
reports pin its SHA-256. The top-level LVS comparisons still report a mismatch.

### VCTRL on the VCO's TopMetal2 pin (#37, 2026-12-23)

Stream `09df94ba…` takes VCTRL from the loop filter at (−417.7, −449.08) µm through TopVia2.
A 4 µm TopMetal2 trace runs east to x = −66 µm and then north to the VCO landing at y = −104 µm.
The route is 696.78 µm long and has zero recorded collisions. The other route records, including
VOP and VON, reproduce those on `d52b2dce…`.

The 20 µm VCO keep-out now has zero forbidden-layer intrusions, down from three. Top-level metal
clears the IND and NoRCX markers by 23.00 µm (5 µm required). Cutting the top-level contact to
the VCTRL landing in a scratch stream disconnects the filter from the VCO. The conductor check
rejects both this open and the VCTRL-to-ground short.

Both DRC engines report zero violations, with all 590 declared native rule categories observed.
Supply ERC reports zero findings and one island per declared net (`clean_partial`). All 16 LVS
envelopes pin this stream. The top-level LVS mismatch remains. [LVS results](lvs/README.md#vctrl-on-topmetal2-37-2026-12-23)

### Net texts on their route's metal (#37, 2026-12-23)

Stream `847801e8…` (was `09df94ba…`) moves the `DN`, `FB`, `PSP` and `VCP` texts from Metal5 text
(`67/25`) to Metal4 text (`50/25`). No polygon, route or placement changed: all 18 route records
reproduce, and 17 now name their `label_layer`. The other, `VCO_GND`, is a second strap of `VSS` and
stamps no text.

The router stamped every signal net's text at its base pin on `67/25`. A signal star's base stack
rises only to the metal its first leg leaves on, which is Metal4 when the first segment is
vertical. For `FB`, `PSP` and `VCP` it was, so their texts sat over no Metal5 and named no net in
LVS. `DN`'s text attached only through a later leg's Metal5 pad. `Router.star` now stamps the text
on the first leg's metal, and the generator refuses a stream with a top-level text over no
conductor of its metal. `scripts/check-top-connectivity.py` applies the same rule to the
committed stream. `scripts/test-layout-top.sh` runs `scripts/router_label_test.py` on a small
layout and refuses a stream whose `FB` text was moved off its metal.

[What this changes for LVS](lvs/README.md#net-texts-and-the-port-names-37-2026-12-23). DRC and ERC
on this stream: [drc/README.md](drc/README.md#net-texts-on-metal4-37-2026-12-23).
