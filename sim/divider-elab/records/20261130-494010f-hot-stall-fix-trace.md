# Divider hot-corner trace after the retiming 20261130-494010f (issue #199)

**Simulation result.** With ideal differential drive at 3.300 V and A = 4, the 60 ns traces show `DT` high when the `TC` flop captures it. `DT` rose 216–219 ps before capture at SLOW/125 °C, 625 MHz, and 192–197 ps before capture at TYP/125 °C, 687.5 MHz. The 160 ns speed runs at those two points each passed with an equivalent N of 100. At 687.5 MHz the SLOW counter stalled before reaching Q = 0010, and the TYP A = 7 case gave N = 105 twice where 103 was programmed. [Speed grid](20261130-494010f-corners.md#speed)

All traces used the `cml2cmos`, `mcounter` and `acounter` chain at M = 12, 3.3 V and 125 C, the ramped-start bench `divider_corner.cir` of #198 (after the 3 ns ramp, BP and BN drive opposite 0.2 V peak sinusoids around 3.18 V common mode, 0.8 Vpp differential, as in the pre-fix trace) and A = 4 unless stated. SLOW is `hbt_wcs`, `mos_ss`, `cap_wcs`, `res_wcs`; TYP is `hbt_typ`, `mos_tt`, `cap_typ`, `res_typ`.

**Circuit under test (`494010f`).** In `mcounter`, `q1 & q3n & q2n` holds high on the 3 → 2 count. From `q0n`, XT3 drives `DTN = NAND(q0n, q1 & q3n & q2n)` and XT4 drives `DT = INV(DTN)`. The upper-bit path from `q1` passes through all four gates XT1–XT4. The bit-1 borrow flag is `q0n` itself. The registered `b2` and `b3` load from `TC2`, and the `b3` count term selects state 9. The q hold terms omit `TCN`. XL0B and XL0Y give `D0 = NAND(q0, NAND(M0, TC2)) = !q0 OR (M0 AND TC2)`, which loads M0 at Q = 0001. In `acounter`, `za = TCN & s1` and `wb = TCN & s2` are already high on 7 → 6. The changing `s0` reaches D1 through XL1A and XL1Y. On 5 → 4 the path from `s0n` to D1 passes through XN10, XN10B, XL1B and XL1Y. The complemented state outputs come from `dff_tg_hv_qn`. The `CK → CKL` buffer uses `inv2x_hv`. The zero-delay model of the netlist decodes Q = 0010 only, counts down with period M and holds MC high for exactly A clocks in the operating range. In the M = 1 negative control, the free-running state now wraps from 0 to 7 and repeats after nine clocks (previously 17).

**Method.** Each unit ran once with local `klt sim` (single-unit runs; the grid went to the batch fleet), ngspice-47, `tran 20p 60n 0 20p`, `save all`, `options.waveforms`. [gen_hot_trace_requests.py](../gen_hot_trace_requests.py) writes the three requests of the units issue #199 names; the A = 0 and A = 7 units are the 687.5 MHz requests with the `a0v`/`a1v`/`a2v` ties at 0 V and 3.3 V. [trace_raw.py](../trace_raw.py) interpolates 1.65 V crossings between adjacent samples; the table below summarizes the elapsed time between the last input crossing before a rising `CKL` edge and the clock crossing at that edge. The 60 ns runs resolve internal node crossings. The separate 160 ns speed runs provide the graded divider results. The raw waveforms were discarded after the tables were taken.

## The decode against the sampling edge

`DT` rises when the counter enters Q = 0010 and `XFT` captures it on the next rising edge of `CKL`. The first row of each unit is the first terminal count after start-up.

| Unit | `DT` rise (ns) | q0 fall before it (ns) | capture `CKL` rise (ns) | `DT` before the edge | `DTN` before the edge | `TC` / `TC2` rise, `TCN` fall (ns) | `FB` rise (ns) |
|---|---:|---:|---:|---:|---:|---|---:|
| SLOW/125C 625 MHz | 19.748 | 0.376 | 19.967 | 219 ps | 632 ps | 20.916 / 20.902 / 20.893 | 22.184 |
| SLOW/125C 625 MHz | 38.973 | 0.372 | 39.191 | 218 ps | 628 ps | 40.141 / 40.126 / 40.117 | 41.406 |
| SLOW/125C 625 MHz | 58.183 | 0.374 | 58.399 | 216 ps | 628 ps | 59.348 / 59.335 / 59.325 | (run ends) |
| TYP/125C 687.5 MHz | 18.236 | 0.343 | 18.433 | 197 ps | 575 ps | 19.277 / 19.266 / 19.277 | 20.435 |
| TYP/125C 687.5 MHz | 35.710 | 0.343 | 35.904 | 194 ps | 572 ps | 36.749 / 36.738 / 36.748 | 37.904 |
| TYP/125C 687.5 MHz | 53.172 | 0.345 | 53.364 | 192 ps | 572 ps | 54.209 / 54.198 / 54.208 | 55.364 |

In both A = 4 traces, `TC` and `TC2` rise and `TCN` falls after the edge that captures `DT`. Successive post-startup `FB` rises are 12 clock cycles apart (19.22 ns at SLOW and about 17.46 ns at TYP).

The bench drives the converter directly. Its equivalent divide ratio is N = 8 × CK edges + MC-high CK edges per feedback window. Restricting the archived SLOW speed run to its first 60 ns gives three `FB` rises at 1.702, 22.184 and 41.406 ns. The single complete window after startup contains 12 CK edges, four with MC high, giving N = 100. Three rises fall below the grader's four-edge minimum. The first 60 ns of the TYP speed run contain four rises and both post-startup windows give the same counts. In the full 160 ns speed runs, each case has nine rises and N = 100 in all seven graded windows. [Archived speed crossings](20261130-494010f-speed-klt-report.json.gz) · [Grader](../divider_corner_record.py)

On the retimed circuit, `q0n` crosses about 0.25 ns ahead of `q0` and drives a NAND2 followed by an inverter. The table times `DT` from the complementary `q0` fall. The interval was 0.372–0.376 ns at SLOW and 0.343–0.345 ns at TYP.

Before retiming, `DT` rose 154 ps (SLOW) and 139 ps (TYP) after the preceding `CKL` rise and fell before the next rise in each case. Neither edge captured the pulse. The archived pre-fix observations leave the triggering counter transition and intended capture edge unidentified, so a comparable pre-fix `q0`-to-`DT` delay is unknown. [Pre-fix trace](20261110-3f59e40-hot-stall-trace.md#which-stage-misses-the-pulse)

## Node activity, 6 to 60 ns

| node | SLOW/125C 625 MHz, A = 4 | TYP/125C 687.5 MHz, A = 4 | SLOW/125C 687.5 MHz, A = 4 |
|---|---|---|---|
| `xcv.cmo` | 0.87 to 3.15 V, 34 rises | 0.86 to 3.14 V, 37 rises | 0.92 to 3.12 V, 37 rises |
| `ckl` | -0.04 to 3.39 V, 34 rises | -0.04 to 3.38 V, 37 rises | -0.02 to 3.39 V, 37 rises |
| `q0` | 17 rises, 16 falls | 19 rises, 18 falls | 18 rises, 18 falls |
| `dt` | -0.15 to 3.42 V, **3 rises** | -0.15 to 3.41 V, **3 rises** | -0.16 to 0.09 V, **0 rises** |
| `dtn` | -0.08 to 3.39 V, 3 falls | -0.08 to 3.39 V, 3 falls | 3.17 to 3.38 V, 0 falls |
| `tc` / `tcn` / `tc2` | 3 rises / 3 falls / 3 rises | 3 / 3 / 3 | 0 / 0 / 0 |
| `fb` | -0.07 to 3.40 V, **2 rises** | -0.08 to 3.39 V, **3 rises** | 0 rises |
| `mc` | 2 rises, 3 falls | 3 rises, 3 falls | 0 rises |

## Data-to-clock crossing intervals in steady state

Times are in ps. The table lists the inputs with the shortest crossing intervals from 20 ns onward. All other inputs had intervals longer than 350 ps throughout that window.

| Unit | `m.d1` | `m.d2` (reload edge) | `m.db2` | `m.db3` | `m.dt` | `a.d0` | `a.d1` | `a.d2` | `a.dm` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| SLOW/125C 625 MHz, A = 4 | 176 to 193 | 277 to 282 | 211 to 230 | 210 to 232 | 216 to 218 | 219 to 339 | 176 to 196 | 155 to 159 | 128 to 200 |
| TYP/125C 687.5 MHz, A = 4 | 158 to 174 | 162 to 163 | 198 to 209 | 197 to 212 | 192 to 194 | 226 to 310 | 178 to 229 | 129 to 131 | 113 to 220 |

The shortest intervals in the two A = 4 traces both occur on `a.dm`, the `MC` next-state input. It crossed 128 ps before the clock at SLOW/125C and 113 ps before the clock at TYP/125C. Clock-to-Q in these traces was 0.87 ns (TYP) to 1.0 ns (SLOW). To compute setup slack, the crossing interval would also need the receiving flop's setup requirement at the observed data slew, clock slew and corner. These runs did not characterize that requirement.

## The four hot units that still fail

- **SLOW/125C 687.5 MHz, A = 4, 0 and 7: no toggle, one `FB` edge.** After the start-up transient the program counter alternates 10 <-> 11 (1010 <-> 1011): `q1` never clears. The first failing edge is at 9.707 ns: `q0` falls at 9.227 (1.01 ns after the previous edge), `c1 = NAND(q0, q1)` rises at 9.370 and `D1` falls at 9.630, 77 ps before the edge; the `XQ1` master crosses 1.65 V at 9.726, after the edge, and re-latches the old value, so `q1` stays 1 and Q = 0010 is never decoded. The `acounter`'s `D1` arrives 13 to 54 ps before its edge at this corner. These are two-gate paths from a Q output; at SLOW/125C they do not fit the 1.455 ns period and no decode change reaches them. `DT`, `TC`, `TC2` and `FB` have no crossing in 6 to 60 ns at all three A codes.
- **TYP/125C 687.5 MHz, A = 7. Setup violation at the A-counter D1 input.** The grid recorded N = 105, 105, 103, 103, 103, 103, 103. Any wrong graded window gives FAIL. The `acounter` loads 7 and alternates 7 <-> 6 for two periods. On the 7 -> 6 transition `s0` falls at 22.323 (0.98 ns after the edge), `l1a = NAND(za, s0)` rises at 22.454 and `D1` falls at 22.698, 105 ps before the 22.803 edge; `D1` is a `NAND3` output and its fall is a slow three-stack pull-down (0.5 ns from 3.3 V to 0.1 V), the `XQ1` master follows it down to 0.84 V at 22.95 and is then pushed back by its re-latching feedback before the loop has inverted, so `s1` is captured as 1 and the state returns to 7. The later windows in this run captured the new value. With a marginal master-latch capture, mismatch or noise could change which cycles fail. This deterministic run gives neither a recurrence bound nor an error rate. The same unit with A = 0 gives N = 96 and with A = 4 gives N = 100 on every window.

## Disposition

At 3.300 V with ideal drive, the 625 MHz divider case for the required channel reached N = 100 at SLOW/125C. At 687.5 MHz the TYP/125C cases with A = 4 and A = 0 passed. The two 60 ns A = 4 traces show `DT` high at capture. At SLOW/125C and 687.5 MHz the M-counter misses a next-state capture before it reaches the decode state, so this trace cannot establish `DT` timing there. Issue #521 tracks those three SLOW cases and the recurring risk of wrong N at TYP/125C, A = 7. Both speed targets still need verification at the specified supply extremes (including 2.970 V/SLOW/125C at 625 MHz) and MOS skew corners. A closed-loop run is needed to establish 5.0 GHz lock.
