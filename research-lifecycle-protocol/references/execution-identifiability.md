# R8/R9 execution identifiability and bounded diagnosis

This contract extends existing experiments, assurance and repairs. It adds no R
stage, collection, scientific score or R10/R14 enum. Failure Memory remains the
stop-rule authority; Evidence Outcome remains the result/transaction authority.
The schemas in [../schemas](../schemas/preflight-protocol.schema.json) and
[protocol template](../templates/preflight-protocol.template.json) define the
machine carriers. Incomplete designs may be stored while planned. They cannot run.

## PEIG: design before permission

R7 records relevant attacks in assurance with `id`, `target`, `severity` (critical,
high, medium, low), `risk_type` and `kill_condition`. High/critical scientific
uncertainties with `target` and `risk_type` are also part of the inventory. R8
stores `experiments[].execution_protocol`; R9 consumes it. Formal permissions
cover X3/X4/X5 and targeted X6, including central claims. Exploration, X1 sanity
and X2 calibration use bounded diagnostic permission and never confirm a claim.
Stage X2 still has an empty claim_targeted. Pilot never retroactively becomes X3.

The protocol binds target claims, existing competing hypotheses, all affected R7
attack IDs, experimental arms, comparisons, training freedom/capacity, compute,
intervention definition/frozen dose/observable manipulation check, optimizer/LR/
schedule/batch/steps/tuning budget/diagnostics, splits/seeds/metrics/minimum meaningful
effect/statistics, and four outcome criteria with decisions. It includes stop,
failure and redesign conditions. Criteria are prospective. The independent
scientific review binds the actual design digest; PASS/UNKNOWN/FAIL judgments
are distinct from syntactic completeness.
Risk inventory includes the exact target, all of its ancestors and all competing
hypotheses. Narrowing to a child claim does not drop either child-specific or
inherited attacks. R10 diagnosis requirements also follow claim ancestry.

Each risk has exactly one disposition:

- `DESIGN_CONTROL`: an existing comparison directly fixes the relevant variables;
- `DISCRIMINATING_CONTROL`: a real comparison predicts different observations
  under competing hypotheses and maps them to different research decisions;
- `SCOPE_LIMIT`: explicit limited claim scope, exclusions and source R10 repair;
- `UNIDENTIFIABLE`: named owner and finite HOLD or exploratory study.

A control ID alone is insufficient. The gate resolves its arms, checks actual
values for every claimed controlled variable and differing contrast variable,
checks capacity/training freedom/compute/tuning symmetry, and requires distinct
hypothesis predictions and decision branches. Scope limits must already exist in
claim.scope and a NARROW_SCOPE repair. They do not erase Failure Memory. Capacity
risk requires a matched capacity comparison; intervention risk requires an
observable, frozen dose definition. Human review checks whether these quantities
and predictions scientifically address the attack. The machine does not prove
causality from field names or review scores.

`PASS` allows only the frozen formal budget. `PILOT_ONLY` allows a prospectively
specified goal, measurement, decision branches, maximum runs/hours and stop
condition. `HOLD` denies affected validation. A pilot requires an execution
protocol even before its first run. No global freeze of independent exploration.
A scientific UNKNOWN gives a finite HOLD. Human exceptions name reviewer, reason,
scope, expiry and maximum hours; they authorize only a bounded exploratory pilot,
retain the failed/unknown checks, and never produce mechanical formal PASS.

## Finite gate and AALG

The route's execution ledger is scheduler telemetry, not evidence. Policy freezes
on its first operation. Defaults: at most 3 unsuccessful revisions in each of the separate formal and
diagnostic permission classes per
claim line/evidence snapshot; at most 2 equivalent diagnostic attempts; at most
1 pilot run and 2 GPU hours per claim line/evidence snapshot; receipts expire in
900 seconds. Lower or higher project limits must be configured before the first
operation. Rewriting cards, adding controls/documents, changing IDs/seeds or
narrowing prose does not reset these counters. A failing revision consumes one
attempt; passing a genuinely completed design can proceed without demanding any
new ablations. Once the formal revision limit is reached, HOLD/REDESIGN is terminal for
formal execution at that evidence snapshot. A separately bounded prospective pilot
remains available to obtain independent evidence. Targetless X1/X2 exploration
has separate design/mode budgets so calibration does not consume sanity permission. No auto-generated followup chain. Independent evidence
or a human-reviewed new mechanism protocol can reopen a diagnosis; it cannot
silently release a scientific stop rule.
Managed protocol stop signatures bind the scientific design; target overlap is
checked separately through claim/hypothesis ancestry. Renaming a hypothesis or
using a child claim cannot evade an unchanged-design stop rule. Legacy protocol
signatures keep their original semantics.

R10 `RUN_TEST`, `FIX_IMPLEMENTATION` and diagnostic `NARROW_SCOPE` actions attach
`repairs[].diagnostic_protocol`. Its schema is
[../schemas/diagnostic-protocol.schema.json](../schemas/diagnostic-protocol.schema.json).
It answers substantive difference, new observed evidence or testable premise,
competing predictions, decision branches and terminal fallback. Post-hoc proposals
are `exploratory`; confirmed hypotheses require independent observations from a
new identifying protocol, excluding hypothesis-generating evidence.

Equivalence uses stable claim ancestry/risk type bindings, a digest of source-bound
scientific evidence content (not its ID), and the actual scientific design
projection (arm/comparison labels and seed excluded). Narrative explanations,
uncertainty edits, reports, new experiment IDs and preregistration timestamps are
not evidence. An unchanged mechanism/design with no new evidence is equivalent.
Changing a free-text mechanism name is not a new mechanism: a changed hypothesis ID or structural-distance label does not reset the same
design. A distinct mechanism requires a new identifying design and a source-bound
independent scientific review, binding the hypothesis snapshot and protocol.

The ledger returns `STOP_DIAGNOSIS` with existing outcome `REDESIGN` and T8 routing
(R5.1 once, then R3/R6), or `PIVOT_RECOMMENDED` for an already stopped line. R14
still decides pivot/archive; R10 still owns claim changes. Negative results remain
negative; unverified causes remain unknown/uncertainty. Diagnostics cannot upgrade
them, rewrite original preregistration, or bypass check-plan.

## Supported execution boundary and receipts

There was no GPU launcher in this package before this interface. All Skill-managed
execution now goes through `scripts/experiment_execute.py` (`issue`, `run`,
`diagnose`, `scheduler-check`). Existing `evidence_outcome.py check-plan` also
checks PEIG when an execution_protocol is present. Legacy states remain readable,
but the launcher never certifies legacy experiments without a reviewed protocol.

A manifest binds argv, working directory, environment overrides, requested hours,
and exact file bytes for code/config/data_split/preregistration. Code entries must
include the executable when it is a local program; Python/module/remote launchers
must list every relevant implementation/config/dependency artifact. The command
and resource envelope must correspond to the reviewed protocol. Hashes bind the
listed bytes, not unlisted files or remote images. An optional `arm` field names
which arm of the protocol this dispatch runs; see the dispatch scope below.

`issue` produces a locally sealed, expiring, single-use receipt, stored in an
append-only hash-chained route ledger. It binds full state, protocol, preregistration,
manifest, code/config/split bytes, budget, PEIG verdict and engine source digests.
`run` locks the ledger, checks seal/registry/expiry/content and reruns all gates,
reserves the budget and consumes the receipt before invoking argv without a shell.
A preview (`run` without `--execute`) never starts its command and never consumes
the receipt. Concurrent launches
cannot reuse receipts. Failed commands still consume budget; elapsed time does not
refund a reservation. A forced CUDA_VISIBLE_DEVICES mask binds the listed GPUs. A timeout of requested
GPU-hours divided by device count enforces the local wall-clock envelope. Child
stdout/stderr go to a retained run log, keeping CLI receipts structured.
PEIG/AALG errors are structured JSON with nonzero exit codes (3 denied, 4 invalid
input). A *scientific* change to what a dispatch depends on requires a new receipt;
bookkeeping writes do not. Result collection binds the original execution protocol;
outcome application does not mint execution permission.

### Dispatch scope: a receipt licenses one dispatch

The precondition on `issue` is about the **dispatch**, not the **start**: a receipt
licenses one execution, not one experiment card. It requires that the experiment has
produced **no result yet** (empty `result`, no `result_at_state_version`, no
`outcome_analysis`, no `result_pending`) — not that `status == planned`.

`status` is operational telemetry, not a scientific state. A single experiment can
legitimately need several dispatches: a multi-arm benchmark dispatched arm by arm, a
replica on another machine, a run resumed after a crash (the last two under the human
envelope described below). Equating "started" with
"resulted" makes a seven-arm benchmark impossible to sign arm by arm. What must stay
impossible is **issuing after a result**: the report would then be fitted to the data
it is supposed to predict. An experiment that already has a result (`status`
`done`/`failed`, or any result field present) is refused with
`POST_EXECUTION_PREREGISTRATION` or `EXECUTION_FINISHED`.

Each dispatch is identified by **experiment + arm**. A manifest may carry an optional
`arm` naming an arm that actually exists in the frozen protocol; the identity is
`(experiment_id, arm)`. One identity can be consumed once: re-dispatching an arm that
already holds a consumed receipt reports `EXECUTION_ALREADY_DISPATCHED`. Arm-level and
experiment-level consumptions cannot be mixed on one experiment: a manifest is refused
with `EXECUTION_IDENTITY_AMBIGUOUS` when its identity does not match the granularity of
the earlier consumption, because the budget cannot then be attributed mechanically. An
`arm` absent from the protocol reports `UNKNOWN_ARM`. A manifest without `arm` keeps
the legacy semantics — the whole experiment may be consumed once — so historical
ledgers are unaffected.

Design freeze and command binding are two different things. Receipt binding checks the
**design digest** (the protocol without its `scientific_review` block): one protocol
legitimately carries one reviewed command per dispatch, one per arm, while the frozen
scientific design must stay byte-identical across all of them. Rewriting that design
after dispatch is reported as `executed protocol design was rewritten after dispatch`.
Legacy receipts carry no `design_digest` and are still checked against the full
protocol byte for byte.

Every receipt records its `precedence`, i.e. whether the timing of the design is
machine-provable:

| Value | Meaning |
|---|---|
| `preregistered` | The dispatch happened before the experiment started. |
| `managed` | An earlier receipt already binds this exact design digest, so the design provably predates this dispatch. |
| `post_start_result_free` | The experiment started outside the runner and no receipt binds the design. The design is still result-free, but the start order is unverified. |

`post_start_result_free` is an **honest label, not a retroactive approval**: when the
machine cannot prove the order, the receipt does not claim it did. It relaxes nothing
downstream — PEIG, preregistration binding and manifest content binding are all
re-run exactly as before.

### What a receipt is allowed to bind

A receipt is bound to **what this dispatch depends on**, not to the whole route, so that
unrelated work cannot void it and one bad record cannot poison the chain:

| Bound | Not bound |
|---|---|
| the experiment card minus its volatile fields (`status`, `result*`, `outcome_analysis`, `execution_records`, the authorization) | the rest of `research-state.json` |
| the target lineage the experiment rests on (its claims and hypotheses) | other experiments' records and telemetry |
| the frozen design (`design_digest`), preregistration, data split, the reviewed files and the engine | the per-command `execution_digest`, which legitimately differs per arm |
| the scheduler's decision projection (`next_actions` + EIG records) | `state_version` and `active_runs` |

Two consequences follow, and both are deliberate:

- **Issuing or reviewing one arm does not invalidate another arm's receipt.** A seven-arm
  benchmark can be signed arm by arm, and the receipts can be prepared in advance.
- **Rebuilding the scheduler for another experiment does not invalidate a receipt in
  flight.** A changed decision projection still does; a version bump alone does not.

A legacy receipt (no `scientific_digest`) keeps the old whole-state contract; it is not
silently reinterpreted.

### Splitting one experiment across machines

Real deployments split a benchmark in two different ways, and only one of them needs a
human signature:

| Split | Identity | Needs a human envelope? |
|---|---|---|
| Different **arms** on different hosts | `(experiment, arm)` differs per dispatch | No. Each arm is consumed once; all dispatches share one `budget_hours`, so the sum of the requested hours must fit it. |
| Segments of **one execution** on different hosts | `(experiment, arm)` repeats | Yes. A continuation, a retry after a crash, or a replica each reuse the identity. |

The second case is what `experiments[].reissue_authorization` exists for. It is a
bounded, expiring, human-signed envelope, recorded in the state so it is visible in
every audit:

```json
{"reviewer": "<who signed>", "reason": "<why this repeat is legitimate>",
 "source": "<the instruction this rests on, quoted>",
 "kind": "reissue", "purpose": "continuation | replica | retry | capacity",
 "scope": "<arm id> | experiment | *",
 "expires_at": 1799999999, "max_extra_runs": 2, "max_extra_hours": 40}
```

`source` is not decoration: it is the only field that says *what the human actually
asked for*. An authorization without it is refused, so a reviewer string alone cannot
manufacture permission.

- `purpose` names what the repeat *is*: `continuation` (the arm is not finished),
  `retry` (the attempt failed and produced no result), `replica` (an independent
  repeat) or `capacity` (extra compute for the same identity). The receipt copies it,
  so the ledger distinguishes the three cases without reading prose.
- `max_extra_runs` and `max_extra_hours` are counted from the ledger, cumulatively per
  experiment across every envelope it has used, including already-issued and
  not-yet-expired receipts. A third attempt after the envelope is
  spent reports `REISSUE_QUOTA_EXHAUSTED`; an attempt after `expires_at` reports
  `REISSUE_EXPIRED`; an arm outside `scope` reports `REISSUE_SCOPE`.
- Extra hours only raise the **compute** ceiling. The envelope never bypasses PEIG,
  the result-free precondition, preregistration binding, the execution review or the
  state/ledger gates: a reissue for an experiment that already has a result is still
  refused with `POST_EXECUTION_PREREGISTRATION`.
- Changing the envelope creates a new authorization digest. That is a new human
  decision with its own audit entry, not a quota reset the agent can perform silently.

A repeated dispatch must not be able to replace the run it repeats. If the earlier
segment produced a record, that record stays; if the machine died after consuming the
receipt, the ledger shows the consume and the segment is legitimately abandoned
(`ABANDONED_SEGMENT`), so a crash does not block the continuation. A replica naming a
dispatch the ledger never consumed is refused (`replica names a dispatch that was never
consumed`). For `replica`, both results are reported as a replication, never as "the
better of two runs"; for `continuation`, the segments together are one result, and only
the final segment's receipt backs it.

### Budget and quota are not reset by unrelated writes

Accounting is keyed by **experiment identity or equivalent design family**, never by the family
alone. The family key contains the evidence snapshot, so recording one result changes it; a
strict family filter would then forget every hour already spent and silently reopen the
protocol budget. The union is monotone: new evidence can only add to what is charged, and a
renamed card still inherits the family's past consumption.

The human `reissue` envelope is cumulative for the same reason. Its quota and extra hours count
every repeat this experiment ever consumed, across envelopes. Replacing the authorization with
identical limits produces a new digest but not a new quota; raising `max_extra_runs` or
`max_extra_hours` is the explicit human act that grants more. Likewise the finite REDESIGN
counter is scoped to `(family, arm)`: an arm that keeps failing cannot exhaust its siblings'
revision budget, renaming the experiment cannot reset the count (the family is unchanged), and
genuinely new evidence reopens it (the family has moved).

### Human override: an explicit authorization

The same envelope carries a second kind, `"kind": "override"`, with `"clear": [...]` naming
the gate codes it releases. There is no privileged set of codes: a clear human authorization
is the condition, so a static gate that keeps blocking a moving environment can be released by
name, including a design or result gate. The envelope still carries `reviewer`, `reason`,
`source` (the instruction, quoted) and `scope`, grants no compute
(`max_extra_runs = 0`, `max_extra_hours = 0`), and is recorded on the receipt and in the
state, so the decision travels with the dispatch. Any code the envelope does not name still
blocks.

`permanent: true` removes the time bound. A bounded override carries `expires_at` and has to
be re-signed when it lapses; a permanent one omits `expires_at` and stays usable, which is the
channel for a gate that is structural for this project rather than transient staleness. A
receipts issued under an envelope is voided if the envelope is edited or removed afterwards
(`EXEMPTION_CHANGED`).

`MISSING_EIG` is the one code where the waiver also needs a subject. The scheduler reports
`MISSING_EIG: <experiment>` for a completed experiment whose expected-information-gain row
was never recorded; the row is bookkeeping, not evidence, and a route imported from before
the rule may carry the gap forever. An override clearing `MISSING_EIG` must list the
experiments it exempts in `targets`, so a legacy row for one experiment cannot release a
different experiment's missing row. The exemption releases dispatch only: `scheduler_check`
still reports the gap and the state is not edited. Matching is by gate code
(`MISSING_EIG: X1` -> `MISSING_EIG`), so `STALE_SCHEDULER` keeps its old spelling.

Receipt integrity is not a gate: `FORGED_RECEIPT`, `UNKNOWN_OR_USED_RECEIPT` and
`EXPIRED_RECEIPT` are checked before the envelope is consulted and are not in `clear`.

### Quarantining an unverifiable historical record

A record whose receipt the ledger cannot authenticate may be marked
`"provenance": "legacy_unverified"`. It is skipped by the route-wide provenance scan,
so it cannot block another experiment, but it is refused when it is the subject of a
new result (`a quarantined record cannot back a new result`), and a mark that
contradicts the ledger (the receipt *does* have events) is an error
(`legacy mark contradicts the ledger`). The mark is a quarantine, not a pardon.

R9 retains one `execution_record` (`{arm, receipt, launch_seal, dry_run}`) per
dispatch in `experiments[].execution_records`, not a single one. A `planned`
experiment may not carry any record; a `done`/`failed` experiment must carry at
least one; a `running` experiment may temporarily carry none (issued but not yet
launched). Every record still binds the same frozen design and preregistration, and a
preview record (`dry_run: true`) is never execution evidence.

The ledger/key must be retained and protected by the operator. A same-user attacker
can replace code, state, ledger or key; this is not a security sandbox. Direct
`torchrun`, shell/SSH, sbatch, notebooks, other GPU services, pre-existing jobs,
unlisted dependencies and commands that detach child jobs are outside interception.
Use a site-specific scheduler adapter for remote budget enforcement. Do not claim
that the Skill globally blocks GPUs or cancels already-running jobs.

## Scheduler: evidence-grounded eligibility before EIG

`scheduler-check` binds telemetry state_version and validates each actual EIG
record against the corresponding immutable outcome receipt's state_delta and
observations. It recomputes the existing high/medium/low/zero rating. Predicted EIG
remains an estimate. Uncertainty downgrades/new uncertainty alone can retain the
legacy rating, but cannot authorize a diagnostic: AALG still requires evidence,
distinct possible observations, changed decision and bounded cost. No score or
number of documents is a PEIG success criterion. Scheduler-check also applies
Failure Memory and PEIG to selected experiments; bounded diagnosis is checked at
issue time against the shared ledger. Telemetry cannot be cited as evidence.

## Migration

Original S1–S7/V1–V24, eight collections, R10 dispositions and R14 verdicts remain
unchanged. Additive EX1 checks enforce extension shape and immutable execution
snapshots, without requiring every old experiment to have new fields. Backfill
real R7 attacks/designs only when planning a new managed execution. Historical
experiments receive no retrospective PASS. Install by copying the entire package,
including schemas; validate the copy with `scripts/release_check.py`. Existing
external installation directories are not modified by development.

## Commands and source bindings

See [../README.md](../README.md) for issue/run/diagnose/scheduler-check commands.
The managed boundary requires current scheduler input and seals its digest too.
Each protocol outcome carries preregistration_id whose criterion exactly matches
the frozen outcome observation. The runner returns one execution_record (receipt,
launch_seal, dry_run) per dispatch; R9 persists them in `execution_records` before
outcome analysis.
**预览（`run` 不带 `--execute`）是零副作用**：它不写 `consume` 事件、不扣 GPU 小时或 Pilot 次数、
不占用一次性 Receipt，并返回 `preview: true`、`consumed: false`、`would_execute` 与 `budget`
（预览明确说明"将要执行什么"）。正式 `--execute` 在外部命令启动前**原子消费**一次 Receipt，
防止并发双启动；历史 Ledger 中既有的 `dry_run: true` consume 事件保留原样且不参与预算扣减
（v2.3.2 之前产生的记录因此不再阻塞合法执行）。`execution_record.launch_seal` 只有在真实执行时
才有值，预览记录永远无法作为执行 provenance。The outcome CLI
checks consumed provenance against the ledger, including --execution-ledger for
an explicit route path. Library clients call verify_result_execution themselves.
The launch flag must be a boolean and agree with the authenticated consumption
event. Changing a dry-run record to false cannot turn telemetry into evidence.

Diagnostic review_digest binds the proposal, tested protocol and hypothesis
snapshot. A preregistered diagnosis must have its digest in the original
preregistration.diagnostic_protocols; adding it after execution fails receipt
verification. Independent ad hoc observations use evidence[].diagnostic_observation
with kind/location/content/digest. Only source-bound observations count as new
scientific evidence; a new E ID or source locator does not reset budgets.

The scientific_review.execution_digest binds the exact command manifest, resource
request, targeted claim/hypothesis content and ancestry, and
code/config/split/preregistration file bytes. Compute it with
experiment_execute.execution_review_digest only after reviewing those artifacts;
issue refuses an unreviewed command even when the abstract design passed PEIG.
Config files contain execution_design (arms/intervention/evaluation), and split
files contain data_split; the gate compares these with the protocol. These carrier
checks do not prove arbitrary training code actually honors them. Inspect the
implementation or use a site adapter with runtime operation checks. This is the
remaining semantic trust boundary. Listed files are rehashed at dispatch; dynamic
imports, code that changes its own GPU mask, concurrent malicious file mutation
and detached descendants are outside filesystem/process isolation.

The ledger verifies an authenticated chain plus a persistent head marker. Missing
or truncated history fails closed. A crash between event and head persistence may
require operator recovery; the system never silently resets counters. Do not reuse
a ledger from another route or copy its key into scientific artifacts.
