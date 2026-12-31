# Issue #143: 31 generated #97 probe requests removed, regeneration attested

Simulated-evidence housekeeping, no new simulation. Extends the issue #106 cleanup (operator ruling r7-q12: results and attestations are append-only; regenerable inputs are not) to these probes, by the `extend` decision recorded on issue #143 (auto-selected under `--yolo`, not an operator ruling). This record supersedes every citation below of the removed request files. The cited records are unchanged.

## What was removed

31 tracked `loop-power/request-*.json` files, 1303065 bytes, all generator output. The exact names are in the digest block. Both seeds (`request-stage2-97-fix1.json`, `request-modulus-97-a2.json`), the generated deck `loop_power_body_forced97.spice` (kept requests and the regeneration chain name it) and every other request stay tracked.

## Regeneration check

Base commit: `7a68fdeffe24c83d8f067bb66799d0375efaeeb4`. Clean-room scratch directory holding `sim/corner_set.py` and, under `sim/corner-verification/loop-power/`, only `*.py`, `loop_power_body.spice`, `request-stage2-97-fix1.json` and `request-modulus-97-a2.json`; all 31 outputs absent. Commands, run in that `loop-power/` directory:

```sh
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
```

- Before the repair step: 0 of 31 identical to the tracked bytes (`cmp`). After it: **31 of 31 identical**.
- The rebuilt `loop_power_body_forced97.spice` is identical to the tracked copy.
- Name the files when running `repair_res_loading.py`. With no arguments it rewrites every request beside it: it appends a `_comment` entry to the 18 issue #106 shards, and in a checkout it stops on `request-loop-power-nominal-97.json` (process name outside the DR-004 bundles).
- Re-running from a fresh checkout: see "Generated request files" in `sim/corner-verification/README.md`.

## Digests of the removed files (sha256, paths relative to `loop-power/`)

```sha256
506a58ee97ef77791e96d36f6daf50e51e37f9c923dcda764f11a5ae32b58066  request-bittrace-97-FAST-125-2.97.json
31a09b9104cb7321d497b96cd7b8a17ff34f64a0c5b3becc1af2b6d6db7762af  request-bittrace2-97-SLOW-125-2.97.json
a1b5dbf824806110bc13926e32e4ff3b3030ab2012ae0c330694050d6cc86c61  request-bittrace2-97-TYP-125-2.97.json
cc802e0dfc4057546444451b9ab142f211abdf4748af9399f98441a8aada4fb2  request-bittrace3-97-SLOW-125-2.97.json
9926e0516fbbc41f6bf3fec227187c24779b0e1c210b7832046cc8aad85eb54e  request-clock-97-a.json
d0bc0ff32e97972199d85d3f4eaac2ffd9cafeda3ce4c8a25b9f432ae0c688bb  request-clock-97-b.json
d513db013721eb146f27d7b37aa21fe6868a4a7f60df0d5cbec2f1b399da7982  request-d2settle-97-FAST-125-2.97.json
d4310f79e57a664793e6d5af9014d9cf4f2535bedeb3734a5a24b9862e1b885a  request-d2settle-97-TYP-27-2.97.json
7d21932e94f811e387017c8524113a47f525cbf9bd93e6bed370062ec14c7be1  request-diag125-97-FAST-2.97.json
f3b7b77d2ba7fdcca25e77593bade96b41085db91c46ca05209a847ed1c56dd5  request-diag125-97-SLOW-2.97.json
44631d6e884ff641b5e339444da3066f8a9cbacc9da0eb2263562bf085ed6ca6  request-diag125-97-SLOW-3.63.json
865b05060dc90618de4e7d5bd84a8fd96f64ef2218fd21bf63ef173329d8c82f  request-diag125-97-TYP-2.97.json
df8a787e9403f50941687db674386943b63130e25e4f045043e465de28d62dc4  request-dtgate-97-SLOW-125-2.97-n34.json
299646b1199474237074ad961320b30527517a6628ff7d95f98d7e17eaf557b3  request-dtgate-97-SLOW-125-2.97.json
166c7095ebd4768f633fecc9813634b79a0ac5a83c636d7477d7e0eb82534e14  request-edge-97-FAST-125-2.97.json
b988514bd0d756c51070b46aa3609917a9fe7bc74c0faeae07076dea4e9be3c3  request-edge-97-TYP-27-2.97.json
0a9eeab96e659b32fde505e1c2c8f47f169375e3f70d4770692aee4a6f7649ad  request-forced-97-SLOW-125-2.97.json
675c464b42cd6827a6e16fc09a82e0398c635341c2e3ba0b704f4bc88a9df5eb  request-forcedprobe-97-FAST-125-2.97.json
1fbeaf49d78b3cc28589dbf1ce1040dd1e3e2d5bdffdf79df3c708c3f8451707  request-forcedprobe-97-SLOW-125-2.97.json
d9722f18c6afc710e055fe00a2017315d4d3aa47ee47356bac80688a4c918228  request-forcedprobe-97-TYP-125-2.97.json
ab4df48b06d46d02aa3dabf3b569097c8ed6e808b31e599b00f515dfd720b00d  request-forcedprobe2-97-SLOW-125-2.97.json
4915ac2088b3d0c9f5ac031b189ffa90919e3cabc72d1aff2b737d464d33f010  request-probe-97-b.json
3ae3528be2f4f427b71bb4a787d5ed0f11cdecccebafdc0c1976a14e859df10a  request-slew-97-SLOW-125-2.97.json
afd01ec466da61b1c56a06a8bc1619c8eb25e687318e9d7d785ed484a9a268da  request-slew-97-TYP-125-2.97.json
503d3fe9688ce385ecb3fd67deb0d9b539e2cc693d92f78769bc4121187334fe  request-slew-97-TYP-27-2.97.json
14df0af94088b168618bcd2b02a17a8790a71a599b5e698c957c8ace96dde9e2  request-state-97-a.json
10e8a74ca5f6f3962accbb3e4f76e6fc27815772d663b2b3716a2e32fb8061a6  request-state-97-b.json
a09c15ec61c7bf8dc4bc350f70cc82748d827ea39aa9c40eb9ae4f7dd9e48e68  request-state-97-c.json
3533dc9626220e81f2da5da99b9c22bcac840330a101caecac2d730658764e12  request-statesnap-97-FAST-125-2.97.json
e8fe03bed8086ccafd4442362abb3b14cf65c26621e0dd1522fc64bfdf80e1e1  request-tclevels-97-SLOW-125-2.97.json
dd032c7bd2c98556a6ababa5100c21491f4c3152b0f41870e227b4bc9bb33952  request-tclevels-97-TYP-125-2.97.json
```

Each row's `cmp` result is "identical" (31 of 31, above).

## Citation map

Every file under `records/` (including the compressed reports) was scanned for `request-` names, with `{a,b}`, `<x>` and `*` patterns expanded against the 31. In the counter-state/clock-chain record, each `-b.json` takes its prefix from the request on the same line. For the setup-phase record, `make_forced_probe_97c.py` gives the filenames of the FAST and TYP runs. To verify a table entry, rebuild `request-<name>.json` and compare its SHA-256 with the digest above.

| citing record (in `loop-power/records/`) | removed requests |
|---|---|
| `20261104-issue97-125c-diagnosis-measurements.json` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97`, `slew-97-SLOW-125-2.97`, `slew-97-TYP-125-2.97`, `slew-97-TYP-27-2.97` |
| `20261104-issue97-clockbuffer-refutation.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261104-issue97-counter-state-clock-chain.md` | `state-97-a`, `state-97-b`, `probe-97-b`, `clock-97-a`, `clock-97-b`, `state-97-c` |
| `20261104-issue97-d-delay-hold-trial-measurements.json` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261104-issue97-d-delay-hold-trial.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261104-issue97-d2-settle.md` | `d2settle-97-FAST-125-2.97`, `d2settle-97-TYP-27-2.97` |
| `20261104-issue97-edge-trace-and-tc-buffer-measurements.json` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261104-issue97-edge-trace-and-tc-buffer.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97`, `edge-97-FAST-125-2.97`, `edge-97-TYP-27-2.97` |
| `20261104-issue97-qn-tap-trial.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261104-issue97-stage2-18-corner-after-selfbias.md` | `clock-97-b` |
| `20261104-issue97-tc-fanout-split.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261105-issue97-bit-trace.md` | `bittrace-97-FAST-125-2.97` |
| `20261105-issue97-fast-typ-125c-setup-phase.md` | `forcedprobe-97-SLOW-125-2.97` (seed), `forcedprobe-97-FAST-125-2.97` and `forcedprobe-97-TYP-125-2.97` (run inputs) |
| `20261105-issue97-mcounter-qn-tc2-in-tree.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261105-issue97-qn-tap-plus-tc2-trial-measurements.json` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261105-issue97-qn-tap-plus-tc2-trial.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261105-issue97-slow-125c-first-clock-trace.md` | `bittrace3-97-SLOW-125-2.97` |
| `20261105-issue97-slow-125c-forced-state-probed.md` | `forcedprobe-97-SLOW-125-2.97`, `forcedprobe2-97-SLOW-125-2.97` |
| `20261105-issue97-slow-125c-forced-state.md` | `forced-97-SLOW-125-2.97`, `statesnap-97-FAST-125-2.97` |
| `20261105-issue97-tc-chain-two-125c-corners.md` | `bittrace2-97-SLOW-125-2.97`, `bittrace2-97-TYP-125-2.97`, `tclevels-97-SLOW-125-2.97`, `tclevels-97-TYP-125-2.97` |
| `20261106-issue97-dt-decode-replica-flops-trial.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261106-issue97-dt-gate-probe.md` | `dtgate-97-SLOW-125-2.97-n34`, `dtgate-97-SLOW-125-2.97`, `forcedprobe-97-SLOW-125-2.97` |
| `20261106-issue97-dt-nand-nor-trial.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261106-issue97-dt-parallel-driver-trial.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261106-issue97-dt-split-driver-trial.md` | `diag125-97-FAST-2.97`, `diag125-97-SLOW-2.97`, `diag125-97-SLOW-3.63`, `diag125-97-TYP-2.97` |
| `20261124-235121-d0a486d-dirty-nqs-preload-probe-accounting.md` | all 31 |
| `20261125-issue451-nqs-preload-probes.md` | all 31 |

Also naming `request-*.json` as a whole set (a statement about the tracked files at that record's commit): `20261124-235121-d0a486d-dirty-nqs-preload-probe-accounting.md`.
