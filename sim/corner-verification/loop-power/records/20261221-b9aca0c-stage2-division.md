# Stage-2 C-grid division at `b9aca0c` (20261221-123745)

**Simulated, not measured. 16 of 18 corners divide by 100 (50.00 MHz from the 5.0 GHz drive); 0 divide at 50 MHz as far as the window shows but lack the fourth edge; 2 converge with wrong division; 0 converge without division; 0 are inconclusive.**

- **Method**: `klt sim` on the Spot batch fleet, request `request-stage2-res.json` (`make_requests.py --res-stage2`, SHA-256 `711b1a144943e69defe206dcd02afe649db4ad96b93f1fb245c6d1f7915bdbd9`), circuit revision `b9aca0c`. The real prescaler (`design/netlist/prescaler.spice`, `add4d3b39706`) drives the real M/A divider (`design/netlist/divider.spice`, `2d1d9b6bda36`) at N = 100 from an ideal 5.0 GHz differential sine. Rails, drive common mode and the 50 µA reference ramp over 3 ns (`loop_power_body.spice`). Transient `4p 120n 0 4p`; FB rising crossings of 1.65 V after 40 ns are read from the `fbr` series. A corner divides with at least four FB rises, every observed period within 0.25 % of 20.00 ns and no missing subsequent rise. The stage-2 `tfb` window is 58.5-61.5 ns; a period inside the broader stage-2 period window at another modulus (19.8 ns is N = 99) is recorded as wrong division. Supply currents are averaged over 40-120 ns; power = V_dd x |I|.
- **Fleet jobs**: `klt-sim-2ecd6c664fa6`, `klt-sim-2e6269a1dae1`. Instance type(s): c7i.4xlarge. Runner `klt` 0.10.0, client `klt` 0.10.10.dev206+g3d5baf8d32fc.

- **Simulator**: the fleet ran `ngspice-47`, pin is 47 (`sim/pins.json`): **match**. the 7 model and OSDI libraries the fleet loaded hash to `sim/pins.json`.

- **Power over the 16 dividing corners** (prescaler + divider + the 1.71 mW nominal PFD/CP/bias constant): 22.27 to 36.02 mW against the 20 mW nominal target of row 11 (largest: FAST 125 °C 3.63 V). Row 11's target applies at nominal conditions; the other corners are the envelope, not a pass or fail. The lock detector, reference and clock buffering are not in this bench.

| Process | T (°C) | VDD (V) | Outcome | N | FB rises after 40 ns (ns) | Periods (ns) | tfb (ns) | Prescaler (mW) | Divider (mW) | Runtime (s) | Note |
|---|---:|---:|---|---:|---|---|---:|---:|---:|---:|---|
| FAST | -40 | 2.97 | divides | 100 | 49.1, 69.1, 89.1, 109.1 | 20.007, 20.003, 20.001 | 60.011 | 5.94 | 16.67 | 653 |  |
| FAST | -40 | 3.63 | divides | 100 | 51.4, 71.4, 91.4, 111.4 | 20.007, 20.003, 20.001 | 60.011 | 7.36 | 26.71 | 654 |  |
| FAST | 27 | 2.97 | divides | 100 | 51.9, 71.9, 91.9, 111.9 | 20.005, 20.002, 20.001 | 60.008 | 5.86 | 16.80 | 299 |  |
| FAST | 27 | 3.63 | divides | 100 | 49.8, 69.8, 89.8, 109.8 | 20.005, 20.002, 20.001 | 60.008 | 7.26 | 26.76 | 307 |  |
| FAST | 125 | 2.97 | divides | 100 | 52.5, 72.5, 92.5, 112.5 | 20.003, 20.001, 20.000 | 60.004 | 5.75 | 17.20 | 289 |  |
| FAST | 125 | 3.63 | divides | 100 | 59.4, 79.4, 99.4, 119.4 | 20.001, 20.000, 20.000 | 60.001 | 7.12 | 27.19 | 304 |  |
| SLOW | -40 | 2.97 | divides | 100 | 40.5, 60.5, 80.5, 100.6 | 20.011, 20.008, 20.005 | 60.023 | 5.71 | 15.03 | 690 |  |
| SLOW | -40 | 3.63 | divides | 100 | 53.4, 73.5, 93.5, 113.5 | 20.011, 20.007, 20.005 | 60.023 | 7.06 | 24.01 | 700 |  |
| SLOW | 27 | 2.97 | divides | 100 | 52.5, 72.5, 92.5, 112.5 | 20.008, 20.005, 20.003 | 60.017 | 5.46 | 15.14 | 299 |  |
| SLOW | 27 | 3.63 | divides | 100 | 41.4, 61.4, 81.4, 101.4 | 20.014, 20.008, 20.004 | 60.026 | 6.74 | 24.07 | 294 |  |
| SLOW | 125 | 2.97 | divides | 100 | 51.5, 71.5, 91.5, 111.5 | 20.007, 20.004, 20.002 | 60.013 | 5.11 | 15.44 | 290 |  |
| SLOW | 125 | 3.63 | wrong_division | 99 | 53.9, 73.7, 93.5, 113.3 | 19.804, 19.802, 19.801 | 59.407 | 6.33 | 24.64 | 290 | FB period 19.80 ns divides by 99: inside the stage-2 window, not N = 100 |
| TYP | -40 | 2.97 | divides | 100 | 53.0, 73.0, 93.0, 113.0 | 20.008, 20.005, 20.003 | 60.016 | 5.85 | 15.78 | 749 |  |
| TYP | -40 | 3.63 | divides | 100 | 49.9, 69.9, 89.9, 109.9 | 20.011, 20.006, 20.003 | 60.020 | 7.23 | 25.22 | 768 |  |
| TYP | 27 | 2.97 | divides | 100 | 60.0, 80.0, 100.0, 120.0 | 20.006, 20.003, 20.002 | 60.011 | 5.70 | 15.90 | 288 |  |
| TYP | 27 | 3.63 | divides | 100 | 52.5, 72.5, 92.5, 112.5 | 20.008, 20.004, 20.002 | 60.014 | 7.05 | 25.29 | 307 |  |
| TYP | 125 | 2.97 | wrong_division | 99 | 52.5, 72.3, 92.1, 111.9 | 19.805, 19.802, 19.801 | 59.409 | 5.49 | 16.34 | 300 | FB period 19.80 ns divides by 99: inside the stage-2 window, not N = 100 |
| TYP | 125 | 3.63 | divides | 100 | 41.1, 61.1, 81.1, 101.1 | 20.007, 20.002, 20.001 | 60.011 | 6.79 | 25.70 | 295 |  |

Command: `klt sim request-stage2-res.json --backend batch --max-units-per-job 9 --max-concurrent-jobs 2 --timeout-s 2400 --wait-for-capacity 600 --format json`


## Reading

Sixteen corners divide by 100; two divide by 99: SLOW at 125 C and 3.630 V, and TYP at 125 C and 2.970 V. At [45e9833](20261221-45e9833-stage2-division.md) four did: SLOW at 27 C and 2.970 V and SLOW at 125 C and 2.970 V now divide by 100. The two that remain are the corners the [modulus-control probe](20261221-b9aca0c-modulus-probe.md) reads as the shortest leads at the MC pin (+0.066 ns and -0.016 ns; the successful TYP/125 C/3.630 V observation had 0.18 ns of lead).

- **The circuit** (`b9aca0c`; netlists byte-identical at `1eb2590`, the final circuit revision): `cml2cmos` has one `inv2x_hv` output inverter instead of two `inv_hv`, its pair inputs swapped so CK keeps its polarity, an 8 x IREF tail and a 0.054 pF coupling cap; the divider's CKL buffer is two `inv2x_hv` then four; the MC stage of `acounter` is a `dff_tg_hv_qno` (no Q inverter) fed by the dual NOR-NOR network from the mcounter's unbuffered complement flags `TCI`/`TCNI`. `design/netlist/prescaler.spice` is unchanged (`add4d3b39706`). `scripts/run-divider-elab.sh` passes on it at `1eb2590` (count and speed, local ngspice-47, nominal corner: [record](../../../divider-elab/records/20261221-123448-1eb2590.md)).
- **Two earlier cuts of the same change are not the circuit here.** `a946dd2` (the dropped stage, swapped pair and MC on the QN of a `dff_tg_hv_qn`) divided at 12 of 18 and by 98 at SLOW/125 C/2.970 V: its MC setup path then ran through the NOR network from the buffered TC flags and missed the clock edge at that corner. `f3ceff9` (a second `inv2x_hv` in parallel in the converter) divided at the same 16 of 18 with the nominal divider at 21.46 mW, and was reverted.
- **Power.** The divider draws 15.0-27.2 mW over the grid and the prescaler 5.1-7.4 mW, the same currents at the two divide-by-99 corners. Over the 16 dividing corners the sum with the nominal PFD/CP/bias constant is 22.27-36.02 mW; the 3.630 V corners stand at 30.6-36.0 mW. At nominal (TYP, 27 C, 3.300 V) on the same ramped body the prescaler draws 6.37 mW and the divider 20.24 mW, a 28.32 mW subtotal with the PFD/CP/bias constant against 27.01 mW at `9eb9ce5`: the divider gained 1.33 mW (the 8 x IREF tail and the larger CKL buffer). `scripts/run-loop-power.sh` (DC start) did not converge on this circuit; [the loop-power record](../../../loop-power/records/20261221-1eb2590-ramped-nominal.md) has both facts.
- **Runtime.** The -40 C units took 653-768 s and the others 288-307 s, nine units per `c7i.4xlarge` job; the 2400 s per-unit timeout was not approached.
- **Open on #97.** The fix is not complete: SLOW/125 C/3.630 V and TYP/125 C/2.970 V still divide by 99. An additional 0.15 ns of MC lead is a design estimate to test at those corners. The probe record names where the time goes (the converter's coupled step and its output inverter's ramp, 0.3-0.5 ns at 125 C, and the two buffer stages at 0.32 ns) and the lever not yet tried (the prescaler's `mc_conv` divider; the observed 0.066 ns lead at SLOW/125 C/3.630 V failed to swallow and 0.18 ns at TYP/125 C/3.630 V succeeded, so neither observation establishes the setup-time bound at a failing corner). The nominal divider power rose by 1.33 mW (the 8 x IREF tail and the larger CKL buffer); the row-11 gap is unchanged in kind. The `lcpll_divider` layout cell is generated from the previous netlist and is placement-only; it was not regenerated.
