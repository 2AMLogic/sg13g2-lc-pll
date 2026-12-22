# sim/pfd

The 50 MHz re-grade that spec section 7 (gate G5) makes the adoption of the `sg13g2-pll` PFD
conditional on. Dead zone and charge-vs-phase only; typical corner, nominal supply; simulated. The same
deck per C-grid corner states the DR-007 section 3 method-N inputs (tau_0, I_eff, the UP/DN state durations;
issue #519): the last section below.

```bash
scripts/run-pfd-sweep.sh                      # the pinned PFD, unmodified; writes records/<date>-<sha>.md
scripts/test-fetch-vco.sh 2AMLogic/sg13g2-pll fetch-pll.sh design/pfd.sch                     # negative controls for the PFD pin's fetch/verify path
```

One transient, phase stepped inside the deck: REF fixed at 50 MHz, FB a PWL source delayed by phi_k,
phi from -10 ns to +10 ns (T_ref/2) in 10 ps (|phi| <= 1 ns), 50 ps (to 3 ns) and 250 ps steps; the
PFD drives `design/cp.sch` held at 2.0 V and the current is integrated per cycle. The estimators (charge
window, dead-zone threshold, monotonicity tolerance) are written in every record next to the number.

**Finding (see the records)**: two gradings, in order.
1. Pin `sg13g2-pll@83e59fe` (records `20261023-172209-a47e23f`, `20261023-172447-a47e23f`): **fails**. Over
   phi = -10 ns to +10 ns the per-cycle charge stays between -136 fC and -99 fC (fitted slope 0.1 uA
   against a nominal I_cp of 200 uA), so there is no curve to read a dead zone from. The `reset` net was
   `NAND(UP, DN)` through two inverters, i.e. idle-high, into the active-high `R` input of both
   `srlatch` cells, which holds the latches in reset. The diagnostic variant (one inverter removed;
   not the adopted PFD, not a grade) gave slope 192 uA, which supported that reading.
2. Pin `sg13g2-pll@e71ff61` (merge of `sg13g2-pll#284`, closing `#283`; third reset-chain inverter added
   to the top-level `pfd`): re-graded unmodified, see the newest record in `records/`. Function check
   passes, slope 191.9 uA vs I_cp 200 uA, dead zone 0 ps at the 10 ps step, monotonic.
   Typical corner and nominal supply only; simulated, not measured; spec row 7 not graded.

**Path (settled 2026-10-23, done 2026-10-30)**: upstream fix and re-pin, no local PFD. The defect was
reported as `2AMLogic/sg13g2-pll#283` (sibling of its #56) and fixed by `sg13g2-pll#284`. The pin was
bumped to the fix's merge commit (full SHA, per-file sha256), `scripts/test-fetch-vco.sh 2AMLogic/sg13g2-pll fetch-pll.sh design/pfd.sch` still refuses
the tampered file (`negative-control-fetch-pll-20261030.txt`), and `scripts/run-pfd-sweep.sh` was run
unmodified. The diagnostic mode that edited a scratch copy of the pinned netlist (one reset
inverter removed) was removed after the re-pin: it targeted the *old* netlist shape and is not
meaningful against the fixed pin. Its record is `records/20261023-172447-a47e23f`; its generator
is commit `a47e23f` in this repository's history.

- `records/` is dated and append-only. `negative-control-*.txt`: output of `scripts/test-fetch-pll.sh`.
- ngspice is held to 2 OpenMP threads (shared host); the sweep takes several minutes.

## Charge-vs-delay per corner: the method-N inputs (issue #519)

[DR-007](../../spec/decision-records/DR-007-reference-noise-and-method-n.md) section 3's charge-pump
conversion needs, per corner at the corner's V_ctrl: **tau_0**, the charge-balance offset (the REF-FB delay
at which the pump's charge per reference cycle is zero; the loop locks there, not at zero delay), **I_eff** =
dQ/dtau at tau_0 by the central difference over the two swept points that bracket it, and the **UP-only,
DN-only, both-on and both-dumped durations** at tau_0, each counting once and together one T_ref. The nominal
record above states only its zero crossing; none of the rest was in any record. The nominal deck now also
saves `v(up)` and `v(dn)` next to `i(VO)`, so every nominal record carries these readings too.

```bash
scripts/run-pfd-sweep.sh corners debug        # one corner (mos_tt, 27 C, 3.3 V, V_ctrl 2.0 V) on the batch fleet; deck and log kept
scripts/run-pfd-sweep.sh corners stage1 | stage2   # the C-grid (30 + 36 corners) on the batch fleet; never run locally
scripts/run-pfd-sweep.sh attach <run dir> <job id | shard map>   # finish a run whose client died
scripts/run-pfd-sweep.sh resume <run dir>                      # finish a run a Spot reclaim interrupted (only the lost units re-run)
scripts/run-pfd-sweep.sh report <run dir>    # rebuild a run's .md from its saved request + report (no PDK, no klt)
python3 -I sim/pfd/pfd_balance.py inputs --report records/<id>-stage1/report.json.gz \
    --pump-noise-report ../pump-noise/records/<id>-stage1/report.json.gz --source-record sim/pfd/records/<id>-stage1.md \
    --out noise-inputs.json                    # the inputs file `pump_noise.py convert` reads, keyed by the pump-noise corner_ids
python3 -m pytest -q scripts/test_pfd_durations.py   # the grader on synthetic waveforms (PDK-free)
```

**Deck.** The same `pfd_sweep.spice.tmpl`, read as a `klt sim` circuit body by
`sim/pfd/gen_pfd_corner_request.py` (the cards before its `.control` block; the `.lib` card is klt's, one
per process corner; the FB schedule is written out in place of the template's `.include @@FB_FILE@@`, so
that REF and FB logic levels can be rescaled with VDD). The pinned PFD and `cp.spice` are the nominal
bench's, unmodified. One transient per corner, the nominal sweep's own `.tran 25p 6860000p 0 25p` and
phase schedule (now defined once, in the generator: `gen_pfd_corner_request.py schedule` prints it for the
nominal script too). Per swept cycle one `.meas tran q<k> AVG i(VO)` over that cycle's charge window
(Q_k = AVG x window, the trapezoid on ngspice's own points the nominal awk applies), plus two `crossings`
series, `v(up)` and `v(dn)` at VDD/2, from which every cycle's UP and DN pulse edges are read.

**Grid.** The PFD and the pump hold HV MOS only, so the MIM and HBT axes do not touch this deck: stage 1 =
MOS {tt, ss, ff, sf, fs} x T {-40, 27, 125} C at 3.300 V (15 points), stage 2 = SLOW / TYP / FAST x T x supply
{2.970, 3.630} V (REF and FB levels follow VDD), each at V_ctrl {1.65, 2.0} V: 30 and 36 corners, the points
and the V_ctrl list `sim/pump-noise` ran, so every corner here has a spectra record to convert. Submitted
with `klt sim --backend batch --wait-for-capacity 600`; 16 units per job run concurrently on the fleet's
16-vCPU instances (about 150 s of ngspice per corner), at most 4 jobs in flight, a stated job bound of 3400 s.
**Nothing runs locally**: this host's ngspice does not load the pinned `psp103.osdi`, so the debug corner
went to the fleet too.

**Readings (`sim/pfd/pfd_balance.py`).** tau_0 is the first sign change of Q(phi) in increasing phi,
interpolated linearly between the bracketing swept points (the nominal record's `phi0`); I_eff = (Q_hi -
Q_lo) / (phi_hi - phi_lo) over that bracket; the durations come from the bracketing cycles' pulse edges at
VDD/2 (both-on = the UP/DN overlap, UP-only and DN-only = the rest of each pulse, both-dumped = the rest of
T_ref), and **at tau_0 are the linear interpolation of the two brackets** (for a tri-state PFD they are affine
in phi on either side of zero, so over a 10 ps bracket this is exact to the edge rates); the values extracted
from the simulation at both brackets are printed beside them. The grader refuses a corner klt did not run to
`pass`, one with a missing charge or crossing series, Q that does not start negative and end positive, no sign
change, a local slope outside 0.2-2 x I_cp,nom, a downward step of more than 0.5 fC between consecutive swept
points within +-100 ps of tau_0 (the nominal script's whole-curve monotonicity is a separate grade: near aligned edges, |phi| <
250 ps, its solver noise reaches -2.3 fC per step at -40 C, far from every tau_0 read over the grid, 805 to 1161 ps), or a bracketing cycle
without exactly one overlapping UP and DN pulse (`PULSE_SHAPE`).

The stage-1 run's second shard was Spot-reclaimed twice (jobs `klt-sim-4bbe9163e9e2`, `klt-sim-84b16d2688b2`); `resume`
re-ran its 15 units as `klt-sim-9ba019d95abc` and harvested the 15 the first shard (`klt-sim-02c94b5489b7`) had finished.
The record's header names the job that finished the re-run; the run directory keeps every job's receipt
(`out/batch-receipt*.json`) and stderr, and the report's `remote.run` counts the rounds.

**Record.** `records/<id>-<name>/` holds the run as the fleet saw it (`request.json`, `body.cir`, the klt
report, stderr; the debug run also its deck and ngspice log) and `records/<id>-<name>.md` the record: the
DR-007 section 5 fields that apply, then one block per corner with tau_0 and its bracket, I_eff, the
durations at both brackets and at tau_0, the linear-region slope (the nominal record's line) and, around
tau_0, Q and the durations per swept point. Simulated, not measured; V_ctrl is a stated parameter, not the
VCO's lock point (gate G4 open), so nothing here is a C-grid grade. Beside each stage record,
`records/<id>-<name>-pump-noise-inputs.json` is the inputs file `pump_noise.py convert` reads, keyed by the
corner_ids of the `sim/pump-noise` report of the same stage (the two decks spell their corner_ids differently:
the pump-noise deck has a VHI source for its ideal UP/DN levels); a pump-noise corner without a passing
corner here is reported missing, never 0. Both files are converted: `scripts/run-pump-noise.sh convert`
(`sim/pump-noise/README.md`, "Real-corner conversion") applied them to all 66 corners in
`sim/pump-noise/records/20261201-055759-32664d5-conversion.md` (#524).

**Finding (nominal, V_ctrl 2.0 V, the debug run)**: tau_0 = 945.21 ps and I_eff = 183.27 uA, against DR-007's
illustration 945 ps and 183 uA (bracket 940 / 950 ps: -0.95 / +0.88 fC). At tau_0 the pump is both-on for
717 ps, UP-only for 952 ps, DN-only for 11 ps and dumped for the rest of the 20 ns. Q at phi = 0 is -162.7 fC
although the UP and DN pulses there are within 7 ps of each other at VDD/2: the asymmetry that puts the
balance point ~950 ps away from aligned edges is inside the pump's steering (the sourcing leg's turn-on),
which the loop pays for as static phase error; it is the pump's and #253's to read, not this bench's.
Over the 66 C-grid corners (all passing): tau_0 805 to 1161 ps, I_eff 168 to 191 uA, both-on 520 to 1101 ps,
UP-only 810 to 1170 ps, DN-only 6 to 17 ps.
