# sim/jitter

Spec row 8, method L (spec section 4): the linear phase-domain model of `sim/loop-model` at the design point,
written as a dated record with every section 4 method field. Gate G6 has a cost measurement on the divided-down
output of the stand-in loop. The method T jitter cross-check (at least eight 100 µs windows) remains open under #86.

Five terms. Two are computed here: the VCO's target 1/f^2 line and R1 thermal noise. The three in-band terms
(reference x N^2, PFD/CP x N^2, divider/prescaler) are **inputs**, given as single-sideband phase-noise tables
referred to the PFD input, each with its source, in an optional `NOISE_INPUTS` file. **A term with no input is
reported as missing** - `null` in `sigma_phi_sq_rad2_by_term`, named in `missing_terms`, and named in the
record's result line - **never as 0.0**, so a partial result cannot be summed as if it were complete. No input
file is needed for the default run. [The R-REF-1 input](r-ref-1.json) supplies the external reference alone.
Its [method-L record](records/20261126-083754-a8f665e-r-ref-1.json) checks that share across the 25-point design
sweep. The pump's term now has its first real input, the charge pump alone and a floor: the method-N
conversion of `sim/pump-noise/records/20261201-055759-32664d5-conversion.md` (#524), whose jitter record
[`records/20261201-055802-32664d5.md`](records/20261201-055802-32664d5.md) supplies `pfd_cp_x_N2` and names
the reference and the divider as still missing. The PFD's edge jitter, the reference source and the divider
still need their inputs (method T, #86, and R-REF-1's source) for a complete row 8 result.

```bash
python3 -m venv .venv && .venv/bin/pip install numpy pytest     # once
PYTHON=.venv/bin/python scripts/run-jitter.sh                    # writes records/<date>-<sha>.md
PYTHON=.venv/bin/python scripts/test-jitter-negative.sh          # C2 = C1 must fail the gate; inputs must be stated

# R-REF-1: check the external reference mask with the replay in DR-007 section 1
# (python3 sim/loop-model/loop_model.py --noise-inputs sim/jitter/r-ref-1.json ..., then its jq gate).
# That replay is the verified route. The generator's own record text names, per missing term, what owes its
# input: R-REF-1's source for the reference, method T for the PFD's edge jitter and the divider (DR-007 sections 1, 3-4).
```

With `NOISE_INPUTS` set the record states the inputs rather than only naming the file. It gives the file's
path and sha256, lists each supplied term with the model's own one-line summary of its table and the term's
`source` string (read back from the model's method block, not re-parsed from the file), and copies the file
next to the record as `<id>-noise-inputs.json`, linked from the record - so the full tables travel with the
record even when the file came from outside this repository. A term with no entry in the file is still named
as missing in the result line. With `NOISE_INPUTS` unset no copy is written and the record is unchanged.

`NOISE_INPUTS` file format - every term optional, `source` mandatory, `f_hz` strictly increasing; the table is
interpolated linearly in dB over log f and held flat beyond its end points (one point is a flat floor):

```json
{
  "pfd_cp_x_N2": {
    "ssb_dbc_per_hz": [[1e3, -140.0], [1e7, -150.0]],
    "source": "where this number comes from - a bench record, a datasheet, a stated requirement"
  }
}
```

An unknown term name, or a term without a non-empty `source`, is rejected with a non-zero exit.

The operating point (N, the reference, the row 5 f_c band and PM bound, the design I_cp and Kvco with their
grids) is `sim/loop-model/loop_model.py`'s default, the ratified spec values. `LOOP_PARAMS=<file>` runs the
bench at another one (#709: the row 2 fallback and stretch references, N = 90-110, PM >= 60 deg). The file is
the model's `--params` format - every field as `{"value": ..., "source": ...}`, `f_out_hz` optional and checked
against N * f_ref, see `loop_model.py`'s docstring. The record then states the file's path and sha256, copies
it next to itself as `<id>-loop-params.json`, and states every value with the source it was given; with
`LOOP_PARAMS` unset the record states the default the same way. The record text never types an operating-point
value: N, f_ref, f_out, the design I_cp and Kvco, the band and the PM bound are all read from the model's own
method block. A file that is incomplete, or holds a value that is not a finite positive number, stops the bench
before any record is written and names the field.

## Method T cost ladder (gate G6)

```bash
scripts/run-jitter-t-cost.sh --smoke     # ONE short local ngspice (2 us, about 20 s): a probe, not the ladder
scripts/run-jitter-t-cost.sh             # ladder as ONE `klt sim` deck-list request to the Spot batch fleet
```

Transient noise (`trnoise` white frequency noise on the behavioural phase accumulator) on the `sim/loop-tran`
closed loop, divided-down FB output, nominal corner, stop times 20 / 50 / 100 / 200 us, timed per unit.
Seed control is unverified: same-seed replays on ngspice 47 gave different `trnoise` realizations.
At about 10.7 s per simulated µs, the 815 µs run projects to about 8,700 s, above the 3,600 s job limit.
The source uses the spec section 3 target line to estimate run cost. Row 8 remains ungraded.
See the [cost and estimator-variance record](records/20261103-140556-4050b52-tcost.md) for the
window counts and the options for #86. Its erratum documents how the original waveform export precision
affects the variance estimates. New runs export 16 digits and check feedback throughout each complete window.
