#!/usr/bin/env python3
"""cognition.py — Cognitive Insight Engine: persistent scientific cognitive memory.

What this module is
-------------------
A **read-only cognitive projection** over the canonical Research State plus an
append-only revision log. It never writes `research-state.json`, never changes
`claims[].status`, never touches `contract`, and never creates a second
authoritative state.

Three layers, one direction of authority:

    Canonical    .research-lifecycle-protocol/routes/<R>/research-state.json
                 + frozen preregistration + raw evidence            ← sole authority
    Event        .research-lifecycle-protocol/routes/<R>/cognition/model-revisions.jsonl
                 structural assertions + canonical pointers        ← append-only, no epistemics
    Derived      .research-lifecycle-protocol/routes/<R>/cognition/index.json
                 .research-lifecycle-protocol/routes/<R>/cognition/context-brief.md
                 rebuildable from the two layers above             ← never authoritative

**Support levels are computed, never declared.** A revision event may name a
mechanism's structure (variables, conditions, boundaries, predictions, rivals)
and must cite canonical ids. Whether that mechanism is speculation, a
literature-supported hypothesis, an experiment-supported mechanism or a refuted
mechanism is *derived* from `verification_tier` / `strength` / `epistemic_status`
/ `validity` / claim `status`. A revision that asserts support for itself is a
hard violation (`C2`), not a shortcut.

Rule ids are a separate namespace from the state checker:
`state_check.py` owns S1—S7 / V1—V24. This module owns `CM1`—`CM9` and never
redefines a state rule. See `references/cognitive-memory-policy.md`.

Usage
-----
    python3 cognition.py build    --state <state.json> [--cognition <dir>]
    python3 cognition.py validate --state <state.json> [--cognition <dir>]
    python3 cognition.py brief    --state <state.json> [--cognition <dir>] [--budget N]
    python3 cognition.py check    --state <state.json> [--cognition <dir>]
    python3 cognition.py --selftest
    python3 cognition.py --list-kinds

Exit codes (same convention as the rest of the skill):
    0  pass
    1  argument error
    3  hard violation
    4  environment not satisfied (missing / unreadable / invalid JSON)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SCHEMA_INDEX = "research-idea-pipeline/cognitive-index@1"
SCHEMA_REVISION = "research-idea-pipeline/cognition-revision@1"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_HARD = 3
EXIT_ENV = 4

COGNITION_DIRNAME = "cognition"
INDEX_NAME = "index.json"
REVISIONS_NAME = "model-revisions.jsonl"
INSIGHT_CARDS_NAME = "insight-cards.jsonl"
BRIEF_NAME = "context-brief.md"

STATE_NAME = "research-state.json"
SCHEDULER_NAME = "scheduler.json"

# ---------------------------------------------------------------------------
# Frozen vocabularies
# ---------------------------------------------------------------------------

#: Cognitive memory classes (Phase 1 §1.1). Each canonical class maps to one
#: projection section; none of them is a new first-class Research State object.
MEMORY_CLASSES: Tuple[str, ...] = (
    "mechanistic", "anomaly", "competition", "scientific_value",
)

#: Revision event kinds. `mechanism_*` and `competition_*` and `anomaly_record`
#: are Phase 1. `prediction_*` are Phase 2. `strategy_update` is Phase 3.
REVISION_KINDS: Tuple[str, ...] = (
    "mechanism_create",
    "mechanism_revise",
    "mechanism_weaken",
    "mechanism_refute",
    "mechanism_reactivate",
    "mechanism_merge",
    "anomaly_record",
    "competition_open",
    "competition_resolve",
    "prediction_freeze",
    "prediction_assessment",
    "strategy_update",
)

MECHANISM_KINDS: Tuple[str, ...] = tuple(
    kind for kind in REVISION_KINDS if kind.startswith("mechanism_"))

#: Actors permitted to append a revision. R12/R13 are read-only views of the
#: state and must not create cognitive revisions from narrative work.
REVISION_ACTORS: Tuple[str, ...] = (
    "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R9.O", "R10", "R11", "R14", "CIE",
)

#: Writers permitted to append a `strategy_update` (rule `SV6`). R14 owns the strategy *route*
#: and proposes; it must not write the cognitive layer. The Meta-Controller is the writer, and
#: this tuple is the single source both the writer and the validator consult so the two can
#: never disagree again.
STRATEGY_REVISION_ACTORS: Tuple[str, ...] = ("R3", "R4", "R5", "R6", "R11", "CIE")

#: The actor recorded by the Meta-Controller channel when it commits strategy updates.
STRATEGY_UPDATE_ACTOR: str = "CIE"

#: Derived support ladder, weakest first. This replaces the free-text notion of
#: "how much do we believe this mechanism" with a function of canonical evidence.
SUPPORT_LEVELS: Tuple[str, ...] = (
    "speculative", "hypothesis", "literature_supported",
    "experiment_supported", "refuted",
)

#: Mechanism lifecycle status. Only `refuted` and `weakened` are evidence-driven;
#: `dormant` and `merged` are explicit research decisions and must be recorded as
#: such, not inferred.
MECHANISM_STATUSES: Tuple[str, ...] = (
    "active", "weakened", "refuted", "dormant", "merged",
)

COMPETITION_STATUSES: Tuple[str, ...] = (
    "open", "resolved", "undecidable_recorded",
)

#: Keys a revision event may never use, in any position of `after` / `before`.
#: These are exactly the canonical mutations a cognitive projection is forbidden
#: to perform: support self-certification, claim lifecycle, and research anchors.
FORBIDDEN_REVISION_KEYS: Tuple[str, ...] = (
    "epistemic_status", "support_level", "support", "claim_status",
    "claims_status", "contract", "anchor", "research_goal", "primary_anchor",
    "out_of_scope", "validity",
)

#: Structural fields a mechanism revision may carry.
MECHANISM_FIELDS: Tuple[str, ...] = (
    "statement", "scope", "core_variables", "dependencies",
    "necessary_conditions", "boundaries", "invariants", "counterexamples",
    "pending_predictions", "competes_with", "merged_into", "dormant", "note",
)

#: Structural fields a revision payload may carry, per event kind. A payload key that
#: is not listed for that kind is a shape error, not a silently ignored extra. This
#: replaces the earlier flat allow-list so that a new kind cannot inherit fields it has
#: no meaning for.
ANOMALY_FIELDS: Tuple[str, ...] = (
    "observation", "frozen_prediction", "importance", "reproduced", "open_question",
    "related_mechanisms", "exploratory", "outcome_class", "experiment_id", "assessment",
)
COMPETITION_FIELDS: Tuple[str, ...] = (
    "mechanisms", "shared_explanation", "conflicting_predictions", "predictions",
    "discriminating_intervention", "decidable", "decision_impact", "conclusion", "winner",
    "discrimination_rule",
)
PREDICTION_FIELDS: Tuple[str, ...] = (
    "freeze_digest", "outcomes", "criteria_present", "prediction_id", "experiment_id",
    "outcome_mode", "branch_rule", "outcome_class", "assessment", "observed", "reason", "note",
)
STRATEGY_FIELDS: Tuple[str, ...] = (
    "note", "priors", "operator", "action", "evidence", "observations",
)

REF_KEYS: Tuple[str, ...] = (
    "claims", "evidence", "assumptions", "hypotheses", "experiments",
    "literature", "failures", "uncertainties",
)

EMPTY_REFS: Dict[str, List[str]] = {key: [] for key in REF_KEYS}

#: Where a projected entry came from. `legacy_derivation` means it was reconstructed from
#: canonical state because no revision event covers it; it is a projection, never a
#: fabricated history, and it disappears once a revision covers the same object.
LEGACY_ORIGIN = "legacy_derivation"
REVISION_ORIGIN = "revision_log"

LEGACY_MECHANISM_PREFIX = "LM-"
LEGACY_ALTERNATIVE_PREFIX = "LM-ALT-"
LEGACY_ANOMALY_PREFIX = "LAN-"
LEGACY_COMPETITION_PREFIX = "LCP-"

#: Allowed payload keys per revision kind. `declared_support` is accepted for mechanism
#: kinds only so that a self-rating can be recorded as a conflict (`CM7`).
PAYLOAD_KEYS: Dict[str, Tuple[str, ...]] = {
    **{kind: MECHANISM_FIELDS + ("declared_support",) for kind in MECHANISM_KINDS},
    "anomaly_record": ANOMALY_FIELDS,
    "competition_open": COMPETITION_FIELDS,
    "competition_resolve": COMPETITION_FIELDS,
    "prediction_freeze": PREDICTION_FIELDS,
    "prediction_assessment": PREDICTION_FIELDS,
    "strategy_update": STRATEGY_FIELDS,
}

#: Id prefixes per canonical array, taken from state_check.py S2.
ID_PREFIX: Dict[str, str] = {
    "claims": "C", "evidence": "E", "assumptions": "AS", "hypotheses": "H",
    "experiments": "X", "literature": "LIT", "failures": "F", "uncertainties": "U",
}

CONTEXT_TIERS = ("hot", "warm", "cold")

#: The documented `warning` severity of the CM namespace
#: (`references/cognitive-memory-policy.md` §2): `CM0`—`CM6` block, `CM7`—`CM9` warn.
#:
#: `CM10` belongs to the same family as `CM8`: it reports a competition that cannot be decided
#: because a frozen outcome has no machine-decidable criterion. The policy fixes that handling
#: in three places — an absent criterion is "legal but not decidable"
#: (`prediction_compare.criterion_errors`), legacy states "compare as `UNTESTABLE` and receive
#: no retrospective verdict" (`prediction_compare` module docstring), and such an outcome is
#: "reported as `retrospective`" (`legacy-handoff.md` §3). A note about a legal legacy state
#: must not turn `check` permanently red, and it is not index drift.
#:
#: Before this table was enforced, every CM diagnostic behaved as if it were hard: `check`
#: exited 3 for `CM7`—`CM10`, and `legacy_handoff` escalated a projection note into a blocking
#: `LH12` — so a legacy project refused to be taken over because of the index that the previous
#: takeover had written.
#: v3.0：`CM3-index_absent` 是「派生视图还没建」，不是状态损坏——缺投影不阻塞科研。
#: （`CM3` 本身仍是硬规则，用于真正的引用缺失；只有「索引不存在」这条降为 advisory。）
WARNING_RULES: Tuple[str, ...] = ("CM7", "CM8", "CM9", "CM10", "CM3-index_absent")


def is_warning(rule: str) -> bool:
    """Whether a rule id carries the documented `warning` severity."""
    return rule in WARNING_RULES or rule.startswith("CM3-index_absent")


def hard_only(diagnostics: Iterable[Diagnostic]) -> List[Diagnostic]:
    """The diagnostics that actually block: everything outside the warning table."""
    return [diagnostic for diagnostic in diagnostics if not is_warning(diagnostic.rule)]


def warnings_only(diagnostics: Iterable[Diagnostic]) -> List[Diagnostic]:
    return [diagnostic for diagnostic in diagnostics if is_warning(diagnostic.rule)]


#: Default context budget: characters of the generated brief. The brief is a
#: recovery aid, not a state dump; the policy requires a bounded context.
DEFAULT_BUDGET = 6000

VALUE_LIMIT = 72


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------

class Diagnostic:
    """One machine-readable finding: rule id + JSON pointer + detail."""

    __slots__ = ("rule", "path", "detail")

    def __init__(self, rule: str, path: str, detail: str) -> None:
        self.rule = rule
        self.path = path
        self.detail = detail

    def render(self) -> str:
        return f"{self.rule}  {self.path}  {self.detail}"

    def as_dict(self) -> Dict[str, str]:
        return {"rule": self.rule, "path": self.path, "detail": self.detail}

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Diagnostic):
            return NotImplemented
        return (self.rule, self.path, self.detail) == (other.rule, other.path, other.detail)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Diagnostic({self.rule!r}, {self.path!r})"


class CognitionError(Exception):
    """Environment-level failure: missing file, unreadable input, invalid JSON."""


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def canonical_json(value: Any) -> str:
    """Stable serialisation used for digests and for reproducibility tests."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest_of(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def digest_of_lines(records: Sequence[Dict[str, Any]]) -> str:
    return digest_of(list(records))


def load_state(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        raise CognitionError(f"state file not found: {path}")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CognitionError(f"state file is not valid JSON: {path} ({exc})") from exc
    if not isinstance(doc, dict):
        raise CognitionError(f"state root must be an object: {path}")
    return doc


def load_insight_cards(path: Path) -> Tuple[List[Dict[str, Any]], List[Diagnostic]]:
    """Read insight cards through the module that owns their schema.

    The import is deliberately local: `prediction_compare` imports this module for the
    canonical view, so a module-level import would be circular.
    """
    import prediction_compare as pc
    return pc.load_cards(path)


def project_insights(
    state: Dict[str, Any],
    cards: Sequence[Dict[str, Any]],
    audits: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Classify insight cards from canonical facts, never from their own label.

    `audits` carries Control Plane SENA artifacts loaded by the caller (see
    `prediction_compare.load_audits`). Without them a card cannot be certified as
    evidence-supported: the audit's actual result is not in the state, and guessing it is
    exactly what the certification gate refuses to do.
    """
    if not cards:
        return {"insights": [], "diagnostics": []}
    import prediction_compare as pc
    insights: List[Dict[str, Any]] = []
    diagnostics: List[Diagnostic] = []
    for card in cards:
        derived, reasons = pc.classify_insight(card, state, audits)
        diagnostics.extend(pc.insight_card_errors(card, state, audits))
        insights.append({
            "id": card.get("id"),
            "declared_class": card.get("declared_class"),
            "derived_class": derived,
            "observation": card.get("observation", ""),
            "proposed_mechanism": card.get("proposed_mechanism", ""),
            "novel_prediction": card.get("novel_prediction"),
            "discriminating_intervention": card.get("discriminating_intervention"),
            "scope_boundary": card.get("scope_boundary", ""),
            "reasons": reasons,
            "retrospective": not bool(card.get("refs")),
        })
    insights.sort(key=lambda item: str(item.get("id")))
    return {"insights": insights, "diagnostics": diagnostics}


def load_revisions(path: Path) -> Tuple[List[Dict[str, Any]], List[Diagnostic]]:
    """Read the JSONL revision log. Malformed lines are reported, not raised.

    A torn last line (crash during append) must not make the whole cognitive
    memory unreadable; it becomes a diagnostic so the operator can repair it.
    """
    diagnostics: List[Diagnostic] = []
    records: List[Dict[str, Any]] = []
    if not path.exists():
        return records, diagnostics
    if not path.is_file():
        raise CognitionError(f"revision log is not a file: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise CognitionError(f"revision log is not valid UTF-8: {path}") from exc
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError as exc:
            diagnostics.append(Diagnostic(
                "CM1", f"{REVISIONS_NAME}:{lineno}",
                f"无法解析为 JSON（{exc.msg}）；请修复或删除该行"))
            continue
        if not isinstance(record, dict):
            diagnostics.append(Diagnostic(
                "CM1", f"{REVISIONS_NAME}:{lineno}", "修订事件必须是 JSON 对象"))
            continue
        record["_line"] = lineno
        records.append(record)
    return records, diagnostics


def cognition_dir_for(state_path: Path, override: Optional[Path] = None) -> Path:
    if override is not None:
        return override
    return state_path.parent / COGNITION_DIRNAME


def route_of(state_path: Path) -> str:
    """Route letter is the directory that owns the canonical state file."""
    return state_path.parent.name


# ---------------------------------------------------------------------------
# Canonical index: fast id lookup + validity
# ---------------------------------------------------------------------------

class CanonicalView:
    """Read-only view of the canonical state. The only source of scientific fact."""

    def __init__(self, state: Dict[str, Any]) -> None:
        self.state = state
        self.state_version = state.get("state_version") if isinstance(
            state.get("state_version"), int) else 0
        self.by_key: Dict[str, Dict[str, Dict[str, Any]]] = {}
        for key in REF_KEYS:
            entries = state.get(key)
            table: Dict[str, Dict[str, Any]] = {}
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                        table.setdefault(entry["id"], entry)
            self.by_key[key] = table
        # assurance / repairs are carriers without uniform ids; expose them for
        # competition and refutation checks through their own lookups.
        self.assurance = state.get("assurance") if isinstance(state.get("assurance"), list) else []
        self.repairs = state.get("repairs") if isinstance(state.get("repairs"), list) else []

    def get(self, key: str, ident: str) -> Optional[Dict[str, Any]]:
        return self.by_key.get(key, {}).get(ident)

    def contains(self, key: str, ident: str) -> bool:
        return ident in self.by_key.get(key, {})

    def validity_of(self, key: str, ident: str) -> Tuple[str, str]:
        entry = self.get(key, ident)
        if entry is None:
            return "missing", "引用不存在"
        validity = entry.get("validity")
        if not isinstance(validity, dict):
            return "unknown", "缺少 validity"
        status = validity.get("status")
        reason = validity.get("reason")
        return (status if isinstance(status, str) else "unknown",
                reason if isinstance(reason, str) else "")


def normalize_refs(raw: Any) -> Dict[str, List[str]]:
    """Coerce a revision's `refs` block into the eight canonical arrays."""
    refs: Dict[str, List[str]] = {key: [] for key in REF_KEYS}
    if not isinstance(raw, dict):
        return refs
    for key in REF_KEYS:
        values = raw.get(key)
        if isinstance(values, list):
            refs[key] = [value for value in values if isinstance(value, str) and value.strip()]
    return refs


def iter_refs(refs: Dict[str, List[str]]) -> Iterable[Tuple[str, str]]:
    for key in REF_KEYS:
        for ident in refs.get(key, []):
            yield key, ident


def merge_refs(target: Dict[str, List[str]], extra: Dict[str, List[str]]) -> Dict[str, List[str]]:
    merged = {key: list(target.get(key, [])) for key in REF_KEYS}
    for key in REF_KEYS:
        for ident in extra.get(key, []):
            if ident not in merged[key]:
                merged[key].append(ident)
    return merged


# ---------------------------------------------------------------------------
# Derived support — the anti self-certification core
# ---------------------------------------------------------------------------

TIER_ORDER: Dict[str, int] = {"T0": 0, "T1": 1, "T2": 2, "T3": 3, "T4": 4, "T5": 5}

#: Refutation through a failure memory entry requires one of these kinds.
REFUTING_FAILURE_KINDS: Tuple[str, ...] = ("falsified", "failed-to-reproduce")


def tier_at_least(tier: Any, floor: int) -> bool:
    if not isinstance(tier, str) or tier not in TIER_ORDER:
        return False
    return TIER_ORDER[tier] >= floor


def derive_support(
    view: CanonicalView,
    refs: Dict[str, List[str]],
    declared: Optional[str] = None,
) -> Tuple[str, List[str], List[str]]:
    """Derive a mechanism's support level from canonical facts only.

    Returns `(level, reasons, conflicts)`. `reasons` records which canonical
    objects produced the level; `conflicts` records a disagreement between what
    a revision claimed about itself and what the canonical evidence supports.
    The derivation never reads a revision-declared level.
    """
    reasons: List[str] = []
    has_any_ref = any(refs.get(key) for key in REF_KEYS)

    # --- refutation takes precedence over every positive signal -------------
    for claim_id in refs.get("claims", []):
        claim = view.get("claims", claim_id)
        if isinstance(claim, dict) and claim.get("status") in ("contradicted", "killed"):
            reasons.append(f"claims[{claim_id}].status={claim['status']}")
    for evidence_id in refs.get("evidence", []):
        evidence = view.get("evidence", evidence_id)
        if not isinstance(evidence, dict):
            continue
        contradicts = evidence.get("contradicts")
        status, _ = view.validity_of("evidence", evidence_id)
        if (isinstance(contradicts, list) and contradicts
                and tier_at_least(evidence.get("verification_tier"), 2)
                and status == "valid"):
            reasons.append(f"evidence[{evidence_id}] 反驳且达 T2")
    for failure_id in refs.get("failures", []):
        failure = view.get("failures", failure_id)
        if isinstance(failure, dict) and failure.get("kind") in REFUTING_FAILURE_KINDS:
            reasons.append(f"failures[{failure_id}].kind={failure['kind']}")
    for repair in view.repairs:
        if not isinstance(repair, dict) or repair.get("disposition") != "KILL_BRANCH":
            continue
        targets = repair.get("targets")
        if not isinstance(targets, list):
            continue
        touched = set(refs.get("claims", [])) | set(refs.get("hypotheses", []))
        if touched & {t for t in targets if isinstance(t, str)}:
            reasons.append("repairs[KILL_BRANCH] 覆盖本机制引用的候选")
    if reasons:
        return "refuted", reasons, _conflict("refuted", declared)

    # --- experiment support -------------------------------------------------
    for evidence_id in refs.get("evidence", []):
        evidence = view.get("evidence", evidence_id)
        if not isinstance(evidence, dict):
            continue
        status, _ = view.validity_of("evidence", evidence_id)
        if status != "valid" or not tier_at_least(evidence.get("verification_tier"), 2):
            continue
        if evidence.get("kind") != "experiment" or evidence.get("strength") != "strong":
            continue
        if evidence.get("epistemic_status") not in ("Observed", "Supported"):
            continue
        supports = evidence.get("supports")
        backed = False
        if isinstance(supports, list):
            for claim_id in supports:
                claim = view.get("claims", claim_id)
                if isinstance(claim, dict) and claim.get("status") in ("supported", "partially-supported"):
                    backed = True
                    reasons.append(f"evidence[{evidence_id}] 支持 claims[{claim_id}]（{claim['status']}）")
        if backed:
            return "experiment_supported", reasons, _conflict("experiment_supported", declared)

    # --- literature support -------------------------------------------------
    for evidence_id in refs.get("evidence", []):
        evidence = view.get("evidence", evidence_id)
        if not isinstance(evidence, dict):
            continue
        status, _ = view.validity_of("evidence", evidence_id)
        if status != "valid" or not tier_at_least(evidence.get("verification_tier"), 1):
            continue
        if evidence.get("kind") == "literature":
            reasons.append(f"evidence[{evidence_id}] 为文献证据且达 T1")
        elif evidence.get("epistemic_status") == "Supported":
            reasons.append(f"evidence[{evidence_id}] epistemic_status=Supported")
    if reasons:
        return "literature_supported", reasons, _conflict("literature_supported", declared)
    for literature_id in refs.get("literature", []):
        literature = view.get("literature", literature_id)
        if isinstance(literature, dict) and literature.get("relation") in ("supports", "uses-same-theory"):
            reasons.append(f"literature[{literature_id}].relation={literature['relation']}")
    if reasons:
        return "literature_supported", reasons, _conflict("literature_supported", declared)

    if not has_any_ref:
        return "speculative", ["无 canonical 引用"], _conflict("speculative", declared)
    for hypothesis_id in refs.get("hypotheses", []):
        if view.contains("hypotheses", hypothesis_id):
            reasons.append(f"hypotheses[{hypothesis_id}] 为候选解释")
    for assumption_id in refs.get("assumptions", []):
        if view.contains("assumptions", assumption_id):
            reasons.append(f"assumptions[{assumption_id}] 为显式假设")
    return "hypothesis", (reasons or ["仅有人工登记的机制结构"]), _conflict("hypothesis", declared)


def _conflict(derived: str, declared: Optional[str]) -> List[str]:
    if declared is None:
        return []
    if declared == derived:
        return []
    return [f"修订声明的支持等级为 {declared}，canonical 事实推出 {derived}；以 canonical 为准"]


def stagnation_fingerprint(view: CanonicalView, refs: Dict[str, List[str]]) -> str:
    """A stable identity for 'the same explanation proposed again'.

    Two mechanisms with the same canonical anchor set explain the same facts
    from the same starting point; treating them as independent progress is the
    duplication this engine exists to prevent.
    """
    anchors: List[str] = []
    for key, ident in iter_refs(refs):
        anchors.append(f"{key}:{ident}")
    return digest_of(sorted(anchors))


# ---------------------------------------------------------------------------
# Index construction (pure function of state + revisions)
# ---------------------------------------------------------------------------

def _empty_structure() -> Dict[str, Any]:
    return {
        "core_variables": [], "dependencies": [], "necessary_conditions": [],
        "boundaries": [], "invariants": [], "counterexamples": [],
        "pending_predictions": [], "competes_with": [],
    }


def _as_list(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    return [value]


class _Builder:
    """Folds the revision log into projected cognitive structures."""

    def __init__(self, view: CanonicalView, revisions: Sequence[Dict[str, Any]]) -> None:
        self.view = view
        self.revisions = sorted(
            (record for record in revisions if isinstance(record, dict)),
            key=lambda record: (record.get("seq") if isinstance(record.get("seq"), int) else 0,
                                record.get("_line", 0)),
        )
        self.diagnostics: List[Diagnostic] = []
        self.mechanisms: Dict[str, Dict[str, Any]] = {}
        self.anomalies: Dict[str, Dict[str, Any]] = {}
        self.competitions: Dict[str, Dict[str, Any]] = {}

    # -- helpers ------------------------------------------------------------
    def _resolve(self, refs: Dict[str, List[str]], path: str) -> Tuple[List[str], List[str]]:
        """Return `(stale_reasons, missing_refs)` for a reference set."""
        stale: List[str] = []
        missing: List[str] = []
        for key, ident in iter_refs(refs):
            if not self.view.contains(key, ident):
                missing.append(f"{key}:{ident}")
                self.diagnostics.append(Diagnostic(
                    "CM3", path, f"引用的 canonical 对象不存在：{key}[{ident}]"))
                continue
            status, reason = self.view.validity_of(key, ident)
            if status in ("invalid", "stale", "pending"):
                stale.append(f"{key}[{ident}].validity={status}" + (f"（{reason}）" if reason else ""))
                self.diagnostics.append(Diagnostic(
                    "CM3", path,
                    f"引用的对象已失效：{key}[{ident}]（{status}）；该认知条目自动标记过期并退出 hot memory"))
            elif status == "unknown":
                stale.append(f"{key}[{ident}] 缺少 validity.status")
        return stale, missing

    def _mechanism(self, subject: str, path: str) -> Dict[str, Any]:
        entry = self.mechanisms.get(subject)
        if entry is None:
            entry = {
                "id": subject,
                "statement": "",
                "scope": "",
                "structure": _empty_structure(),
                "declared_intents": [],
                "refs": {key: [] for key in REF_KEYS},
                "revision_ids": [],
                "first_seq": None,
                "last_seq": None,
                "merged_into": None,
                "dormant": False,
                "lost_competitions": [],
                "won_competitions": [],
            }
            self.mechanisms[subject] = entry
        return entry

    # -- revision folding ---------------------------------------------------
    def fold(self) -> None:
        seen_ids: Dict[str, int] = {}
        for record in self.revisions:
            path = f"{REVISIONS_NAME}:{record.get('_line', '?')}"
            ident = record.get("id")
            if isinstance(ident, str):
                if ident in seen_ids:
                    self.diagnostics.append(Diagnostic(
                        "CM1", path, f"修订事件 id 重复：{ident}"))
                seen_ids[ident] = record.get("_line", 0)
            kind = record.get("kind")
            if kind not in REVISION_KINDS:
                self.diagnostics.append(Diagnostic(
                    "CM1", path, f"未知的修订事件类型：{kind!r}"))
                continue
            refs = normalize_refs(record.get("refs"))
            subject = record.get("subject")
            if not isinstance(subject, str) or not subject.strip():
                self.diagnostics.append(Diagnostic("CM1", path, "修订事件缺少 subject"))
                continue
            if kind in MECHANISM_KINDS:
                self._fold_mechanism(record, refs, subject, kind, path)
            elif kind == "anomaly_record":
                self._fold_anomaly(record, refs, subject, path)
            elif kind in ("competition_open", "competition_resolve"):
                self._fold_competition(record, refs, subject, kind, path)
            # prediction_* and strategy_update are folded by their own phases;
            # they are accepted here so the log stays a single append-only file.

    def _apply_structure(self, entry: Dict[str, Any], payload: Any, path: str) -> None:
        if payload is None:
            return
        if not isinstance(payload, dict):
            self.diagnostics.append(Diagnostic("CM1", path, "after/before 必须是对象"))
            return
        for key in payload:
            if key in FORBIDDEN_REVISION_KEYS:
                self.diagnostics.append(Diagnostic(
                    "CM2", path,
                    f"修订事件不得声明 {key}；支持等级与 Claim 状态只能由 canonical 证据推出"))
                continue
            if key == "declared_support":
                # Accepted only so it can be recorded as a conflict (CM7); it is
                # never adopted as the mechanism's support level.
                continue
            if key not in MECHANISM_FIELDS:
                # Reported by `validate_revisions` under the per-kind contract; the
                # builder only ignores what it has no place for.
                continue
        for field in ("statement", "scope", "note"):
            if isinstance(payload.get(field), str) and payload[field].strip():
                entry[field] = payload[field]
        structure = entry["structure"]
        for field in ("core_variables", "dependencies", "necessary_conditions",
                      "boundaries", "invariants", "counterexamples", "pending_predictions"):
            if field in payload:
                structure[field] = _as_list(payload.get(field))
        if "competes_with" in payload:
            rivals = [r for r in _as_list(payload.get("competes_with")) if isinstance(r, str)]
            for rival in rivals:
                if rival not in structure["competes_with"]:
                    structure["competes_with"].append(rival)
        if isinstance(payload.get("merged_into"), str):
            entry["merged_into"] = payload["merged_into"]
        if payload.get("dormant") is True:
            entry["dormant"] = True

    def _fold_mechanism(self, record: Dict[str, Any], refs: Dict[str, List[str]],
                        subject: str, kind: str, path: str) -> None:
        entry = self._mechanism(subject, path)
        seq = record.get("seq")
        if not isinstance(seq, int):
            self.diagnostics.append(Diagnostic("CM1", path, "修订事件缺少整数 seq"))
            return
        if entry["first_seq"] is None:
            entry["first_seq"] = seq
        entry["last_seq"] = seq
        entry["revision_ids"].append(record.get("id"))
        entry["refs"] = merge_refs(entry["refs"], refs)
        entry["declared_intents"].append(kind)
        self._apply_structure(entry, record.get("after"), path)
        if kind == "mechanism_create" and not entry["statement"]:
            self.diagnostics.append(Diagnostic(
                "CM4", path, f"新建机制 {subject} 必须给出 statement"))

    def _fold_anomaly(self, record: Dict[str, Any], refs: Dict[str, List[str]],
                      subject: str, path: str) -> None:
        entry = self.anomalies.get(subject)
        if entry is None:
            entry = {
                "id": subject,
                "observation": "",
                "frozen_prediction": None,
                "reproduced": None,
                "importance": "medium",
                "exploratory": False,
                "open_question": "",
                "related_mechanisms": [],
                "refs": {key: [] for key in REF_KEYS},
                "revision_ids": [],
                "last_seq": None,
            }
            self.anomalies[subject] = entry
        entry["revision_ids"].append(record.get("id"))
        entry["refs"] = merge_refs(entry["refs"], refs)
        entry["last_seq"] = record.get("seq")
        after = record.get("after")
        if isinstance(after, dict):
            for field in ("observation", "importance", "open_question", "frozen_prediction"):
                if field in after and not isinstance(after.get(field), (dict, list)):
                    entry[field] = after.get(field)
            if isinstance(after.get("reproduced"), bool):
                entry["reproduced"] = after["reproduced"]
            if isinstance(after.get("exploratory"), bool):
                entry["exploratory"] = after["exploratory"]
            if isinstance(after.get("related_mechanisms"), list):
                entry["related_mechanisms"] = [m for m in after["related_mechanisms"]
                                               if isinstance(m, str)]
        if not entry["observation"]:
            self.diagnostics.append(Diagnostic(
                "CM5", path, f"异常 {subject} 必须给出 observation"))

    def _fold_competition(self, record: Dict[str, Any], refs: Dict[str, List[str]],
                          subject: str, kind: str, path: str) -> None:
        entry = self.competitions.get(subject)
        if entry is None:
            entry = {
                "id": subject,
                "mechanisms": [],
                "shared_explanation": "",
                "conflicting_predictions": [],
                "discriminating_intervention": "TBD",
                "predictions": [],
                "decision_impact": "unknown",
                "discrimination_rule": None,
                "status": "open",
                "conclusion": "",
                "decidable": None,
                "refs": {key: [] for key in REF_KEYS},
                "revision_ids": [],
                "last_seq": None,
            }
            self.competitions[subject] = entry
        entry["revision_ids"].append(record.get("id"))
        entry["refs"] = merge_refs(entry["refs"], refs)
        entry["last_seq"] = record.get("seq")
        after = record.get("after")
        if isinstance(after, dict):
            if isinstance(after.get("mechanisms"), list):
                entry["mechanisms"] = [m for m in after["mechanisms"] if isinstance(m, str)]
            for field in ("shared_explanation", "discriminating_intervention", "conclusion"):
                if isinstance(after.get(field), str):
                    entry[field] = after[field]
            if isinstance(after.get("conflicting_predictions"), list):
                entry["conflicting_predictions"] = list(after["conflicting_predictions"])
            if isinstance(after.get("predictions"), list):
                entry["predictions"] = [item for item in after["predictions"]
                                        if isinstance(item, dict)]
            if isinstance(after.get("decision_impact"), str):
                entry["decision_impact"] = after["decision_impact"]
            if isinstance(after.get("discrimination_rule"), dict):
                entry["discrimination_rule"] = after["discrimination_rule"]
            if isinstance(after.get("decidable"), bool):
                entry["decidable"] = after["decidable"]
        if kind == "competition_open":
            if len(entry["mechanisms"]) < 2:
                self.diagnostics.append(Diagnostic(
                    "CM6", path, f"竞争 {subject} 必须给出至少两个机制"))
        else:
            entry["status"] = "resolved"
            winner = after.get("winner") if isinstance(after, dict) else None
            if isinstance(winner, str):
                entry["winner"] = winner
                for rival in entry["mechanisms"]:
                    mechanism = self.mechanisms.get(rival)
                    if mechanism is None:
                        continue
                    if rival == winner:
                        mechanism["won_competitions"].append(subject)
                    else:
                        mechanism["lost_competitions"].append(subject)
            if isinstance(after, dict) and after.get("decidable") is False and not winner:
                entry["status"] = "undecidable_recorded"
            if not entry["conclusion"]:
                self.diagnostics.append(Diagnostic(
                    "CM6", path, f"竞争 {subject} 收口必须给出 conclusion"))

    # -- projection ---------------------------------------------------------
    def project(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        mechanisms = [self._project_mechanism(mid) for mid in _id_order(self.mechanisms)]
        anomalies = [self._project_anomaly(aid) for aid in _id_order(self.anomalies)]
        competitions = [self._project_competition(cid) for cid in _id_order(self.competitions)]
        return mechanisms, anomalies, competitions

    def _project_mechanism(self, mid: str) -> Dict[str, Any]:
        entry = self.mechanisms[mid]
        path = f"mechanisms[{mid}]"
        stale, missing = self._resolve(entry["refs"], path)
        declared = None
        for record in self.revisions:
            if record.get("subject") == mid and record.get("kind") in MECHANISM_KINDS:
                after = record.get("after")
                if isinstance(after, dict):
                    candidate = after.get("declared_support")
                    if isinstance(candidate, str):
                        declared = candidate
        level, reasons, conflicts = derive_support(self.view, entry["refs"], declared)
        for conflict in conflicts:
            self.diagnostics.append(Diagnostic("CM7", path, conflict))
        status = _mechanism_status(entry, level)
        unresolved = bool(missing)
        return {
            "id": mid,
            "statement": entry["statement"],
            "scope": entry["scope"],
            "structure": entry["structure"],
            "support_level": level,
            "support_reasons": reasons,
            "status": status,
            "stale": bool(stale) or unresolved,
            "stale_reasons": stale,
            "missing_refs": missing,
            "canonical_refs": {key: list(entry["refs"].get(key, [])) for key in REF_KEYS},
            "revision_ids": [r for r in entry["revision_ids"] if isinstance(r, str)],
            "fingerprint": stagnation_fingerprint(self.view, entry["refs"]),
            "lost_competitions": entry["lost_competitions"],
            "won_competitions": entry["won_competitions"],
            "declared_intents": entry["declared_intents"],
        }

    def _project_anomaly(self, aid: str) -> Dict[str, Any]:
        entry = self.anomalies[aid]
        path = f"anomalies[{aid}]"
        stale, missing = self._resolve(entry["refs"], path)
        return {
            "id": aid,
            "observation": entry["observation"],
            "frozen_prediction": entry["frozen_prediction"],
            "reproduced": entry["reproduced"],
            "importance": entry["importance"],
            "exploratory": entry["exploratory"],
            "open_question": entry["open_question"],
            "related_mechanisms": entry["related_mechanisms"],
            "canonical_refs": {key: list(entry["refs"].get(key, [])) for key in REF_KEYS},
            "revision_ids": [r for r in entry["revision_ids"] if isinstance(r, str)],
            "stale": bool(stale) or bool(missing),
            "stale_reasons": stale,
            "missing_refs": missing,
        }

    def _project_competition(self, cid: str) -> Dict[str, Any]:
        entry = self.competitions[cid]
        path = f"competitions[{cid}]"
        stale, missing = self._resolve(entry["refs"], path)
        known = [m for m in entry["mechanisms"] if m in self.mechanisms]
        unknown = [m for m in entry["mechanisms"] if m not in self.mechanisms]
        for rival in unknown:
            self.diagnostics.append(Diagnostic(
                "CM6", path, f"竞争引用了未登记的机制：{rival}（该机制在本日志中没有任何修订事件）"))
        payload = {
            "id": cid,
            "mechanisms": entry["mechanisms"],
            "shared_explanation": entry["shared_explanation"],
            "conflicting_predictions": entry["conflicting_predictions"],
            "predictions": entry["predictions"],
            "discriminating_intervention": entry["discriminating_intervention"],
            "decision_impact": entry["decision_impact"],
            "discrimination_rule": entry.get("discrimination_rule"),
            "status": entry["status"],
            "conclusion": entry["conclusion"],
            "decidable": entry["decidable"],
            "canonical_refs": {key: list(entry["refs"].get(key, [])) for key in REF_KEYS},
            "revision_ids": [r for r in entry["revision_ids"] if isinstance(r, str)],
            "stale": bool(stale) or bool(missing),
            "stale_reasons": stale,
            "missing_refs": missing,
            # Structural presence only: the scientific verdict comes from
            # `prediction_compare.distinguishability`, which checks comparability,
            # conflict, resolution and the pre-declared rule.
            "has_distinguishing_power": bool(
                entry["conflicting_predictions"]
                and entry["discriminating_intervention"] not in ("", "TBD", None)
                and entry.get("discrimination_rule")),
            "discrimination_rule_present": bool(entry.get("discrimination_rule")),
        }
        if entry.get("winner"):
            payload["winner"] = entry["winner"]
        if not payload["has_distinguishing_power"] and entry["status"] == "open":
            self.diagnostics.append(Diagnostic(
                "CM8", path,
                "开放竞争尚未给出「冲突预测 + 可执行判别干预 + 预先声明的判别规则」；"
                "仅并列多个可能原因不算机制竞争"))
        return payload


def _id_order(table: Dict[str, Any]) -> List[str]:
    """Deterministic order: numeric id suffix, then registration sequence."""
    def key(ident: str) -> Tuple[int, int, int, str]:
        digits = "".join(ch for ch in ident if ch.isdigit())
        try:
            number = int(digits) if digits else 0
        except ValueError:  # pragma: no cover - digits-only guard
            number = 0
        entry = table[ident]
        seq = entry.get("first_seq") if isinstance(entry, dict) else None
        origin_rank = 1 if isinstance(entry, dict) and entry.get("origin") == LEGACY_ORIGIN else 0
        return (origin_rank, number, seq if isinstance(seq, int) else 0, ident)
    return sorted(table, key=key)


def _mechanism_status(entry: Dict[str, Any], level: str) -> str:
    if level == "refuted":
        return "refuted"
    if entry.get("merged_into"):
        return "merged"
    if entry.get("dormant"):
        return "dormant"
    if entry.get("lost_competitions"):
        return "weakened"
    intents = entry.get("declared_intents") or []
    if "mechanism_weaken" in intents and "mechanism_reactivate" not in intents:
        return "weakened"
    return "active"


def _projection(origin: str, retrospective: bool, derived_from: List[str],
                missing: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"origin": origin, "retrospective": retrospective,
            "derived_from": derived_from, "missing": list(missing or [])}


def derive_legacy_structures(
    view: CanonicalView,
    covered_claims: set,
    covered_hypotheses: set,
    covered_experiments: set,
) -> Dict[str, Any]:
    """Reconstruct mechanisms, competitions, anomalies and boundaries from canonical state.

    This is what makes a legacy takeover possible without inventing history. Every entry
    cites the canonical object it was derived from, is marked `retrospective`, and never
    claims a prediction that was not frozen at the time. A `done` experiment without a
    preregistration yields no prediction and no verdict; it yields an `unknown` marker.
    """
    mechanisms: List[Dict[str, Any]] = []
    anomalies: List[Dict[str, Any]] = []
    competitions: List[Dict[str, Any]] = []
    boundaries: List[Dict[str, Any]] = []
    diagnostics: List[Diagnostic] = []

    claim_mechanism: Dict[str, str] = {}
    for claim in view.state.get("claims", []) or []:
        if not isinstance(claim, dict):
            continue
        claim_id = claim.get("id")
        if not isinstance(claim_id, str) or claim_id in covered_claims:
            continue
        contract = claim.get("contract") if isinstance(claim.get("contract"), dict) else {}
        assumptions = [ident for ident in _as_list(contract.get("critical_assumptions"))
                       if view.contains("assumptions", ident)]
        evidence = [ident for ident in (_as_list(claim.get("supporting_evidence"))
                                        + _as_list(claim.get("refuting_evidence")))
                    if view.contains("evidence", ident)]
        failures = [ident for ident in _as_list(claim.get("known_flaws"))
                    if view.contains("failures", ident)]
        refs = {"claims": [claim_id], "evidence": evidence,
                "assumptions": assumptions, "failures": failures,
                "hypotheses": [], "experiments": [], "literature": [], "uncertainties": []}
        stale, missing = _resolve_refs(view, refs, f"mechanisms[{claim_id}]", diagnostics)
        # `known_flaws` is a *link* required by V4, not a recorded refutation of this
        # claim. Inferring `refuted` from it would be over-reach, so the reconstruction
        # derives support without the failure anchors but still cites them for
        # traceability, and surfaces them through `boundaries` as forbidden repeats.
        level, reasons, _ = derive_support(view, _without_failures(refs))
        mechanism_id = LEGACY_MECHANISM_PREFIX + claim_id
        claim_mechanism[claim_id] = mechanism_id
        mechanisms.append({
            "id": mechanism_id,
            "statement": _text_or(contract.get("statement"), claim.get("statement")),
            "scope": _text_or(contract.get("scope"), claim.get("scope")),
            "structure": {
                "core_variables": [],
                "dependencies": [],
                "necessary_conditions": assumptions,
                "boundaries": [claim.get("scope")] if _text_or(claim.get("scope")) else [],
                "invariants": [],
                "counterexamples": evidence if claim.get("refuting_evidence") else [],
                "pending_predictions": _pending_predictions(view, contract),
                "competes_with": [],
            },
            "support_level": level,
            "support_reasons": reasons,
            "status": "refuted" if level == "refuted" else "active",
            "stale": bool(stale) or bool(missing),
            "stale_reasons": stale,
            "missing_refs": missing,
            "canonical_refs": {key: list(refs[key]) for key in REF_KEYS},
            "revision_ids": [],
            "fingerprint": stagnation_fingerprint(view, refs),
            "lost_competitions": [],
            "won_competitions": [],
            "declared_intents": [],
            "provenance": _projection(LEGACY_ORIGIN, True, [f"claims:{claim_id}"], missing),
        })
        # A named alternative becomes a *competing mechanism* only when the claim also
        # carries an evidence contract naming a real discriminating experiment. Without
        # that, `nearest_alternative` is a noted caveat, and deriving a second mechanism
        # from it would manufacture a competition that the project never declared.
        experiment_id = contract.get("minimal_discriminating_experiment")
        alternative = claim.get("nearest_alternative")
        if (isinstance(alternative, str) and alternative.strip()
                and isinstance(experiment_id, str)
                and view.contains("experiments", experiment_id)):
            alternative_id = LEGACY_ALTERNATIVE_PREFIX + claim_id
            alt_refs = {key: [] for key in REF_KEYS}
            alt_refs["claims"] = [claim_id]
            mechanisms.append({
                "id": alternative_id,
                "statement": alternative,
                "scope": claim.get("scope", ""),
                "structure": {**_empty_structure(), "competes_with": [mechanism_id]},
                "support_level": "hypothesis",
                "support_reasons": ["canonical 的 nearest_alternative 指定的替代解释"],
                "status": "active",
                "stale": bool(stale) or bool(missing),
                "stale_reasons": stale,
                "missing_refs": missing,
                "canonical_refs": {key: list(alt_refs[key]) for key in REF_KEYS},
                "revision_ids": [],
                "fingerprint": stagnation_fingerprint(view, alt_refs),
                "lost_competitions": [],
                "won_competitions": [],
                "declared_intents": [],
                "provenance": _projection(
                    LEGACY_ORIGIN, True,
                    [f"claims:{claim_id}", "claims[].nearest_alternative"], missing),
            })
            conflicting, unknown_predictions = _frozen_prediction_refs(view, experiment_id)
            competitions.append({
                "id": LEGACY_COMPETITION_PREFIX + claim_id,
                "mechanisms": [mechanism_id, alternative_id],
                "shared_explanation": "claim 与其 canonical nearest_alternative 都能解释同一批观察",
                "conflicting_predictions": conflicting,
                "predictions": [],
                "discriminating_intervention": experiment_id,
                "status": "open",
                "conclusion": "",
                "decidable": None,
                "decision_impact": "unknown",
                "canonical_refs": {"claims": [claim_id], "experiments": [experiment_id],
                                   **_empty_ref_tail()},
                "revision_ids": [],
                "stale": bool(stale) or bool(missing),
                "stale_reasons": stale,
                "missing_refs": missing,
                "has_distinguishing_power": False,
                "provenance": _projection(
                    LEGACY_ORIGIN, True,
                    [f"claims:{claim_id}", f"experiments:{experiment_id}"], unknown_predictions),
            })
            if unknown_predictions:
                diagnostics.append(Diagnostic(
                    "CM10", f"competitions[{LEGACY_COMPETITION_PREFIX + claim_id}]",
                    "历史竞争无法判定区分力："
                    + "；".join(unknown_predictions)))

    for hypothesis in view.state.get("hypotheses", []) or []:
        if not isinstance(hypothesis, dict):
            continue
        hypothesis_id = hypothesis.get("id")
        if not isinstance(hypothesis_id, str) or hypothesis_id in covered_hypotheses:
            continue
        refs = {key: [] for key in REF_KEYS}
        refs["hypotheses"] = [hypothesis_id]
        refs["assumptions"] = [ident for ident in _as_list(hypothesis.get("depends_on"))
                           if view.contains("assumptions", ident)]
        refs["literature"] = ([hypothesis["nearest_prior"]]
                          if view.contains("literature", hypothesis.get("nearest_prior")) else [])
        stale, missing = _resolve_refs(view, refs, f"mechanisms[{hypothesis_id}]", diagnostics)
        level, reasons, _ = derive_support(view, refs)
        mechanisms.append({
            "id": LEGACY_MECHANISM_PREFIX + hypothesis_id,
            "statement": _text_or(hypothesis.get("statement")),
            "scope": _text_or(hypothesis.get("scientific_scope")),
            "structure": {
            "core_variables": [],
            "dependencies": [],
            "necessary_conditions": refs["assumptions"],
            "boundaries": [hypothesis.get("scientific_scope")]
                          if _text_or(hypothesis.get("scientific_scope")) else [],
            "invariants": [],
            "counterexamples": [],
            "pending_predictions": [],
            "competes_with": [],
            },
            "support_level": level,
            "support_reasons": reasons,
            "status": "refuted" if level == "refuted" else (
            "dormant" if hypothesis.get("status") in ("archived", "killed") else "active"),
            "stale": bool(stale) or bool(missing),
            "stale_reasons": stale,
            "missing_refs": missing,
            "canonical_refs": {key: list(refs[key]) for key in REF_KEYS},
            "revision_ids": [],
            "fingerprint": stagnation_fingerprint(view, refs),
            "lost_competitions": [],
            "won_competitions": [],
            "declared_intents": [],
            "provenance": _projection(LEGACY_ORIGIN, True, [f"hypotheses:{hypothesis_id}"], missing),
        })

    for experiment in view.state.get("experiments", []) or []:
        if not isinstance(experiment, dict):
            continue
        experiment_id = experiment.get("id")
        if not isinstance(experiment_id, str) or experiment_id in covered_experiments:
            continue
        unexpected = [item for item in _as_list(experiment.get("unexpected"))
                  if isinstance(item, str) and item.strip()]
        failed = experiment.get("status") == "failed"
        if not unexpected and not failed:
            continue
        preregistered = isinstance(experiment.get("preregistration"), dict)
        refs = {key: [] for key in REF_KEYS}
        refs["experiments"] = [experiment_id]
        evidence = [ident for ident in _as_list(experiment.get("known_flaws"))
                if view.contains("failures", ident)]
        refs["failures"] = evidence
        refs["claims"] = [ident for ident in _as_list(experiment.get("claim_targeted"))
                      if view.contains("claims", ident)]
        stale, missing = _resolve_refs(view, refs, f"anomalies[{experiment_id}]", diagnostics)
        unknown: List[str] = []
        if not preregistered:
            unknown.append("该实验没有预注册：历史观察只能标为探索性异常，不得反推预测成功或失败")
        observation = "；".join(unexpected) if unexpected else f"{experiment_id} 以 failed 结束"
        anomalies.append({
            "id": LEGACY_ANOMALY_PREFIX + experiment_id,
            "observation": observation,
            "frozen_prediction": None,
            "reproduced": None,
            "importance": "high" if failed else "medium",
            "open_question": _text_or(experiment.get("interpretation")),
            "related_mechanisms": [],
            "exploratory": not preregistered,
            "canonical_refs": {key: list(refs[key]) for key in REF_KEYS},
            "revision_ids": [],
            "stale": bool(stale) or bool(missing),
            "stale_reasons": stale,
            "missing_refs": missing,
            "provenance": _projection(LEGACY_ORIGIN, True, [f"experiments:{experiment_id}"],
                                  missing + unknown),
        })

    boundaries.extend(_legacy_boundaries(view))
    return {"mechanisms": mechanisms, "anomalies": anomalies,
            "competitions": competitions, "boundaries": boundaries,
            "diagnostics": diagnostics}


def _without_failures(refs: Dict[str, List[str]]) -> Dict[str, List[str]]:
    pruned = {key: list(refs.get(key, [])) for key in REF_KEYS}
    pruned["failures"] = []
    return pruned


def _empty_ref_tail() -> Dict[str, List[str]]:
    return {key: [] for key in REF_KEYS if key != "claims"}


def _text_or(value: Any, fallback: Any = "") -> str:
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(fallback, str):
        return fallback
    return ""


def _pending_predictions(view: CanonicalView, contract: Dict[str, Any]) -> List[str]:
    """Frozen prediction references only. A legacy experiment without a preregistration
    and a criterion contributes nothing; the gap is recorded as `unknown` instead."""
    experiment_id = contract.get("minimal_discriminating_experiment")
    if not isinstance(experiment_id, str):
        return []
    refs, _ = _frozen_prediction_refs(view, experiment_id)
    return refs


def _frozen_prediction_refs(view: CanonicalView, experiment_id: str) -> Tuple[List[str], List[str]]:
    experiment = view.get("experiments", experiment_id)
    if not isinstance(experiment, dict):
        return [], [f"{experiment_id} 不存在"]
    preregistration = experiment.get("preregistration")
    if not isinstance(preregistration, dict):
        return [], [f"{experiment_id} 历史上没有预注册"]
    refs: List[str] = []
    unknown: List[str] = []
    for outcome in preregistration.get("outcomes") or []:
        if not isinstance(outcome, dict):
            continue
        outcome_id = outcome.get("id")
        if not isinstance(outcome_id, str):
            continue
        if isinstance(outcome.get("criterion"), dict):
            refs.append(f"{experiment_id}:{outcome_id}")
        else:
            unknown.append(f"{experiment_id}:{outcome_id} 没有可判定判据")
    return refs, unknown


def _resolve_refs(
    view: CanonicalView,
    refs: Dict[str, List[str]],
    path: str,
    diagnostics: List[Diagnostic],
) -> Tuple[List[str], List[str]]:
    """Shared provenance resolution for legacy derivation."""
    stale: List[str] = []
    missing: List[str] = []
    for key, ident in iter_refs(refs):
        if not view.contains(key, ident):
            missing.append(f"{key}:{ident}")
            diagnostics.append(Diagnostic("CM3", path,
                                      f"引用的 canonical 对象不存在：{key}[{ident}]"))
            continue
        status, reason = view.validity_of(key, ident)
        if status in ("invalid", "stale", "pending"):
            stale.append(f"{key}[{ident}].validity={status}" + (f"（{reason}）" if reason else ""))
        elif status == "unknown":
            stale.append(f"{key}[{ident}] 缺少 validity.status")
    return stale, missing


def _legacy_boundaries(view: CanonicalView) -> List[Dict[str, Any]]:
    """失效边界与禁止重复方向：从 failure memory 与 narrowing repair 投影出来。"""
    boundaries: List[Dict[str, Any]] = []
    for failure in view.state.get("failures", []) or []:
        if not isinstance(failure, dict):
            continue
        for rule in _as_list(failure.get("stop_rules")):
            if not isinstance(rule, dict):
                continue
            boundaries.append({
                "kind": "stop_rule",
                "target": failure.get("id"),
                "scope": rule.get("scope", ""),
                "rule": rule.get("rule", ""),
                "revisit_conditions": rule.get("revisit_conditions", ""),
                "origin": LEGACY_ORIGIN,
            })
        for entry in _as_list(failure.get("negative_knowledge")):
            if not isinstance(entry, dict) or entry.get("retry_allowed") is not False:
                continue
            boundaries.append({
                "kind": "retry_forbidden",
                "target": entry.get("target_id") or failure.get("id"),
                "scope": failure.get("why", ""),
                "rule": entry.get("finding", ""),
                "revisit_conditions": entry.get("revisit_conditions", ""),
                "origin": LEGACY_ORIGIN,
            })
    for failure in view.state.get("failures", []) or []:
        if not isinstance(failure, dict):
            continue
        if failure.get("kind") not in REPEAT_BLOCKING_KINDS:
            continue
        boundaries.append({
            "kind": "failed_repeat",
            "target": failure.get("id"),
            "scope": failure.get("what", ""),
            "rule": f"该方向已被证否或无法复现（kind={failure.get('kind')}）："
                    "不得原样重复，也不得仅换 seed 放行",
            "revisit_conditions": "只有在新的判别证据或明确的 regime 改变下才重开",
            "origin": LEGACY_ORIGIN,
        })
    for repair in view.repairs:
        if not isinstance(repair, dict):
            continue
        if repair.get("disposition") in ("NARROW_SCOPE", "KILL_BRANCH"):
            boundaries.append({
                "kind": "scope_boundary",
                "target": ", ".join(str(t) for t in _as_list(repair.get("targets"))),
                "scope": repair.get("state_delta", ""),
                "rule": repair.get("flaw", ""),
                "revisit_conditions": "",
                "origin": LEGACY_ORIGIN,
            })
    for key in REF_KEYS:
        for ident, entry in sorted(view.by_key.get(key, {}).items()):
            status = (entry.get("validity") or {}).get("status")
            if status in ("invalid", "stale"):
                boundaries.append({
                    "kind": "invalidated_object",
                    "target": f"{key}:{ident}",
                    "scope": (entry.get("validity") or {}).get("reason", ""),
                    "rule": f"{key}[{ident}].validity={status}",
                    "revisit_conditions": "",
                    "origin": LEGACY_ORIGIN,
                })
    boundaries.sort(key=lambda item: (item["kind"], str(item["target"]), item["rule"]))
    return boundaries


def project_strategy(
    state: Dict[str, Any],
    index: Dict[str, Any],
    scheduler: Optional[Dict[str, Any]],
    revisions: Sequence[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Derived scientific-value and strategy view. Telemetry stays labelled as telemetry."""
    if scheduler is None:
        return None
    import strategy_memory as sm
    operators = sm.operator_priors(state, index, scheduler)
    return {
        "source": "derived from state + scheduler.json (telemetry, never evidence)",
        "operators": operators,
        "taste": sm.calibrated_preferences(state, index, scheduler),
        "recommendation": sm.recommend_strategy(state, index, scheduler, revisions),
    }


def build_index(
    state: Dict[str, Any],
    revisions: Sequence[Dict[str, Any]],
    route: str = "",
    insight_cards: Optional[Sequence[Dict[str, Any]]] = None,
    scheduler: Optional[Dict[str, Any]] = None,
    audits: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], List[Diagnostic]]:
    """Build the cognitive index. Pure: no I/O, no mutation of `state`.

    Two sources feed the projection. The revision log carries structure the agent
    recorded while researching; the **legacy derivation** reconstructs the same
    structures from canonical state alone for a project that predates this layer. The
    derivation is a projection, not a fabricated history: entries carry
    `origin: legacy_derivation` and `retrospective: true`, and they disappear as soon as
    a revision covers the same canonical object.
    """
    view = CanonicalView(state)
    builder = _Builder(view, revisions)
    builder.fold()
    mechanisms, anomalies, competitions = builder.project()
    diagnostics = builder.diagnostics

    covered_claims = {ident for mechanism in mechanisms
                      for ident in mechanism["canonical_refs"].get("claims", [])}
    covered_hypotheses = {ident for mechanism in mechanisms
                          for ident in mechanism["canonical_refs"].get("hypotheses", [])}
    covered_experiments = {ident for anomaly in anomalies
                           for ident in anomaly["canonical_refs"].get("experiments", [])}
    legacy = derive_legacy_structures(view, covered_claims, covered_hypotheses,
                                      covered_experiments)
    mechanisms = mechanisms + legacy["mechanisms"]
    anomalies = anomalies + legacy["anomalies"]
    competitions = competitions + legacy["competitions"]
    diagnostics.extend(legacy["diagnostics"])

    duplicates: Dict[str, List[str]] = {}
    for mechanism in mechanisms:
        duplicates.setdefault(mechanism["fingerprint"], []).append(mechanism["id"])
    for fingerprint, ids in sorted(duplicates.items()):
        if len(ids) > 1:
            diagnostics.append(Diagnostic(
                "CM9", "mechanisms[]",
                f"机制 {ids} 的 canonical 锚点集合完全相同（fingerprint {fingerprint[:19]}…）；"
                "实质等价的解释不得当作独立进展"))

    legacy_count = sum(
        1 for mechanism in mechanisms
        if (mechanism.get("provenance") or {}).get("origin") == LEGACY_ORIGIN)
    if not revisions and legacy_count:
        mode = "legacy_derivation"
    elif legacy_count:
        mode = "mixed"
    else:
        mode = "revision_log"

    # One projection, computed once: `build`, `check` and `validate` must agree on it, and
    # a card's class must not depend on which command asked for the index.
    projected = project_insights(state, insight_cards or [], audits)
    index = {
        "_schema": SCHEMA_INDEX,
        "route": route,
        "state_version": view.state_version,
        "provenance_mode": mode,
        "digest": {
            "state": digest_of(state),
            "revisions": digest_of_lines([_strip_internal(r) for r in revisions]),
            "insight_cards": digest_of_lines(
                [_strip_internal(c) for c in (insight_cards or [])]),
            "scheduler": digest_of(scheduler) if scheduler is not None else "",
        },
        "mechanisms": mechanisms,
        "anomalies": anomalies,
        "competitions": competitions,
        "insights": projected["insights"],
        "boundaries": legacy["boundaries"],
        "counts": {
            "mechanisms": len(mechanisms),
            "legacy_mechanisms": legacy_count,
            "anomalies": len(anomalies),
            "competitions": len(competitions),
            "boundaries": len(legacy["boundaries"]),
            "insights": sum(1 for item in projected["insights"]
                            if item.get("derived_class") == "predictive_insight_candidate"),
            "evidence_supported_insights": sum(
                1 for item in projected["insights"]
                if item.get("derived_class") == "evidence_supported_insight"),
            "stale_mechanisms": sum(1 for m in mechanisms if m["stale"]),
            "refuted_mechanisms": sum(1 for m in mechanisms if m["status"] == "refuted"),
        },
        "diagnostics": [d.as_dict() for d in sorted(
            diagnostics, key=lambda d: (d.rule, d.path, d.detail))],
    }
    strategy = project_strategy(state, index, scheduler, revisions)
    if strategy is not None:
        index["strategy"] = strategy
        index["counts"]["discouraged_operators"] = len(strategy["operators"]["discouraged"])
    return index, diagnostics


def _strip_internal(record: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in record.items() if not key.startswith("_")}


def full_index(
    state: Dict[str, Any],
    revisions: Sequence[Dict[str, Any]],
    route: str = "",
    insight_cards: Optional[Sequence[Dict[str, Any]]] = None,
    scheduler: Optional[Dict[str, Any]] = None,
    audits: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], List[Diagnostic]]:
    """The index as written to disk: projection plus the complete diagnostic set.

    A single entry point, so `build`, `validate`, `check`, `brief` and `recall`
    can never disagree about what the index should contain.
    """
    index, build_diagnostics = build_index(state, revisions, route, insight_cards, scheduler,
                                           audits)
    diagnostics = _dedupe(list(build_diagnostics) + validate_revisions(state, revisions))
    diagnostics.extend(project_insights(state, insight_cards or [], audits)["diagnostics"])
    index["diagnostics"] = [d.as_dict() for d in sorted(
        diagnostics, key=lambda d: (d.rule, d.path, d.detail))]
    return index, diagnostics


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_revisions(
    state: Dict[str, Any],
    revisions: Sequence[Dict[str, Any]],
) -> List[Diagnostic]:
    """Validate the append-only revision log against canonical state."""
    view = CanonicalView(state)
    diagnostics: List[Diagnostic] = []
    seen_ids: Dict[str, int] = {}
    last_seq = 0
    for record in revisions:
        path = f"{REVISIONS_NAME}:{record.get('_line', '?')}"
        if record.get("_schema") != SCHEMA_REVISION:
            diagnostics.append(Diagnostic(
                "CM1", path, f"_schema 必须是 {SCHEMA_REVISION!r}"))
        ident = record.get("id")
        if not isinstance(ident, str) or not ident.strip():
            diagnostics.append(Diagnostic("CM1", path, "缺少非空 id"))
        elif ident in seen_ids:
            diagnostics.append(Diagnostic("CM1", path, f"id 重复：{ident}"))
        else:
            seen_ids[ident] = record.get("_line", 0)
        seq = record.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            diagnostics.append(Diagnostic("CM1", path, "seq 必须是正整数"))
        else:
            if seq <= last_seq:
                diagnostics.append(Diagnostic(
                    "CM1", path, f"seq 必须严格递增（当前 {seq}，前一条 {last_seq}）"))
            last_seq = seq
        kind = record.get("kind")
        if kind not in REVISION_KINDS:
            diagnostics.append(Diagnostic("CM1", path, f"未知的事件类型：{kind!r}"))
        if not isinstance(record.get("summary"), str) or not record.get("summary", "").strip():
            diagnostics.append(Diagnostic("CM1", path, "缺少非空 summary"))
        actor = record.get("actor")
        if actor not in REVISION_ACTORS:
            diagnostics.append(Diagnostic(
                "CM1", path, f"actor 必须是 {list(REVISION_ACTORS)} 之一，实际 {actor!r}"))
        version = record.get("at_state_version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 0:
            diagnostics.append(Diagnostic("CM1", path, "at_state_version 必须是非负整数"))
        elif version > view.state_version:
            diagnostics.append(Diagnostic(
                "CM3", path,
                f"at_state_version={version} 超过当前 state_version={view.state_version}；"
                "修订不得指向未来状态"))
        trigger = record.get("trigger")
        if not isinstance(trigger, dict) or not str(trigger.get("kind", "")).strip():
            diagnostics.append(Diagnostic(
                "CM3", path, "缺少 trigger（认知修订必须指明触发它的 canonical 事件或证据）"))
        refs = normalize_refs(record.get("refs"))
        if not any(refs.get(key) for key in REF_KEYS):
            diagnostics.append(Diagnostic(
                "CM3", path, "refs 为空：认知修订必须指向 canonical 状态、实验结果或有效修订记录"))
        for key, ref_ident in iter_refs(refs):
            if not view.contains(key, ref_ident):
                diagnostics.append(Diagnostic(
                    "CM3", path, f"悬空引用 {key}[{ref_ident}]"))
                continue
            status, reason = view.validity_of(key, ref_ident)
            if status in ("invalid", "stale", "pending"):
                diagnostics.append(Diagnostic(
                    "CM3", path,
                    f"引用了失效对象 {key}[{ref_ident}]（{status}）；该修订必须重审或标记不可恢复"))
        for field in ("before", "after"):
            payload = record.get(field)
            if payload is None:
                continue
            if not isinstance(payload, dict):
                diagnostics.append(Diagnostic("CM1", path, f"{field} 必须是对象"))
                continue
            allowed = PAYLOAD_KEYS.get(kind if isinstance(kind, str) else "", ())
            for key in payload:
                if key in FORBIDDEN_REVISION_KEYS:
                    diagnostics.append(Diagnostic(
                        "CM2", path,
                        f"{field}.{key} 被禁止：认知修订不得声明支持等级、Claim 状态或研究锚点"))
                elif key == "declared_support":
                    diagnostics.append(Diagnostic(
                        "CM7", path,
                        "declared_support 只是自评；支持等级一律由 canonical 事实推出，"
                        "该字段会被记录为冲突而不被采用"))
                elif key not in allowed:
                    diagnostics.append(Diagnostic(
                        "CM1", path,
                        f"{field} 含事件类型 {kind!r} 不接受的字段：{key}；"
                        f"该类型允许 {list(allowed)}"))
    return diagnostics


def validate_index(
    state: Dict[str, Any],
    revisions: Sequence[Dict[str, Any]],
    index: Dict[str, Any],
    insight_cards: Optional[Sequence[Dict[str, Any]]] = None,
    scheduler: Optional[Dict[str, Any]] = None,
    audits: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Diagnostic]:
    """Recompute the index and compare. Any drift is a hard violation."""
    diagnostics: List[Diagnostic] = []
    if index.get("_schema") != SCHEMA_INDEX:
        diagnostics.append(Diagnostic(
            "CM3", INDEX_NAME, f"_schema 必须是 {SCHEMA_INDEX!r}"))
    if index.get("state_version") != state.get("state_version"):
        diagnostics.append(Diagnostic(
            "CM3", INDEX_NAME,
            f"索引 state_version={index.get('state_version')} 与 "
            f"canonical state_version={state.get('state_version')} 不一致"))
    digest = index.get("digest") if isinstance(index.get("digest"), dict) else {}
    if digest.get("state") != digest_of(state):
        diagnostics.append(Diagnostic(
            "CM3", INDEX_NAME, "索引的 state 摘要与当前 research-state.json 不一致；必须重建"))
    if digest.get("revisions") != digest_of_lines(
            [_strip_internal(r) for r in revisions]):
        diagnostics.append(Diagnostic(
            "CM3", INDEX_NAME, "索引的 revisions 摘要与当前 model-revisions.jsonl 不一致；必须重建"))
    if digest.get("insight_cards") != digest_of_lines(
            [_strip_internal(c) for c in (insight_cards or [])]):
        diagnostics.append(Diagnostic(
            "CM3", INDEX_NAME, "索引的 insight_cards 摘要与当前 insight-cards.jsonl 不一致；必须重建"))
    if digest.get("scheduler") != (digest_of(scheduler) if scheduler is not None else ""):
        diagnostics.append(Diagnostic(
            "CM3", INDEX_NAME, "索引的 scheduler 摘要与当前 scheduler.json 不一致；必须重建"))
    expected, build_diagnostics = full_index(
        state, revisions, str(index.get("route", "")), insight_cards, scheduler, audits)
    # Diagnostics are advisory output, not projected science: compare the
    # projection itself, so a torn log line cannot masquerade as index drift.
    left = {k: v for k, v in expected.items() if k != "diagnostics"}
    right = {k: v for k, v in index.items() if k != "diagnostics"}
    if canonical_json(left) != canonical_json(right):
        diagnostics.append(Diagnostic(
            "CM3", INDEX_NAME, "索引内容与由 canonical state + revisions 重建的结果不一致"))
    for entry in index.get("mechanisms", []) if isinstance(index.get("mechanisms"), list) else []:
        if not isinstance(entry, dict):
            continue
        level = entry.get("support_level")
        if level not in SUPPORT_LEVELS:
            diagnostics.append(Diagnostic(
                "CM3", f"{INDEX_NAME}:mechanisms[{entry.get('id')}]",
                f"support_level 非法：{level!r}"))
        status = entry.get("status")
        if status not in MECHANISM_STATUSES:
            diagnostics.append(Diagnostic(
                "CM3", f"{INDEX_NAME}:mechanisms[{entry.get('id')}]",
                f"status 非法：{status!r}"))
    for entry in index.get("competitions", []) if isinstance(index.get("competitions"), list) else []:
        if isinstance(entry, dict) and entry.get("status") not in COMPETITION_STATUSES:
            diagnostics.append(Diagnostic(
                "CM3", f"{INDEX_NAME}:competitions[{entry.get('id')}]",
                f"status 非法：{entry.get('status')!r}"))
    # A warning produced by the rebuild describes the *canonical state* (for example a legacy
    # competition whose frozen outcomes have no criterion). It is not a mismatch between the
    # stored index and the rebuild, so it must not be reported as drift — `LH12` treats every
    # diagnostic here as "the index is inconsistent", and that claim would be false.
    diagnostics.extend(hard_only(build_diagnostics))
    return _dedupe(diagnostics)


def _dedupe(diagnostics: Iterable[Diagnostic]) -> List[Diagnostic]:
    seen: Dict[Tuple[str, str, str], Diagnostic] = {}
    for diagnostic in diagnostics:
        seen.setdefault((diagnostic.rule, diagnostic.path, diagnostic.detail), diagnostic)
    return [seen[key] for key in sorted(seen)]


# ---------------------------------------------------------------------------
# Context recovery: hot / warm / cold
# ---------------------------------------------------------------------------

def focus_ids(view: CanonicalView) -> List[str]:
    """Ids the current research question directly needs (hot-memory seed)."""
    focus: List[str] = []
    for uncertainty in view.state.get("uncertainties", []) or []:
        if not isinstance(uncertainty, dict):
            continue
        if uncertainty.get("status") != "open":
            continue
        if uncertainty.get("importance") in ("critical", "high"):
            _push(focus, uncertainty.get("id"))
            test = uncertainty.get("cheapest_discriminating_test")
            if isinstance(test, str) and test != "TBD":
                _push(focus, test)
    for claim in view.state.get("claims", []) or []:
        if isinstance(claim, dict) and claim.get("status") in ("partially-supported", "supported"):
            _push(focus, claim.get("id"))
    for experiment in view.state.get("experiments", []) or []:
        if isinstance(experiment, dict) and experiment.get("status") in ("planned", "running"):
            _push(focus, experiment.get("id"))
    for repair in view.repairs:
        if isinstance(repair, dict) and repair.get("closure") == "ACCEPTED_LIMITATION":
            for target in _as_list(repair.get("targets")):
                if isinstance(target, str):
                    _push(focus, target)
    for hypothesis in view.state.get("hypotheses", []) or []:
        if isinstance(hypothesis, dict) and hypothesis.get("status") in ("active", "elite"):
            _push(focus, hypothesis.get("id"))
    return focus


def _push(target: List[str], value: Any) -> None:
    if isinstance(value, str) and value and value not in target:
        target.append(value)


def recall(
    index: Dict[str, Any],
    state: Dict[str, Any],
    budget: int = DEFAULT_BUDGET,
) -> Dict[str, Any]:
    """Select a bounded, relevant, provenance-carrying context slice."""
    view = CanonicalView(state)
    focus = set(focus_ids(view))
    hot: List[Dict[str, Any]] = []
    warm: List[Dict[str, Any]] = []
    cold: List[Dict[str, Any]] = []

    candidates: List[Tuple[int, int, str, Dict[str, Any]]] = []
    for mechanism in index.get("mechanisms", []) or []:
        refs = set()
        for values in (mechanism.get("canonical_refs") or {}).values():
            if isinstance(values, list):
                refs.update(v for v in values if isinstance(v, str))
        overlap = len(refs & focus)
        candidates.append((-overlap, refs and 0 or 1, str(mechanism.get("id")), mechanism))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))

    for _, _, _, mechanism in candidates:
        entry = {
            "id": mechanism.get("id"),
            "statement": mechanism.get("statement", ""),
            "support_level": mechanism.get("support_level"),
            "status": mechanism.get("status"),
            "scope": mechanism.get("scope", ""),
            "refs": mechanism.get("canonical_refs", {}),
            "stale": mechanism.get("stale", False),
            "origin": (mechanism.get("provenance") or {}).get("origin", REVISION_ORIGIN),
            "retrospective": bool((mechanism.get("provenance") or {}).get("retrospective")),
            "pending_predictions": list((mechanism.get("structure") or {})
                                        .get("pending_predictions") or []),
        }
        if mechanism.get("stale"):
            entry["stale_reasons"] = mechanism.get("stale_reasons", [])
            cold.append(entry)
            continue
        if mechanism.get("status") in ("active", "weakened") and reuse_overlap(mechanism, focus):
            hot.append(entry)
        elif mechanism.get("status") in ("refuted", "weakened"):
            warm.append(entry)
        else:
            cold.append(entry)

    anomalies_hot = [a for a in index.get("anomalies", []) or []
                     if not a.get("stale") and a.get("importance") in ("critical", "high")]
    competitions_open = [c for c in index.get("competitions", []) or []
                         if c.get("status") in ("open", "undecidable_recorded") and not c.get("stale")]

    return {
        "focus": sorted(focus),
        "hot": {"mechanisms": hot, "anomalies": anomalies_hot, "competitions": competitions_open},
        "warm": {"mechanisms": warm},
        "cold": {"mechanisms": cold},
        "failure_constraints": failure_constraints(state),
        "open_obligations": open_obligations(state),
        "boundaries": list(index.get("boundaries") or []),
        "budget": budget,
    }


def reuse_overlap(mechanism: Dict[str, Any], focus: set) -> bool:
    for values in (mechanism.get("canonical_refs") or {}).values():
        if isinstance(values, list) and focus & {v for v in values if isinstance(v, str)}:
            return True
    return False


#: Failure kinds that forbid a plain repeat of the same protocol.
REPEAT_BLOCKING_KINDS: Tuple[str, ...] = ("falsified", "failed-to-reproduce", "unsupported")


def failure_constraints(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Recover failure memory together with its repeat-prohibition conditions.

    Phase 1 requires a new session to recover "历史失败及其禁止重复条件".
    Failure memory is canonical (`failures[]`); this function only selects and
    summarises it, and never invents a condition that the state does not carry.
    """
    constraints: List[Dict[str, Any]] = []
    failures = state.get("failures")
    if not isinstance(failures, list):
        return constraints
    for failure in failures:
        if not isinstance(failure, dict):
            continue
        kind = failure.get("kind")
        stop_rules = [r for r in _as_list(failure.get("stop_rules")) if isinstance(r, dict)]
        negative = [n for n in _as_list(failure.get("negative_knowledge")) if isinstance(n, dict)]
        if not stop_rules and not negative and kind not in REPEAT_BLOCKING_KINDS:
            continue
        retry_flags = [n.get("retry_allowed") for n in negative
                       if isinstance(n.get("retry_allowed"), bool)]
        if any(flag is False for flag in retry_flags):
            retry = "blocked"
        elif any(flag is True for flag in retry_flags):
            retry = "conditional"
        elif kind in REPEAT_BLOCKING_KINDS:
            retry = "blocked"
        else:
            retry = "unknown"
        constraints.append({
            "id": failure.get("id"),
            "kind": kind,
            "what": failure.get("what", ""),
            "retry": retry,
            "stop_rules": [
                {"id": rule.get("id"), "scope": rule.get("scope", ""),
                 "rule": rule.get("rule", ""),
                 "revisit_conditions": rule.get("revisit_conditions", "")}
                for rule in stop_rules
            ],
            "retry_conditions": [n.get("retry_conditions", "") for n in negative
                                 if n.get("retry_conditions")],
            "revisit_conditions": [n.get("revisit_conditions", "") for n in negative
                                   if n.get("revisit_conditions")],
        })
    constraints.sort(key=lambda item: (str(item.get("id")), str(item.get("kind"))))
    return constraints


def open_obligations(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Recover the previous round's decisions and unfinished obligations."""
    obligations: List[Dict[str, Any]] = []
    for repair in (state.get("repairs") if isinstance(state.get("repairs"), list) else []):
        if not isinstance(repair, dict):
            continue
        if repair.get("closure") == "ACCEPTED_LIMITATION":
            obligations.append({
                "kind": "accepted_limitation",
                "flaw": repair.get("flaw", ""),
                "disposition": repair.get("disposition"),
                "state_delta": repair.get("state_delta", ""),
            })
    return obligations


def render_brief(
    index: Dict[str, Any],
    state: Dict[str, Any],
    budget: int = DEFAULT_BUDGET,
) -> str:
    """Render the context-recovery brief. Speculation is always labelled."""
    view = CanonicalView(state)
    selection = recall(index, state, budget)
    lines: List[str] = []
    lines.append("# Cognitive Context Brief")
    lines.append("")
    lines.append("Generated from `research-state.json` + `cognition/model-revisions.jsonl`.")
    lines.append("This file is a rebuildable projection. It is not evidence and not a state.")
    lines.append("Every mechanism line carries its derived support level; a mechanism without")
    lines.append("canonical support appears as `speculative`, never as an established fact.")
    lines.append("Entries marked [RETROSPECTIVE] were reconstructed from canonical state, not")
    lines.append("recorded while researching; they carry no prediction that was never frozen.")
    lines.append("")
    lines.append(f"- route: `{index.get('route', '')}`")
    lines.append(f"- state_version: {index.get('state_version')}")
    lines.append(f"- mechanisms: {index.get('counts', {}).get('mechanisms', 0)}"
                 f"（stale {index.get('counts', {}).get('stale_mechanisms', 0)}）")
    lines.append(f"- competition: {index.get('counts', {}).get('competitions', 0)}")
    lines.append(f"- provenance_mode: {index.get('provenance_mode', 'revision_log')}"
                 f"（legacy 投影 {index.get('counts', {}).get('legacy_mechanisms', 0)} 条）")
    lines.append("")

    lines.append("## Research contract (read-only, human-owned)")
    contract = state.get("contract") if isinstance(state.get("contract"), dict) else {}
    lines.append(f"- goal: {_clip(contract.get('goal', 'TBD'))}")
    lines.append(f"- primary_anchor: {_clip(contract.get('primary_anchor', 'TBD'))}")
    lines.append("")

    lines.append("## Hot memory — what the current question needs now")
    hot = selection["hot"]
    if not hot["mechanisms"]:
        lines.append("- (no mechanism is anchored to the current focus)")
    for entry in hot["mechanisms"]:
        lines.append(
            f"- `{entry['id']}` [{entry['support_level']}/{entry['status']}]"
            f"{_origin_tag(entry)} {_clip(entry['statement'])} ← {_refs(entry['refs'])}")
    for anomaly in hot["anomalies"]:
        lines.append(f"- anomaly `{anomaly['id']}` [{anomaly.get('importance')}] "
                     f"{_clip(anomaly.get('observation', ''))} ← {_refs(anomaly.get('canonical_refs', {}))}")
    for competition in hot["competitions"]:
        lines.append(
            f"- competition `{competition['id']}` [{competition.get('status')}] "
            f"{' vs '.join(competition.get('mechanisms', []))} | "
            f"intervention: {_clip(competition.get('discriminating_intervention', 'TBD'))}")
    lines.append("")

    lines.append("## Warm memory — related history")
    if not selection["warm"]["mechanisms"]:
        lines.append("- (none)")
    for entry in selection["warm"]["mechanisms"]:
        lines.append(f"- `{entry['id']}` [{entry['support_level']}/{entry['status']}]"
                     f"{_origin_tag(entry)} {_clip(entry['statement'])} ← {_refs(entry['refs'])}")
    lines.append("")

    lines.append("## Cold memory — index only")
    cold = selection["cold"]["mechanisms"]
    if not cold:
        lines.append("- (none)")
    for entry in cold:
        reason = "; ".join(entry.get("stale_reasons", []) or []) or entry.get("status", "")
        lines.append(f"- `{entry['id']}` [{entry['support_level']}] {_clip(reason)}")
    lines.append("")

    strategy = index.get("strategy")
    if strategy:
        recommendation = strategy.get("recommendation") or {}
        lines.append("## Scientific value and adaptive discovery")
        lines.append(f"- menu: `{recommendation.get('menu')}` "
                     f"(operator {recommendation.get('operator')}) — "
                     f"{_clip(recommendation.get('reason', ''))}")
        lines.append(f"- alternatives: {', '.join(recommendation.get('alternatives') or [])}")
        lines.append(f"- discouraged operators (admissible, with reactivation conditions): "
                     f"{', '.join(strategy['operators'].get('discouraged') or []) or '(none)'}")
        lines.append(f"- exploration floor: "
                     f"{', '.join(item.get('operator', '') for item in strategy['operators'].get('exploration_floor') or [])}")
        preferences = strategy.get("taste", {}).get("evidence_calibrated") or []
        for item in preferences:
            lines.append(f"- `{item.get('id')}` [{item.get('confidence')}] "
                         f"{_clip(item.get('statement', ''))} ← "
                         f"{_clip(', '.join(item.get('basis') or []), 60)}")
        lines.append(f"- anchor: {_clip((strategy.get('taste') or {}).get('human_specified', {}).get('primary_anchor'))}"
                     "（用户所有，策略学习不得修改）")
        lines.append("")
        lines.append("Telemetry is labelled: this section is derived from state plus scheduler.json and is never evidence.")
        lines.append("")

    lines.append("## Insight candidates")
    insights = index.get("insights") or []
    if not insights:
        lines.append("- (no insight card is registered)")
    for item in insights:
        lines.append(f"- `{item.get('id')}` [derived={item.get('derived_class')}"
                     f" / declared={item.get('declared_class')}] "
                     f"{_clip(item.get('observation', ''))} "
                     f"| prediction: {_clip((item.get('novel_prediction') or {}).get('ref'), 30)} "
                     f"| intervention: {_clip(item.get('discriminating_intervention'), 30)}")
    lines.append("")

    lines.append("## Boundaries — invalidation and forbidden repeats")
    boundaries = selection["boundaries"]
    if not boundaries:
        lines.append("- (no invalidation boundary is recorded)")
    for item in boundaries[:20]:
        lines.append(f"- [{item.get('kind')}] `{item.get('target')}` "
                     f"{_clip(item.get('rule', ''))}")
        if item.get("revisit_conditions"):
            lines.append(f"  - revisit only if: {_clip(item['revisit_conditions'])}")
    if len(boundaries) > 20:
        lines.append(f"- …还有 {len(boundaries) - 20} 条，见 `index.json` 的 boundaries")
    lines.append("")

    lines.append("## Failure memory — what must not be repeated")
    constraints = selection["failure_constraints"]
    if not constraints:
        lines.append("- (no recorded failure constrains the next round)")
    for item in constraints:
        lines.append(f"- `{item['id']}` [{item['kind']}] retry={item['retry']} "
                     f"{_clip(item.get('what', ''))}")
        for rule in item.get("stop_rules", []):
            lines.append(f"  - stop rule `{rule.get('id')}` (scope {_clip(rule.get('scope'), 40)}): "
                         f"{_clip(rule.get('rule', ''))}")
            if rule.get("revisit_conditions"):
                lines.append(f"    revisit only if: {_clip(rule['revisit_conditions'])}")
        for condition in item.get("retry_conditions", []):
            lines.append(f"  - retry only if: {_clip(condition)}")
    lines.append("")

    lines.append("## Previous decision and open obligations")
    decision = state.get("decision") if isinstance(state.get("decision"), dict) else {}
    if decision:
        lines.append(f"- verdict: {_clip(decision.get('verdict', 'TBD'))}"
                     f" | next_phase: {_clip(decision.get('next_phase', 'TBD'))}")
        lines.append(f"- rationale: {_clip(decision.get('rationale', ''))}")
    else:
        lines.append("- (no decision recorded yet)")
    for obligation in selection["open_obligations"]:
        lines.append(f"- accepted limitation [{obligation.get('disposition')}]: "
                     f"{_clip(obligation.get('flaw', ''))}")
    lines.append("")

    diagnostics = index.get("diagnostics", []) or []
    lines.append("## Provenance warnings")
    if not diagnostics:
        lines.append("- (none)")
    for diagnostic in diagnostics[:20]:
        lines.append(f"- {diagnostic.get('rule')} {diagnostic.get('path')} "
                     f"{_clip(diagnostic.get('detail', ''))}")
    if len(diagnostics) > 20:
        lines.append(f"- …还有 {len(diagnostics) - 20} 条，见 `index.json` 的 diagnostics")
    lines.append("")

    lines.append("## Next action")
    lines.append(f"- {_clip(next_action_hint(view, index))}")
    lines.append("")

    text = "\n".join(lines)
    return _enforce_budget(text, budget)


def next_action_hint(view: CanonicalView, index: Dict[str, Any]) -> str:
    undecided = [c for c in index.get("competitions", []) or []
                 if c.get("status") == "open" and not c.get("has_distinguishing_power")]
    if undecided:
        ids = ", ".join(str(c.get("id")) for c in undecided)
        return (f"开放竞争 {ids} 尚无判别干预；先设计能分开两者预测的最小干预，"
                "不要继续增加解释。")
    open_uncertainties = [u for u in view.state.get("uncertainties", []) or []
                          if isinstance(u, dict) and u.get("status") == "open"
                          and u.get("importance") in ("critical", "high")]
    if open_uncertainties:
        first = open_uncertainties[0]
        return (f"最高价值的未决问题：{_clip(first.get('question', ''))}"
                f"（判别测试 {first.get('cheapest_discriminating_test', 'TBD')}）。")
    return "无未决高价值问题；按 scheduler 的 next_action_policy 选择下一动作。"


def _origin_tag(entry: Dict[str, Any]) -> str:
    """Make a reconstructed projection visible; it is never presented as a live record."""
    if entry.get("retrospective"):
        return " [RETROSPECTIVE]"
    return ""


def _refs(refs: Any) -> str:
    if not isinstance(refs, dict):
        return "—"
    parts: List[str] = []
    for key in REF_KEYS:
        values = refs.get(key)
        if isinstance(values, list) and values:
            parts.append(f"{key}:{','.join(str(v) for v in values)}")
    return " ".join(parts) if parts else "—"


def _clip(value: Any, limit: int = VALUE_LIMIT) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _enforce_budget(text: str, budget: int) -> str:
    if budget <= 0 or len(text) <= budget:
        return text
    lines = text.splitlines()
    kept: List[str] = []
    used = 0
    omitted = 0
    for line in lines:
        if used + len(line) + 1 > budget - 80:
            omitted += 1
            continue
        kept.append(line)
        used += len(line) + 1
    kept.append("")
    kept.append(f"_[context budget {budget} 已截断 {omitted} 行；完整内容见 `index.json`]_")
    return "\n".join(kept) + "\n"


# ---------------------------------------------------------------------------
# Snapshot guard: building cognition must not touch canonical state
# ---------------------------------------------------------------------------

def state_fingerprint(path: Path) -> str:
    if not path.is_file():
        raise CognitionError(f"state file not found: {path}")
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------

def load_scheduler(path: Path, *, strict: bool = True) -> Optional[Dict[str, Any]]:
    """Read scheduler telemetry.

    In ordinary research context the scheduler is an *optional* auxiliary input: absence,
    invalid JSON, invalid UTF-8 or a non-object root all mean "telemetry unavailable" and
    must not stop unrelated cognition or research. Pass ``strict=True`` only when the user
    explicitly asked to diagnose that scheduler file and a parse error should be surfaced.
    """
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        if strict:
            raise CognitionError(f"scheduler is not valid JSON: {path} ({exc})") from exc
        return None
    if not isinstance(payload, dict):
        if strict:
            raise CognitionError(f"scheduler root must be an object: {path}")
        return None
    return payload


def projection_inputs(
    state: Dict[str, Any],
    route_dir: Path,
) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """The index inputs that live outside `research-state.json`, read one way only.

    `build`, `check`, `validate` and the Legacy Handoff all rebuild the same index, so they
    must all supply the same inputs. Reading cards in one place and not another made the
    handoff report a false "index drift" for any project holding insight cards or a
    `scheduler.json` — the projection, not the project, was inconsistent.

    The SENA audit artifacts are loaded through their owning module
    (`prediction_compare.load_audits`) so that certification reads the same artifact the
    Structural Equivalence checker validates.
    """
    import prediction_compare as pc
    cognition_dir = route_dir / COGNITION_DIRNAME
    try:
        cards, _ = load_insight_cards(cognition_dir / INSIGHT_CARDS_NAME)
    except (CognitionError, OSError, ValueError):
        cards = []
    # Each auxiliary source is isolated: a corrupt scheduler must not discard valid cards
    # or valid structural-equivalence audits, and vice versa.
    try:
        scheduler = load_scheduler(route_dir / SCHEDULER_NAME, strict=False)
    except (CognitionError, OSError, ValueError, TypeError):
        scheduler = None
    try:
        audits, _ = pc.load_audits(state, route_dir)
    except (OSError, ValueError, CognitionError):
        audits = {}
    return cards, scheduler, audits


def _load_inputs(state_path: Path, cognition_dir: Path):
    """Everything the index builder needs, read once so `build` and `check` agree."""
    state = load_state(state_path)
    revisions, parse_diagnostics = load_revisions(cognition_dir / REVISIONS_NAME)
    # cards / scheduler / audits are optional auxiliary inputs; projection_inputs reads them
    # tolerantly so a corrupt scheduler or audit artifact cannot break a rebuild.
    cards, scheduler, audits = projection_inputs(state, state_path.parent)
    return state, revisions, parse_diagnostics, cards, scheduler, audits


def op_build(state_path: Path, cognition_dir: Path) -> int:
    before = state_fingerprint(state_path)
    state, revisions, parse_diagnostics, cards, scheduler, audits = _load_inputs(
        state_path, cognition_dir)
    index, index_diagnostics = full_index(state, revisions, route_of(state_path), cards, scheduler,
                                          audits)
    diagnostics = _dedupe(list(parse_diagnostics) + list(index_diagnostics))
    index["diagnostics"] = [d.as_dict() for d in sorted(
        diagnostics, key=lambda d: (d.rule, d.path, d.detail))]
    cognition_dir.mkdir(parents=True, exist_ok=True)
    (cognition_dir / INDEX_NAME).write_text(
        json.dumps(index, ensure_ascii=False, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    (cognition_dir / BRIEF_NAME).write_text(
        render_brief(index, state), encoding="utf-8")
    after = state_fingerprint(state_path)
    if before != after:
        print("CM0  canonical state was modified during a cognitive build; aborting",
              file=sys.stderr)
        return EXIT_HARD
    hard = [d for d in diagnostics]
    print(f"built {cognition_dir / INDEX_NAME} "
          f"(mechanisms={len(index['mechanisms'])}, diagnostics={len(hard)})")
    for diagnostic in hard:
        print("  " + diagnostic.render())
    return EXIT_OK


def op_validate(state_path: Path, cognition_dir: Path) -> int:
    state, revisions, parse_diagnostics, cards, scheduler, audits = _load_inputs(
        state_path, cognition_dir)
    diagnostics = list(parse_diagnostics) + validate_revisions(state, revisions)
    index_path = cognition_dir / INDEX_NAME
    if not index_path.is_file():
        diagnostics.append(Diagnostic(
            "CM3-index_absent", INDEX_NAME,
            "索引不存在（可选投影）：需要时运行 build，不影响继续科研"))
    else:
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            diagnostics.append(Diagnostic("CM3", INDEX_NAME, f"索引不是合法 JSON：{exc.msg}"))
            index = None
        if isinstance(index, dict):
            diagnostics.extend(validate_index(state, revisions, index, cards, scheduler,
                                              audits))
    diagnostics = _dedupe(diagnostics)
    hard = hard_only(diagnostics)
    warnings = warnings_only(diagnostics)
    for diagnostic in diagnostics:
        prefix = "[advisory] " if is_warning(diagnostic.rule) else ""
        print(prefix + diagnostic.render())
    print(f"validate: {len(hard)} 处问题（规则 CM1—CM10）"
          + (f"；另有 {len(warnings)} 条 legacy 提示（不阻断）" if warnings else ""))
    return EXIT_OK if not hard else EXIT_HARD


def op_brief(state_path: Path, cognition_dir: Path, out: Optional[Path], budget: int) -> int:
    state, revisions, _, cards, scheduler, audits = _load_inputs(state_path, cognition_dir)
    index, _ = full_index(state, revisions, route_of(state_path), cards, scheduler, audits)
    text = render_brief(index, state, budget)
    target = out or (cognition_dir / BRIEF_NAME)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"brief written to {target} ({len(text)} chars, budget {budget})")
    return EXIT_OK


def op_recall(state_path: Path, cognition_dir: Path, budget: int) -> int:
    state, revisions, _, cards, scheduler, audits = _load_inputs(state_path, cognition_dir)
    index, _ = full_index(state, revisions, route_of(state_path), cards, scheduler, audits)
    print(json.dumps(recall(index, state, budget), ensure_ascii=False, indent=2))
    return EXIT_OK


def op_check(state_path: Path, cognition_dir: Path) -> int:
    before = state_fingerprint(state_path)
    state, revisions, parse_diagnostics, cards, scheduler, audits = _load_inputs(
        state_path, cognition_dir)
    index, index_diagnostics = full_index(state, revisions, route_of(state_path), cards, scheduler,
                                          audits)
    diagnostics = list(parse_diagnostics) + list(index_diagnostics)
    index_path = cognition_dir / INDEX_NAME
    if index_path.is_file():
        try:
            stored = json.loads(index_path.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                diagnostics.extend(validate_index(state, revisions, stored, cards, scheduler,
                                              audits))
        except json.JSONDecodeError as exc:
            diagnostics.append(Diagnostic("CM3", INDEX_NAME, f"索引不是合法 JSON：{exc.msg}"))
    else:
        diagnostics.append(Diagnostic(
            "CM3-index_absent", INDEX_NAME,
            "索引不存在（可选投影）：需要时运行 build，不影响继续科研"))
    brief_path = cognition_dir / BRIEF_NAME
    if index_path.is_file() and brief_path.is_file():
        expected = render_brief(index, state)
        actual = brief_path.read_text(encoding="utf-8")
        if expected != actual:
            diagnostics.append(Diagnostic(
                "CM3", BRIEF_NAME, "context brief 不是由当前 state 与 revisions 生成；先运行 build"))
    elif brief_path.exists():
        diagnostics.append(Diagnostic("CM3", BRIEF_NAME, "brief 存在但索引缺失"))
    diagnostics = _dedupe(diagnostics)
    if state_fingerprint(state_path) != before:
        diagnostics.append(Diagnostic("CM0", STATE_NAME, "认知检查过程修改了 canonical state"))
    hard = hard_only(diagnostics)
    warnings = warnings_only(diagnostics)
    for diagnostic in diagnostics:
        prefix = "[advisory] " if is_warning(diagnostic.rule) else ""
        print(prefix + diagnostic.render())
    print(f"check: {len(hard)} 处问题（规则 CM1—CM10）"
          + (f"；另有 {len(warnings)} 条 legacy 提示（不阻断）" if warnings else ""))
    return EXIT_OK if not hard else EXIT_HARD


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------

def _selftest_state() -> Dict[str, Any]:
    version = 4
    validity = lambda reason: {"status": "valid", "reason": reason, "since_state_version": version}
    return {
        "state_version": version,
        "contract": {"goal": "判断机制 M 是否解释目标现象", "primary_anchor": "phenomenon",
                     "constraints": [], "resources": [],
                     "provisional_anchor_rationale": "先形式化", "out_of_scope": []},
        "claims": [{
            "id": "C1", "statement": "机制 M 解释目标现象", "parent": None, "subclaims": [],
            "status": "partially-supported", "supporting_evidence": ["E1"], "refuting_evidence": [],
            "nearest_alternative": "替代机制 N", "falsifier": "干预 I 后现象消失", "scope": "数据集 A",
            "known_flaws": [], "depends_on": [], "validity": validity("已按预注册写入"),
        }],
        "evidence": [{
            "id": "E1", "kind": "experiment", "supports": ["C1"], "contradicts": [],
            "strength": "strong", "scope": "数据集 A", "epistemic_status": "Observed",
            "source_ref": "X1（seed=0）", "verification_tier": "T2", "depends_on": ["X1"],
            "validity": validity("X1 已 done"),
        }],
        "assumptions": [{"id": "AS1", "statement": "测量无偏", "status": "explicit",
                         "challenged_by": [], "if_false": "现象不可归因",
                         "depends_on": [], "validity": validity("仍被接受")}],
        "hypotheses": [{
            "id": "H1", "statement": "机制 M 是主因",
            "structural_signature": {"assumption_distance": 1, "formulation_distance": 1,
                                     "representation_distance": 0, "theory_lens_distance": 1,
                                     "mechanism_distance": 2},
            "novelty_source": "迁移", "theory_lens": "逆问题", "nearest_prior": "LIT1",
            "falsifier": "干预 I 无效", "expected_information_gain": 0.4, "status": "elite",
            "niche": "mechanism-shift", "island": "P2", "generation": 0,
            "operator": "assumption_breaker", "parents": [], "depends_on": ["AS1"],
            "validity": validity("AS1 未推翻"), "scientific_scope": None,
        }],
        "experiments": [{
            "id": "X1", "parent": None, "stage": "X3", "claim_targeted": ["C1"],
            "alternative_targeted": ["ALT-1"], "code_commit": "abc123", "data_split": "A/train",
            "seed": 0, "metric": "效应量", "result": "效应量 0.8", "interpretation": "初步",
            "unexpected": [], "known_flaws": [], "next_branches": [], "status": "done",
            "preregistration": {"frozen_at_state_version": 3, "outcomes": [
                {"id": "O1", "observation": "效应量 ≥ 0.5",
                 "update": [{"target": "C1", "op": "strengthen"}]}]},
            "result_at_state_version": 4, "depends_on": [], "validity": validity("按预注册写入"),
            "outcome_analysis": None, "execution_protocol": None,
        }],
        "literature": [{"id": "LIT1", "ref": "[Author, Venue/Year]", "relation": "shares-structure",
                        "depends_on": [], "validity": validity("未受波及")}],
        "failures": [], "uncertainties": [{
            "id": "U1", "question": "机制 M 是否在数据集 B 上成立？", "importance": "high",
            "uncertainty": "high", "cheapest_discriminating_test": "TBD", "status": "open",
            "depends_on": [], "validity": validity("未受波及"),
        }],
        "assurance": [], "repairs": [],
    }


def _selftest_revisions() -> List[Dict[str, Any]]:
    def record(ident, seq, kind, subject, refs, after, actor="R3", version=4):
        return {"_schema": SCHEMA_REVISION, "id": ident, "seq": seq, "kind": kind,
                "subject": subject, "actor": actor, "at_state_version": version,
                "summary": f"{kind} for {subject}",
                "trigger": {"kind": "experiment_result", "ref": "X1"},
                "refs": refs, "after": after}
    return [
        record("REV1", 1, "mechanism_create", "M1",
               {"hypotheses": ["H1"], "assumptions": ["AS1"]},
               {"statement": "解耦带来增益", "core_variables": ["耦合强度"],
                "necessary_conditions": ["测量无偏"], "pending_predictions": ["PR1"]}),
        record("REV2", 2, "mechanism_create", "M2",
               {"claims": ["C1"], "evidence": ["E1"]},
               {"statement": "耦合强度决定落差", "pending_predictions": ["PR2"]}),
        record("REV3", 3, "competition_open", "CP1",
               {"claims": ["C1"], "evidence": ["E1"]},
               {"mechanisms": ["M1", "M2"], "shared_explanation": "两者都能解释数据集 A 的落差",
                "conflicting_predictions": ["PR1 在数据集 B 预测增益", "PR2 在数据集 B 预测无增益"],
                "discriminating_intervention": "X1",
                "discrimination_rule": {"statistic": "difference_of_means",
                                        "min_separation": 0.2}}, actor="R6"),
        record("REV4", 4, "anomaly_record", "AN1",
               {"experiments": ["X1"], "evidence": ["E1"]},
               {"observation": "数据集 B 上落差反转", "importance": "high",
                "reproduced": False, "open_question": "反转是否来自实现错误？"}),
    ]


def selftest() -> int:
    failures = 0

    def check(name: str, condition: bool) -> None:
        nonlocal failures
        if not condition:
            failures += 1
            print(f"[FAIL] {name}")

    state = _selftest_state()
    revisions = _selftest_revisions()
    index, diagnostics = build_index(state, revisions, "A")
    check("clean fixture builds without diagnostics",
          [d for d in diagnostics if d.rule != "CM8"] == [])
    check("two mechanisms survive competition", len(index["mechanisms"]) == 2)
    check("competition recorded", len(index["competitions"]) == 1)
    check("M2 is experiment-supported",
          next(m for m in index["mechanisms"] if m["id"] == "M2")["support_level"]
          == "experiment_supported")
    check("M1 stays at hypothesis level: a proposed explanation is not evidence",
          next(m for m in index["mechanisms"] if m["id"] == "M1")["support_level"] == "hypothesis")
    check("build is deterministic", canonical_json(build_index(state, revisions, "A")[0])
          == canonical_json(index))
    check("revision validation clean", validate_revisions(state, revisions) == [])

    # self-certification must be rejected, not honoured
    forged = list(revisions) + [{
        "_schema": SCHEMA_REVISION, "id": "REV5", "seq": 5, "kind": "mechanism_revise",
        "subject": "M1", "actor": "R3", "at_state_version": 4, "summary": "claim support",
        "trigger": {"kind": "experiment_result", "ref": "X1"},
        "refs": {"hypotheses": ["H1"]}, "after": {"epistemic_status": "experiment_supported"},
    }]
    forged_diagnostics = validate_revisions(state, forged)
    check("declared epistemic_status is a hard violation",
          any(d.rule == "CM2" for d in forged_diagnostics))

    # declared_support is recorded as a conflict and never adopted
    conflict = list(revisions) + [{
        "_schema": SCHEMA_REVISION, "id": "REV6", "seq": 5, "kind": "mechanism_revise",
        "subject": "M1", "actor": "R3", "at_state_version": 4, "summary": "self rating",
        "trigger": {"kind": "experiment_result", "ref": "X1"},
        "refs": {"hypotheses": ["H1"]}, "after": {"declared_support": "experiment_supported"},
    }]
    conflict_index, _ = build_index(state, conflict, "A")
    m1 = next(m for m in conflict_index["mechanisms"] if m["id"] == "M1")
    check("self-declared support is not adopted", m1["support_level"] == "hypothesis")
    check("self-declared support raises a conflict diagnostic",
          any(d["rule"] == "CM7" for d in conflict_index["diagnostics"]))

    # an invalidated evidence source marks derived memory stale
    stale_state = json.loads(json.dumps(state))
    stale_state["evidence"][0]["validity"]["status"] = "invalid"
    stale_state["evidence"][0]["validity"]["reason"] = "源实验作废"
    stale_index, stale_diagnostics = build_index(stale_state, revisions, "A")
    m2 = next(m for m in stale_index["mechanisms"] if m["id"] == "M2")
    check("invalidated evidence makes derived memory stale", m2["stale"] is True)
    check("invalidated evidence is reported", any(d.rule == "CM3" for d in stale_diagnostics))

    # missing reference detection
    broken = list(revisions) + [{
        "_schema": SCHEMA_REVISION, "id": "REV7", "seq": 5, "kind": "mechanism_create",
        "subject": "M3", "actor": "R3", "at_state_version": 4, "summary": "dangling",
        "trigger": {"kind": "experiment_result", "ref": "X9"}, "refs": {"claims": ["C404"]},
        "after": {"statement": "无来源的机制"},
    }]
    check("dangling reference is detected",
          any(d.rule == "CM3" and "C404" in d.detail for d in validate_revisions(state, broken)))

    # index drift detection
    drifted = json.loads(json.dumps(index))
    drifted["mechanisms"][0]["support_level"] = "experiment_supported"
    check("index drift is detected", any(d.rule == "CM3" for d in validate_index(state, revisions, drifted)))

    # context recovery
    brief = render_brief(index, state)
    check("brief labels support levels",
          "hypothesis" in brief and "experiment_supported" in brief)
    check("brief states it is not evidence", "not evidence and not a state" in brief)
    selection = recall(index, state)
    check("stale mechanisms never enter hot memory",
          all(not m["stale"] for m in selection["hot"]["mechanisms"]))
    bounded = render_brief(index, state, budget=400)
    check("brief honours the context budget", len(bounded) <= 600)

    # state immutability
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        state_path = root / STATE_NAME
        state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        cognition_dir = root / COGNITION_DIRNAME
        cognition_dir.mkdir()
        (cognition_dir / REVISIONS_NAME).write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in revisions) + "\n",
            encoding="utf-8")
        before = state_fingerprint(state_path)
        check("build exits 0", op_build(state_path, cognition_dir) == EXIT_OK)
        check("build never modifies canonical state", state_fingerprint(state_path) == before)
        check("validate exits 0 after build", op_validate(state_path, cognition_dir) == EXIT_OK)
        check("check exits 0 after build", op_check(state_path, cognition_dir) == EXIT_OK)
        state_path.write_text(json.dumps(_selftest_state() | {"state_version": 5},
                                         ensure_ascii=False), encoding="utf-8")
        check("stale index is detected after a state change",
              op_check(state_path, cognition_dir) == EXIT_HARD)

    print(f"selftest: {'PASS' if failures == 0 else 'FAIL'} ({failures} failures)")
    return EXIT_OK if failures == 0 else EXIT_ERROR


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # noqa: D401 - argparse hook
        self.print_usage(sys.stderr)
        print(f"argument error: {message}", file=sys.stderr)
        raise SystemExit(EXIT_ERROR)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(description="Cognitive Insight Engine — persistent cognitive memory")
    parser.add_argument("command", nargs="?",
                        choices=["build", "validate", "brief", "check", "recall"])
    parser.add_argument("--state", help="path to research-state.json")
    parser.add_argument("--cognition", help="path to the cognition directory")
    parser.add_argument("--out", help="output path for the brief")
    parser.add_argument("--budget", type=int, default=DEFAULT_BUDGET,
                        help="context brief character budget")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--list-kinds", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.selftest:
        return selftest()
    if args.list_kinds:
        for kind in REVISION_KINDS:
            print(kind)
        return EXIT_OK
    if not args.command:
        build_parser().print_usage(sys.stderr)
        print("argument error: a command is required", file=sys.stderr)
        return EXIT_ERROR
    if not args.state:
        print("argument error: --state is required", file=sys.stderr)
        return EXIT_ERROR
    state_path = Path(args.state).expanduser()
    cognition_dir = cognition_dir_for(
        state_path, Path(args.cognition).expanduser() if args.cognition else None)
    try:
        if args.command == "build":
            # v2.1.0 storage gate: cognitive projections are derived writes — a
            # v3.0：只有旧根的项目直接继续（零迁移）；两根并存才算真实歧义。
            try:
                import rlp_paths as _rlp
            except ImportError:
                _rlp = None
            if _rlp is not None and getattr(args, "state", None):
                _project = _rlp.project_root_from_state(Path(args.state).expanduser().resolve())
                _report = _rlp.runtime_status(_project)
                if _report["status"] == _rlp.RUNTIME_STATUS_AMBIGUOUS:
                    raise _rlp.AmbiguousStorageRoot(_report["reason"])
                if _report["status"] == _rlp.RUNTIME_STATUS_INVALID:
                    raise _rlp.InvalidStorageRoot(_report["reason"])
                # cooperative maintenance lock: derived projections are control-plane writes
                with _rlp.maintenance_guard(_project):
                    return op_build(state_path, cognition_dir)
            return op_build(state_path, cognition_dir)
        if args.command == "validate":
            return op_validate(state_path, cognition_dir)
        if args.command == "brief":
            return op_brief(state_path, cognition_dir,
                            Path(args.out).expanduser() if args.out else None, args.budget)
        if args.command == "check":
            return op_check(state_path, cognition_dir)
        if args.command == "recall":
            return op_recall(state_path, cognition_dir, args.budget)
    except CognitionError as exc:
        print(f"environment error: {exc}", file=sys.stderr)
        return EXIT_ENV
    print(f"argument error: unknown command {args.command!r}", file=sys.stderr)
    return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
