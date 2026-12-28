# DR-009: The adopted lock_detector's pull-up body goes on VSS, as a recorded local divergence from the pin

- **Status**: proposed (Builder agent, issue #677; ratification by the record PR's review)
- **Date**: 2026-12-21
- **Decided by**: Builder agent (issue #677)

## Context

`lock_detector` is adopted by pin from `2AMLogic/sg13g2-pll@e71ff61` (`reuse.lock.json`), fetched and
sha256-verified, and instantiated in `pll_top` on `UP`/`DN` (CLAUDE.md, spec section 7: adopt or record why not).
The pinned schematic `design/lock_detector.sch` declares the pull-up `RPU` (an `rhigh`, `w=0.5u l=500u`) with
`body=sub!`, a floating global. Every nMOS body and p-substrate contact in the cell is on `VSS`, and so is the
drawn resistor: on the routed stream `3115dce0…`, `klt extract layout/top.gds --top lcpll_lockdet --deck sg13g2`
gives the 500 x 0.5 um `rhigh` a `VSS` bulk. The p-substrate is one net, shared with the nMOS taps, so no tap
island can give the resistor an independent body. The flattened per-cell LVS of `lcpll_lockdet` against
`design/netlist/pll_top.spice` could therefore never pair the resistor: 39 of 40 devices, with
`device.unmatched` on `PU` and `net.merged` on the reference net `SUB!` (#665).

Upstream resolved the same terminal twice: the SG13CMOS5L sibling put it on `VSS` (`sg13g2-pll#138`, for
`#136`), and the SG13G2 schematic followed in `sg13g2-pll@494ed186` (closes `#667`), which changes only
`body=sub!` to `body=VSS`.

A pin bump cannot take that commit without also taking the resize it sits on. Between the pin and `494ed186`
the upstream file gained the #302 resize (`dc642daa`: `RPU w=0.5u l=700u`) and
its validation (`9f9504a`). No upstream commit carries both `body=VSS` and `l=500u`. The adopted sizing here
(`XRPU w=0.5u l=500u`, `XCW`, `XMPD`) is the one the 50 MHz re-grade (`sim/lock-detector/`) graded, and
`#677` fixes it.

## Decision

The RPU body is on `VSS`. The pin stays at `e71ff61`, and the divergence is carried in this repository:

- `design/lock_detector.sch` and `design/lock_detector.sym` are the pinned files' bytes, with exactly one
  attribute changed (`body=sub!` -> `body=VSS` on the `RPU` instance). They shadow the fetched cell on
  `XSCHEM_LIBRARY_PATH` (`design/xschemrc` lists `design/` before `.fetched/sg13g2-pll/design`; xschem resolves
  a cell's `.sch` beside its `.sym`, so the symbol must be local too, byte-identical).
- `design/netlist/lock_detector.spice` (new block of `design/netlist.sh`) and the `lock_detector` subckt of
  `design/netlist/pll_top.spice` are regenerated through `klt netlist`, never raw `xschem`.
- `scripts/check-lockdet-divergence.sh`, run by `design/netlist.sh` after `scripts/fetch-pll.sh`, passes only
  when the symbol is byte-identical to the pin's and the schematic equals the pin's after that one
  substitution. A pin bump that changes the cell in any other way, or one that already puts the body on `VSS`,
  fails the netlist step: in the second case the local copy is redundant and is removed by that bump.

Why a local divergence and not a bump: the bump would silently change the graded sizing (`500u` -> `700u`) and
the lock thresholds with it. That resize is upstream's later re-derivation for 50 MHz (its #302), validated in its
own bench; adopting it is a separate decision, and #677 fixes the adopted sizing. Why not a differently named
local cell: the instance, the LVS reference top and the bench all name `lock_detector`; a one-attribute divergence
under the same name keeps the adoption contract legible and the diff to the pin auditable by one script.

## Evidence

- **Netlist.** Regenerated with `klt 0.10.10.dev246+gee6e74a21e78` (xschem 3.4.7, IHP-Open-PDK v0.3.0). Against
  the previous committed `design/netlist/pll_top.spice` exactly three lines move: the `lock_detector`
  `sch_path` / `sym_path` stamps and `XRPU VDD VWIN VSS rhigh w=0.5u l=500u m=1 b=0` (was `sub!`). Every other
  card, including `XMPD w=0.25u l=12u` and `XCW w=45u l=45u`, is byte-identical. `design/netlist/lock_detector.spice`
  differs from the pin's own `design/netlist/lock_detector.spice` only in header, stamps and that card.
  `design/netlist.sh --check` passes for both blocks.
- **Layout.** Regenerated from the corrected `pll_top.spice` using the recorded layout build
  (`klt 0.9.3.dev5517+g9fff520e45e2`, KLayout Python 0.30.13, PDK v0.3.0). The existing VSS nMOS
  rings cover the resistor substrate, so the redundant `sub!` tap island is omitted. Both PFD and
  lock-detector cell checks and the integrated layout check pass.
- **LVS** (`layout/lvs/README.md`, section "Lock-detector resistor body resolved (#677)"): flattened per-cell
  compare of `lcpll_lockdet` on stream `313a9f3f…` against the unmodified `design/netlist/pll_top.spice`,
  `klt 0.10.10.dev246+gee6e74a21e78`: `match`, 40 / 40 / 40 devices, 23 / 23 / 23 nets, 5 / 5 / 5 pins, 0
  errors. `ignore_mos_bulk` is `false`, `body_verification` is `verified` (37 MOS bodies inspected) and
  `sg13g2_passive_pairing` is `all_devices_paired`, so the resistor is paired as a device, not waived.
- **Swapped-net control.** `scripts/test-lvs-cells-negative.sh` gained the lock-detector case: with only
  `XRPU`'s body moved from `VSS` to `VDD` in a scratch copy of the reference, the same request returns
  `mismatch`. The comparison compares the resistor's body terminal.
- **Functional bench** (`sim/lock-detector/README.md`, last section): the 50 MHz re-grade re-run on
  `design/netlist/lock_detector.spice` at commit `52fb2c0`, method unchanged, on `ngspice-47`: nominal, stage 2
  (18 of 18 graded) and stage 1 (42 of 45 graded). Verdict unchanged: the delay window clears the 2.5 ns floor
  everywhere graded (smallest 2.70 ns), the lock thresholds sit at 25-50 % of T_ref and `LOCK` is active-low. The trip
  voltages and delay-window delays are identical to the 2026-11-03 values in every graded corner (240 of 240
  numbers, exactly).

## Limits

- The divergence is a connectivity correction, not a sizing or topology change. The two decks hold the resistor
  body at 0 V (the old bench grounded `sub!` through `VSUB`; it is now on `VSS`, the bench ground), so they are the
  same circuit, and the trip voltages and delay windows of every graded corner reproduce the earlier readings
  exactly (the interpolated threshold phases move by up to 0.38 ns across the common graded corners).
- **Three stage-1 corners are not graded on the corrected deck:** `mos_ss-{typ,bcs,wcs}` at -40 C, 3.3 V abort at
  the transient operating point on `ngspice-47`, again when the three units are resubmitted alone. A control with
  the previous deck passes the same three units on the
  same engine, each only after "DC operating point recovered via dynamic gmin stepping": the operating point there is
  marginal in both decks, and a body tied to ground through its own voltage source recovers where the same body on
  the `VSS` node does not. That is a solver path, not a circuit difference. Their cold-SLOW thresholds at 3.3 V
  stand as the 2026-11-03 readings; a bench that converges them on the corrected deck (solver options or a homotopy
  retry) is a separate change.
- Upstream `main` is not on the adopted sizing. A future bump to `494ed186` or later adopts the `700u` resize
  and must re-grade the cell (spec section 7) before it lands; until then this record is the authority for the
  body connection in this repository.

## Not decided here

- The `LOCK` polarity and the lock thresholds at 50 MHz (`sg13g2-pll#296`, `sim/lock-detector/README.md`): the
  cell is still adopted with that finding, not as a graded pass.
- Whether to adopt upstream's #302 resize.
