# Roadmap

An integer-N LC PLL on IHP SG13G2 that closes a loop around the pinned `sg13g2-vco`, with the tank's
spiral inductor and varactor placed inside a larger layout next to switching circuits. The deliverable
is one 5.0 GHz channel from a 50 MHz reference (N = 100) that meets the rows ratified by DR-001
([`spec/target-spec.md`](spec/target-spec.md)) across the C-grid, and all 11 items of the T1
(sim-validated) checklist graded `met` by `klt signoff`, with DRC and LVS clean with the VCO in place
and the loop re-verified post-layout. Tool friction found on the way is filed against `klayout-tools`
([`CLAUDE.md`](CLAUDE.md)).

**Status as of 2026-12-21, `main` @ `9799e05`.** Every number below is simulated, never measured.
This file orders the work. `WORK_PLAN.md` is the label-state queue and `WORK_LOG.md` the merge
history; the verdict of record is [`manifests/sg13g2-lc-pll.signoff.json`](manifests/sg13g2-lc-pll.signoff.json),
and the evidence lives in `sim/*/records/`, `layout/` and `spec/decision-records/`.

## Where it stands

**Not-T1: 5 of 11 T1 items met** (`klt signoff`, `klayout-tools==0.9.1`, the pin in
`.github/workflows/signoff.yml`).

| T1 item | Status | Evidence / what is missing |
|---|---|---|
| 1 Design sources | met | `manifests/design-sources.attest.json` |
| 2 Layout | met | `layout/top.gds`, `manifests/layout.attest.json` |
| 3 DRC clean | met | `layout/drc/top.drc.json`, clean for the layers the deck covers ([`layout/drc/README.md`](layout/drc/README.md)) |
| 4 LVS clean | unmet | both top-level reports are `mismatch`. All six loop cells match their own subcircuit. At the top level 1,032 of 1,033 devices pair; the PDK runset reads the VCO's mirrored inductor reversed (`sg13g2-vco#62`), and five port-name findings follow it: four are sub-cell pin texts joining the top-level names in the flat runset compare (`klayout-tools#10608`), one is the VCO's inductor text. [`layout/lvs/README.md`](layout/lvs/README.md); #37 |
| 5 Corner verification | unmet | `partial_coverage`: rows 5 and 6 are declared without a gap; rows 1, 7 (upper edge), 8, 9, 10 and 11 are declared gaps in `manifests/sg13g2-lc-pll.json`; #39, #86, #97 |
| 6 Monte Carlo | unmet | `check_failed`: the charge-pump campaign fails row 7's 2 % mismatch limit ([`sim/cp-mc/README.md`](sim/cp-mc/README.md)); no open issue owns it (question 3) |
| 7 Post-layout | unmet | no `klt pex` run; #41 |
| 8 Characterization | unmet | `measurements/characterization.md` is a skeleton, 0 of 14 rows over the C-grid; #48 |
| 9 Testbenches | met | `manifests/testbenches.attest.json`, re-stamped from a real cold start (PR #648, PR #662) |
| 10 Repo hygiene | met | `manifests/repo-hygiene.attest.json` |
| 11 Power delivery | unmet | a first `klt erc` supply run is committed (`layout/erc/`, all six declared nets one island each), but the item also needs item 4's LVS supply pairing; #38 |

Spec gates ([`spec/target-spec.md`](spec/target-spec.md) §Gates):

- **G1 open.** At 5.0 GHz the nominal device-only probe gave 1.837 fF differential on prescaler
  snapshot `334d242e` and 1.8854 fF on the later 8.0 µm variant. The 7.8 µm record leaves input
  capacitance unprobed. The current prescaler (`add4d3b3`) still needs a load probe.
  [DR-006 probe history](spec/decision-records/DR-006-clock-output-swing-and-load.md).
- **G3** closed by DR-002. **G5** re-graded at 50 MHz (`sim/pfd/records/`,
  `sim/lock-detector/records/`). **G8** has zero forbidden-layer intrusions after the TopMetal2 VCTRL route (#37). [Keep-out record](layout/README.md#vctrl-on-the-vcos-topmetal2-pin-37-2026-12-23).
- **G2 open, and it is the largest finding in the repo.** With the prescaler on the tank, the pinned
  VCO oscillates at 3.670-4.327 GHz in the latest C-grid record
  (`sim/corner-verification/vco-prescaler-load/records/20261202-ramp125-stage2.md`): 0 of 36 loaded
  units inside the 4.5-5.5 GHz band, and 3 of 18 units at 125 C below the 0.40 Vpp swing floor (the
  125 C figures are a stated approximation). Row 1 (5.0 GHz) cannot close on this pin.
- **G4 open at 5.0 GHz.** The pinned VCO has graded f(Vctrl) curves for all 135 nominal-rail PVT
  points and 18 supply sub-corners. The highest frequency on any curve is 4.3196 GHz. No curve
  reaches 5.0 GHz, so the grid gives neither V_hi,req nor local Kvco at the target. Upstream
  [#50](https://github.com/2AMLogic/sg13g2-vco/issues/50) closed on December 7.
  [Graded tuning record at `bbed39f`](https://github.com/2AMLogic/sg13g2-vco/blob/bbed39febdbf36854b7246c527c8da043912d09b/sim/oscillator-core/records/20261206-204103-682295e6-pvt-grid-closeout.md).
- **G6 open** (#88; PR #93 parked). **G7 not started**: no supply-isolation simulation and no issue.

Design findings that are open:

- **The divider divides by 99 at some stage-2 corners.** The 125 C stop of #197/#199/#521 is fixed
  (54 of 54 at 3.300 V with ideal drive, `sim/divider-elab/records/20261205-e660442-corners.md`), but
  with the real prescaler at the supply limits 14 of 18 corners divide by 100
  (`sim/corner-verification/loop-power/records/20261221-45e9833-stage2-division.md`); #97.
- **Nominal loop power exceeds row 11's 20 mW target.** With 5.0 GHz drive at TYP, 3.300 V and
  27 °C, the subtotal is 27.01 mW, already 7.01 mW over target before adding the lock detector,
  reference buffering or clock buffering. The 14 divide-by-100 corners at 2.970 V or 3.630 V
  give a supply-corner envelope of 21.51–34.13 mW. DR-003's 30 mW fallback remains proposed.
  [Nominal power record](sim/loop-power/records/20261221-042044-9eb9ce5.md).
- **Tank-node routing alone exceeds the 2.1 fF differential budget.** The adopted floorplan's
  geometric estimate is 9.19 fF for routing. Adding the historical 1.837 fF device probe gives
  the 11.0 fF estimate. The edge pins from `sg13g2-vco#420` have been available since #670
  and await adoption. The spec §6 Q1 buffer decision remains open.
  [Floorplan estimate](layout/tank-floorplan-2026-11-20.md).
- **The VCO pin is `sg13g2-vco@bbed39f`** (`reuse.lock.json`, bumped by #670), with the VCO ground
  tied at the top level. Its smoke run fails on the pinned `ngspice-47` (#567,
  `sim/vco-smoke/records/20261221-100810-bbed39f.md`); this is a toolchain record, not a loop result.

## Now

1. **Route the remaining loop cells and LVS each against its own subcircuit** (#665, very important).
   PR #678 channel-routed the PFD and lock detector; the divider and prescaler are still placement-only.
2. **Resolve the lock detector's pull-up resistor body connection** (#677): the adopted netlist puts
   it on `sub!`, the layout on `VSS`, which is the one device the lock detector's LVS does not pair.
3. **Divide by 100 at every stage-2 corner** (#97). PR #676 shortens the modulus-control path and
   reports 16 of 18; it is parked for a fresh item-9 attestation, and two corners still divide by 99.
4. **G6 transient-noise cost record** (#88). PR #93 holds the measurement and is parked on a merge
   conflict that needs the operator's attention.

## Next

- **Top-level LVS match** (#37): waits on `sg13g2-vco#62`, where the VCO's own layout meets the same
  inductor-order limit of the PDK runset, and on `klayout-tools#10608`, a top-only label scope for
  the runset engine. The top-level net texts sit on their conductors; four of the five strict
  port names are sub-cell pin texts joining the top-level names, the fifth is the VCO's inductor
  text.
- **ERC supply spec graded for item 11** (#38) and **PEX delta** (#41): after #37. #41 is also the
  first extracted number for the tank-node load.
- **Row 11 C-grid envelope** (part of #39): after #97, and a loop-power rerun with the changed divider.
- **Row 8 method T cross-check** (#86): after G6 (#88).

## Later

- **Rows 1, 9 and 10, and row 7's upper edge** (#86) depend on the VCO reaching 5.0 GHz under
  load (G2), tuning curves that provide a 5.0 GHz operating point (G4), and correct division
  (#97). Grade these rows with the real VCO, prescaler and counters.
- **G7 supply isolation**: not started and no issue. Spec §5 sets the quantity and limit when the
  isolation is simulated, and the pinned VCO does not yet run in band.
- **Characterization report** (#48): after items 5, 6 and 7 have envelopes to cite.
- **Shuttle seat, measured silicon**: the last two rungs of the README ladder; nothing scheduled.

## Blocked and waiting

- **Operator attention:** PR #93 (merge conflict); PR #179 with #178 (retire or keep the
  `prescaler-g3` chain bench; review requested changes and CI is red); #461 (re-stamp one
  `layout/provenance.json` field on a PDK host).
- **Waiting on a tool release:** #436 is decided — move the signoff pin to a released `klt` that
  reproduces the committed cells, with no re-stamp of committed evidence — and waits for such a release.
- **Deferred by decision:** #435 (remove the archived /4/5 prescaler cells) rides with the next
  manifest regeneration made for a real design change. #143 and #146 are held cleanup proposals.
- **Awaiting an out-of-band check:** #237 (PR #662 merged; one acceptance step needs a live run).
- **Upstream:** the VCO band shortfall blocks G2 and G4 (question 1).
  [sg13g2-vco#53](https://github.com/2AMLogic/sg13g2-vco/issues/53) tracks the separate phase-noise campaign.
- **Tracker hygiene:** the checklist in #5 still reads as of 2026-10-17; the record in `manifests/`
  supersedes it.

## Not planned

- Redesigning, resizing or forking the VCO: it is consumed by pinned reference; changes are raised on
  `sg13g2-vco` ([`README.md`](README.md) §Scope).
- Fractional-N, and the full 4.5-5.5 GHz band before the single 5.0 GHz channel closes.
- Relaxing a ratified row to make a result pass; a row changes only by a superseding decision record.
- A hand-flattened LVS reference: it would be a second, unreviewed netlist (`layout/lvs/README.md`).
- Re-stamping committed evidence to chase a tool version (#436).

## Open direction questions

1. Row 1 cannot close on the pinned VCO (gate G2: 0 corners inside 4.5-5.5 GHz). Is the band shortfall
   fixed in `sg13g2-vco` (a tank retarget, request R-VCO-1 of DR-001) or by a superseding record
   here, and which issue owns it? None is open in this repository.
2. The adopted routes alone are estimated at 9.19 fF against the 2.1 fF tank-node budget. Does
   the loop get the output buffer of spec §6 Q1 (a `spec/` decision record plus a record on
   `sg13g2-vco`), or is the budget itself superseded? No issue is open for either.
3. Item 6: row 7 fails its 2 % mismatch limit, #82 is closed and PR #138 (the 6 % proposal) closed
   unmerged. Is the next step a new 6 % proposal at a stated yield, or the bounded charge-pump
   redesign that #82's ruling named as the alternative?
4. With row 11's nominal subtotal at 27.01 mW before the lock detector and buffering, should the
   project ratify DR-003's 30 mW fallback or reduce divider power to meet the 20 mW target?
5. Reference and clock buffering are not in the design (`sim/testbench-inventory.md`), and DR-006's
   clock-output row 15 is proposed and stated as not met. Do they belong to this block or to the
   wrapper that consumes it?
