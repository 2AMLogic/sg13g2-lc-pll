# Nominal divider and loop power at 5.0 GHz on the ramped body

**Simulated at TYP, 27 °C and 3.300 V (`mos_tt`, `cap_typ`, `hbt_typ`, `res_typ`), the prescaler and divider of circuit `1eb2590` produced 50.00 MHz at FB.** The rising crossings at 1.65 V after 40 ns occurred at 59.7218, 79.7283, 99.7316 and 119.7332 ns; `tfb` is 60.011 ns, inside the stage-2 window of 58.5-61.5 ns.

The nominal row-11 subtotal was **28.32 mW**, 8.32 mW above the 20 mW target before adding lock-detector or reference and clock buffering power. The VCO core is excluded by the row definition. [Target spec, row 11](../../../spec/target-spec.md)

**Why this is not `scripts/run-loop-power.sh`.** That bench starts from the DC operating point found by gmin stepping. On this circuit its transient produced no data: `singular matrix` on the slave nodes of two counter flops, `Dynamic gmin stepping failed`, every node NaN, and the script exited before writing a record ([ngspice log](20261221-123527-1eb2590-ngspice.txt)). The same deck ran on `f3ceff9`, which differs from this circuit by one `inv2x_hv` in parallel in the converter. The stage-2 bench ramps the rails, drive common mode and reference from 0 V over 3 ns and converged at all 18 corners on this circuit ([grid record](../../corner-verification/loop-power/records/20261221-b9aca0c-stage2-division.md)); its body, with the nominal corner and the same 40-120 ns rail averages, gives the numbers here. The difference between the two benches' nominal numbers on the same circuit is not measured.

## Power comparison with issue 84

All columns are simulated nominal power in mW for a working N = 100 chain at 5.0 GHz. Each subtotal includes the same blocks. [Issue 84](https://github.com/2AMLogic/sg13g2-lc-pll/issues/84)

| Circuit | Prescaler and reference | M/A divider | PFD, charge pump and bias | Subtotal |
|---|---:|---:|---:|---:|
| Original report cited in #84 | 6.41 | 14.89 | 1.71 | 23.01 |
| #84 baseline before its clock-sharing trial | 6.41 | 15.78 | 1.71 | 23.90 |
| #84 shared-clock trial, experimental netlist | 6.41 | 13.02 | 1.71 | 21.14 |
| `9eb9ce5`, `scripts/run-loop-power.sh` (DC start) | 6.39 | 18.91 | 1.71 | 27.01 |
| `1eb2590`, ramped body (this record) | 6.37 | 20.24 | 1.71 | **28.32** |

The divider rose by 1.33 mW against `9eb9ce5`: the converter's tail is 8 x IREF instead of 4 x IREF (about 0.7 mW at 3.300 V) and the CKL buffer drives four `inv2x_hv` instead of three (about 0.9 mW), partly offset by the removed inverter. The prescaler is unchanged in netlist and in power. [Previous nominal record](20261221-042044-9eb9ce5.md)

## Simulation and provenance

- `klt sim` on the Spot batch fleet, request `request-loop-power-nominal-97.json` (SHA-256 `1db0b88674de1e7f094f9b6e6b5d0782389028efab6310e28969ef00e0898d3c`), built from `make_requests.py` `res_stage2()` with the stage-1 nominal process and `res_typ`; circuit revision `1eb2590` (`design/netlist/prescaler.spice` `add4d3b39706242e`, `design/netlist/divider.spice` `2d1d9b6bda3604ab`, byte-identical to `b9aca0c`). Fleet job `klt-sim-6a470f7de542`, instance type m6i.4xlarge, runner `klt` 0.10.0. [klt report](20261221-1eb2590-ramped-nominal-klt-report.json.gz)
- The bench is `loop_power_body.spice` (SHA-256 `96d7e1a23e7cd395`): supplies, the 50 µA reference and the drive common mode ramp from 0 V over 3 ns; an ideal 5.0 GHz differential sine at 0.4 Vpp drives the real prescaler; the divider is programmed M = 12, A = 4. `tran 4p 120n 0 4p`.
- In the 40-120 ns window the mean currents were 1.92953 mA from the prescaler rail and 6.13281 mA from the divider rail; each times 3.300 V gives the first two power entries. The 1.71 mW PFD, charge-pump and bias entry is the same constant as the previous nominal record, from the separate 50 MHz simulation. [Locked-state record](../../loop-tran/records/20261124-180540-c7e5a6b-dirty.md)
- The fleet ran `ngspice-47`, the version in `sim/pins.json`; the model and OSDI libraries it loaded hash to `sim/pins.json`. Unit runtime 217 s. The unit carries one `dc_homotopy_recovery` info diagnostic (gmin stepping at the all-zero t = 0 point of the ramped start). [Pins](../../pins.json)
- Not in this bench: the lock detector, the reference and the clock buffers, and the implementation cost of the bias generator. Simulated, not measured.
