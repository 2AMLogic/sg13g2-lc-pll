# sim/lock-detector

Gate G5, lock-detector half (spec section 7): the pinned `sg13g2-pll@e71ff61` PFD driving the
adopted `lock_detector` at REF = 50 MHz (T_ref = 20 ns), 3.3 V. Everything here is **simulated, not
measured**, pre-layout, and the numbers are quasi-static (see Method); the PFD half is in [`../pfd/`](../pfd/README.md).
The cell is the pinned one since 2026-12-21 through a repo-local source that differs from the pin in one attribute,
RPU's body on `VSS` instead of `sub!` ([`DR-009`](../../spec/decision-records/DR-009-lock-detector-rpu-body-on-vss.md));
the records before that date simulated the pin's own netlist. The newest records are in the last section.

```bash
scripts/run-lock-detector.sh nominal                 # ONE local ngspice (mos_tt/cap_typ/res_typ, 27 C, 3.3 V), ~10 min
scripts/run-lock-detector.sh closed PHI_PS V0 TUS    # ONE closed-loop transient, nothing held (spot check)
scripts/run-lock-detector.sh grid1                   # klt sim --backend batch: 45 points at 3.3 V   (never local)
scripts/run-lock-detector.sh grid2                   # klt sim --backend batch: 18 supply sub-corners (never local)
scripts/run-lock-detector.sh resume <grid dir>       # klt sim --backend batch --resume: finish a grid whose shards were never launched
scripts/run-lock-detector.sh report <grid dir>       # rebuild the record .md from request.json + report.json alone
                                                     # (no PDK, ngspice, klt or network; records are append-only:
                                                     # replay onto a scratch copy of the grid dir)
scripts/test-fetch-vco.sh 2AMLogic/sg13g2-pll fetch-pll.sh design/pfd.sch                            # negative controls for the pin (now 30 files)
```

Method (held-VWIN, why, the estimators): [`method.md`](method.md), reproduced in every record. A failed batch submit is
reported (exit non-zero), never run locally.

## Verdict (records dated 2026-11-03, commit `7fb70bf`)

| Check | Result | Records |
|---|---|---|
| Assert window `twin` (ERR 50 % to ERRD 50 %, the `delaywin_hv` delay) vs the >= 2.5 ns floor of spec section 7 | **PASS**: nominal 5.20 ns rise / 3.68 ns fall; smallest of 63 corners 2.70 ns (SLOW, 27 C, 2.97 V, fall) | nominal, grid1, grid2 |
| PFD at 50 MHz presents | UP and DN each >= 0.76 ns wide at phi = 0 (reset-chain pulse); ERR (UP xor DN) = |phi| + about 0.2 ns | nominal table |
| LOCK trip phase errors, as a fraction of T_ref | **outside DR-006's recorded 11.7-24.4 % / 18.7-36.6 %**. Nominal: VWIN-rising trip at 7.6-7.8 ns = 38-39 % T_ref, VWIN-falling trip at 10.0 ns = 49.9 % (the T_ref/2 edge of the sweep); hysteresis about 2.3 ns. Over grid1 the rising-trip phase error spans 4.98-9.93 ns (24.9-49.6 % T_ref) | nominal, grid1, grid2 |
| Can LOCK be driven to its out-of-window level at all within |phi| <= T_ref/2? | **No in 24 of 45 (grid1) and 9 of 18 (grid2) corners** (+side): the VWIN-falling trip is never reached; hot and slow corners are worst | grid1, grid2 |
| **LOCK polarity** | **active-low as netlisted**: `schmitt_hv` is inverting and VWIN charges up when the phase error is inside the window, so LOCK = 0 when phase-locked and rises to VDD when the phase error is large. Confirmed in a closed-loop transient (phi = 0, VWIN(0) = 0: LOCK falls as VWIN crosses about 2.1 V, matching the 2.138 V ramp-measured trip) | closed-phi0 |
| Held-VWIN model vs closed loop | consistent: phi = 9 ns, VWIN(0) = 3.3 V dips to 0.41 V and recovers toward the model's V_eq = 1.44 V (1.30 V at 7 us, still rising); phi = 0 charges through the upper trip at the modelled time | closed-phi0, closed-phi9000 |
| LOCK steady state, no chatter | at phi = 0 and 9 ns the Schmitt output stays on one level once past its trip; no multiple crossings in the sampled points (only 10 samples per run: this is not a chatter proof) | closed-* |

**Gate G5, lock detector: not closed.** The delay-window criterion passes everywhere it was run, but at 50 MHz the
detector's thresholds sit at a quarter to a half of a reference period and in about half the corners cannot flag even a
T_ref/2 phase error, and `LOCK` is active-low where the name and `pll_top`'s consumers presumably expect active-high. Spec
section 7 asks for the 50 MHz re-grade and the >= 2.5 ns window; it states no lock-threshold row, and spec row 10 (lock time) is
defined on frequency and static phase error, not on `LOCK`, so no spec row is relaxed or failed here. The finding is filed on
`2AMLogic/sg13g2-pll#296`; no local copy of the cell was made.

## What this does not establish

- No closed-loop LOCK threshold sweep: the thresholds are quasi-static balances of simulated currents (resolved only to the 0.5-2 ns
  phase grid), cross-checked by two closed-loop spot checks at the nominal corner. A closed-loop run per phase point costs hours.
- Corners: the C-grid here has no HBT axis (no HBT in the cells) and pairs the rhigh corner with the MIM corner by name; the
  spec defines no resistor axis. Stage 3 (405-point cross) not run. No Monte Carlo, no post-layout, no supply-noise coupling.
- `ngspice-46` on both the standing host and the fleet; `sim/pins.json` pins 47 (warning in each record).
- One batch submission (45 units as a single job) was abandoned before completion because klt itself warned it would exceed the
  fleet's 3600 s job ceiling; it was resubmitted sharded at 2 units per job. No result from it is used.

## Files

- `method.md`: method text shared by every record. `records/`: dated, append-only (`*-nominal.md`, `*-closed-*.md`,
  `*-grid1.md`, `*-grid2.md`, with the request, merged report, and first partial report in the matching directories).
  `negative-control-fetch-pll-*.txt`: output of `scripts/test-fetch-pll.sh` after the pin gained `lock_detector.spice`.
- The 20261103-004411 closed-loop record's time column was corrected after the fact from its own ngspice log (the script
  labelled the samples one step early); the log and values are unchanged.

## Re-run on the corrected RPU body (2026-12-21, commit `52fb2c0`, DR-009)

The decks include `design/netlist/lock_detector.spice`, derived by `design/netlist.sh` from the repo-local
`design/lock_detector.sch`: the pinned cell with `XRPU VDD VWIN VSS rhigh w=0.5u l=500u m=1 b=0` (was `sub!`).
The bench no longer grounds `sub!` (`.global sub!` and `VSUB sub! 0 0` are gone from the decks: nothing else used it).
Both decks hold the resistor body at 0 V, so they are electrically the same circuit. Sizing is the pin's. The engine
moved with the fleet: `ngspice-47` (the `sim/pins.json` pin), where the 2026-11-03 records ran 46. **Simulated, not
measured.** 60 of 63 corners graded; the three that were not are below.

| Record | Corners | Result | 2026-11-03 |
|---|---|---|---|
| `20261221-184416-52fb2c0-nominal.md` | 1 (`mos_tt`/`cap_typ`/`res_typ`, 27 C, 3.3 V) | trips 1.076 V / 2.138 V; delay window 5.199 ns rise / 3.680 ns fall; VWIN-rising trip at 7632 ps (+) / 7853 ps (-); VWIN-falling trip at 9800 ps (+) / 9962 ps (-) | same trips and delay window; 7632 / 7810 ps; 9978 / n/a ps |
| `20261221-184416-52fb2c0-grid2.md` | 18 supply sub-corners, all graded | smallest delay window 2.70 ns (SLOW, 27 C); rising trip 5.11-9.55 ns (+, 16 corners) and 5.00-9.87 ns (-, 17), no crossing in 2 and 1; falling trip 6.80-9.90 ns (+, 9) and 6.87-9.90 ns (-, 9), no crossing in 9 and 9 | 2.70 ns; 4.98-9.53 / 5.00-9.85 ns; 6.88-9.88 / 6.92-9.86 ns; same counts |
| `20261221-184416-52fb2c0-grid1/` (no record file, see below) | 45 at 3.3 V, **42 graded** | smallest delay window 2.83 ns (`mos_fs-wcs`, 27 C); rising trip 5.53-9.98 ns (+, 40 corners) and 5.09-9.90 ns (-, 40); falling trip 6.70-9.92 ns (+, 19) and 6.59-9.96 ns (-, 19) | same 42 corners: 2.83 ns; 5.53-9.93 / 5.16-9.89 ns over 40 and 40; 6.71-9.98 / 6.81-9.84 ns over 19 and 18 |

**Verdict unchanged: gate G5, lock detector, not closed.** The delay-window criterion (>= 2.5 ns) holds at every
graded corner, the smallest being 2.70 ns. The lock thresholds still sit at 25-50 % of T_ref, `LOCK` is still active-low,
and the falling trip is still unreachable inside |phi| <= T_ref/2 in about half the corners. The trip voltages
and delay-window delays are identical to the 2026-11-03 values in every graded corner (240 of 240 numbers compared
exactly); the pulse-width tables agree to the printed digit. The threshold phases interpolated from the `I_net`
balance currents, which differ between the two engines at the numerical-noise level (sub-uA near zero), move by up
to 0.38 ns across the common graded corners. Comparing the 42 common graded stage-1 corners by corner ID, the positive-side falling-trip
crossings remain at the same 19 corners. The negative-side count rises from 18 to 19, gaining a crossing at
`mos_tt-typ`, 27 °C. Both rising-trip counts remain at 40 of 42.

**Three stage-1 corners are not graded on the corrected deck:** `mos_ss-{typ,bcs,wcs}` at -40 C, 3.3 V. ngspice
aborted each at the transient operating point (`Dynamic gmin stepping failed`, `Transient op failed, timestep too
small`), so they carry 0 of 244 valid measurements and are ungraded. All three passed on 2026-11-03.
The stage-1 table compares the same 42 graded corners in both runs. In the corrected run, the rising trip has
2 no-crossing corners on each side, and the falling trip has 23 on each side, among those 42. The older run
had 2 and 2 rising-trip no-crossing corners and 23 and 24 falling-trip no-crossing corners over the same set. A control isolated the cause: the
same three units with the **previous** deck (`sub!` grounded through `VSUB`, the pin's `lock_detector.spice`) on the
same fleet engine pass 3 of 3 with 244 measurements, each only after `DC operating point recovered via dynamic gmin
stepping` (`mos_ss-typ`: delay window 5.86 / 3.18 ns, the 2026-11-03 row). Resubmitted alone with the committed
deck, the three units fail the same way (0 of 3, same diagnostics): the abort is deterministic, not a fleet effect.
The operating point there is marginal in
both decks; a resistor body tied to ground through its own voltage source recovers, the same body on the `VSS`
node does not. That is a solver path, not a circuit difference: the control deck differs from the committed one only
in those two source lines and the one netlist card. The cold-SLOW thresholds at 3.3 V are therefore the 2026-11-03
readings; a bench that converges them on the corrected deck (solver options or a homotopy retry, as the SG13CMOS5L
sibling's bench has) is not part of this change.

**Run history.** The fleet was saturated: in stage 1, twelve shards exhausted the 600 s capacity wait and were
resubmitted as capacity returned, two shard jobs died after launch (three failures in all) and were resubmitted, and
all 45 units completed, none lost. `scripts/run-lock-detector.sh resume` then had nothing to resubmit (`--resume` reused all 45 units of the
completed run); it archived the first report as `report-first-attempt.json.gz` (the same 42 of 45) and appended its
attempt to `klt-stderr.txt`. Nothing was run locally. The driver writes a stage record only for a passing report, so
stage 1 has its request, report and stderr log committed under `20261221-184416-52fb2c0-grid1/` and its readings are
this section. Stage 2 and the nominal corner completed on the first submission. The nominal corner took 2955 s on a
shared host (two other sweeps' ngspice on the same 8 cores) and its log carries the same 206
`Unknown model type pspnqs103va - ignored` lines as the 2026-11-03 log (the deck loads no NQS device).

**Replay provenance.** On this klt the report records the PFD include (under the gitignored `.fetched/`) as a closure
entry with no path, so `report <grid dir>` reads its digest off the report's single `external` entry and says so only
when that digest equals the `reuse.lock.json` pin for `design/netlist/pfd.spice`; otherwise it is `unrecorded`. The
dropped path is filed as `2AMLogic/klayout-tools#10246`.
