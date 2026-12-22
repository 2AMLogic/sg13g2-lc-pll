# Divider deck DC start-up probes (issue #643), 2026-12-19

Why `scripts/run-divider-elab.sh` cannot pass at `ad4f2f4` (its decks, runner and grader are those of `7a43783`): the
elaboration deck has no DC operating point, and the operating point the speed deck does get is not a settled logic state.
Simulated, **nominal corner only** (`hbt_typ` / `mos_tt` / `cap_typ` / `res_typ`, 27 C, 3.3 V), ngspice-47
(`~/.local/opt/ngspice-47p1`), PDK model libraries hash-checked by `scripts/lib-pdk.sh`, dispatch host `loom-crew-6`,
2026-12-19. Not measured.

## Method

One local `ngspice -b` at a time on the decks as committed at `ad4f2f4`, rendered with the substitutions
`scripts/run-divider-elab.sh` makes, `.spiceinit` `set ngbehavior=hsa`.

1. `divider_elab`: as committed.
2. `divider_speed`, `divider_tran`, `divider_speedC`: the committed circuit with its `.control` replaced by `op` and a
   `print` of the converter latch (`xcv.xin`, `xcv.cmob`, `xcv.cmo`), the clock (`ck`, `ckl`), every `mcounter` and
   `acounter` flop output and the `FB` flop's master and slave; the `.save` line removed so those nodes exist.

The decks written for the fix were then run the same way, one at a time; the passing run of the whole bench is the
runner's own record.

## (a) The elaboration deck has no operating point

`divider_elab` as committed stops after 80 s with `no simulations run!` (#643: ngspice exit 1, the same log on the Spot
sim image). Its log, in order:

| log line | meaning |
|---|---|
| `The temperature limiting function received NaN.` | an HBT model evaluation returned NaN during the operating-point search |
| `Starting dynamic gmin stepping` / `Dynamic gmin stepping failed` | first fallback |
| `Starting true gmin stepping` / `True gmin stepping failed` | second fallback |
| `Starting source stepping` / `source stepping failed` | third fallback |
| `Transient op started` / `Error: Transient op failed, timestep too small` | the transient's own initial operating point fails too |
| `iref -nan`, `rr -nan`, `xqr.t nan`, every `xn100.*`, `xn90.*`, `xn110.*`, `xa0.*`, `xa7.*` node `-nan` | no node has a value |
| `No. of Data Rows : 0` | nothing was simulated |
| `doAnalyses: TRAN: Timestep too small; initial timepoint: trouble with xqr:npn13g2v_nx_vbic-instance q.xqr.qnpn13g2v` | the solver's report; `xqr` is the IREF bias device, not a counter |
| `tran simulation(s) aborted` then `ELAB_OK n100 n90 n110 a0 a7` | the control script goes on after the abort, so the old `grep ELAB_OK` check passes on a deck that simulated nothing |

## (b) The speed deck's operating point is not a logic state

`op` on `divider_speed` as committed converges by dynamic gmin stepping (after the same NaN message), so the deck runs.
What it starts from, per instance (`xr625` at 625 MHz and `xr687` at 687.5 MHz are identical):

| node | DC value (V) | what it should be at a settled start |
|---|---|---|
| `xcv.xin`, `xcv.cmob`, `ck` | 1.531, 1.531, 1.531 | 0 or 3.3: the converter's output latch (`XI1` with feedback `XRF1`) is AC-coupled to the pair (`XCI1`), so with the input at its common mode nothing drives it off the inverter's metastable point |
| `ckl` | 0.390 | 0 or 3.3: the clock buffer output that clocks every flop |
| `xm.tc_q` (`TC`) | 3.300 | terminal count asserted at t = 0 |
| `xfb.m`, `xfb.s` (`FB`) | 3.300, 0.000 | the `FB` flop holds a 1 in its master behind a low slave |
| `xm.q0`, `xm.q0n`, `xm.q0n_q` | 3.300, 0.000, 3.300 | `q0n` and its guaranteed-complement copy `q0n_q` disagree |
| `xm.u2..u0` | 111 | `mcounter` at its last state |
| `xa.s7..s2` (`MC` = `s2`) | 000100 | not a thermometer code |

So `FB` sits at a logic level, but the first thing the transient does is resolve the converter latch and clock a
terminal count and a 1 through the `FB` flop. #643's as-is transient on the Spot image shows it: `FB` rises at 0.79 ns,
before one 625 MHz clock period (1.6 ns) has elapsed, and the window it opens holds 15 `CK` and 4 `MC`-high clocks,
N = 124. That window is start-up, and the all-window rule graded it as a reload.

## The decks that keep their DC start

Flop outputs at DC in V. `mcounter` state is `q1 u2u1u0 q0`; a copy that disagrees with the flop it mirrors is in
**bold**.

| deck, instance | `op` | `ck` | `FB` master, slave | `TC` | `mcounter` state | `acounter` `s7..s2` | as committed, #643 Spot image |
|---|---|---|---|---|---|---|---|
| `divider_tran`, `xd100` | dynamic gmin stepping | 1.531 | 0, 0 | 0 | 0 000 0, but **`q0n_q` 0.000** against `q0n` 3.300 | 000000 | `COUNT` grader exit 0, N = 100 on every window |
| `divider_tran`, `xd90` | dynamic gmin stepping | 1.531 | 0, 0 | 0 | 0 000 **`q0_b` 3.300**; `q0n` 3.300 against **`q0n_b` 0.000**, **`q0n_q` 0.000** | 000000 | N = 90 on every window |
| `divider_speedC`, `xm3` | dynamic gmin stepping, no NaN message | no converter | 0, 0 | 0 | 0 010 `q0` 3.300 against **`q0_b` 0.000**; `q0n` 0.000 against **`q0n_b` 3.300** | 000000 | `N` = 100 on every window, 625 MHz |
| `divider_speedC`, `xm4` | as `xm3` | no converter | 0, 0 | 0 | 0 010 1 (consistent) | 000000 | `N` = 100 on every window, 687.5 MHz |
| `divider_speedA` | not probed | | | | | | #643: deck completes, `A` grader exit 0, 96 / 96 / 103 / 103 on every window, first `FB` edge 20-25 ns |

In these decks the converter latch and the fanout-split flop copies are as unsettled as in `divider_speed`, but `TC` is
low and the `FB` flop is empty at t = 0, so the first `FB` edge is a real counter reload and the all-window rule grades
them correctly. They are therefore left on their DC start and on the all-window rule.

## Not probed

- `divider_speedA` as committed: no `op` probe of it was completed.
- What the DC start of the pre-`494010f` counters looked like: not probed. The last passing record before it,
  `20261113-130133-e6cf10d-dirty.md`, grades every window right, so the counters recovered from the state gmin stepping
  found then; why the counters of `494010f` do not recover from the state above was not traced.
- Corners other than nominal, the real prescaler driving the converter, supply other than 3.3 V.

## Outcome

The bench fix that follows from these probes: `divider_elab`, `divider_speed` and `divider_speedA` take the 3 ns ramp of
`sim/divider-elab/divider_corner.cir` (VDD, IREF, the input common mode and the logic-high tie rise together from 0 V,
the sine starts at the end), so their transient starts from the trivial all-zero operating point and their first full
`FB` window is start-up, reported and not graded (`scripts/divider_speed_counts.py RAMPED`); `divider_tran` and
`divider_speedC` keep their DC start and the all-window rule; every deck must reach its stop time with finite data before
anything is graded (`REACHED`). The passing evidence is the runner's own record written after this one,
`20261219-175609-486057c.md`: exit 0, and every start-up window of the ramp-started decks is opened by the `FB` edge at
1.617 ns while the rails rise.
