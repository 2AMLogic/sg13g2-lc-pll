# DR-006: PLL clock output swing and load: a consumer request, stated as not met

- **Status**: proposed. Row 15 records the consumer’s requested lower bound. The operator owns ratification
  of any interface minimum once a sufficient swing is established.
- **Date**: 2026-11-10
- **Decided by**: Builder agent, issue #206. Docs only: no simulation, no design change.

## Context

The downstream 10 Gb/s half-rate SerDes TX mux requests a 5.0 GHz clock with **at least 0.4 Vpp per pin
(0.8 Vpp differential for complementary, balanced signals)**. Its bench drives `ckp` from 0.4 to 0.8 V
and `ckn` from 0.8 to 0.4 V, with a common-mode stimulus of 0.6 V. At ss / 1.08 V the consumer reports
only 4.1 mVpp differential at the mux output at −40 °C and 31 mVpp at 27 °C. The mux failed to switch at
both points. A sufficient input swing and whether increasing swing alone restores switching remain open.
[Consumer DR-009 (proposed)](https://github.com/2AMLogic/sg13g2-serdes/blob/f72fa11/spec/decisions/DR-009-mux-clock-swing.md)
and [clock requirement](https://github.com/2AMLogic/sg13g2-serdes/blob/f72fa11/spec/clock-requirement.md).

The PLL would drive the mux pins `ckp/ckn` on the external side of two 7 × 7 µm `cap_cmim` capacitors
(`XCca/XCcb`). Each feeds a CMOS squarer whose feedback resistor (`XRfa/XRfb`) sets its DC bias.
AC coupling separates that bias from the driver's DC level. The allowable driver common-mode range
still depends on driver headroom and device and coupling-capacitor voltage limits. The consumer
specifies the receiver circuit and supplies no scalar input impedance or termination value. The sibling
SG13G2 PLL also leaves its driver common mode open.
[Pinned receiver and stimulus](https://github.com/2AMLogic/sg13g2-serdes/blob/f72fa11/sim/tx/tx_mos_mux2to1_cml.sp#L35-L77) and
[sibling DR-011](https://github.com/2AMLogic/sg13g2-pll/blob/c482d474/spec/decision-records/DR-011-clock-output-swing-statement.md).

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

1. Row 15 applies over the PLL C-grid, with a PLL supply of 2.97–3.63 V (§5). The 1.08 V rail
   in the consumer’s slow-corner test supplies the receiver.
2. **Status: not met / not claimed.** The PLL top connects `VOP/VON` internally between `XVCO` and `XPS`.
   There is no consumer-facing clock pair or graded 5.0 GHz swing into the mux. The operator's decision
   on an interface minimum needs a consumer switching criterion and a passing loaded waveform at the weak corner.
3. I6 continues to specify the internal tank. Row 15 adds no ratified target.

## Consequences

- **Voltage gain at 5.0 GHz remains open.** At the weakest of the 36 prescaler-loaded points
  (3.670 GHz, SLOW, 2.97 V, Vctrl 3.3 V, 125 °C approximation), the tank delivered 0.3858 Vpp
  differential. The requested 0.8 Vpp is 2.07× that result. All 36 had less than 0.8 Vpp tank swing
  and operated below 4.5 GHz.
  Sizing a 5.0 GHz output stage requires the in-band tank swing and the proposed link's loaded
  voltage transfer. A transformer or resonant network can step up voltage and change the impedance
  seen by the tank. [Loaded sweep CSV](../../sim/corner-verification/vco-prescaler-load/records/20261202-ramp125-stage2-corners.csv).
- **A second tap remains an open Q1 decision.** The §1 ceiling is 2.1 fF differential for the
  prescaler, any added input and routing together. The probe drives the pins at ±0.5 V and divides
  the current into one pin by 1 V differential. Two equal shunts of capacitance C to AC ground
  therefore present C/2 differentially. An illustrative gate estimate of 0.3–0.4 fF per pin
  contributes 0.15–0.20 fF differential before routing. A candidate circuit needs its own
  admittance result. [Probe definition](../../sim/prescaler-div89/cin_probe.spice.tmpl).
- The nominal probe on prescaler snapshot `334d242e` gave 1.837 / 1.950 fF at 5.0 / 5.5 GHz,
  leaving 0.263 / 0.150 fF before routing. The later 8.0 µm latch variant gave 1.8854 / 1.9948 fF
  at the same frequencies (TYP, 27 °C, 3.3 V). The 7.8 µm record explicitly leaves input
  capacitance unprobed. For a tap decision, probe the current `add4d3b3` prescaler with its bias
  resistors, the candidate and routing on the same differential port at 5.0 and 5.5 GHz across
  the applicable corners. Report conductance as well as capacitance (§1).
  [Original probe](../../sim/prescaler-div89/records/20261106-222812-0ffb789-cin.md),
  [8.0 µm probe](../../sim/prescaler-div89/records/20261110-182-cml-dff-latch-resize.md) and
  [7.8 µm record](../../sim/prescaler-div89/records/20261110-186-cml-dff-latch-l7p8.md).
- If a tank buffer is adopted, Q1 assigns its design to this block. R-VCO-3 requires a record
  on `sg13g2-vco` to supersede row 7's no-buffer statement and re-grade VCO rows 1 and 2.
  G2 also re-checks swing and startup with the buffer attached. G1 and G2 remain open.
  A divided clock would require consumer agreement on a different frequency. A tank-budget
  change would require a VCO decision record.
- **Interface grading (method T, owed).** Name the PLL output pair and replace the ideal clock
  sources in the pinned receiver bench with that driver. At 5.0 GHz over C-grid, report per-pin
  Vpp, differential Vpp and common mode at `ckp/ckn` alongside mux output switching on the same
  transient. Include ss / 1.08 V at −40 °C and 27 °C on the receiver side. An equivalent receiver
  model must reproduce the pinned circuit's loading and switching over the requested swing and
  corners. For the small-signal load characterization, apply a differential AC excitation at
  `ckp/ckn` and report the 5 GHz input impedance about the DC operating point. The large-signal
  switching check still requires a transient.
- The operator may authorize a provisional lumped load for characterization while the PLL output
  is being designed. The pinned mux provides the reference for validating any such equivalent.
  The Sky130 sibling authorized a provisional 1 pF load for its own output. Its DR-008 is proposed
  and its rows 14/15 are draft. [Sky130 DR-008](https://github.com/2AMLogic/sky130-pll/blob/b6e7f081/spec/decision-records/DR-008-clk-output-load-and-buffer-scope.md).

## Not done

The receiver's differential small-signal impedance, its sufficient input swing, and the PLL's
delivered waveform are ungraded. Buffer design and simulation are follow-up work.
