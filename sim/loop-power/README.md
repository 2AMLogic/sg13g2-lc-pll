# sim/loop-power

Spec row 11 for the circuits that exist: the CML prescaler and the M/A divider at N = 100, driven at 5.0 GHz
by an ideal source, supply current averaged over a window, plus PFD + CP + bias taken from the newest
`sim/loop-tran` record. Nominal corner, simulated, **row 11 not graded**.

```bash
scripts/run-loop-power.sh        # 3 ns ramp from 0 V, then a 40–120 ns transient average
```

**Start-up (#731).** Both rails, the 50 µA reference and the drive common mode ramp from zero over 3 ns,
the start-up of the stage-2 corner bench (`loop_power_body.spice`); the circuit body is the corner bench's.
`tran` runs without `uic`, so ngspice still solves an initial operating point, with the sources at their
time-zero values (rails and drive at 0 V). What is gone is the separate, fully powered `op` measurement, and the
record says so where it used to print `OP_IDDP` and `OP_IDDD`. The averaging window must start at or after the
3 ns ramp (`W0` below `3n` is refused), because power is computed as 3.3 V × mean current. A powered DC start does not converge on the #97 divider in ngspice 47: `singular matrix` on the
slave nodes of two counter flops, then `Dynamic gmin stepping failed`, no data rows
([on `main` at `fa9610c`](records/20261228-101707-fa9610c-ngspice.txt);
[on the #676 branch](records/20261221-123527-1eb2590-ngspice.txt)). On the divider before #97 it ran
([`9eb9ce5`, DC start](records/20261221-042044-9eb9ce5.md)).

**Nominal.** On the circuit from #732 (`3c59672`), the nominal driver and the
ramped fleet bench both give **28.45 mW** at 5.0 GHz, 27 °C and 3.300 V. Both
report mean rail currents of 1.94381 mA for the prescaler and 6.15672 mA for the
M/A divider. Adding the 1.7142 mW PFD, charge-pump and bias contribution before
rounding gives 28.445949 mW, or 8.45 mW over the 20 mW target. The four FB rising
edges in the 40–120 ns window gave individual periods of 20.0065, 20.0032 and 20.0016 ns.
The first rise was 19.7218 ns after the window opened and the last was
0.2668 ns before it closed. The three periods and both window-end gaps confirm
division by 100. Using the unrounded mean period gives 49.99 MHz, consistent
with the fleet's 60.0114 ns across three periods.
The change to the `mc_conv` reference and input resistors accounts for the 0.13 mW
increase over the earlier ramped fleet run.
[Nominal driver record with per-cycle and window-end grading](records/20261229-104608-3e203dc.md) ·
[Nominal fleet record on the same circuit](records/20261228-3c59672-ramped-nominal.md)

On the circuit from #676, the nominal driver and the fleet bench both gave
**28.32 mW** with the same 3 ns ramp, netlists and averaging window. Their mean rail
currents agreed to all five printed digits, 1.92953 mA and 6.13281 mA. Against the
earlier 27.01 mW DC-start record, both the divider and the start-up changed, so this
comparison cannot isolate the effect of the ramp.
[Nominal driver record](records/20261228-102630-160fc31.md) ·
[Start-up wording correction](records/20261228-102630-160fc31-correction.md) ·
[Nominal fleet record on the same circuit](records/20261221-1eb2590-ramped-nominal.md)

**Corner grid.** The stage-2 bench runs on the Spot fleet through `klt sim`.
Its [nominal request](../corner-verification/loop-power/request-loop-power-nominal-97.json)
uses the same [ramped circuit body](../corner-verification/loop-power/loop_power_body.spice)
as the nominal driver. The [corner-grid directory](../corner-verification/loop-power/)
contains the rest of the requests and their records.
The [local ramped run at `7642903`](records/20261221-135136-7642903.md) was the #676 branch's trial of
this same start-up, reverted there because it drifted the item-9 envelope without a cold start.

The driver retains the simulator log on failure. It writes a power record only after ngspice succeeds,
both rail averages are available, and the FB trace reaches `TSTOP`. Confirming division by 100 requires
at least three rising crossings at 1.65 V in the window and every consecutive interval within 19.95–20.05 ns.
The first crossing must be within 20.05 ns of the start and the last within 20.05 ns of the end,
so a stalled clock cannot leave a gap longer than one valid period in the power average.
The displayed FB frequency uses the mean period. The lock detector (`design/lock_detector.sch`, not simulated in this bench) and the
reference and clock buffering (no schematic) are listed as owed, not counted as zero.

The issue-84 shared-clock-pair attempt (`records/20261106-issue84-shared-clock-pair-attempt.md`) cites scratch
scripts, `attempts/issue-84/mkvar.py`, `runvar.sh` and `split-rails.sh`. They no longer elaborate on current
`main` and were removed (issue #418); the exact scripts remain in git history at `7eaef35`.
