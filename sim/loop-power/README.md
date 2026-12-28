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

**Nominal.** [`20261228-102630-160fc31.md`](records/20261228-102630-160fc31.md), on `main` after #676
(wording corrected in [this note](records/20261228-102630-160fc31-correction.md)):
the divide is confirmed (FB 50.00 MHz, four edges in the window) and the simulated subtotal is **28.32 mW**,
6.37 mW prescaler + 20.24 mW divider + 1.71 mW PFD, charge pump and bias, 8.32 mW above the 20 mW target
before the owed blocks. The ramped fleet run of 2026-12-21 read the same 28.32 mW
([`20261221-1eb2590-ramped-nominal.md`](records/20261221-1eb2590-ramped-nominal.md)) on the same rail
currents to all five printed digits (1.92953 mA and 6.13281 mA): same netlists, same start-up body, same
40–120 ns window, same ngspice 47 and pinned PDK, so the difference is zero.

Against the 27.01 mW DC-start record the subtotal is 1.31 mW higher, and that comparison changes two
things at once: the divider (#97) and the start-up. The prescaler, unchanged in netlist, moved 6.39 to
6.37 mW; the divider moved 18.91 to 20.24 mW, which its netlist change accounts for (converter tail 4 x to
8 x IREF, CKL buffer driving four `inv2x_hv` instead of three; see the ramped-nominal record). The
start-up's own share on this divider is not separately measured, because the DC start does not converge on
it; the number is the same either way for the nominal row, since this bench is the ramped one.

**Corner grid.** The ramped fleet request is the corner-grid path, not the nominal entry point. The
stage-2 bench [`loop_power_body.spice`](../corner-verification/loop-power/loop_power_body.spice) runs
through `klt sim` on the Spot fleet; the grid, its requests and its records are under
[`sim/corner-verification/loop-power/`](../corner-verification/loop-power/). Its nominal point is
[`request-loop-power-nominal-97.json`](../corner-verification/loop-power/request-loop-power-nominal-97.json),
whose 2026-12-21 run produced the 28.32 mW above ([comparison with #84](records/20261221-1eb2590-ramped-nominal.md)).
The [local ramped run at `7642903`](records/20261221-135136-7642903.md) was the #676 branch's trial of
this same start-up, reverted there because it drifted the item-9 envelope without a cold start.

The record states whether the FB output actually divides to 50 MHz in the window; if it does not, the currents
are labelled as not a row 11 number. The lock detector (`design/lock_detector.sch`, not simulated in this bench) and the
reference and clock buffering (no schematic) are listed as owed, not counted as zero.

The issue-84 shared-clock-pair attempt (`records/20261106-issue84-shared-clock-pair-attempt.md`) cites scratch
scripts, `attempts/issue-84/mkvar.py`, `runvar.sh` and `split-rails.sh`. They no longer elaborate on current
`main` and were removed (issue #418); the exact scripts remain in git history at `7eaef35`.
