# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.
Direction lives in the hand-written roadmap: [`ROADMAP.md`](ROADMAP.md).

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-02T19:38:56Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#207**: docs(spec): add clock-output interface row 15 and DR-006, stated as not met *(held: champion ratification hold)*
- **#522**: fix(divider): decode the terminal count from q0n and cut the M/A counter paths to two gates *(held: champion ratification hold)*
- **#566**: chore(loom): resync installed Loom to v0.20.70 *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#149**: Divider speed decks use PSP RF models but never load psp103_nqs.osdi (attest 9 fails on a clean host) *(held)*

## Important

`loom:important`; taken before unlabelled work.

- **#37**: T1 item 4 (LVS clean): klt lvs of the integrated layout vs the top netlist (npn13G2v recognized) *(held)*
- **#38**: T1 item 11 (power delivery): klt erc supply spec for the section-5 supply branches *(held)*
- **#39**: T1 item 5 (corner verification): klt sim envelopes over C-grid for every target row *(held)*
- **#41**: T1 item 7 (post-layout): klt pex delta report for the integrated loop *(held)*
- **#48**: T1 item 8 (characterization): per-row characterization report over the DR-001 rows, attested with klt signoff --attest 8 *(held)*
- **#86**: Item 5 remainder (gated): C-grid envelopes for rows 1, 8, 9, 10 and row 7 upper edge *(held)*
- **#97**: Divider/prescaler stops dividing at 3.630 V and 125 C corners (row 11 C-grid) *(held)*
- **#199**: Divider M-counter terminal-count path fails setup at 125C (7 of 54 corner units)
- **#242**: Enforce the item-9 attest check in CI once testbenches.attest.json comes from a real cold start *(held)*
- **#277**: README status line and ladder position contradict the signoff record (still says "Nothing is designed or simulated yet") *(held)*
- **#350**: layout: nothing asserts the per-cell routing record, so a routed cell regressing to partial lands green (plus dead chain_links helper)
- **#521**: Divider counters: two-gate next-state paths miss setup at SLOW/125C 687.5 MHz; acounter D1 fall misses on 7 -> 6 at TYP/125C 687.5 MHz (A = 7) *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#350**: layout: nothing asserts the per-cell routing record, so a routed cell regressing to partial lands green (plus dead chain_links helper)
- **#580**: Remove repeated full-series crossing scans from PFD pulse_intervals
- **#582**: Remove the pnpm prerequisite from npm check aliases

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#88**: G6: measure transient-noise cost versus run length for method T
- **#199**: Divider M-counter terminal-count path fails setup at 125C (7 of 54 corner units)
- **#206**: spec: state clock output swing and load for a downstream TX mux
- **#343**: layout: route the charge-pump and loop-filter cells and LVS each against its own subcircuit (first slice of intra-cell routing for item 4)
- **#567**: ngspice-47 (the pin) cannot solve the pinned VCO's operating point: VBIC self-heating thermal NaN at every temperature; the fleet now runs 47
- **#575**: Reuse parsed pump-noise reports across batch corner conversions
- **#583**: Remove repeated full-series scans and unguarded CLI execution from scripts/divider_speed_counts.py

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#207**: docs(spec): add clock-output interface row 15 and DR-006, stated as not met — closes #206 *(held: champion ratification hold)*
- **#522**: fix(divider): decode the terminal count from q0n and cut the M/A counter paths to two gates *(held: champion ratification hold)*
- **#566**: chore(loom): resync installed Loom to v0.20.70 *(held: champion merge-risk hold)*

## Proposed

Issues carrying `loom:curated`.

- **#37**: T1 item 4 (LVS clean): klt lvs of the integrated layout vs the top netlist (npn13G2v recognized) *(curated)* *(held)*
- **#39**: T1 item 5 (corner verification): klt sim envelopes over C-grid for every target row *(curated)* *(held)*
- **#48**: T1 item 8 (characterization): per-row characterization report over the DR-001 rows, attested with klt signoff --attest 8 *(curated)* *(held)*
- **#88**: G6: measure transient-noise cost versus run length for method T *(curated)*
- **#97**: Divider/prescaler stops dividing at 3.630 V and 125 C corners (row 11 C-grid) *(curated)* *(held)*
- **#149**: Divider speed decks use PSP RF models but never load psp103_nqs.osdi (attest 9 fails on a clean host) *(curated)* *(held)*
- **#178**: Stale sim/prescaler-g3: drives the old /4-/5 stage, not the merged /8-/9 prescaler *(curated)* *(held)*
- **#199**: Divider M-counter terminal-count path fails setup at 125C (7 of 54 corner units) *(curated)*
- **#206**: spec: state clock output swing and load for a downstream TX mux *(curated)*
- **#237**: Retire the stale smoke-record clause in sim/testbench-inventory.json (needs a re-attestation #228 could not run locally) *(curated)* *(held)*
- **#277**: README status line and ladder position contradict the signoff record (still says "Nothing is designed or simulated yet") *(curated)* *(held)*
- **#343**: layout: route the charge-pump and loop-filter cells and LVS each against its own subcircuit (first slice of intra-cell routing for item 4) *(curated)*
- **#461**: Re-stamp layout/provenance.json inputs.gen_integrated.sha256 on a PDK host *(curated)* *(held)*
- **#567**: ngspice-47 (the pin) cannot solve the pinned VCO's operating point: VBIC self-heating thermal NaN at every temperature; the fleet now runs 47 *(curated)*
- **#575**: Reuse parsed pump-noise reports across batch corner conversions *(curated)*

## Proposed (Architect / Hermit)

- **#143**: Stop tracking 19 regenerable loop-power probe request JSONs (extends #106) *(hermit)* *(held)*
- **#146**: Consolidate crossing-probe boilerplate across 11 loop-power make_*_97 generators *(hermit)* *(held)*
- **#435**: Remove archived /4/5 prescaler cells (div45_dm, div2_cml and its two sub-cells): unused since DR-005 *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 3 |
| Very important | 1 |
| Important | 12 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 3 |
| In Progress (`loom:building`) | 7 |
| Held, no other bucket | 5 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 3 |
| Curated | 15 |
| Architect / Hermit proposals | 3 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
