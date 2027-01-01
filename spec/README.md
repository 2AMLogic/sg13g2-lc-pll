# spec

- [`target-spec.md`](target-spec.md): the ratified target specification
  (targets, none measured), including the `sg13g2-vco` interface table.
- [`decision-records/`](decision-records/): one record per spec decision.
  `DR-001` ratifies the target spec. Records are append-only: a changed row
  needs a superseding record.
  `DR-002` resolves gate G3 (second-stage flavour: HBT CML).
  `DR-003` proposes the row 11 loop-power fallback (<= 30 mW); proposed, not ratified.
  `DR-005` supersedes row 4's prescaler arrangement with a div-2/3 first stage plus
  a fixed div-4 (P = 8/9), restoring contiguous N; proposed, not ratified.
  `DR-006` states the clock-output interface (row 15: swing and load) as not met; proposed,
  not ratified.
  `DR-007` states the reference phase-noise requirement (R-REF-1), splits DR-001's
  in-band share three ways, and defines method N (charge pump only); proposed.
  `DR-008` drops the vendored design-evidence tier checklist and the `--tiers-doc`
  override; the pinned `klt` selects it (operator ruling of 2026-11-23 on #223).
  `DR-009` puts the adopted `lock_detector`'s pull-up body on `VSS` as a recorded local
  divergence from the `sg13g2-pll` pin (sizing unchanged); proposed.
  `DR-010` proposes a row 11 loop-power limit of <= 45 mW at the worst C-grid point, after
  the C-grid envelope showed DR-003's 30 mW is exceeded at 3.63 V; proposed, not ratified.
  This index lists only records on `main`. A `DR-NNN` number is claimed by the PR
  that proposes it, so the next free number is read off `main` plus the open PRs,
  not cached here.
