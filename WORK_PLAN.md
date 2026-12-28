# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.
Direction lives in the hand-written roadmap: [`ROADMAP.md`](ROADMAP.md).

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-28T23:10:09Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#37**: T1 item 4 (LVS clean): klt lvs of the integrated layout vs the top netlist (npn13G2v recognized) *(held)*
- **#38**: T1 item 11 (power delivery): klt erc supply spec for the section-5 supply branches *(held)*
- **#39**: T1 item 5 (corner verification): klt sim envelopes over C-grid for every target row *(held)*
- **#41**: T1 item 7 (post-layout): klt pex delta report for the integrated loop *(held)*
- **#48**: T1 item 8 (characterization): per-row characterization report over the DR-001 rows, attested with klt signoff --attest 8 *(held)*
- **#86**: Item 5 remainder (gated): C-grid envelopes for rows 1, 8, 9, 10 and row 7 upper edge *(held)*
- **#731**: scripts/run-loop-power.sh does not converge on the #97 divider: restore the documented nominal row-11 bench

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#88**: G6: measure transient-noise cost versus run length for method T
- **#731**: scripts/run-loop-power.sh does not converge on the #97 divider: restore the documented nominal row-11 bench

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#738**: chore(loom): resync installed Loom to v0.20.199

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

_None._

## Proposed

Issues carrying `loom:curated`.

- **#37**: T1 item 4 (LVS clean): klt lvs of the integrated layout vs the top netlist (npn13G2v recognized) *(curated)* *(held)*
- **#39**: T1 item 5 (corner verification): klt sim envelopes over C-grid for every target row *(curated)* *(held)*
- **#48**: T1 item 8 (characterization): per-row characterization report over the DR-001 rows, attested with klt signoff --attest 8 *(curated)* *(held)*
- **#88**: G6: measure transient-noise cost versus run length for method T *(curated)*
- **#731**: scripts/run-loop-power.sh does not converge on the #97 divider: restore the documented nominal row-11 bench *(curated)*

## Proposed (Architect / Hermit)

- **#143**: Stop tracking 31 regenerable loop-power probe request JSONs (extends #106) *(hermit)* *(held)*
- **#435**: Remove archived /4/5 prescaler cells (div45_dm, div2_cml and its two sub-cells): unused since DR-005 *(hermit)* *(held)*
- **#734**: Remove empty rejection lists from channel and banded layout planners *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 7 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 2 |
| Held, no other bucket | 2 |
| PRs awaiting review | 1 |
| Approved PRs awaiting merge | 0 |
| Curated | 5 |
| Architect / Hermit proposals | 3 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
