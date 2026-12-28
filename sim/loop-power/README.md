# sim/loop-power

Spec row 11 for the circuits that exist: the CML prescaler and the M/A divider at N = 100, driven at 5.0 GHz
by an ideal source, supply current averaged over a window, plus PFD + CP + bias taken from the newest
`sim/loop-tran` record. Nominal corner, simulated, **row 11 not graded**.

```bash
scripts/run-loop-power.sh        # DC start, then a 40–120 ns transient average
```

For the #97 divider, ngspice 47 failed to converge from the powered DC state at 27 °C and 3.300 V.
The script exited before writing a power record. [DC-start log](records/20261221-123527-1eb2590-ngspice.txt)

The [nominal fleet request](../corner-verification/loop-power/request-loop-power-nominal-97.json)
uses the stage-2 bench, which ramps both supplies, the reference current and drive common mode
from zero over 3 ns. Four FB rises in the 40–120 ns window confirmed 50.00 MHz. On `1eb2590` the
simulated subtotal was 28.32 mW, including 6.37 mW for the prescaler, 20.24 mW for the divider and
1.71 mW for PFD, charge pump and bias. [Comparison with #84](records/20261221-1eb2590-ramped-nominal.md)
On `3c59672` (the `mc_conv` reference and input RC changed, #97) it is 28.45 mW: 6.41, 20.32 and
1.71 mW, the same four FB edges. [Record](records/20261228-3c59672-ramped-nominal.md)

The [local ramped run](records/20261221-135136-7642903.md) used the script and deck at
`7642903`. That version omitted the DC pre-pass and its `OP_IDDP` and `OP_IDDD` readings.

The record states whether the FB output actually divides to 50 MHz in the window; if it does not, the currents
are labelled as not a row 11 number. The lock detector, reference and clock buffering have no schematic and are
listed as owed, not counted as zero.

The issue-84 shared-clock-pair attempt (`records/20261106-issue84-shared-clock-pair-attempt.md`) cites scratch
scripts, `attempts/issue-84/mkvar.py`, `runvar.sh` and `split-rails.sh`. They no longer elaborate on current
`main` and were removed (issue #418); the exact scripts remain in git history at `7eaef35`.
