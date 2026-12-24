# Testbench inventory, spec rows 1-11 (T1 item 9)

The machine-read list is [`testbench-inventory.json`](testbench-inventory.json), graded by
`klt signoff --attest 9 --inventory sim/testbench-inventory.json`. This file is the per-row map
the JSON cannot express: which bench covers which row, and which rows have no simulation bench and
who owns them. **No row is graded by any bench here**; every bench is nominal corner, simulated,
not measured. Row grading is the C-grid (#39), Monte Carlo (#40) and post-layout (#41) work.

Cold start for the whole list: `scripts/run-benches.sh` (scratch records; a bench's own script writes
the committed record). Pins: [`pins.json`](pins.json).

| Row | Parameter | Bench (script, deck) | What it does today | Missing / owner |
|---|---|---|---|---|
| 1 | Output frequency, channel | `run-loop-tran.sh`, `sim/loop-tran/` | closed loop reaches 5.0 GHz **on a behavioural VCO/divider stand-in** | lock with the real VCO, prescaler and counters: no bench. Needs the VCO's graded f(Vctrl) (gate G4, `sg13g2-vco` #50/#53) and a divider that runs at 625 MHz (#61). Corners: #39 |
| 2 | Reference frequency | none (arithmetic, DR-001) | | no simulation bench by design (method A) |
| 3 | Division ratio | `run-divider-elab.sh`, `sim/divider-elab/` | count check N = 100, 90 at a 100 MHz clock, graded against the expected N (#236: the bench exits nonzero on a mismatch) | speed: the divider does **not** divide at 625 MHz (see `sim/loop-power` record); #61 |
| 4 | Prescaler | `run-prescaler-g1.sh`, `run-prescaler-g3.sh`, `sim/prescaler-div89/` (`klt sim`) | G1 load and toggle limit (superseded /8-/10 build), G3 chain /8 and /9 plus flavour pairs, nominal; /8 and /9 at 5.0 and 5.5 GHz over 27 PVT x 3 supplies, async modulus phases, supply power (`sim/prescaler-div89/records/`); gate G2 nominal (VCO with and without the prescaler load, `sim/vco-prescaler-load/records/`) | Gate G2 stays open. The [nominal bench](vco-prescaler-load/README.md) uses stage 0 of the batch generator. The C-grid misses row 1 and uses a startup proxy for row 6. At 125 °C the original PDK runs failed to converge. The approved `dsubw` approximation gives partial coverage. In [stage 1](corner-verification/vco-prescaler-load/records/20261110-dsubw125-stage1.md), 17/45 loaded cases converged. In [stage 2](corner-verification/vco-prescaler-load/records/20261110-dsubw125-stage2.md), 9/18 loaded and 18/18 unloaded cases converged. Two of the nine converged loaded cases had differential swing below 0.40 V. See #173 for the remaining loaded cases. |
| 5 | Loop bandwidth, PM | `sim/loop-model/loop_model.py` (method L), pytest | f_c and PM over Kvco x I_cp | circuit-level check: C-grid, #39 |
| 6 | Charge-pump current | `run-cp-dc.sh` | static I_up and I_dn at 200 uA nominal | trim range, corners: #39 |
| 7 | CP compliance, mismatch | `run-cp-dc.sh`, `run-pfd-sweep.sh` | static window, PFD charge vs phase (nominal); the PFD charge-vs-delay sweep per C-grid corner through `klt sim` (`run-pfd-sweep.sh corners`, `sim/pfd/records/`, batch): tau_0, I_eff and the UP-only / DN-only / both-on / both-dumped durations at the charge-balance offset, DR-007 section 3's conversion inputs (#519) | V_hi,req needs gate G4; Monte Carlo #40; the per-corner V_ctrl is a stated list (1.65 / 2.0 V) until G4 gives the lock points |
| 8 | Jitter | `run-jitter.sh`, `run-jitter-t-cost.sh`; charge-pump `.noise` by `run-pump-noise.sh`, `sim/pump-noise/` (`klt sim`, batch) | method L over five terms; the VCO target line and R1 are computed, the three in-band terms are inputs (`NOISE_INPUTS`) and a term with none supplied is reported **missing, never zero**, so a run is **partial** and names which terms are missing; the [G6 method T cost ladder](jitter/records/20261103-140556-4050b52-tcost.md) on divided-down feedback took about 10.7 s per simulated µs, putting the spec window above the fleet job limit. Method N now has its bench: the charge pump's output current noise in its four steering states, units calibrated per run, graded per corner, over the C-grid (DR-007 section 3; `sim/pump-noise/records/`); its DR-007 section 3 conversion has its per-corner inputs (tau_0, I_eff and the four steering-state durations from the PFD charge-vs-delay bench, `sim/pfd/`, #519; `pfd_balance.py inputs` writes the file `pump_noise.py convert` reads) **and its first real conversion**: all 66 corners on record (`run-pump-noise.sh convert`, `sim/pump-noise/records/<id>-conversion.md`, #524, gated on the corner-id sets), with `run-jitter.sh` run on the nominal corner's converted table (V_ctrl 2.0 V): `pfd_cp_x_N2` listed with its source as a floor (charge pump only; x9.9 DR-007's joint PFD/CP share at the design point; 1.48 ps rms partial, against 0.442 with the term missing) beside the comparison with DR-007's illustration | in-band inputs: `reference_x_N2` (R-REF-1 states the mask; no source is chosen), the PFD's own edge jitter (`pfd_cp_x_N2` on record is the pump alone, a floor) and the divider's term, from method T; the per-corner lock V_ctrl (gate G4) before any of it is a C-grid grade; method T jitter cross-check and seed-set decision (#86) |
| 9 | Reference spur | `run-loop-tran.sh` | method T on v(Vctrl) at f_ref, stand-in VCO | VCO-output cross-check: no bench; #39, #40 |
| 10 | Lock time | `run-loop-tran.sh` | start at 1.65 V, stand-in VCO, real PFD/CP/filter | real divider in the loop: no bench; #39 |
| 11 | Loop power | `run-loop-power.sh` | prescaler + divider currents at 5.0 GHz in; PFD + CP from the locked `loop-tran` record | lock detector, reference and clock buffering: not in the design; the divider's number is for a chain that does not divide |

Also inventoried, **not** in the cold start: `scripts/run-vco-smoke.sh` (pin and toolchain check of the
consumed VCO; needs `openvaf-r` and the network).

Negative controls: `test-cp-dc-negative.sh`, `test-prescaler-g1-negative.sh`, `test-loop-tran-negative.sh`,
`test-jitter-negative.sh`, `test-pump-noise-negative.sh` (needs a simulator for its two wrong decks). `run-divider-elab.sh`'s graders have theirs as pytest, not as a deck re-run:
`sim/divider-elab/test_divider_speed_counts.py` (the local count and speed grader, #236) and
`test_divider_corner_record.py` (the `klt sim` corner grader). `run-pfd-sweep.sh`'s corner grader has theirs as pytest
(`scripts/test_pfd_durations.py`, on synthetic waveforms and a synthetic report). `run-prescaler-g3.sh` has none yet.
