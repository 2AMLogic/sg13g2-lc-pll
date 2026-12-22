# sim/vco-smoke

Toolchain and pin check for the consumed `sg13g2-vco` (see `reuse.lock.json`).
Not a loop result, not a re-grade of the VCO, no noise number.

```bash
scripts/run-vco-smoke.sh        # fetch + verify, render deck, ONE local ngspice, write a record
scripts/test-fetch-vco.sh       # negative controls for the fetch/verify path
```

Prerequisites: `jq`, `curl` or `gh`, an `ihp-sg13g2` install (`PDK_ROOT`) whose
model libraries match `sim/pins.json`, `openvaf-r` (`OPENVAF_R`, plus
`OPENVAF_LD_LIBRARY_PATH` if libLLVM.so.21 is not system-installed), and an
ngspice that loads OSDI v0.4 (`NGSPICE`, ngspice >= 46; ngspice-42 cannot).

- The wrdata output is read as `vco_tran_<v>.data` or, if absent, `vco_tran_<v>`
  (ngspice-46 writes no suffix); a run with neither file reads `NA NA 0` and fails.
- `records/` — dated, append-only. A failed run is recorded too.
  - [`records/20261202-ngspice47-op-investigation.md`](records/20261202-ngspice47-op-investigation.md) — root-cause investigation of the `ngspice-47` step-start DC OP failure (issue #567), single-variable ablation and solver-option matrix, and same-engine 27 °C ramp-vs-step-start isolation.
  - [`records/20261202-ngspice47-op-repro.spice`](records/20261202-ngspice47-op-repro.spice) / [`records/20261202-ngspice47-op-repro-ngspice.txt`](records/20261202-ngspice47-op-repro-ngspice.txt) — minimal self-contained `ngspice-47` DC OP failure reproducer (zero PDK/OSDI dependencies) and its captured `ngspice-47` log.
  - [`records/20261221-100810-bbed39f.md`](records/20261221-100810-bbed39f.md) — the script's record for the `bbed39f` pin (#670): run failed on the pinned `ngspice-47` with the #567 signature, as on `17e49a8` on 2026-10-18.
  - [`records/20261221-bbed39f-ngspice47-noopiter.md`](records/20261221-bbed39f-ngspice47-noopiter.md) — hand-written note, not a script record: the same bench with `.option noopiter gminsteps=20` on the pinned simulator returns the `ngspice-46` band of the `17e49a8` record at every Vctrl (same netlist bytes).
- `negative-control-*.txt` — output of `scripts/test-fetch-vco.sh` (tampered
  byte, short commit, ref instead of SHA, wrong mode, wrong sha256, file
  missing at the pinned commit are all refused).

## Operator ruling in force (2026-12-02, issue #567)

Under the 2026-12-02 operator ruling (option `a`, attended `/fleet:decide` round
`20261201-r23`, question `r23-lcpll567`), this repo keeps `ngspice` 47
(`sim/pins.json`) and accepts the labelled 1 ns supply ramp within its tested
scope for interim VCO grading, carrying the startup approximation (`1 ns ramp`
and the `dsubw` `tnom = 125` substitution at 125 °C) on the face of each interim
grade.

The committed reproducer fails on `ngspice-47` with the VBIC collector at 3.3 V,
base at 0.7 V, and the diode’s 280 Ω return to ground. The thermal NaN warning
precedes dynamic gmin. Dynamic gmin, true gmin, source stepping and transient OP
then fail. Returning the resistor to the collector retains the diode `off` hint
and self-heating VBIC. The same warning appears and dynamic gmin converges.

On the unloaded 27 °C circuit, the 1 ns ramp gave +69.179 MHz and +8.442 mV
relative to seeded step-start at `Vctrl = 0 V` on the same 47 binary. The
frequency differences at 1.65 V and 3.3 V were +0.076 MHz and +0.019 MHz.
The solver option `.option noopiter gminsteps=20` recovered the unloaded smoke
deck. The loaded VCO+prescaler still failed at 27 °C and 125 °C.
[Investigation and paired results](records/20261202-ngspice47-op-investigation.md)

The fetched template is hashed; the substituted deck is a build product and is
not. Besides the four files the lock names for the VCO, it pins the EM-fitted
inductor model (`sim/inductor-model/sg13g2_inductor_em.spice`), because the
template cannot be elaborated without it. The bench runs one corner, so it
stays a local `ngspice -b` rather than a `klt sim` grid (`klt sim` cannot
express an OSDI deck: klayout-tools#2511).
