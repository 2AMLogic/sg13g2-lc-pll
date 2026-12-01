# sim/pump-noise

The method-N charge-pump noise bench behind [DR-007](../../spec/decision-records/DR-007-reference-noise-and-method-n.md)
section 3 (issue #253): the charge pump's short-circuit **output current noise** in each of its four
steering states, with its units calibrated in every run, over the spec C-grid through `klt sim`, and
the DR-007 section 3 conversion that turns a corner's four spectra into the method-L model's
`pfd_cp_x_N2` input. **Simulated, not measured.** No spec row is graded here, and until gate G4
closes no number here is a C-grid grade: V_ctrl is a stated parameter, not the VCO's lock point.

Method N covers the **charge pump only**. The PFD's own edge jitter is method T on the PFD and the
divider/prescaler is method T-div (#88); DR-007 section 4 withdraws method N for both. A
`pfd_cp_x_N2` input from this bench is a **floor** and says so in its `source`.

```bash
scripts/run-pump-noise.sh debug            # one corner (mos_tt, 27 C, 3.300 V, V_ctrl 2.0 V): records/<id>-debug/ and records/<id>-debug.md
scripts/run-pump-noise.sh grid1 | grid2    # the C-grid stages (30 + 36 corners) on the Spot batch fleet
scripts/run-pump-noise.sh report <run dir> # rebuild a run's .md from its saved request + report (no PDK)
scripts/run-pump-noise.sh attach <run dir> <job id>   # finish a run whose client died while the fleet had no capacity
scripts/test-pump-noise-negative.sh        # wrong decks and wrong calibrations must trip the named check
python3 -m pytest -q sim/pump-noise        # grader, conversion, both run-jitter.sh outcomes (needs numpy, jq)
```

## Deck

`pump_noise.spice.tmpl` is the circuit body (klt owns the `.control` block and the `.lib` cards);
`gen_requests.py` renders it to `pump_noise.cir` and writes `request-stage{1,2}.json` and
`request-debug.json` (`--check` verifies all four are current; CI runs it). Four copies of
`design/netlist/cp.spice` (checked current against `design/cp.sch` by `design/netlist.sh --check`
before a fresh run), one per state, each with its output held at V_ctrl by an ideal source through a
noiseless 0 V sense and a 1 V/A CCVS, each with its own ideal 20 uA IREF:

| copy | UP / DN | state | reads |
|---|---|---|---|
| `XCP_B` | 1 / 1 | both asserted (the reset-overlap state of t_on in lock) | the residual, `S_both` |
| `XCP_U` | 1 / 0 | UP only | `I_up = +i(VSENSE_U)`, `S_up` |
| `XCP_D` | 0 / 1 | DN only | `I_dn = -i(VSENSE_D)`, `S_dn` |
| `XCP_Z` | 0 / 0 | neither (both tails dumped) | the dumped current, `S_off` |

plus a 1 kohm resistor (`RCAL`) through a noiseless unity VCVS for the units calibration. The copies
share only ideal nodes, so the four states share one deck, one corner and one run: the corner count
is the grid's, not four times it. One `op`, then one `.noise` per state and for the calibration,
10 kHz to 10 MHz at 10 points per decade (31 points, `analysis_steps`); every point comes home as a
`<step>.spectrum.onoise_spectrum[k]` measurement, and `onoise_total` (ngspice's own rms over the
band) comes along as a cross-check. **The loop filter is not in the deck**: the method-L model
applies the shaping and R1's thermal noise is already a separate model term.

## Grid

From `sim/corner_set.py`. The pump holds HV MOS alone, so the MIM and HBT axes of the 135-point grid
do not touch it: stage 1 = MOS {tt, ss, ff, sf, fs} x T {-40, 27, 125} C at 3.300 V (15 points), stage
2 = SLOW / TYP / FAST x T x supply {2.970, 3.630} V (18 sub-corners, VDD and VHI as one rail). V_ctrl
is a `corners.variants` axis over **1.65 V** (row 7's lower compliance edge) and **2.0 V** (the
probe's point), so each stage runs twice its points: 30 and 36 corners. Both stages are submitted
with `klt sim --backend batch --wait-for-capacity 600`; the job id is read from `environment.remote`
in the `--report-out` report and written into the record. Nothing is run locally except, where the
host's ngspice loads the pinned `psp103.osdi`, the one debug corner (`PUMP_NOISE_BACKEND=local`).

The first stage-1 submission
([`records/20261201-005554-d6a274c-stage1.md`](records/20261201-005554-d6a274c-stage1.md), job
`klt-sim-77983ba0a309`) failed every corner: the generator had written the short corner names
(`tt`, `ss`, ...) as `.lib` sections, and klt passes a bare process name through to the `.lib`
card without checking it against the library. The generator now writes `cornerMOShv.lib`'s own
section names, and the run script checks every section the request names against the pinned
library before submitting (`check_sections`). The record stays as evidence of the failed run.

## Grader (`pump_noise.py grade|record`)

A corner is a result only if every named check passes; the record names what tripped.

| check | requirement | basis |
|---|---|---|
| `CALIBRATION_UNITS` / `CALIBRATION_TEMPERATURE` / `CALIBRATION_MISMATCH` | the 1 kohm reading equals sqrt(4kTR) at the corner's temperature within 0.1 % at every point | the probe's 4.071372e-09 V/sqrt(Hz) at 27 C; a reading equal to 4kTR is a power density (`sqrnoise`), a reading equal to sqrt(4kTR) at another temperature is the wrong temperature |
| `LEG_UP_LEVEL`, `LEG_DN_LEVEL` | I_up and I_dn, each read with its leg alone, in 100-400 uA | spec row 6 design range (the cp-dc C-grid limits); a leg that sinks/sources is a polarity-reversed deck |
| `OFF_STATE_DUMPED` | the neither copy reads below 1 % of the smaller leg | no channel connects to VOUT when both tails are dumped (the probe reads 4 fA) |
| `RESIDUAL_CONSISTENT` | the both-asserted net current equals I_up - I_dn within 2 % of the smaller leg | both legs are steered to a node held at the same V_ctrl in every copy; 2 % is row 7's mismatch band |
| `TOTAL_INCONSISTENT` | ngspice's `onoise_total`^2 matches the trapezoid of the 31 points within 5 % | the points read must be the spectrum the step produced (0.2 % seen) |
| `BOTH_STATE_LIVE`, `UP_STATE_LIVE`, `DN_STATE_LIVE` | each asserted state's spectrum is at least 10 x the dumped state's at every point | a leg carrying its tail to VOUT against a node that sees gate leakage and switch coupling only; the debug corner reads 857x at its worst point (10 MHz). **This is the check that catches a copy wired dumped**: its residual is as small as a balanced copy's |
| `CORNER_ERROR` | klt itself ran the corner to `pass` | a failed solve is not a result |
| pins (run level) | the model library and OSDI hashes the report records equal `sim/pins.json` | the run must have loaded the pinned models |

## Record

`records/<id>-<name>/` holds the run as the fleet saw it (`request.json`, `body.cir`, the klt
report `report.json.gz`, stderr; the debug run also its per-corner deck and ngspice log under
`out/`) and `records/<id>-<name>.md` is the record: the method in DR-007 section 5's ten fields, then
one block per corner with the ten fields filled in. **`records/` is dated and append-only.** The
record states `pfd_cp_x_N2`: **missing** for every corner, never 0, until an inputs file exists.

## Conversion (`pump_noise.py convert`)

DR-007 section 3, per corner, with every input explicit and sourced:

    S_phi,in(f) = [d_both S_both + d_up S_up + d_dn S_dn + d_off S_off] x (2 pi / I_eff)^2   [rad^2/Hz]
    L_in(f)     = S_phi,in(f) / 2              dBc/Hz = 10 log10(L_in(f))

    python3 -I sim/pump-noise/pump_noise.py convert --report records/<id>-<name>/report.json.gz \\
        --inputs <charge-balance inputs>.json --corner <klt corner_id> \\
        --bench-source sim/pump-noise/records/<id>-<name>.md --out noise-inputs.json --details conversion.json

The inputs file carries `t_ref_s` and, per `corner_id`, `vctrl_v`, `i_eff` (`value_a` = dQ/dtau at
tau_0 with its `source`, or DR-007's stated approximation `design_icp_a` with
`error_bound_factor` = (I_cp/I_eff)^2) and the four `durations` at charge balance with their
`source` (each counts once, together one T_ref). **Per-corner I_eff and the durations do not exist
yet** (issue #519 produces them from `sim/pfd`); a corner with no entry is reported **missing**,
the converter exits non-zero and writes nothing. The output's only term is `pfd_cp_x_N2`, whose
`source` names the bench record, DR-007 section 3 and the charge-pump-only scope; the real-corner
conversion is owned by #519's PR or a follow-up. `test_pump_noise.py` exercises the path on a
hand-computed **fixture** (labelled fixture, never a result) and checks both `run-jitter.sh`
outcomes: with the term supplied its record lists it with source and scope; with none supplied
`missing_terms` contains it.

## Limits, repeated in every record

First-order estimate whose flicker part is an upper bound (DR-007 Limits); `.noise` about the
operating point ignores the switching transients at the window's edges; the probe's and this bench's
numbers are one small-signal operating point per state, not a cyclostationary analysis.
