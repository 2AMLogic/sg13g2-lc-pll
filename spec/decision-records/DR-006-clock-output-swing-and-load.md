# DR-006: PLL clock output swing and load: a consumer request, stated as not met

- **Status**: proposed. Adopting 0.8 Vpp differential as a ratified target is a decision for the operator; until
  then row 15 of `spec/target-spec.md` is a request row, not a ratified target.
- **Date**: 2026-11-10
- **Decided by**: Builder agent, issue #206. Docs only: no simulation, no design change.

## Context

A downstream 10 Gb/s half-rate SerDes TX mux (`2AMLogic/sg13g2-serdes`, `spec/decisions/DR-009-mux-clock-swing.md`
and `spec/clock-requirement.md`, Level / load row; cited via the issue and read at `f72fa11`; the consumer's own grading, not re-verified here)
needs the 5.0 GHz clock at **≥ 0.4 V per side (0.8 Vpp differential), common mode ≈ 0.6 V**, into a self-biased,
AC-coupled squarer. In the consumer's pinned bench (`sim/tx/tx_mos_mux2to1_cml.sp` at `f72fa11`, lines 70–71) `ckp` is
driven 0.4 → 0.8 V and `ckn` 0.8 → 0.4 V (0.4 Vpp per pin, 0.8 Vpp differential, 0.6 V common mode) at the mux's `ckp/ckn`
input pins, which sit on the external side of the coupling capacitors `XCca/XCcb` (lines 46 and 52, `cap_cmim` 7 µm x 7 µm)
and connect to the mux instance (line 77). Behind the capacitors a self-biased inverter (feedback `XRfa`, `rppd`) sets its own
DC level. The receiver is a circuit load: the consumer gives **no scalar** 5 GHz input impedance, but the pinned deck fully
defines the circuit (coupling capacitors, self-bias resistors, `XMP1/XMN1` gates), so its input impedance at 5 GHz is
determinable with one `.ac` run on that deck; that run is owed, not done here. The requester reports that at ss / 1.08 V the mux output was not switched with 0.4 V per side, so the
real need is higher; no higher figure was given. DR-009 is proposed there, not ratified (read at `f72fa11`).

`spec/target-spec.md` had no row for the clock at an output interface. I6 (VCO row 7) is a **target**: no output buffer
in v1, swing ≥ 0.40 Vpp differential (0.20 Vpp per side, balanced), current-limited, 204.1 µA tail, at the tank. It is a
minimum with no upper bound, so comparing it with the request does not establish a required gain or a buffer.

The freshest simulation that grades tank swing with the prescaler attached is `sim/corner-verification/vco-prescaler-load/records/20261202-ramp125-stage2.md`
(method T, simulated not measured; prescaler netlist sha256 `add4d3b3…` = the current `design/netlist/prescaler.spice`; ngspice 47 = the
`sim/pins.json` pin). It covers 36 loaded units (27 °C and 125 °C, 2.97/3.63 V, Vctrl 0/1.65/3.3 V, three process corners), 36 of 36
converged. Differential tank swing is **0.452–0.726 Vpp at 27 °C and 0.386–0.642 Vpp at 125 °C** (0.386–0.726 Vpp overall);
3 of the 18 125 °C units are below row 7's 0.40 Vpp. **Every 125 °C figure is an approximation** (varactor `dsubw` card with
`tnom = 125`, 1 ns supply ramp; the record's own label), and the 27 °C units run the same substitution and ramp as a control. All
units sit at f_osc 3.670–4.327 GHz, none in the 4.5–5.5 GHz band, so none is swing at a 5.0 GHz output into the squarer.
The earlier record `20261110-stage2.md` (ngspice 46, prescaler snapshot `41c32b6c…`, 125 °C not converged) is superseded for this
purpose and is not cited for a figure.

## Decision

1. `spec/target-spec.md` gains **row 15**, a clock-output interface row: node (not yet defined), swing per side and
   differential, common mode, load (the consumer's self-biased AC-coupled squarer circuit; its **5 GHz input impedance is not given as a scalar; derivation owed**), supply, corner set
   (C-grid), and method owed (T). The request is recorded as the requester gave it. Figures are the requester's
   request or the VCO's target; none is simulated or measured here.
2. **Status: not met / not claimed.** No swing at a 5 GHz output into the squarer is graded, so no pass and no measured
   failure is claimed. The row must not be read as met. The consumer applies the swing at its mux `ckp/ckn` pins, outside the coupling capacitors, so the
   ≈ 0.6 V is the **deck's pulse offset, not a receiver need**: the coupling capacitors block DC and the receiver self-biases, so the
   coupling does not constrain the driver's common mode; it is bounded only by the receiver's device reliability (not derived
   here), as `sg13g2-pll` DR-011 declines to define a common-mode figure for the same request. **Open:** the future PLL output
   pins and the swing this block delivers into the mux input; `VOP/VON` are connected only internally
   (`XVCO` to `XPS`, `design/netlist/pll_top.spice`). The requester's 1.08 V is the receiver's supply in a coupled
   test, separate from this block's own 2.97–3.63 V grid (§5).
3. I6 and every other ratified row are **unchanged**. The request is not folded into I6 and I6 is not reworded to fit it.

## Consequences

- **Voltage gain is needed; only the mechanism is open.** The freshest loaded tank swing (above) is at most 0.726 Vpp differential
  at every graded unit, under the 0.8 Vpp request at all of them (at worst 0.8 / 0.386 = 2.07x short, at 125 °C, approximation).
  A passive AC-coupled link has |Av| <= 1, so row 15 needs a gain stage (the 0.8 Vpp itself is the requester's figure, not ratified).
  That stage cannot hang on the tank: after the prescaler's 1.837 fF the §1 budget leaves 0.263 fF (5.0 GHz) / 0.150 fF
  (5.5 GHz) differential, shared with routing (historical device-level estimates, snapshot caveat below), and a minimum
  `sg13_lv_nmos` gate is already roughly 0.3–0.4 fF single-ended (estimate, not simulated here), so no realizable 5 GHz gain
  stage plus interconnect fits. Q1's test (first-stage Cin against 2.1 fF) is therefore already decided against a **second tank
  tap**. The alternatives, each a decision for the operator and not made here: (a) take the output from a post-prescaler node
  (not at 5.0 GHz, so it is not the clock the request names unless the consumer accepts another frequency), or (b) move the
  budget by a record on `sg13g2-vco`. If a buffer is adopted, per Q1 (§6) it is designed here,
  not in the VCO. It would supersede VCO row
  7's "no output buffer" statement and re-grades VCO rows 1 and 2 (and G2's swing and startup re-check), so a record on
  `sg13g2-vco` is required (request R-VCO-3). That issue is a follow-up; this record does not file it on the VCO's behalf
  and edits no VCO file or `reuse.lock.json`.
- The **2.1 fF tank-load budget (§1) is unchanged**. The buffer input counts against it together with the prescaler
  input (DR-005 records 1.837 fF at 5.0 GHz and 1.950 fF at 5.5 GHz, **historical nominal device-level estimates** from
  Im(Ydiff)/(2πf) at the prescaler's DC operating point on netlist `334d242e…`; the current netlist, `add4d3b3…`, models
  the input-stage bias resistors. The 0.263 / 0.150 fF left from 2.1 fF is for that snapshot only and is shared by routing
  and any new input. A fresh simulation is needed before it is used as design margin.)
- **Provisional grading load: not stated, on purpose.** `sky130-pll` DR-008 ratified a provisional lumped characterization load so
  its row is gradable. Here the real receiver circuit already exists in the consumer's deck, so a lumped stand-in would be a
  weaker bench than the circuit itself. Method T for row 15 is owed against that circuit (or its `.ac` impedance, above); whether to
  ratify a provisional lumped load instead, until the output node exists, is a question for the operator.
- Whether the ≥ 0.8 Vpp differential is attainable, with which buffer, at what power, is open: a later design and
  simulation issue, graded over C-grid with the method of §4, including the ss / 1.08 V case the requester names.
- Q1 and the Gates table get an appended entry in `spec/target-spec.md` ("Appended updates"); G1 and G2 stay open.

## Not done

No buffer is designed or simulated. No swing is graded at an output node or into the squarer. The receiver's equivalent 5 GHz input
impedance is not derived (no scalar from the consumer; determinable from the pinned deck, owed), nor is its sufficient input swing (consumer DR-009 is proposed, pinned `f72fa11`). The consumer's ss / 1.08 V requirement is not quantified. Row 15 is unratified.
