# Roadmap

An integer-N LC PLL on IHP SG13G2 that closes a loop around the pinned `sg13g2-vco`; this file says
where the block stands against its ratified targets and the T1 checklist, and what comes next.

**Status as of 2026-11-15, `main` @ `9083335`.** Every number below is simulated, never measured.
`WORK_PLAN.md` is the label-state queue and `WORK_LOG.md` the merge history; this file is the plan
they do not carry. The verdict of record is `manifests/sg13g2-lc-pll.signoff.json`.

## Where it stands

**Not-T1: 4 of 11 T1 items met** (`klt signoff`, `klayout-tools==0.9.1`).

| T1 item | Status | Evidence / what is missing |
|---|---|---|
| 1 Design sources | met | `manifests/design-sources.attest.json` |
| 2 Layout | met | `layout/top.gds`, `manifests/layout.attest.json` (placement-level routing, supplies not routed) |
| 3 DRC clean | met | `layout/drc/top.drc.json`, clean for the layers the deck covers (PR #248) |
| 4 LVS clean | unmet | first envelope is `mismatch` (`layout/lvs/top.lvs.json`): the hierarchical reference does not pair with the flat extraction; #37 |
| 5 Corner verification | unmet | row 6 stage 1 passes, stage 2 fails; rows 1, 7, 8, 9, 10, 11 are declared gaps; the method-L row-5 envelope is cited (`sim/loop-model/records/`, `model-run`); #39, #86 |
| 6 Monte Carlo | unmet | charge-pump campaign fails the row 7 mismatch target (`sim/cp-mc/records/`); #82 |
| 7 Post-layout | unmet | no `klt pex` run; #41 |
| 8 Characterization | unmet | `measurements/characterization.md` is a skeleton, 0 of 14 rows over the C-grid; #48 |
| 9 Testbenches | unmet | `stale_evidence` at the 0.9.1 pin: inventoried bench files drifted after the committed cold start; 0.8.0 could not see member-level drift. Real cold start waits on #242 (#149) |
| 10 Repo hygiene | met | `manifests/repo-hygiene.attest.json` |
| 11 Power delivery | unmet | no `klt erc` supply spec; #38 |

Spec gates (`spec/target-spec.md` §Gates):

- **G1** device-level input load recorded: 1.837 fF differential at 5.0 GHz against the 2.1 fF
  budget, routing excluded (`sim/prescaler-div89/records/`). **G3** closed by DR-002. **G8** recorded
  in `layout/README.md`; `klayout-tools#3849` is closed.
- **G2 open, and it is the largest finding in the repo.** With the pinned VCO (`sg13g2-vco@17e49a8` when
  these records ran; `bbed39f` since #670, with byte-identical netlist and inductor model)
  the C-grid records in `sim/corner-verification/vco-prescaler-load/records/` show 0 corners inside
  the 4.5-5.5 GHz band, loaded or unloaded (3.67-4.32 GHz in the 2026-11-10 records), and 125 C units that abort or fall below
  the 0.40 Vpp swing floor. Row 1 (5.0 GHz) cannot close on this pin.
- **G4 open upstream** (`sg13g2-vco#50`, `#53`): no graded f(Vctrl), so V_hi,req and local Kvco are unknown.
- **G5** lock detector re-graded at 50 MHz, nominal and C-grid (`sim/lock-detector/records/`); the PFD
  record at 50 MHz is nominal only.
- **G6 open** (#88; PR #93 held). **G7 not started**: no supply-isolation simulation and no issue.

Design findings that are open:

- The divider stops dividing at 125 C; traced to the M-counter terminal-count path (#197, #199, #97).
- Tank-node routing at the floorplan floor (#345, `layout/tank-floorplan-2026-11-20.md`): 9.5 / 8.9 fF
  per side, 11.0 fF differential with the 1.837 fF device load, against 2.1 fF. No floorplan of the
  pinned VCO does better: crossing the 20 um keep-out margin alone is 1.72 fF per side, so the budget
  needs the OUTP/OUTN edge pins requested in `sg13g2-vco#420` *and* the spec §6 Q1 buffer decision.
  Geometric, not extracted; PEX delta is #41.
- Three keep-out violations, all the VCTRL pin-access stack; the upstream change (`sg13g2-vco#314`)
  and the tool gap (`klayout-tools#5198`) are both closed, but the pin here predates them
  (a lock bump clears them; see #279).

## In flight (claimed; not available)

PRs #269 (#260), #270 (#263), #271 (#268), #265 (#261) are in review; #262 (DR-007, #252) is approved.

## Now

Unblocked, one PR each, none needs the PDK. Item 1 is held at #277 (`loom:operator`); item 4 is #303
(merged as PR #312), with its pin-bump companion #304 in review; items 2, 3 and 5 have no issue yet
(as of 2026-11-15).

1. **Bring `README.md` status in line with the verdict of record.** The README still says "Nothing is
   designed or simulated yet" and places the block at "spec ratified". Done when the status line and
   ladder position match `manifests/sg13g2-lc-pll.signoff.json`, `layout/lvs/README.md` no longer says
   DRC is `violations`, and item 10 is re-stamped (`scripts/restamp-attest.sh 10`).
2. **Enumerate the M/A counter state sequence for N = 90-110.** The last note on #97 names this as the
   step before any look-ahead or registered terminal-count decode. Done when a PDK-free script and
   test under `sim/divider-elab/` print, per N, the state sequence and whether the state before the
   terminal count is always visited, and a record states which decode options that leaves valid for #199.
3. **Record the delta between the VCO pin and `sg13g2-vco` main.** Done when a dated record lists, per
   file in `reuse.lock.json`, whether its sha256 differs at upstream `main`, whether the VCTRL top-metal
   pin of `sg13g2-vco#314` is present, and which records and attestations here a pin bump would invalidate.
4. **Re-emit the row-5 method-L envelope record in the `klt` `model-run` shape** (#303). Row 5's gap
   names two conditions: the pinned `klt` 0.8.0 lacks the `model-run` evidence kind (first accepted in
   v0.9.0), and `sim/loop-model/records/20261103-030519-221e27b-row5-envelope.json` is not in that
   shape. This item is the second only — the re-emission is pure Python, no PDK and no simulator.
   Done when the record exists in the `model-run` shape with a limits-bearing measurement and a test
   covers it. The pin bump that lets the verdict cite it is in review (#304).
5. **Route the supply nets in `gen_integrated.py`** (#344, in review): VDD/VDDV/VSS, the REF/IREFCP/LOCK
   pins and the divider M/A tie-offs are routed from labelled landings (the first `klt erc` supply run is
   committed with them, `layout/erc/`). Done when the PR is in review; item 2/3 re-stamps and the DRC
   re-run are in the same PR. Needs a PDK host.

## Next

- **Divider fix at 125 C** (#199): needs Now 2 and the hold on PR #200 lifted. Done when the 54-unit
  corner grid of `sim/divider-elab/` grades every unit as dividing.
- **Row 11 C-grid envelope** (#97, part of #39): after #199.
- **Method-N bench for the in-band noise terms** (#253): after #252 merges through PR #262. Done when
  `run-jitter.sh` runs with all three in-band terms supplied and reports no missing term.
- **G6 transient-noise cost record** (#88, PR #93): after #149.
- **Real item-9 cold start enforced in CI** (#242) and the inventory clause (#237): after #149.
- **VCO pin bump** (done 2026-12-21, #670): `reuse.lock.json` moved to `sg13g2-vco@bbed39f`, the VCO
  ground is tied at top level, `scripts/run-vco-smoke.sh` wrote a record for the pin (fails on the pinned
  `ngspice-47` for #567's regression, as on the old pin; the same netlist bytes give the old band with the
  documented workaround), and the keep-out record in `layout/README.md` is re-run: still the 3 VCTRL
  pin-access intrusions. Moving VCTRL onto its new TopMetal2 pin and the tank routes onto the new edge pins
  stay with #37 and #345.
- **LVS match** (#37): needs `klayout-tools#5406` (open) for a hierarchical subcircuit-call reference,
  and the supplies drawn in the layout (#344, in review).
- **ERC supply spec** (#38) and **PEX delta** (#41): after #37.
- **Rows 1, 9, 10 with the real VCO, prescaler and counters** (#86): after G4 upstream, G2 and #199.

## Later

- **Close row 1 at 5.0 GHz.** Question first: does the band shortfall get fixed in `sg13g2-vco` (a tank
  retarget, request R-VCO-1 of DR-001) or by a superseding record here? No upstream issue was found
  open for it on 2026-11-13.
- **Tank-node floorplan.** Answered (#345, `layout/tank-floorplan-2026-11-20.md`): the input pair is
  split one device per tank pin at the closest clean placement to the ring, and the routes are at
  the geometric floor (110.8 / 102.8 um, 11.0 fF differential incl. the device load). Tens of
  micrometres is not enough even in principle - 20 um of margin is 1.72 fF per side - so the loop
  needs the buffer of spec §6 Q1 (plus the `sg13g2-vco#420` edge pins to get from 11 fF to ~4.3 fF);
  that decision goes through `spec/`.
- **G7 supply isolation.** Question first: what quantity and limit grade the VCO branch against VCO
  row 9, given that the pinned VCO does not yet run in band.
- **Row 11 completeness.** Reference and clock buffering are not in the design
  (`sim/testbench-inventory.md`); question first: are they in this block or the wrapper's.
- **Characterization report** (#48): after items 5, 6 and 7 have envelopes to cite.
- **Shuttle seat, measured silicon**: the last two rungs of the README ladder; nothing scheduled.

## Blocked and waiting

- **Decisions pending on the tracker:** #173 (how to treat the loaded 125 C units that abort), #149
  (PSP NQS model in the divider speed decks; blocks #88, #242, #237), #82 with PR #138 (row 7 mismatch
  limit and yield), PR #207 (DR-006, clock-output row), PR #200 (125 C trace record), PR #179 (#178),
  and the removal proposals #219, #223, #227, #250.
- **Upstream:** `sg13g2-vco#50` and `#53` (G4); `klayout-tools#5406` (LVS reference form).
- **Tracker hygiene:** the checklist in #5 still reads as of 2026-10-17 with every box open; the
  record in `manifests/` supersedes it.

Ready, unclaimed issues today: #303 (Now item 4 above), #308 and #297. Every other open issue is in
progress, blocked, held for a decision, or awaiting review (#143 and #146 are held Hermit proposals).
The Now list above is the available work.

## Not planned

- Redesigning, resizing or forking the VCO: it is consumed by pinned reference; changes are raised on `sg13g2-vco`.
- Fractional-N, and the full 4.5-5.5 GHz band before the single 5.0 GHz channel closes.
- Relaxing a ratified row to make a result pass; a row changes only by a superseding decision record.
- A hand-flattened LVS reference: it would be a second, unreviewed netlist (`layout/lvs/README.md`).
