# sg13g2-vco pin `bbed39f` on the pinned `ngspice-47`: the smoke bench with its DC-OP workaround — 2026-12-21

**This is a hand-written note, not a `scripts/run-vco-smoke.sh` record.** The script's own record for
this pin is [`20261221-100810-bbed39f.md`](20261221-100810-bbed39f.md): `DOES NOT OSCILLATE / run
failed`, exit status 1, the same `ngspice-47` step-start operating-point failure as
[`20261018-024845-17e49a8.md`](20261018-024845-17e49a8.md) (dynamic gmin, true gmin and source
stepping all fail, `trouble with xq1`), which is the regression
[`20261202-ngspice47-op-investigation.md`](20261202-ngspice47-op-investigation.md) isolates to the
simulator (issue #567), not to the deck. No `ngspice-46` binary is installed on this host class.
Written for #670, the pin bump `17e49a8` -> `bbed39f`; it re-grades nothing and is not a noise result.

## What was run

The bench of `scripts/run-vco-smoke.sh`, rendered the way the script renders it, plus the one
`.option` line that investigation found for `ngspice-47`:

- **VCO**: `2AMLogic/sg13g2-vco@bbed39febdbf36854b7246c527c8da043912d09b` (`reuse.lock.json`, every
  file sha256-verified). `design/vco.spice` sha256 `090983d6ee9e901a40e3d51bfb01f45742425d6190c3724da13ef4d18be49404`
  and `sim/inductor-model/sg13g2_inductor_em.spice` sha256 `6f24f9857ab7810c91bda5f6307e78f1dfcbe2afd750bb023e28156ded06d6a0`:
  both byte-identical to the `17e49a8` pin, so this is the same netlist the two earlier records ran.
- **Deck**: fetched `design/vco.spice`, placeholder substitution only (`@@MODELS_DIR@@`,
  `@@IND_MODEL@@`, `@@OSDI_MOSVAR@@`), then `.option noopiter gminsteps=20` inserted on the line
  before `VSUP`. That is the only difference from the script's deck.
- **PDK**: IHP-Open-PDK v0.3.0 at `/home/ubuntu/share/pdk`, model libraries hash-checked against
  `sim/pins.json`; typical corner (`hbt_typ`, `mos_tt`, `cap_typ`), 27 C, VDD 3.3 V.
- **OSDI**: `mosvar.osdi` compiled by the script's own run from the PDK's `mosvar.va` (sha256
  `146eec0c2a9c3c437c53109f8ec42af68f75bd9d341e79797d2feda0340a19f6` as pinned), output sha256
  `25e64a374ab523dbfeb7ffed75dcb8b086ee10f06120a9074bd68b92d7b0fb41` (the value `sim/pins.json` records
  for the compiled library).
- **Simulator**: `ngspice-47` (`/home/ubuntu/.local/opt/ngspice-47p1/bin/ngspice`, the binary
  `sim/pins.json` names), single local `ngspice -b`, `OMP_NUM_THREADS=2`, scratch `.spiceinit` =
  `set ngbehavior=hsa`, exit status 0.
- **Method**: the deck's own `.control` block, `tran 1p 20n 0 2p` at Vctrl = 0, 1.65, 3.3 V; frequency
  = (rising mean-crossings of v(OUTP) - v(OUTN) - 1) / span between first and last crossing over the
  10-20 ns window, amplitude = peak-to-peak of the same voltage over the same window -- the script's
  `measure()`, copied unchanged.
- **Host**: `loom-crew-3`, 2026-12-21T10:08Z.

## Result: same band as the `17e49a8` records

| Vctrl (V) | f_osc (GHz) | Vpp diff (V) | cycles | `20261103-124045-17e49a8.md` (`ngspice-46`) |
|---|---|---|---|---|
| 0 | 4.2133 | 0.5939 | 41 | 4.2133 / 0.5939 / 41 |
| 1.65 | 4.1968 | 0.5918 | 41 | 4.1968 / 0.5918 / 41 |
| 3.3 | 3.7971 | 0.5286 | 37 | 3.7971 / 0.5286 / 37 |

Identical at all four published decimals to the oscillating `17e49a8` record, and to the
investigation's `p10_1_full_smoke_noop_g20` arm on the old pin. The operating point converged through
`spice3 gmin stepping`; each transient started through `source stepping`, as in that arm. As the
investigation already established, the pin bump moves no simulated frequency: the netlist bytes did
not change, and this run shows the pinned simulator returning the same numbers for them.

ngspice log: [`20261221-bbed39f-ngspice47-noopiter-ngspice.txt`](20261221-bbed39f-ngspice47-noopiter-ngspice.txt)

## What this note does not establish

- That `scripts/run-vco-smoke.sh` passes on the pinned simulator: it does not, with or without this
  pin, until its deck carries the workaround or the simulator regression is fixed (#567). The script
  is in item 9's attested testbench inventory, so changing it is not part of #670.
- Any PVT corner beyond typical, any loaded (VCO + prescaler) case, and any noise quantity: none was
  simulated here. The 3.80-4.21 GHz band is still below the 5.0 GHz target (G2), for the same reason
  as before the bump.
