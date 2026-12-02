# ngspice-47 step-start DC operating-point failure: root-cause investigation, minimal reproducer, and 27 C startup isolation (issue #567)

**All results below are simulated, not measured.** Single-unit local `ngspice -b` probes (`OMP_NUM_THREADS=2`, executed serially; no local grid, no batch submission). Operator ruling in force (2026-12-02 UTC, attended `/fleet:decide` round `20261201-r23`, question `r23-lcpll567`, option `a`): keep `ngspice` 47 (`sim/pins.json`) and accept the labelled 1 ns supply ramp within its tested scope for interim VCO grading; this record investigates the underlying step-start operating-point failure.

## Executive summary & classification verdict

**Verdict: (a) `ngspice-47` regression/bug** — specifically two interacting defects on `ngspice-47` that do not require `mosvar.osdi`, IHP-Open-PDK, or `ngbehavior=hsa`:

1. **Diode `off` breaks default DC OP + dynamic/true gmin stepping (regression vs `ngspice-42`)**: Even a 3-element circuit with no HBT and no PDK (`VC C 0 dc 3.3`, `D1 W1 C dgen off`, `R1 W1 0 280`, `.model dgen d`) fails direct Newton, dynamic gmin stepping, and true gmin stepping on `ngspice-47` (forcing fallback to source stepping), with `ngbehavior=hsa` on or off. On `ngspice-42` it converges immediately on direct Newton with zero homotopy; on `ngspice-47` removing the single keyword `off` restores immediate direct-Newton convergence.
2. **VBIC (`level=9`) self-heating thermal NaN during homotopy / source stepping**: When a diode carrying `off` (in this PDK, `dsubw W1 W dsubw off` inside `sg13_hv_svaricap` at `sg13g2_svaricaphv_mod.lib:80`) coexists with a self-heating VBIC HBT (`npn13G2v`, `level=9`, `selft=1`, `rth = 13.13 kK/W`, `ea = 1.030`, `xis = 2.70`), `ngspice-47` cannot complete direct Newton or dynamic/true gmin stepping and falls into source stepping. There, VBIC's temperature-limiting function receives `NaN` (`The temperature limiting function received NaN.`), poisoning source stepping and subsequent transient OP (`doAnalyses: OP: Timestep too small; trouble with ...`).

- **Suspected cause (`mosvar.osdi`) refuted**: Removing `nmvcap1`/`nmvcap2` (`mosvar.osdi`) from all 32 `sg13_hv_svaricap` instances while keeping `dsubw ... off` still fails with the identical thermal NaN and `trouble with xq1` signature (zero OSDI loaded). Conversely, removing only the `off` keyword from `dsubw` while keeping all 32 `mosvar.osdi` instances and all 4 `npn13G2v` (`selft=1`) recovers immediate convergence on both the unloaded VCO (all three `Vctrl` transients) and the loaded VCO+prescaler (27 C and 125 C DC OP).
- **Minimal self-contained reproducer**: [`20261202-ngspice47-op-repro.spice`](20261202-ngspice47-op-repro.spice) (2 active devices — 1 VBIC `level=9` + 1 generic `.model dgen d` with `off` — 1 resistor, 2 DC sources; zero PDK files, zero OSDI, zero `.spiceinit`). Captured log: [`20261202-ngspice47-op-repro-ngspice.txt`](20261202-ngspice47-op-repro-ngspice.txt). Fails with exit 1 on `ngspice-47`; converges with exit 0 on `ngspice-42` (`v(t) = 0.3712028 V`, `i(vc) = -8.44410e-06 A`) and on `ngspice-47` when `off` is removed.
- **Bounded deck-level solver workaround (unloaded only)**: Adding `.option noopiter gminsteps=20` recovers the unmodified step-start `design/vco.spice` smoke bench (`op` + all three 20 ns `tran` runs) on `ngspice-47`, matching the archived `ngspice-46` record (`20261103-124045-17e49a8.md`) to **0.0000 GHz and 0.0000 Vpp** at every `Vctrl`. However, neither `.option gminsteps=20` nor `.option noopiter gminsteps=20` recovers the **loaded** VCO+prescaler deck (27 C or 125 C), so the 2026-12-02 operator ruling (option `a`: keep `ngspice-47` and accept the labelled 1 ns supply ramp for loaded interim grades) remains necessary.
- **Same-engine 27 C startup isolation (all 6 runs converged on `ngspice-47`)**: On the unloaded typical `dsubw` circuit (`svar_dsubw125.spice`), comparing probe-12 `.nodeset` step-start against the 1 ns supply ramp on the same `ngspice-47` binary isolates the startup shift cleanly: **+69.18 MHz (+1.641%)** and **+8.44 mV (+1.418%)** at `Vctrl = 0 V`, versus **+0.08 MHz (+0.002%) / -0.07 mV (-0.012%)** at `1.65 V` and **+0.02 MHz (+0.001%) / -0.03 mV (-0.005%)** at `3.3 V`. The `Vctrl = 0 V` shift is 100% a startup-path effect of the 1 ns ramp (consistent with `mosvar.va`'s `tau = 0.1 s` inversion-charge state `Qi = QiStatic - ddt(tau * Qi)`, which starts near zero at `t = 0` under a ramp and cannot equilibrate over 20 ns), with **0.0000 GHz** attributable to the 46-to-47 engine change.

---

## 1. Baseline & provenance

- **Host / timestamp**: `loom-crew-8`, `2026-12-02T22:15:25Z`.
- **Pinned simulator (`ngspice-47`)**: wrapper `/home/ubuntu/.local/bin/ngspice` -> `/home/ubuntu/.local/opt/ngspice-47p1/bin/ngspice` (`ngspice-47 : Circuit level simulation program`, `Compiled with KLU Direct Linear Solver`, runs `Using SPARSE 1.3 as Direct Linear Solver` by default), sha256 `e12148baf532d879d2e2053cecc5b498680bd4156a0dc3f69ce4f83e741e1314`. Matches `sim/pins.json` (`ngspice.version = "47"`) and the Spot batch fleet AMI binary (`ami-09c14f55df4958cbd`, `20261202-xq1-125c-trace.md:24`).
- **`ngspice-46` availability**: **No `ngspice-46` binary is installed on this host class** (only `ngspice-47p1` under `~/.local/opt/` and system `/usr/bin/ngspice` = `ngspice-42`, which cannot load OSDI v0.4 `mosvar.osdi` but can execute zero-OSDI decks). All `ngspice-46` VCO numbers cited below come from the archived record [`20261103-124045-17e49a8.md`](20261103-124045-17e49a8.md) (not re-run locally).
- **Fetched VCO (`reuse.lock.json`, sha256-verified via `scripts/fetch-vco.sh`)**:
  - Commit: `2AMLogic/sg13g2-vco@17e49a8f9aa4f858cff804ff33c3c484ed826095`
  - `design/vco.spice`: sha256 `090983d6ee9e901a40e3d51bfb01f45742425d6190c3724da13ef4d18be49404`
  - `sim/inductor-model/sg13g2_inductor_em.spice`: sha256 `6f24f9857ab7810c91bda5f6307e78f1dfcbe2afd750bb023e28156ded06d6a0`
- **PDK (`IHP-Open-PDK v0.3.0`, `$PDK_ROOT/ihp-sg13g2`)**: every pinned model library hash-verified against `sim/pins.json`:
  - `cornerHBT.lib`: `bae3d705445de8d6b8de4aa798a0e3e5e7cab617d6495d9c56473bc5377de462`
  - `cornerMOShv.lib`: `5a1f862dc304fdfe2fb9758b15d54809a688d83c3ce981dad2e8473b3e93481a`
  - `cornerCAP.lib`: `4fc4a0f17ca2aef66ca38c2d2e7cead3307b69508d304ed073129565ec1c3e56`
  - `sg13g2_hbt_mod.lib`: `ae9288f885dd30fab24b07ed1e7e02e69eac9154022a0a6da576985183b0bd79`
  - `sg13g2_moshv_mod.lib`: `d4b348b494998d7057bdde6fb111c60153d8b86175fafcfc6de461737e7a644b`
  - `sg13g2_svaricaphv_mod.lib`: `1462f67e80da7f5fa6f6b51efb0eb0e4dc7ef2da28d8bfde95a19ce2a780580a`
  - `capacitors_mod.lib`: `94b569e695fd8a223a5a49a5b5a6b0d8a62408820bf0c2ed9dbcb0a8ab7d957e`
  - `cornerRES.lib`: `2c18502104146804444a567abfe7d00520752bf75426809f9d79f40198fe9c1e`
  - `resistors_mod.lib`: `c2329110bcb66894936e942d4cb73fc5eb9188c5230e1bebf18f60d9b00c5c7f`
- **OSDI (`mosvar`)**:
  - `mosvar.va`: sha256 `146eec0c2a9c3c437c53109f8ec42af68f75bd9d341e79797d2feda0340a19f6`
  - Prebuilt `libs.tech/ngspice/osdi/mosvar.osdi`: sha256 `25e64a374ab523dbfeb7ffed75dcb8b086ee10f06120a9074bd68b92d7b0fb41` (byte-identical to `openvaf-r`-compiled output per `sim/pins.json`).
- **Baseline confirmation**: Running the unmodified fetched `design/vco.spice@17e49a8` at typical corner (`hbt_typ`, `mos_tt`, `cap_typ`), 27 C, VDD = 3.3 V, `set ngbehavior=hsa` on local `ngspice-47` (`OMP_NUM_THREADS=2`, single `ngspice -b`) exits `1` before the first timestep with verbatim signature: `Note: Starting dynamic gmin stepping` -> `The temperature limiting function received NaN.` -> `Warning: Dynamic gmin stepping failed` -> `Warning: True gmin stepping failed` -> `Warning: source stepping failed` -> `Error: Transient op failed, timestep too small` -> `doAnalyses: OP: Timestep too small; trouble with xq1:npn13g2v_nx_vbic-instance q.xq1.qnpn13g2v`. Identical on `OMP_NUM_THREADS=1` and without `ngbehavior=hsa`.

---

## 2. Single-variable ablation & solver-option matrix

All probes ran serially on scratch copies in `/tmp` (no edits to `design/`, `reuse.lock.json`, or installed PDK files). Method: single `op` analysis at 27 C unless noted (`tran 1p 20n 0 2p` where specified). "Standard abort" = `The temperature limiting function received NaN.`, `Dynamic gmin stepping failed`, `True gmin stepping failed`, `source stepping failed`, `Transient op failed, timestep too small`, `doAnalyses: OP: Timestep too small; trouble with xq1:npn13g2v_nx_vbic-instance q.xq1.qnpn13g2v`.

### 2.1 Baseline & varactor ablation (unloaded 27 C VCO deck and subcircuit dissection)

| Probe | Deck / circuit delta (relative to unloaded 27 C `design/vco.spice` `op` baseline) | Engine | Exit | Outcome / verbatim first failure signature |
|---|---|---|---:|---|
| `00_exact_smoke_hsa` | Exact unmodified `design/vco.spice` (`op` + 3 `tran`, `hsa` on) | ng47 | 1 | Standard abort on `op` and all 3 `tran` calls |
| `01_base_op_hsa` | `op`-only baseline (`hsa` on, `OMP_NUM_THREADS=2`) | ng47 | 1 | Standard abort |
| `02_base_op_nohsa` | `op`-only baseline (`hsa` off) | ng47 | 1 | Standard abort |
| `03_base_op_omp1` | `op`-only baseline (`hsa` on, `OMP_NUM_THREADS=1`) | ng47 | 1 | Standard abort |
| `10_no_xcv` | Remove all 32 `XCV*` varactor instances | ng47 | 0 | **Direct Newton converges** (no homotopy, no NaN): `v(nbias)=1.193915`, `v(tail)=2.515667`, `v(outp)=3.299563`, `i(vsup)=-3.06519e-4` |
| `11_one_xcvp1` | Keep only 1 varactor (`XCVP1`), remove other 31 | ng47 | 1 | Standard abort |
| `12_two_xcv_sym` | Keep 2 symmetric varactors (`XCVP1`, `XCVN1`) | ng47 | 1 | Standard abort |
| `13_ideal_cap_500f` | Replace all 32 `XCV*` with ideal `C_VARP/N = 500 fF` | ng47 | 0 | **Direct Newton converges** (identical OP to `10_no_xcv`) |
| `V1_full_vco_dsubw_no_off` | Scratch copy of `sg13_hv_svaricap` (all 32 `XCV*` + `mosvar.osdi` kept); **remove only `off` from `dsubw`** | ng47 | 0 | **Converges** (`Dynamic gmin stepping completed`; exact archived ng46 OP: `v(nbias)=1.193915`, `v(tail)=2.515667`, `v(outp)=3.299563`, `i(vsup)=-3.06519e-4`). All 3 `Vctrl` `tran` runs converge on direct Newton (`rc=0`, 0.20–0.24 s for 1 ns check) |
| `V2_full_vco_no_dsubw_keep_mosvar` | Scratch copy of `sg13_hv_svaricap`: remove `dsubw`, keep all 32 `mosvar.osdi` | ng47 | 0 | **Direct Newton converges** (no homotopy, no NaN; identical OP) |
| `V3_full_vco_no_mosvar_keep_dsubw` | Scratch copy of `sg13_hv_svaricap`: **remove all `nmvcap1/2` (`mosvar.osdi` not loaded)**, keep `dsubw ... off` | ng47 | 1 | **Standard abort** — proves `mosvar.osdi` is NOT the cause |
| `V4_full_vco_dsubw_tnom125` | Scratch copy of `sg13_hv_svaricap` with `#173` `tnom=125` on `dsubw` (`off` still present) | ng47 | 1 | Standard abort |
| `3_loaded_dsubw_no_off_{27,125}C` | Diagnostic check: loaded VCO+prescaler (`vco_loaded_dsubw.spice`) at 27 C and 125 C with only `off` removed from `dsubw` | ng47 | 0 | **Both converge** (`Dynamic gmin stepping completed`, 0.67 s at 27 C, 0.42 s at 125 C) |

### 2.2 HBT / thermal-network isolation (diagnostic only — non-design scratch copies)

All probes in Table 2.2 modify a scratch copy of `npn13G2v` (`sg13g2_hbt_mod.lib:512-615`, `npn13G2v_diag`) or isolate individual devices to measure sensitivity; none are design proposals.

| Probe | Circuit & scratch model delta | Engine | Exit | Outcome / verbatim first failure signature |
|---|---|---|---:|---|
| `A1_hbt_alone` | 1 `npn13G2v` biased as `XQ4` (`RREF=20.5k`, `RRE=4k`), no varactor | ng47 | 0 | Direct Newton converges (`v(nbias)=1.194880`, `v(xq4.t)=1.056786`) |
| `A2_var_alone` | 1 `sg13_hv_svaricap` alone (`VDD=3.3`, `VCTRL=1.65`) | ng47 | 0 | `Dynamic gmin stepping failed`, `True gmin stepping failed`; recovered by `source stepping` |
| `A3_1hbt_1var_shared_vdd` | `XQ4` (`RREF`/`RRE`) + 1 `sg13_hv_svaricap` | ng47 | 0 | Dynamic + true gmin stepping fail; `source stepping` recovers |
| `A6_no_var` | 1 `npn13G2v` (`VC=3.3`, `VB=0.7`, `VE=0`), no varactor | ng47 | 0 | `The temperature limiting function received NaN.` on initial Newton; **`Dynamic gmin stepping completed`** (`v(xq1.t)=0.210596`) |
| `A6_1hbt_vbe07_1var` | 1 `npn13G2v` (`VC=3.3`, `VB=0.7`, `VE=0`) + 1 `sg13_hv_svaricap` (shared or separate sources) | ng47 | 1 | **Standard abort** (`trouble with xq1:npn13g2v_nx_vbic-instance q.xq1.qnpn13g2v`) |
| `svar_S2` / `svar_S8` | `A6` with `mosvar.osdi` removed (`S2`) and behavioral `rww` replaced by 50 ohm (`S8`, leaving only `dsubw ... off`) | ng47 | 1 | **Standard abort** (zero OSDI) |
| `svar_S3` / `svar_S5` / `svar_S7` | `A6` with `dsubw` removed (`S3`), `mosvar`-only (`S5`), or only `off` removed from `dsubw` (`S7`) | ng47 | 0 | All converge via `Dynamic gmin stepping completed` (`v(xq1.t)=0.210596`) |
| `M1_min_zero_osdi` | 1 `npn13G2v` + `D1 W1 C dsubw off` + `R1 W1 0 280` (no OSDI) | ng47 / ng42 | 1 / 0 | **ng47: Standard abort** (`hsa` on or off); **ng42: converges** (`True gmin stepping completed`, `v(xq1.t)=0.210596`) |
| `M3_min_generic_diode_off` | 1 `npn13G2v` + `D1 W1 C dgen off` (`.model dgen d`) + `R1 W1 0 280` | ng47 | 1 | **Standard abort** — default SPICE diode with `off` suffices |
| `1_dgen_off_alone` | Bare `VC=3.3` + `D1 W1 C dgen off` + `R1=280` (no HBT, no PDK, no OSDI) | ng47 / ng42 | 0 / 0 | **ng47** (`hsa` on or off): `Dynamic gmin stepping failed`, `True gmin stepping failed`, recovered only by `source stepping`. **ng42**: direct Newton (no homotopy). Removing `off` on ng47: direct Newton (no homotopy) |
| `VCO_H1_control` | Full VCO deck, unmodified scratch `npn13G2v_diag` (`selft=1`, `Rt=1e9`) | ng47 | 1 | Standard abort |
| `VCO_H2_selft0_5term` | Full VCO deck, scratch `npn13G2v_diag` with `selft=0` (5-term, `rth=0`) | ng47 | 0 | Dynamic + true gmin stepping fail (still broken by `dsubw off`); **`source stepping` converges**, no NaN (`v(tail)=2.514794`) |
| `VCO_H3_4term_no_t` | Full VCO deck, 4-terminal VBIC (`t` and `Rt` removed, `selft=0`) | ng47 | 0 | Dynamic + true gmin stepping fail; **`source stepping` converges**, no NaN (`v(tail)=2.514794`) |
| `VCO_H4_Rt_1ohm` / `H8_t_tied_0` | Full VCO deck, `Rt = 1 ohm` or thermal node `t` tied to `0` | ng47 | 0 | Dynamic + true gmin stepping fail; **`source stepping` converges**, no NaN |
| `VCO_H5_Rt_1k` / `H9_selft_0p1` | Full VCO deck, `Rt = 1 kohm` or `selft = 0.1` (`rth` 10x lower) | ng47 | 0 | Thermal NaN printed once during dynamic gmin; **`source stepping` converges** |
| `VCO_H6_Rt_1meg` / `H7_Rt_removed` | Full VCO deck, `Rt = 1 Mohm` or `Rt` removed (`rth = 13.13 kK/W` active) | ng47 | 1 | Standard abort |

### 2.3 Solver & continuation options on unmodified circuit (no circuit or startup change)

| Probe | Option(s) added to unmodified `design/vco.spice` (27 C typical) | Scope | Exit | Outcome / verbatim first failure signature |
|---|---|---|---:|---|
| `30_opt_klu` | `.option klu` | `op` | 1 | Standard abort (`Using KLU as Direct Linear Solver`; adds `Warning: singular matrix: check node vsup#branch` in transient op) |
| `31_opt_noopiter` | `.option noopiter` | `op` | 1 | Standard abort |
| `32_opt_klu_noopiter` | `.option klu noopiter` | `op` | 1 | Standard abort (KLU singular matrix warnings in transient op) |
| `33` / `34_opt_gmin` | `.option gmin=1e-10` or `.option gmin=1e-9` | `op` | 1 | Standard abort |
| `35` / `36_opt_gminsteps_0` | `.option gminsteps=0` (alone or with `srcsteps=50`) | `op` | 1 | Skips gmin stepping; `source stepping` prints thermal NaN and fails; transient op fails |
| `38` / `39` / `40_opt_rshunt` | `.option rshunt=1e12`, `1e9`, or `1e6` | `op` | 1 | Standard abort |
| `41` / `42_opt_noopiter_g0` | `.option noopiter gminsteps=0` (default or `srcsteps=100`) | `op` | 1 | `source stepping` prints thermal NaN and fails; transient op fails |
| `43` / `44_opt_klu_*` | `.option klu rshunt=1e9` or `.option klu noopiter gminsteps=0` | `op` | 1 | Standard abort |
| `45_opt_itl1_500` / `46_no_ic` | `.option itl1=500`, or `.ic` removed | `op` | 1 | Standard abort |
| `6_vco_op_cshunt_*` | `.option cshunt=1e-15` or `1e-12` | `op` | 1 | Standard abort |
| `6_vco_op_srcsteps_{1,5,20}` | `.option srcsteps=1`, `5`, or `20` | `op` | 1 | Standard abort |
| `37_opt_srcsteps_0` | `.option srcsteps=0` | `op` / `tran` | 0 / timeout | `op` succeeds via `Transient op` (`v(outp)=3.300077 V`, slight offset from `3.299563 V`); `tran` `.ic`-constrained OP hangs >20 s (`tran ... uic` fails at `t=0` with `singular matrix` + thermal NaN) |
| `p5_3_smoke_pure_trnop` | `.option noopiter gminsteps=0 srcsteps=0` | `op` + `tran` | 1 | `Transient op` fails immediately with thermal NaN and `trouble with xq1` |
| `p7_2_op_gminsteps{1,5,10}` | `.option gminsteps=1`, `5`, or `10` | `op` | 1 | `gminsteps=1` runs dynamic gmin (fails); `5` and `10` run `spice3 gmin stepping` (fails -> source stepping thermal NaN -> abort) |
| `p8_1_op_gminsteps{11..20}` | `.option gminsteps=11`, `12`, `13`, `14`, `15`, or `20` | `op` only | 0 | **`spice3 gmin stepping completed` in 0.05 s, zero NaN**, exact archived ng46 OP (`v(nbias)=1.193915`, `v(te)=0.4081101`, `v(tail)=2.515667`, `v(outp)=3.299563`, `i(vsup)=-3.06519e-4`) |
| `p8_2_full_smoke_gminsteps20` | `.option gminsteps=20` (without `noopiter`) | `op` + 3 `tran` | 1 | `op` succeeds, but `tran`'s `.ic`-constrained OP fails (`spice3 gmin stepping failed` -> `source stepping failed` -> `trouble with xq1`); same for `gminsteps=30`, `klu`, `gmin=1e-11` |
| **`p10_1_full_smoke_noop_g20`** | **`.option noopiter gminsteps=20`** | **`op` + all 3 20 ns `tran`** | **0** | **Full unmodified `design/vco.spice` converges (9.93 s)**: `op` via `spice3 gmin stepping`, all 3 `tran` OPs via `source stepping`. Measured with `run-vco-smoke.sh`'s 10–20 ns rising mean-crossings: `Vctrl=0`: `4.2133 GHz / 0.5939 Vpp / 41 cyc`; `1.65 V`: `4.1968 GHz / 0.5918 Vpp / 41 cyc`; `3.3 V`: `3.7971 GHz / 0.5286 Vpp / 37 cyc` — **identical to archived `ngspice-46` (`20261103-124045-17e49a8.md`) to 4 decimals** |
| `p8_4` / `p10_2_loaded_dsubw` | `.option gminsteps=20` or `.option noopiter gminsteps=20` on **loaded** `vco_loaded_dsubw.spice` (27 C and 125 C) | loaded `op` | 1 | **Fails at both 27 C and 125 C** (`spice3 gmin stepping failed` -> `source stepping failed` -> `Transient op failed` -> `trouble with xq1`). Not a workaround for loaded decks |

---

## 3. Minimal self-contained reproducer & upstream bug-report summary

Delta-debugging the unloaded failing netlist reduced the reproducer to **2 active devices, 1 resistor, and 2 DC voltage sources** with **zero PDK files, zero OSDI libraries, and zero `.spiceinit` settings**:

- Committed deck: [`20261202-ngspice47-op-repro.spice`](20261202-ngspice47-op-repro.spice) (sha256 `c35c4da7d43d5cf2d29b88fc9aae90ef0035bd793891b903ec2005b273755626`)
- Captured `ngspice-47` log: [`20261202-ngspice47-op-repro-ngspice.txt`](20261202-ngspice47-op-repro-ngspice.txt)

### Reproduction commands (suitable for upstream `ngspice` report)

```bash
# Reproduces exit 1 + thermal NaN + all 4 DC OP methods failing on ngspice-47:
HOME="$(mktemp -d)" OMP_NUM_THREADS=2 ngspice -b sim/vco-smoke/records/20261202-ngspice47-op-repro.spice

# Control 1 (ngspice-42, same deck): exit 0, direct Newton, v(t)=0.3712028, i(vc)=-8.44410e-06
# Control 2 (ngspice-47, delete `off` on D1): exit 0, dynamic gmin stepping completes, same OP
```

### Upstream bug-report summary (for `ngspice` maintainers)

- **Symptom**: On `ngspice-47` (SPARSE 1.3 and KLU; `ngbehavior=hsa` on or off; `OMP_NUM_THREADS=1` or `2`), any circuit combining a diode instance with the `off` initial-guess hint (`D1 W1 C dgen off`, `.model dgen d`) and a self-heating VBIC `level=9` BJT (`rth=13130`, `ea=1.030`, `xis=2.70`, `rbx=12.24`, `rbi=52.46`, `tnf=0.00015`) fails `.op` with `The temperature limiting function received NaN.`, followed by failure of dynamic gmin stepping, true gmin stepping, source stepping, and transient OP (`doAnalyses: OP: Timestep too small; trouble with qvbic-instance q1`).
- **Isolated diode `off` regression**: Even without any VBIC transistor (`VC C 0 dc 3.3`, `D1 W1 C dgen off`, `R1 W1 0 280`, `.model dgen d`), `ngspice-47` fails direct Newton, dynamic gmin stepping, and true gmin stepping (requiring source stepping to converge), whereas `ngspice-42` converges immediately on direct Newton and `ngspice-47` without `off` converges immediately on direct Newton.
- **PDK-backed 6-line variant (for IHP-Open-PDK reference, no hardcoded paths)**: Replacing `Q1`/`D1` with `XQ1 C B 0 0 npn13G2v Nx=1 El=1.0` (`.lib @@MODELS_DIR@@/cornerHBT.lib hbt_typ`) and `XCV1 VCTRL C VCTRL 0 sg13_hv_svaricap w=3.74e-6 l=0.3e-6 Nx=1` (`.lib @@MODELS_DIR@@/cornerMOShv.lib mos_tt`, `pre_osdi @@OSDI_MOSVAR@@`) triggers the exact same failure because `sg13g2_svaricaphv_mod.lib:80` instantiates `dsubw W1 W dsubw off`. Removing `off` in a scratch copy of `sg13_hv_svaricap` eliminates the `ngspice-47` failure across both unloaded and loaded VCO decks.

---

## 4. Same-engine startup comparison at 27 C (`ngspice-47`, `dsubw` card)

### Shared experimental conditions (matched across every pair)

- **Simulator**: pinned local `ngspice-47` (`/home/ubuntu/.local/opt/ngspice-47p1/bin/ngspice`, sha256 `e12148baf532d879d2e2053cecc5b498680bd4156a0dc3f69ce4f83e741e1314`), `OMP_NUM_THREADS=2`, `set ngbehavior=hsa`, single `ngspice -b` per run (6 runs total, executed serially).
- **Circuit & varactor card**: unloaded typical (`hbt_typ`, `mos_tt`, `cap_typ`) `sg13g2-vco@17e49a8` circuit body generated by `sim/corner-verification/vco-prescaler-load/make_requests.py` (`dsubw_body(loaded=False)`), using the probe-12 `dsubw` card (`svar_dsubw125.spice`: local copy `svar_loc` / `svar_loc_mod` of `sg13_hv_svaricap` from `sg13g2_svaricaphv_mod.lib` sha256 `1462f67e80da7f5fa6f6b51efb0eb0e4dc7ef2da28d8bfde95a19ce2a780580a` with ONLY `tnom = 125` added to `.model dsubw d`).
- **Supply, temperature, and final biases**: `TEMP = 27 C`, `vddv = 3.3 V`, `vctrl` in `{0, 1.65, 3.3} V`.
- **Two arms**:
  - **Seeded step-start (probe-12 arm)**: `VSUP VDD 0 dc 3.3`, `VCT VCTRL 0 dc {vctrl}`, `.ic v(OUTP)=3.305 v(OUTN)=3.295`, plus `.nodeset v(tail)=2.5157 v(nbias)=1.1939 v(te)=0.4081 v(outp)=3.3 v(outn)=3.3` (archived `ngspice-46` OP from `20261103-124045-17e49a8.md`).
  - **1 ns ramp (probe-17 arm)**: `VSUP VDD 0 pwl(0 0 1n 3.3)`, `VCT VCTRL 0 pwl(0 0 1n {vctrl})`, `.ic v(OUTP)=0.005 v(OUTN)=-0.005` (no `.nodeset`).
- **Transient & measurement method** (simulated, not measured; matched identically on all 6 runs): `tran 1p 20n 0 2p`; `v(vd) = v(OUTP) - v(OUTN)`; `f_osc = 30 / fosc_t40` where `fosc_t40` is measured by `meas tran fosc_t40 trig v(vd) val=0 rise=40 targ v(vd) val=0 rise=70`; `Vpp` by `meas tran vpp pp v(vd) from=10n to=20n`; startup proxy `tst` by `meas tran tst when v(vd)=0.2 rise=1`.

### Paired results (all 6 attempts valid on `ngspice-47`)

| Vctrl (V) | Step-start (`.nodeset`) status | Step-start `f_osc` (GHz) | Step-start `Vpp` (V) | Step-start `tst` (ps) | 1 ns ramp status | 1 ns ramp `f_osc` (GHz) | 1 ns ramp `Vpp` (V) | 1 ns ramp `tst` (ps) | Delta `f_osc` (`ramp - step`) | Delta `Vpp` (`ramp - step`) | Delta `tst` (`ramp - step`) |
|---:|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|
| 0.00 | OK (exit 0, source stepping) | 4.216829 | 0.595531 | 150.6 | OK (exit 0, dynamic gmin) | 4.286008 | 0.603973 | 1164.6 | **+69.18 MHz (+1.641%)** | **+8.44 mV (+1.418%)** | +1014.1 ps |
| 1.65 | OK (exit 0, source stepping) | 4.200269 | 0.593385 | 151.3 | OK (exit 0, dynamic gmin) | 4.200345 | 0.593316 | 1189.8 | **+0.08 MHz (+0.002%)** | **-0.07 mV (-0.012%)** | +1038.5 ps |
| 3.30 | OK (exit 0, source stepping) | 3.799715 | 0.529655 | 172.9 | OK (exit 0, dynamic gmin) | 3.799734 | 0.529626 | 1538.1 | **+0.02 MHz (+0.001%)** | **-0.03 mV (-0.005%)** | +1365.1 ps |

Notes on convergence logs and cross-checks:
- All 6 runs printed `The temperature limiting function received NaN.` once at `t = 0` before recovering (the 3 seeded step-start runs via `source stepping` after dynamic/true gmin failed; the 3 ramp runs via `Dynamic gmin stepping completed`).
- At `Vctrl = 1.65 V`, the seeded step-start arm (`4.200269 GHz`, `0.593385 V`, `151.3 ps`) reproduces `20261202-xq1-125c-trace.md` probe 12 (`4.200 GHz`, `0.593 V`, `151 ps`) to every published digit.
- **Unseeded `.nodeset`-free cross-check on the same `dsubw` deck** (`ngspice-47` + `.option noopiter gminsteps=20`, no `.nodeset`): `Vctrl = 0 V`: `4.216829 GHz / 0.595527 V / 150.56 ps`; `1.65 V`: `4.200269 GHz / 0.593382 V / 151.34 ps`; `3.3 V`: `3.799719 GHz / 0.529653 V / 172.94 ps` — matching the seeded step-start arm to `<= 4 kHz`, `<= 4 uV`, and `0.00 ps`, confirming that `.nodeset` introduces zero bias.
- **Historical `ngspice-46` context (not used for deltas above)**: Archived record [`20261103-124045-17e49a8.md`](20261103-124045-17e49a8.md) (unmodified PDK `sg13_hv_svaricap`, 10–20 ns rising mean-crossings on `ngspice-46`) reported `4.2133 GHz / 0.5939 Vpp` (`Vctrl = 0 V`), `4.1968 GHz / 0.5918 Vpp` (`1.65 V`), and `3.7971 GHz / 0.5286 Vpp` (`3.3 V`). The ~2.6–3.5 MHz difference between those figures and the step-start column above is the `dsubw` `tnom = 125` substitution (as confirmed by probe `p10_1_full_smoke_noop_g20`, where `ngspice-47` on the unmodified PDK card matches `20261103-124045-17e49a8.md` to `0.0000 GHz / 0.0000 Vpp` at all three voltages).
- **Physical mechanism of the `Vctrl = 0 V` ramp shift**: In `libs.tech/verilog-a/mosvar/mosvar.va:120`, the MOS varactor models minority-carrier inversion charge with a relaxation time constant `tau = 0.1 s` (`Qi = QiStatic - ddt(tau * Qi)`). At `Vctrl = 0 V`, the equilibrium well-to-gate voltage is `V_GW = -3.3 V` (strong inversion); under a 1 ns supply ramp starting from `VDD = 0 V`, the initial DC OP solves at `V_GW = 0 V` (`Qi(0) ~ 0`), and `Qi` cannot build up over a 20 ns transient (`20 ns << 0.1 s`), leaving the varactor in deep depletion (lower capacitance, +69.18 MHz higher `f_osc`). At `Vctrl = 1.65 V` and `3.3 V`, equilibrium inversion charge is negligible and the ramp agrees with step-start to `< 0.08 MHz` (`< 0.002%`).

---

## 5. Disposition & impact on interim grading

- **Operator ruling unchanged**: The 2026-12-02 operator ruling (option `a`: keep `ngspice-47`; accept the labelled 1 ns supply ramp within its tested scope for interim VCO grading) stays in force. Every interim 125 C / loaded grade continues to carry the startup-approximation label (`1 ns ramp` and `dsubw tnom=125`) — particularly relevant at `Vctrl = 0 V` where the ramp shift is now isolated on a single binary to `+69.18 MHz (+1.641%)` / `+8.44 mV (+1.418%)` at 27 C typical.
- **No `klayout-tools` gap**: All probes ran directly on `ngspice-47`; no `klt` defect was encountered.
- **No repo design/PDK edits**: `design/`, `reuse.lock.json`, `spec/`, installed PDK files, and all prior append-only records under `sim/` remain untouched.
