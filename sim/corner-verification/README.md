# sim/corner-verification

T1 item 5 (full corner verification), tracker #5, issue #39. `klt sim` corner envelopes over the
spec C-grid (`spec/target-spec.md` §Corner set). **Simulated, not measured.** This is the first
slice; item 5 is `unmet` and stays so (see "Row status").

## Where the grid ran

All `cp-dc` requests went to the Spot batch fleet (`backend: batch`, `klt sim --wait-for-capacity`),
not the dispatch host. The current manifest-cited records (`20261103-221e27b-stage{1,2}.json`,
after the #67 XBPC 3u -> 4u retune) ran as stage 1 `klt-sim-edf18b3bafa5` and stage 2
`klt-sim-2e00c4ef0e97`. Earlier historical pre-#67 records (`20261103-aaf7d98-stage{1,2}.json`,
stage 1 `klt-sim-68a7987fe626`, stage 2 `klt-sim-370cccc80aa5`, after an initial
`batch_no_capacity` retry; plus an earlier pre-tag pass `klt-sim-d98401a6c111` /
`klt-sim-573cc2fb2559`) remain append-only on disk. **Simulator: ngspice 46 on the fleet, against
the pin of 47** (`sim/pins.json`). The records carry the version in `environment`; the pin is not
met.

## `cp-dc/`: charge pump, rows 6 and 7

`make_requests.py` writes `request-stage{1,2}.json`; the circuit body is the shared
`sim/cp-dc/cp_icp.cir` (the requests reference it as `../../cp-dc/cp_icp.cir`; there is no second
copy). The committed records `20261103-*-stage{1,2}.json` ran against the former `cp_body.spice`
(`netlist_sha256` `eff5595e...6775`, last changed at `ff3bbf7` and still present at `a4f2611`,
`git show a4f2611:sim/corner-verification/cp-dc/cp_body.spice`), which `.include`d
`design/netlist/cp.spice` (`20261103-221e27b-stage{1,2}.json` record the current `cp.spice`
sha256 `99827833...213a` in `environment.netlist_closure`). The merged body adds only
`.option scale=1`, which a single-corner local run showed leaves I_up/I_dn unchanged. The CP holds
only HV MOS, so the HBT and MIM axes do not touch it: the 135-point grid collapses to 15 distinct
points (stage 1, 3.300 V) and the 18 supply sub-corners (stage 2, SLOW/TYP/FAST =
`mos_ss`/`mos_tt`/`mos_ff` here). Records are append-only under `cp-dc/records/`.
Extracted from the simulation at V_out = 1.65 V with IREF = 20 uA: I_up, I_dn (limits 100-400 uA, row 6
design range) and mismatch (limit 2 %, row 7 lower edge). `vtop_est` is the top of the <= 2 % window assuming
mismatch rises monotonically from 1.65 V; it is reported, not graded.

Current manifest-cited records (`20261103-221e27b-stage{1,2}.json`, after #67 XBPC 3u -> 4u):

| | stage 1 (15, 3.300 V) | stage 2 (18, 2.970 / 3.630 V) |
|---|---|---|
| verdict | 15 pass | 18 pass |
| I_up, I_dn at 1.65 V | 193.2-200.6 uA (all inside 100-400 uA) | 189.4-203.9 uA (all inside) |
| mismatch at 1.65 V, worst | 0.95 % (`mos_fs`, -40 C) | 1.57 % (SLOW, 2.970 V, 125 C) |
| window top `vtop_est` | 2.20-2.55 V | 1.80-2.90 V (binding: SLOW/2.970 V/125 C, 1.80 V) |

Historical pre-#67 records (`20261103-aaf7d98-stage{1,2}.json`, XBPC 3u): stage 1 passed 15/15
(I_up/I_dn 195-202 uA, worst mismatch 0.65 % at `mos_ff`/125 C, `vtop_est` 2.30-2.60 V); stage 2
had 17 pass and **1 fail** at FAST/3.630 V/-40 C (mismatch 2.19 % > 2 %). PR #75 (#67) widened
XBPC from 3u to 4u without relaxing the spec, bringing all 33 corners <= 1.57 % (see
`cp-dc/records/20261103-221e27b-stage2.md`). Both `20261103-221e27b-stage{1,2}.json` are cited in
`manifests/sg13g2-lc-pll.json` and grade `met`; item 5 stays `unmet / partial_coverage` because
other rows remain declared gaps.

The window top `vtop_est` at 2.97 V is 1.80-2.15 V (down 0.05-0.10 V from the pre-#67 1.90-2.20 V),
far below the VCO window top of 3.30 V. Whether that matters is decided by V_hi,req (gate G4, VCO
graded f(Vctrl)); it is not graded here.

## `loop-power/`: row 11 (issue #70)

`make_requests.py` writes `request-stage{1,2}.json` (stage 1 = 5 MOS x 3 MIM x 3 HBT x 3 T at 3.300 V = 135; stage 2 = SLOW/TYP/FAST x 3 T x
{2.970, 3.630} V = 18); `loop_power_body.spice` is the prescaler + M/A divider at N = 100 driven at 5.0 GHz (same circuit as
`sim/loop-power`); `make_record.py` grades the downloaded corner artifacts into `loop-power/records/`. Pass each shard's klt report with
`--report` as well: the record's simulator pin verdict is read from `environment.engine_version` of those reports and from nothing else, so
without them it states the check as `unchecked` rather than guessing a version from the corner artifacts. Both stages went to the Spot batch
fleet as sharded jobs (`--max-units-per-job`, the fleet's 3600 s whole-job ceiling); nothing ran on the dispatch host. Simulator: ngspice 46
on the fleet, pin is 47.

### Stage 2 on November 10 (revision `2022314`)

The first run converged at 12 corners. The retry converged at the six remaining -40 C corners.
Together, 15/18 divided to 50 MHz, including 8/9 at 3.630 V. All three misses were at 125 C
(SLOW at both supplies and TYP at 2.970 V). Across the dividing corners the power subtotal,
including the nominal 1.71 mW PFD/CP/bias contribution, was 19.85–31.77 mW. FAST at 125 C
and 3.630 V exceeded the 20 mW target before counting the lock detector, reference and clock
buffering. The later prescaler change still needs a loop-power rerun.
[Initial run](loop-power/records/20261110-051905-2022314-stage2.md) ·
[-40 C retry](loop-power/records/20261110-053343-2022314-stage2.md) ·
[Prescaler revision](../../design/README.md)

### Historical November 3–4 runs

- **November 3 stage 2 (18 corners, all returned and converged)**: only 5 divide to 50 MHz (all at 2.970 V, mostly -40 and 27 C); 13 do not (every
  3.630 V corner, and 125 C). Those 13 are not-a-row-11-number. Over the 5 dividing corners the sum with the nominal PFD/CP/bias constant is
  18.63-19.96 mW before the owed lock detector, reference and clock buffering, so row 11 is **not** shown to pass.
- **Start-up caveat**: the HBT prescaler DC operating point did not converge from the powered state at most corners, so the bench ramps the
  supplies and drive from 0 V (see the file header). A first pass without the ramp converged 4 of 18. A divide failure here may be a start-up
  artifact of that ramp and is not proven to be a design failure; the earlier nominal record used a different start-up and divided.
- **Stage 1 is incomplete**: 40 of 135 corners returned (shard jobs failed or were interrupted, and 11 of 27 shards were never submitted
  because the batch submitter hit its time limit while the fleet was out of capacity); none of the returned corners divides. Not run locally.
  The remaining corners are owed.
  A retry on 2026-11-03 returned no new corners (Spot interruptions, 0.3 jobs/min launch rate); see
  `loop-power/records/20261103-stage1-retry.md`.
- **Start-up probe (2026-11-03)**: at TYP 27 C 3.300 V the divider divides with both the ramp and the nominal record's start-up (tfb 60.0 ns,
  fleet jobs `klt-sim-81ecd652e3a8`, `klt-sim-e4b79b1f4c85`), so the ramp is not the cause at that point; the same point was non-converged in
  the stage-1 grid, so grid non-convergence is partly a fleet effect. Artifact vs design finding for the other corners stays **unresolved**
  (`loop-power/records/20261103-startup-probe.md`). The host's ngspice-42 cannot load the pinned OSDI, so it ran on the fleet.
- **Stage 1, missing-unit attempt (2026-11-03)**: `make_requests.py --missing <stage-1 record>` writes the 95 absent units as two requests
  (93 + 2). 10 of 95 returned (the 93-unit job `klt-sim-74803425bf64` failed: 8 `timeout`, 85 `budget_exceeded`; `--max-units-per-job` was not
  applied under `--batch-set`); none of those 10 divides. Stage 1 is now 50 of 135 returned; 85 are owed, not run locally. See
  `loop-power/records/20261103-193448-b6ec1f3-stage1.md`.
- PFD + CP + bias is one nominal-corner constant (1.71 mW), not a corner value.
- **Start-up question and stage-1 increment (2026-11-03)**: the stage-2 grid on the nominal start-up converges at 3 of 18 corners and never divides where the ramp does not, so non-division at 3.630 V and 125 C is treated as a design finding (#97, related #84); `loop_power_body.spice` is unchanged. Stage 1 is now 71 of 135 returned (21 new from a 29-request per-shard resubmission stopped after 68 min), 5 divide (22.41-24.07 mW with the nominal PFD/CP/bias constant), 64 owed, not run locally. See `loop-power/records/20261103-stage1-accounting-and-startup.md` and `loop-power/records/20261103-215804-0a8000d-stage1.md`.
- **Stage 1 complete (2026-11-04)**: the 7 owed units went to the fleet in one attempt and all returned (3 requests, jobs `klt-sim-4b4630ab2aff`, `-34fad66c6d16`, `-3a00ca345b4a`); stage 1 is 135 of 135, 24 divide (22.41-24.07 mW with the nominal PFD/CP/bias constant, before the owed lock detector, reference and clock buffering), 111 do not divide. Row 11 stays `fail`; ngspice-46 on the fleet against pin 47; simulated, not measured. See `loop-power/records/20261104-stage1-complete-135.md`.

### Limits-bearing envelope on December 29 (issue #39)

`make_requests.py --row11` writes `request-row11-stage{1,2}.json`: resistor models loaded (stage 1 at res_typ), 20 mW limit on
prescaler + divider + the 1.71 mW PFD/CP/bias constant. `make_row11_record.py` reads the two klt reports, which are the `klt signoff`
envelopes. Stage 2 is complete; stage 1 returned 18 of 135 units: the fleet stayed at its instance / vCPU caps and the other 13
shard jobs were cancelled with no result. They are listed in the [record](loop-power/records/20261229-121159-d940e2b-row11.md). The nominal unit is among them.

### Stage 1 rerun on January 1, 2027 (issue #39)

The whole of `request-row11-stage1.json` was rerun with `--wait-for-capacity 600 --max-concurrent-jobs 5`; all 135 units returned
(15 jobs, ngspice 47 matching the pin; simulated, not measured). With the December 29 stage-2 report, on the same netlist closure,
the [record](loop-power/records/20270101-001531-f7e95a7-row11.md) covers all 153 points and supersedes the December 29 one. The
committed stage-1 report has one edit: the local `-o` directory prefix was removed from the `artifacts.log` and `artifacts.deck`
paths, leaving them relative to it. From the repository root, regenerate the January record from the two fleet reports
and compare it with the committed copy.

```sh
cd sim/corner-verification/loop-power
out_dir=$(mktemp -d)
python3 -I make_row11_record.py \
  --stage1 records/20270101-001531-f7e95a7-row11-stage1-klt-report.json \
  --stage2 records/20261229-121159-d940e2b-row11-stage2-klt-report.json \
  --commit f7e95a7 --out "$out_dir/row11.md"
cmp "$out_dir/row11.md" records/20270101-001531-f7e95a7-row11.md
```

### Breakdown and gap on January 1, 2027 (issue #753)

`analyze_row11_breakdown.py` reads the same two reports and writes the
[breakdown](loop-power/records/20270101-054139-2ef2037-row11-breakdown.md): block contributions at 2.970, 3.300 and 3.630 V, the
binding block and corner, the nominal-to-worst reconciliation, and the gap to 20 mW with a stated allowance for each load no bench
measures. The conclusions apply only to the two reports cited by #751. The script verifies their SHA-256 digests before
parsing and rejects any changes, including JSON reformatting. It runs no simulations. The row 11 record above remains the graded result.
[DR-010](../../spec/decision-records/DR-010-row11-loop-power-limit.md) (proposed, not ratified) rests on it. In the same directory:

```sh
out_dir=$(mktemp -d)
python3 -I analyze_row11_breakdown.py \
  --stage1 records/20270101-001531-f7e95a7-row11-stage1-klt-report.json \
  --stage2 records/20261229-121159-d940e2b-row11-stage2-klt-report.json \
  --commit 2ef2037 --out "$out_dir/breakdown.md"
cmp "$out_dir/breakdown.md" records/20270101-054139-2ef2037-row11-breakdown.md
```

## `loop-filter/`: R and C per corner (row 5 input)

`make_requests.py` writes `request-filter.json` (res x cap x T, 27 units); `filter_body.spice` holds the five elements of the
`loopfilter` subcircuit. `sim/loop-model/grid_envelope.py` combines it with the `cp-dc` I_cp reports into the row 5 envelope. The I_cp
inputs were rerun for it on ngspice 47 (the row 6 citations are unchanged).

## `vco-prescaler-load/`: gate G2, VCO rows 1, 2, 6, 7 with the prescaler on the tank (issue #87)

`make_requests.py` writes the circuit bodies (`vco_{loaded,unloaded}.spice`: the fetched, sha256-verified pinned VCO deck, element lines verbatim,
supply and Vctrl as `.param` axes, plus the prescaler instance when loaded) and the requests; `make_record.py` grades the downloaded reports into
`vco-prescaler-load/records/`. Stage 2 (SLOW/TYP/FAST x 3 T x {2.970, 3.630} V x Vctrl {0, 1.65, 3.3} V = 54 units, loaded and unloaded) and
stage 1 (135 units at 3.300 V, Vctrl 1.65 V, loaded only) went to the Spot batch fleet; nothing ran on the dispatch host. The varactor OSDI is
`$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/mosvar.osdi`, resolved on the runner (byte-identical to the pinned compile). Simulator ngspice 46 on
the fleet, pin 47. Simulated, not measured. Fleet jobs: stage 2 `klt-sim-e55abdb69dac` (loaded) and `klt-sim-d42725e9af99` (unloaded), 125 C
`klt-sim-cb2cf885e9cb` / `klt-sim-3d331c63fa67`; stage 1 `klt-sim-f4d4f892ccf2`, `-b09e18b5da16`, `-03fff013900a`, `-a8d6993e1753`, `-f2d460923309`.

Findings, not relaxed:

- **Row 1 fails with and without the load**: 0 of 162 converged corners oscillate inside 4.5-5.5 GHz (3.69-4.30 GHz). The load shifts f by -20 to -7 MHz
  and adds 10-36 mV of swing; it is not the cause.
- **Row 7 swing holds** at every converged corner (min 0.446 V loaded, limit 0.40 V). The row 6 ratio g_m / loss is not extracted; only a startup-time
  proxy (0.2 V reached, 138-182 ps) is recorded.
- **125 C did not start at any corner** (loaded and unloaded): the transient aborts at its first timepoint (HBT, `timestep_too_small`). 125 C is
  therefore **not graded** for any of rows 1, 6, 7; whether this is a netlist or a start-up artifact is not established (filed on `sg13g2-vco` #280).
- Two whole-stage jobs hit the fleet's 3600 s ceiling (about 820 s per corner): the 125 C units were lost and re-run on their own; one shard job of a
  `--batch-set` was refused by the runner check and two stayed `interrupted`, so those were not used (klayout-tools#4885). The stage 2
  records merge the converged units of the jobs listed above; a later report supersedes an earlier one for the same corner.

G2 stays open: row 1 does not close, 125 C is ungraded, row 6 is a proxy.

## Generated request files (not committed, issue #106)

Some `request-*.json` files are generator output and are no longer tracked (`.gitignore` lists the patterns). Records and results stay append-only; these inputs are rebuilt on demand. Digests and the byte-for-byte regeneration check for the families listed here are in `loop-power/records/20261106-issue106-generated-requests-removed.md`; the #97 probe requests have their own subsection below.

- `loop-power/request-stage2-97-s-<PROC>-<T>-<VDD>.json` (18): `cd sim/corner-verification/loop-power && python3 -I make_stage2_shards_97.py` (reads the tracked `request-stage2-97-fix1.json`). Run it before any `make_*_97*.py` probe script, which reads these shards from the current directory.
- `loop-power/request-stage1-missing<i>.json`: `python3 -I make_requests.py --missing <stage-1 records>`. The set that was recorded is two runs: indices 3..21 from the `20261103-133412`, `20261103-193448`, `20261103-215804` records, indices 0..2 from those plus `20261104-032646`.
- `vco-prescaler-load/request-{loaded,unloaded}-stage{1,2}[-<shard>].json` (16): `scripts/fetch-vco.sh && python3 -I sim/corner-verification/vco-prescaler-load/make_requests.py`.
- `vco-prescaler-load/{vco_loaded,vco_unloaded,vco_loaded_dsubw,vco_unloaded_dsubw,svar_dsubw125,sg13g2_inductor_em}.spice` (issue #212): written by the same command. `sg13g2_inductor_em.spice` is a copy of the pinned `.fetched/` VCO inductor model. Records that name these decks are unchanged; see `vco-prescaler-load/records/20261112-issue212-generated-decks-removed.md`.

### `loop-power/` #97 probe requests (31, issue #143)

The `bittrace*`, `clock`, `d2settle`, `diag125`, `dtgate`, `edge`, `forced`, `forcedprobe*`, `probe-97-b`, `slew`, `state`, `statesnap` and `tclevels` requests. Inputs, all tracked in `loop-power/`: `request-stage2-97-fix1.json`, `request-modulus-97-a2.json`, `loop_power_body.spice`, the generators, and `../../corner_set.py`. The generators read each other's output, so keep this order. `make_dt_gate_probe_97.py` runs twice (the `34` argument writes the `-n34` request), and `repair_res_loading.py` comes last: without it none of the 31 matches. It must be given the file names, as below (see the [record](loop-power/records/20261231-issue143-generated-requests-removed.md)). From a fresh checkout, in bash:

```sh
cd sim/corner-verification/loop-power
(
set -e
python3 -I make_stage2_shards_97.py
python3 -I make_125c_requests_97.py
python3 -I make_bit_trace_97.py
python3 -I make_bit_trace_97b.py
python3 -I make_bit_trace_97c.py
python3 -I make_d2_settle_97.py
python3 -I make_edge_trace_97.py
python3 -I make_slew_probe_97.py
python3 -I make_state_snap_97.py
python3 -I make_tc_levels_97.py
python3 -I make_forced_state_97.py
python3 -I make_forced_probe_97.py
python3 -I make_forced_probe_97b.py
python3 -I make_forced_probe_97c.py
python3 -I make_dt_gate_probe_97.py
python3 -I make_dt_gate_probe_97.py 34
python3 -I make_state_requests_97.py
python3 -I make_clock_probe_97.py
python3 -I make_probe_requests_97.py
python3 -I repair_res_loading.py request-bittrace*-97-*.json request-clock-97-*.json request-d2settle-97-*.json \
  request-diag125-97-*.json request-dtgate-97-*.json request-edge-97-*.json \
  request-forced-97-*.json request-forcedprobe*-97-*.json request-probe-97-b.json \
  request-slew-97-*.json request-state-97-*.json request-statesnap-97-*.json \
  request-tclevels-97-*.json
sed -n '/^```sha256$/,/^```$/{//!p}' records/20261231-issue143-generated-requests-removed.md | sha256sum -c --quiet
)
```

No output from the last command means all 31 digests match.

## Row status

| Row | State | Why |
|---|---|---|
| 5 | enveloped, passes (method L) | 4230 points: the 135-point 3.300 V grid at three resistor corners plus the 18 supply sub-corners, with filter R/C varied. f_c 0.724-1.331 MHz, minimum PM 48.19°. Local Kvco from G4 stays open (Kvco is the spec section 3 range). [Record](../loop-model/records/20261229-110221-20cd1a1-row5-grid-envelope.md) |
| 6 | enveloped, passes all 33 | `cp-dc` (`20261103-221e27b-stage{1,2}.json`, cited in manifest, graded `met`) |
| 7 | **gap** | lower edge at 1.65 V passes all 33 corners (worst 1.57 % at SLOW/2.970 V/125 C after #67); upper edge `V_hi,req` needs G4 (`sg13g2-vco#53`, tracked in #86) |
| 1, 9, 10 | **gap** | benches run on a behavioural VCO/divider stand-in; G4 (`sg13g2-vco#53`), G2 (#173), divider (#97/#199); tracked in #86. A stand-in envelope is never reported as a pass |
| 8 | **gap** | method L partial (in-band inputs #252/#253), method T not run (G6, #88); tracked in #86 |
| 11 | **fail**, all 153 points | 153 of 153 points (stage 1: 135; stage 2: 18) divide and exceed 20 mW on an incomplete subtotal: 22.37-36.19 mW, binding FAST/125 °C/3.630 V, nominal 28.44 mW. Lock detector and reference/clock buffering are owed. [Record](loop-power/records/20270101-001531-f7e95a7-row11.md) · [breakdown](loop-power/records/20270101-054139-2ef2037-row11-breakdown.md) |

The prescaler follower Vce against BVCEO (2.2 V min) at the minimum-supply corner is **not**
reported in `cp-dc` (the CP netlist contains no prescaler); it is recorded over the supply
sub-corners in `sim/prescaler-g1/records/` (#68).
