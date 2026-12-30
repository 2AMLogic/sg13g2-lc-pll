# Work Log Archive — 2026-10

Sections moved byte-for-byte from [WORK_LOG.md](../WORK_LOG.md) by `loom-daemon work-docs archive`.

### 2026-10-30

- **Issue #19** (closed): PFD + charge-pump schematic (SG13G2 HV MOS) with a DC compliance / up-down mismatch testbench for spec row 7
- **PR #53**: feat: re-pin sg13g2-pll PFD to reset-parity fix and re-grade at 50 MHz
- **PR #23**: docs: record upstream PFD reset-parity issue and re-pin path

### 2026-10-29

- **Issue #33** (closed): T1 item 10 (repo hygiene): README reproduction steps, harness tests in CI, klt signoff --attest 10
- **PR #42**: ci: add harness workflow, reproduce-records README and item 10 attestation

### 2026-10-28

- **PR #50**: docs(measurements): add characterization report skeleton and item 8 inventory

### 2026-10-24

- **PR #6**: ci: grade T1 tier state with klt signoff against a committed verdict
- **Issue #4** (closed): Commit a T1 block manifest and a klt signoff CI job (T1 item 10)

### 2026-10-23

- **PR #27**: refactor: source shared lib-pdk.sh in the VCO smoke bench
- **PR #25**: feat: warn and record when ngspice differs from the pinned version
- **Issue #26** (closed): Consolidate run-vco-smoke.sh PDK/pin check into lib-pdk.sh (copy has drifted: no thread cap)
- **Issue #22** (closed): sim/pins.json ngspice pin says 47; CP/PFD records ran on ngspice-46
- **PR #21**: feat: charge-pump design sources, CP/PFD benches, and the PFD pin with its failed 50 MHz re-grade
- **PR #20**: feat(sim): method-L loop model and loop-filter sizing over Kvco and I_cp
- **Issue #18** (closed): Linear phase-domain loop model: size the type-II 3rd-order loop filter and grade f_c / PM over the Kvco and I_cp range (spec rows 5, 6, 8 method L)

### 2026-10-21

- **PR #14**: Bump Repo Skills 0.24.3 -> 0.24.7

### 2026-10-20

- **PR #11**: fix: wire package.json gate scripts to fetch-vco negative controls
- **Issue #10** (closed): Replace always-green stub check scripts in package.json with the repo's real checks
### 2026-10-18

- **PR #9**: feat: pin sg13g2-vco with hash-verified fetch and a smoke bench

### 2026-10-17

- **PR #7**: docs(spec): ratify LC-PLL target spec, VCO interface table and DR-001
- **PR #1**: chore(loom): Install Loom 0.19.1181
- **Issue #2** (closed): Draft and ratify the target spec
