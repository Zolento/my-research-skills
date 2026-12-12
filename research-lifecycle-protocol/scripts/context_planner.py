#!/usr/bin/env python3
"""context_planner.py — 按需文档发现与章节读取工具。

职责边界
--------
它**不判断科研执行资格**，不路由意图（那是 `preset_router.py`），也不产生门禁。
它只回答一个问题：

> 给定入口、选中的预设、领域与当前任务，哪些文档与章节与此相关，哪些已真正读取，
> 哪些只是引用，哪些缺失，以及大约需要多少上下文。

`loaded` 只表示**实际读取并返回正文**。`missing` / `referenced` / `available` 只是导航信息，
**不构成科研阻塞**。缺少某个参考文件时如实报告，由调用方决定是否换来源或继续。

旧版 `required` / `blocked_missing` / `can_proceed` / `gates_remaining` / stage gate 的
执行许可语义已废弃。为兼容历史 CLI，仍输出 `required`（改称“优先读取”）与
`blocked_missing`（改称“缺失资料”），但它们**不参与任何科研执行判断**。

Usage
-----
    python3 scripts/context_planner.py list
    python3 scripts/context_planner.py plan --entry continue-research --preset research-loop
    python3 scripts/context_planner.py plan --preset research-audit --domain mri-reconstruction --json
    python3 scripts/context_planner.py load --preset research-loop          # 真正读盘并填 loaded
    python3 scripts/context_planner.py check                                # 校验 registry 的依赖声明
    python3 scripts/context_planner.py --selftest

Exit codes: 0 ok, 1 argument error, 3 registry/config problem.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import section_index as si

SCHEMA_PLAN = "research-idea-pipeline/context-plan@1"
SCHEMA_CONTEXT_DECL = "research-idea-pipeline/context-declarations@1"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_HARD = 3
EXIT_ENV = 4

SKILL_ROOT = Path(__file__).resolve().parent.parent
REGISTRY_NAME = "preset-registry.json"
SHARED_CONTRACT_NAME = "shared-contract.md"
SKILL_DOC_NAME = "SKILL.md"

#: 加载状态。`required` 现在只表示“本任务优先读取”，不是执行前置。
LOAD_STATES: Tuple[str, ...] = (
    "loaded", "required", "conditional", "referenced",
    "available", "not_loaded", "missing",
)

#: 四类预算分开算，只影响“这次加载多少”，不影响科研执行资格。
BUDGETS: Dict[str, int] = {
    "protocol_chars": 60_000,
    "research_chars": 12_000,
    "evidence_chars": 20_000,
    "tool_chars": 8_000,
}

#: 永远不截断的内容类别。超预算时宁可分批，也不静默切掉这些。
NEVER_TRUNCATE: Tuple[str, ...] = (
    "安全约束", "权限边界", "冻结条件", "会改变本轮决定的关键反例",
)

#: 授权等级标签：只用于**报告**，不用于授予权限，也不参与执行判断。
AUTHORIZATION_LEVELS: Tuple[str, ...] = ("read_only", "advisory", "execute")


# ---------------------------------------------------------------------------
# 注册表与领域
# ---------------------------------------------------------------------------

def load_registry(root: Optional[Path] = None) -> Dict[str, Any]:
    root = root or SKILL_ROOT
    return json.loads((root / REGISTRY_NAME).read_text(encoding="utf-8"))


def presets_by_id(registry: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {preset["preset_id"]: preset for preset in registry.get("presets") or []}


def domain_profile_dir(domain: str, root: Optional[Path] = None) -> Path:
    root = root or SKILL_ROOT
    return root / "domain-profiles" / domain


def domain_available(domain: str, root: Optional[Path] = None) -> bool:
    return (domain_profile_dir(domain, root) / "PROFILE.md").is_file()


def _resolve_domain_placeholder(path: str, domain: Optional[str]) -> str:
    if "<profile>" in path:
        if not domain:
            return path
        return path.replace("<profile>", domain)
    return path


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# 计划（纯函数）
# ---------------------------------------------------------------------------

SECTION_SEP = "#"


def split_requirement(rel: str) -> Tuple[str, Optional[str]]:
    """把 `"references/x.md#查询"` 拆成 (路径, 章节查询)。"""
    if SECTION_SEP in rel:
        path, _, query = rel.partition(SECTION_SEP)
        return path, (query.strip() or None)
    return rel, None


def section_text(text: str, query: str) -> Tuple[str, List[str]]:
    """按标题文本命中章节，返回 (正文字符串, section_id 列表)。"""
    sections = si.split_sections(text)
    picked = [section for section in sections
              if query.lower() in section["title"].lower()]
    if not picked:
        return "", []
    return "\n".join(section["text"] for section in picked), [s["id"] for s in picked]


def _entry(rel: str, *, layer: str, reason: str, root: Path,
           kind: str = "document") -> Dict[str, Any]:
    path_rel, query = split_requirement(rel)
    path = root / path_rel
    exists = path.is_file()
    full = path.read_text(encoding="utf-8") if exists else ""
    sections: List[str] = []
    text = full
    if exists and query:
        text, sections = section_text(full, query)
        if not sections:
            exists = False
    return {
        "path": rel,
        "doc": path_rel,
        "section_query": query,
        "sections": sections,
        "kind": kind,
        "layer": layer,
        "reason": reason,
        "exists": exists,
        "chars": len(text),
        "bytes": len(text.encode("utf-8")) if exists else 0,
        "digest": _digest(text) if exists else None,
        "full_chars": len(full),
    }


def plan(
    *,
    entry: str,
    preset_id: Optional[str],
    root: Optional[Path] = None,
    stage: Optional[str] = None,
    authorization: str = "read_only",
    domain: Optional[str] = None,
    state_version: Optional[int] = None,
    blockers: Sequence[str] = (),
    conditional_active: Sequence[str] = (),
    domain_slices: Sequence[str] = (),
    include_deep: bool = False,
) -> Dict[str, Any]:
    """产出这一轮的文档读取建议。**纯函数**，不写盘。

    `required` 是“优先读取”，缺失只进入 `missing` / `blocked_missing`，不阻塞科研。
    `stage`、`blockers` 仅为兼容旧 CLI 而保留，只作为提示，不产生门禁。
    """
    root = root or SKILL_ROOT
    registry = load_registry(root)
    presets = presets_by_id(registry)

    if authorization not in AUTHORIZATION_LEVELS:
        return {"status": "FAIL", "schema": SCHEMA_PLAN,
                "error": f"unknown authorization level: {authorization}"}

    problems: List[str] = []
    missing: List[Dict[str, Any]] = []

    # 1) L0 恒在。
    required: List[Dict[str, Any]] = [
        _entry(SKILL_DOC_NAME, layer="L0", reason="L0 常驻核心，每次激活 RLP 都加载",
               root=root),
    ]

    # 2) 选中预设的声明。
    context: Dict[str, Any] = {}
    if not preset_id:
        context = (registry.get("entry_context") or {}).get(entry) or {}
        if not context:
            available = [item["preset_id"] for item in registry.get("presets") or []
                         if item.get("entry") == entry]
            problems.append(
                f"NEEDS_PRESET: entry {entry} 需要先选定一个预设"
                + (f"（可选：{', '.join(sorted(available))}）" if available else ""))
        for rel in context.get("required") or []:
            rel = _resolve_domain_placeholder(rel, domain)
            probe = _entry(rel, layer="L1", reason=f"{entry} 入口建议读取", root=root)
            if not probe["exists"]:
                missing.append({"path": rel, "reason": f"{entry} 声明要读但文件或章节不存在"})
                continue
            required.append(probe)
    if preset_id:
        preset = presets.get(preset_id)
        if preset is None:
            problems.append(f"unknown preset: {preset_id}")
        else:
            if preset.get("entry") != entry:
                problems.append(
                    f"preset {preset_id} belongs to entry {preset['entry']}, not {entry}")
            context = preset.get("context") or {}
            if not context:
                problems.append(f"preset {preset_id} declares no context block")
            protocol = f"presets/{preset_id}.md"
            if not (root / protocol).is_file():
                missing.append({"path": protocol, "reason": "预设正文缺失"})
            else:
                required.append(_entry(protocol, layer="L1",
                                      reason="选中的唯一一个 Preset 正文", root=root))
            for rel in context.get("required") or []:
                rel = _resolve_domain_placeholder(rel, domain)
                if rel == protocol:
                    continue
                probe = _entry(rel, layer="L1",
                               reason=f"{preset_id} 建议读取", root=root)
                if not probe["exists"]:
                    missing.append({"path": rel, "reason": "预设声明要读但文件或章节不存在"})
                    continue
                required.append(probe)

    # 3) 条件加载：when 命中才进入优先读取。
    active_names = set(conditional_active)
    conditional: List[Dict[str, Any]] = []
    for cond in context.get("conditional") or []:
        when = cond.get("when")
        is_active = when in active_names
        items = []
        for rel in cond.get("load") or []:
            rel = _resolve_domain_placeholder(rel, domain)
            item = _entry(rel, layer="L1", reason=f"条件加载：{when}", root=root)
            item["active"] = is_active
            if is_active and not item["exists"]:
                missing.append({"path": rel, "reason": f"条件 {when} 命中但文件或章节缺失"})
            if is_active and item["exists"]:
                required.append(dict(item))
            items.append(item)
        conditional.append({"when": when, "active": is_active, "items": items})

    # 4) 领域扩展：显式激活才加载。
    domain_block: Dict[str, Any] = {"declared": bool(domain), "profile": domain}
    if domain:
        profile_dir = domain_profile_dir(domain, root)
        if not (profile_dir / "PROFILE.md").is_file():
            domain_block["available"] = False
            missing.append({"path": f"domain-profiles/{domain}/PROFILE.md",
                            "reason": "声明了领域但 Profile 不存在"})
        else:
            domain_block["available"] = True
            domain_block["slices"] = sorted(
                str(path.relative_to(root)) for path in profile_dir.glob("*.md")
                if path.name != "PROFILE.md")
            required.append(_entry(f"domain-profiles/{domain}/PROFILE.md", layer="L1",
                                   reason=f"领域 {domain} 已激活", root=root))
            for name in domain_slices:
                rel = f"domain-profiles/{domain}/{name}.md"
                probe = _entry(rel, layer="L1", reason=f"领域切片：{name}", root=root)
                if not probe["exists"]:
                    missing.append({"path": rel, "reason": f"请求的领域切片不存在：{name}"})
                    continue
                required.append(probe)
                domain_block.setdefault("loaded_slices", []).append(name)

    # 5) 深层参考：默认 available。
    deep: List[Dict[str, Any]] = []
    for rel in context.get("deep_references") or []:
        rel = _resolve_domain_placeholder(rel, domain)
        item = _entry(rel, layer="L2", reason="深层参考，允许不读", root=root)
        if include_deep and item["exists"]:
            item["layer"] = "L1"
            item["reason"] = "本轮显式要求深层参考"
            required.append(dict(item))
        deep.append(item)
    available = [item for item in deep if item["layer"] == "L2"]

    # 6) 明确不加载。
    not_loaded: List[Dict[str, Any]] = []
    loaded_paths = {item["path"] for item in required}
    deep_paths = {item["path"] for item in deep}
    seen: set = set()
    for other in sorted(presets):
        if other == preset_id:
            continue
        rel = f"presets/{other}.md"
        if rel in seen:
            continue
        seen.add(rel)
        not_loaded.append({"path": rel, "reason": "未选中的预设"})
    for path in si.indexed_paths(root):
        if path in loaded_paths or path in deep_paths or path in seen:
            continue
        seen.add(path)
        not_loaded.append({"path": path, "reason": "本次任务不需要"})

    # 7) 预算：分开计，不静默截断；超预算只是提示分批。
    protocol_chars = sum(item["chars"] for item in required if item["layer"] in ("L0", "L1"))
    over_protocol = protocol_chars > BUDGETS["protocol_chars"]
    uncovered = [item["path"] for item in required] if over_protocol else []
    budget = {
        "limits": dict(BUDGETS),
        "used": {"protocol_chars": protocol_chars, "research_chars": 0,
                 "evidence_chars": 0, "tool_chars": 0},
        "over_budget": over_protocol,
        "uncovered": uncovered,
        "never_truncate": list(NEVER_TRUNCATE),
        "policy": ("超预算只建议分批加载，不静默截断，也不影响科研执行资格。"),
    }

    # 8) 兼容提示：stage/blockers 仅作为上下文提示，不产生门禁。
    hints: List[str] = []
    if stage:
        hints.append(f"stage hint: {stage}")
    for item in blockers:
        hints.append(f"context note: {item}")

    core = {
        "schema": SCHEMA_PLAN,
        "skill_version": _skill_version(root),
        "entry": entry,
        "preset_id": preset_id,
        "stage": stage,
        "authorization": authorization,
        "domain": domain,
        "domain_block": domain_block,
        "state_version": state_version,
        "blockers": list(blockers),
        "required": required,
        "conditional": conditional,
        "deep_references": deep,
        "available": available,
        "loaded": [],
        "referenced": [item["path"] for item in deep],
        "not_loaded": not_loaded,
        # 兼容字段：现在等价于 missing（缺失资料），不表示科研阻塞。
        "blocked_missing": missing,
        "missing": missing,
        "budget": budget,
        # can_proceed 恒为 True：文档读取从不决定能否开展科研。
        "can_proceed": True,
        "problems": problems,
        "hints": hints,
        "navigation_only": True,
        "state_semantics": {
            "loaded": "已实际读取并返回正文（execute 之后才非空）",
            "required": "本任务优先读取（不是执行前置）",
            "conditional": "满足 when 才建议读",
            "referenced": "只给路径，未读正文",
            "available": "可选深层材料",
            "not_loaded": "本次明确未读",
            "missing": "建议读但当前不可用；如实报告，不阻塞科研",
        },
    }
    core["plan_digest"] = _digest(json.dumps(core, ensure_ascii=False, sort_keys=True))
    core["status"] = "PASS" if not problems and not missing else "ADVISORY"
    return core


def _skill_version(root: Path) -> Optional[str]:
    text = (root / SKILL_DOC_NAME).read_text(encoding="utf-8")
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("version:"):
            return stripped.split(":", 1)[1].strip().strip('"').strip("'")
    return None


# ---------------------------------------------------------------------------
# 真正读盘：loaded 才有内容
# ---------------------------------------------------------------------------

def execute(plan_payload: Dict[str, Any], root: Optional[Path] = None,
            budget_key: str = "protocol_chars") -> Dict[str, Any]:
    """读 `required` 里的正文，填 `loaded`。缺失项进 `missing`，**不阻塞科研**。"""
    root = root or SKILL_ROOT
    payload = json.loads(json.dumps(plan_payload))
    loaded: List[Dict[str, Any]] = []
    missing: List[Dict[str, Any]] = []
    total = 0
    file_cache: Dict[str, str] = {}
    for item in payload.get("required") or []:
        doc_rel = item.get("doc") or split_requirement(item["path"])[0]
        path = root / doc_rel
        if not path.is_file():
            missing.append({"path": item["path"], "doc": doc_rel, "reason": "建议资料缺失"})
            continue
        if doc_rel not in file_cache:
            file_cache[doc_rel] = path.read_text(encoding="utf-8")
        full = file_cache[doc_rel]
        query = item.get("section_query") or split_requirement(item["path"])[1]
        text = full
        sections: List[str] = []
        if query:
            text, sections = section_text(full, query)
            if not sections:
                missing.append({"path": item["path"], "doc": doc_rel,
                                "reason": f"section query 未命中：{query}"})
                continue
        total += len(text)
        loaded.append({"path": item["path"], "doc": doc_rel, "layer": item["layer"],
                       "chars": len(text), "full_chars": len(full),
                       "digest": _digest(text),
                       "sections": sections if query else (item.get("sections") or []),
                       "text": text})
    payload["loaded"] = loaded
    payload["loaded_chars"] = total
    payload["loaded_paths"] = [item["path"] for item in loaded]
    payload["missing"] = (payload.get("missing") or []) + missing
    payload["blocked_missing"] = payload["missing"]
    payload["status"] = "PASS" if not missing and not payload.get("problems") else "ADVISORY"
    used = dict(payload.get("budget", {}).get("used") or {})
    used[budget_key] = total
    payload.setdefault("budget", {})["used"] = used
    return payload


# ---------------------------------------------------------------------------
# 校验 registry 的依赖声明（配置一致性，不是科研门禁）
# ---------------------------------------------------------------------------

def check(root: Optional[Path] = None) -> Tuple[bool, List[str]]:
    """校验 `preset-registry.json` 的 `context` 块。返回 (ok, problems)。"""
    root = root or SKILL_ROOT
    problems: List[str] = []
    registry = load_registry(root)
    if registry.get("context_schema") != SCHEMA_CONTEXT_DECL:
        problems.append(f"registry.context_schema 不是 {SCHEMA_CONTEXT_DECL}")
    presets = presets_by_id(registry)
    if not presets:
        problems.append("registry 没有任何预设")

    for preset_id, preset in sorted(presets.items()):
        context = preset.get("context")
        if not isinstance(context, dict):
            problems.append(f"{preset_id}: 缺少 context 块")
            continue
        required = context.get("required") or []
        if SHARED_CONTRACT_NAME not in required:
            problems.append(f"{preset_id}: required 未包含 {SHARED_CONTRACT_NAME}")
        if f"presets/{preset_id}.md" not in required:
            problems.append(f"{preset_id}: required 未包含自身协议正文")
        for other in presets:
            if other != preset_id and f"presets/{other}.md" in required:
                problems.append(f"{preset_id}: required 里出现了别的预设 {other}")
        for rel in required + list(context.get("deep_references") or []):
            if "<profile>" in rel:
                continue
            probe = _entry(rel, layer="L1", reason="check", root=root)
            if not probe["exists"]:
                why = ("章节查询未命中" if probe.get("section_query") else "文件不存在")
                problems.append(f"{preset_id}: 声明的路径{why} {rel}")
        for rel in required:
            if rel in (context.get("deep_references") or []):
                problems.append(f"{preset_id}: {rel} 同时是 required 与 deep_reference")
        for cond in context.get("conditional") or []:
            if not cond.get("when"):
                problems.append(f"{preset_id}: conditional 缺少 when")
            if not cond.get("load"):
                problems.append(f"{preset_id}: conditional 缺少 load")
            for rel in cond.get("load") or []:
                if "<profile>" in rel:
                    continue
                probe = _entry(rel, layer="L1", reason="check", root=root)
                if not probe["exists"]:
                    problems.append(f"{preset_id}: conditional {cond['when']} 的路径无效 {rel}")
        if not context.get("forbidden"):
            problems.append(f"{preset_id}: forbidden 为空（等于没声明边界）")
        for domain in context.get("domain_extensions") or []:
            if not domain_available(domain, root):
                problems.append(f"{preset_id}: 声明了不存在的领域扩展 {domain}")

    if not problems:
        for preset_id, preset in sorted(presets.items()):
            payload = plan(entry=preset.get("entry") or "", preset_id=preset_id, root=root,
                           authorization="read_only")
            if payload.get("status") == "FAIL":
                problems.append(f"{preset_id}: 无法生成读取建议 —— {payload.get('error')}")
    return (not problems), problems


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------

def render_markdown(payload: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append(f"# Context Plan · `{payload.get('preset_id')}`")
    lines.append("")
    lines.append(f"- schema: `{payload.get('schema')}`")
    lines.append(f"- entry: `{payload.get('entry')}` / authorization: "
                 f"`{payload.get('authorization')}` / domain: `{payload.get('domain') or '-'}`")
    lines.append(f"- skill_version: `{payload.get('skill_version')}` / "
                 f"plan_digest: `{payload.get('plan_digest')}`")
    lines.append(f"- status: `{payload.get('status')}`（文档导航，不构成执行许可）")
    lines.append("")
    lines.append("| 状态 | 路径 | 层 | 字符 | 原因 |")
    lines.append("|---|---|---|---|---|")
    for item in payload.get("required") or []:
        status = "loaded" if item["path"] in (payload.get("loaded_paths") or []) else "required"
        scope = ""
        if item.get("sections"):
            scope = f" §{','.join(item['sections'])}"
        lines.append(f"| {status} | `{item['path']}`{scope} | {item['layer']} "
                     f"| {item['chars']} | {item['reason']} |")
    for cond in payload.get("conditional") or []:
        for item in cond["items"]:
            mark = "conditional(active)" if cond["active"] else "conditional"
            lines.append(f"| {mark} | `{item['path']}` | L1 | {item['chars']} "
                         f"| {cond['when']} |")
    for item in payload.get("available") or []:
        lines.append(f"| available | `{item['path']}` | L2 | {item['chars']} | 允许不读 |")
    lines.append(f"| not_loaded | （{len(payload.get('not_loaded') or [])} 项） | — | — "
                 f"| 本次不需要 |")
    if payload.get("missing"):
        lines.append("")
        lines.append("## 缺失资料（如实报告，不阻塞科研）")
        for item in payload["missing"]:
            lines.append(f"- `{item['path']}` —— {item['reason']}")
    budget = payload.get("budget") or {}
    lines.append("")
    lines.append(f"预算：protocol {budget.get('used', {}).get('protocol_chars', 0)} / "
                 f"{budget.get('limits', {}).get('protocol_chars')} chars，"
                 f"over_budget={budget.get('over_budget')}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------

def selftest(verbose: bool = False) -> Dict[str, Any]:
    checks: List[Tuple[str, bool, str]] = []

    def expect(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, bool(ok), detail))

    root = SKILL_ROOT

    ok, problems = check(root)
    expect("check: registry 依赖声明合法", ok, "；".join(problems[:3]))

    base = plan(entry="continue-research", preset_id="research-loop", root=root,
                authorization="execute")
    expect("plan: 正常计划 status PASS/ADVISORY", base["status"] in ("PASS", "ADVISORY"))
    expect("plan: can_proceed 恒为 True（不构成执行许可）", base["can_proceed"] is True)
    expect("plan: L0 恒在", base["required"][0]["path"] == SKILL_DOC_NAME)
    expect("plan: 只含一个预设正文",
          sum(1 for item in base["required"] if item["path"].startswith("presets/")) == 1)
    expect("plan: not_loaded 覆盖其余 15 个预设",
          sum(1 for item in base["not_loaded"] if item["path"].startswith("presets/")) == 15)
    expect("plan: loaded 在 execute 之前为空", base["loaded"] == [])
    expect("plan: 无 gates_remaining 字段", "gates_remaining" not in base)

    again = plan(entry="continue-research", preset_id="research-loop", root=root,
                 authorization="execute")
    expect("plan: 同输入同 plan_digest", base["plan_digest"] == again["plan_digest"])

    cond_paths = [item["path"] for cond in base["conditional"] for item in cond["items"]]
    req_paths = [item["path"] for item in base["required"]]
    expect("plan: 条件项未命中时不进 required",
          all(path not in req_paths for path in cond_paths), str(cond_paths))

    active = plan(entry="continue-research", preset_id="research-loop", root=root,
                  authorization="execute", conditional_active=["method_synthesis"])
    active_req = [item["path"] for item in active["required"]]
    expect("plan: 条件命中后进 required",
          any("insight-to-method-policy" in path for path in active_req), str(active_req))

    dom = plan(entry="continue-research", preset_id="research-loop", root=root,
               authorization="execute", domain="mri-reconstruction",
               conditional_active=["method_synthesis"])
    dom_req = [item["path"] for item in dom["required"]]
    expect("plan: 领域激活后加载 PROFILE",
          "domain-profiles/mri-reconstruction/PROFILE.md" in dom_req, str(dom_req))
    no_dom = plan(entry="continue-research", preset_id="research-loop", root=root,
                  authorization="execute")
    expect("plan: 未声明领域则不加载领域文档",
          not any("domain-profiles" in item["path"] for item in no_dom["required"]))

    # 旧阻断态不再是门禁
    blocked = plan(entry="continue-research", preset_id="research-loop", root=root,
                   authorization="execute", blockers=["MAINTENANCE_IN_PROGRESS"])
    expect("plan: 旧阻断态不阻塞（can_proceed 仍 True）", blocked["can_proceed"] is True)
    expect("plan: 旧阻断态记为提示", any("MAINTENANCE_IN_PROGRESS" in h for h in blocked["hints"]))

    expect("plan: 非法授权等级被拒",
          plan(entry="a", preset_id="research-loop", root=root,
               authorization="root")["status"] == "FAIL")

    mismatch = plan(entry="audit", preset_id="research-loop", root=root)
    expect("plan: 预设与入口不匹配被报出", mismatch["problems"] != [],
          str(mismatch["problems"]))

    loaded = execute(base, root=root)
    expect("execute: loaded 有正文", all(item.get("text") for item in loaded["loaded"]))
    expect("execute: missing 不阻塞", loaded["can_proceed"] is True)

    broken = json.loads(json.dumps(base))
    broken["required"].append({"path": "references/does-not-exist.md", "layer": "L1",
                               "kind": "document", "reason": "probe", "exists": False,
                               "chars": 0, "bytes": 0, "digest": None})
    after = execute(broken, root=root)
    expect("execute: 缺失资料不阻塞", after["can_proceed"] is True)
    expect("execute: 缺失项进 missing",
          any("does-not-exist" in item["path"] for item in after["missing"]))

    saved = BUDGETS["protocol_chars"]
    try:
        BUDGETS["protocol_chars"] = 10
        tight = plan(entry="continue-research", preset_id="research-loop", root=root,
                     authorization="execute")
        expect("plan: 超预算标记 over_budget", tight["budget"]["over_budget"] is True)
        expect("plan: 超预算不阻塞", tight["can_proceed"] is True)
    finally:
        BUDGETS["protocol_chars"] = saved

    deep = plan(entry="audit", preset_id="research-audit", root=root, authorization="read_only")
    expect("plan: 深层参考默认只进 available",
          all(item["layer"] == "L2" for item in deep["available"]), str(len(deep["available"])))
    deep_on = plan(entry="audit", preset_id="research-audit", root=root,
                   authorization="read_only", include_deep=True)
    expect("plan: 显式要求时深层参考进 required",
          len(deep_on["required"]) > len(deep["required"]))

    passed = sum(1 for _, ok, _ in checks if ok)
    for name, ok, detail in checks:
        if verbose or not ok:
            print(f"[{'ok  ' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))
    return {"status": "PASS" if passed == len(checks) else "FAIL",
            "passed": passed, "total": len(checks),
            "failures": [name for name, ok, _ in checks if not ok]}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RLP 文档发现与章节读取工具（不判断执行资格）")
    parser.add_argument("command", nargs="?", default=None,
                        choices=[None, "list", "plan", "load", "check"])
    parser.add_argument("--entry", default=None)
    parser.add_argument("--preset", default=None)
    parser.add_argument("--stage", default=None)
    parser.add_argument("--authorization", default="read_only")
    parser.add_argument("--domain", default=None)
    parser.add_argument("--state-version", type=int, default=None)
    parser.add_argument("--blocker", action="append", default=None)
    parser.add_argument("--conditional", action="append", default=None)
    parser.add_argument("--deep", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--root", default=None)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        result = selftest(verbose=True)
        print(json.dumps(result, ensure_ascii=False))
        return EXIT_OK if result["status"] == "PASS" else EXIT_HARD

    root = Path(args.root).resolve() if args.root else SKILL_ROOT

    if args.command == "list":
        registry = load_registry(root)
        for preset in registry["presets"]:
            ctx = preset.get("context") or {}
            print(f"{preset['preset_id']:<28} {preset['entry']:<18} "
                  f"required={len(ctx.get('required') or [])} "
                  f"conditional={len(ctx.get('conditional') or [])} "
                  f"deep={len(ctx.get('deep_references') or [])}")
        return EXIT_OK

    if args.command == "check":
        ok, problems = check(root)
        if ok:
            print("ok   registry context 声明合法，16 个预设全部可生成读取建议")
            return EXIT_OK
        for problem in problems:
            print("FAIL " + problem)
        return EXIT_HARD

    if args.command in ("plan", "load"):
        if not args.preset and not args.entry:
            parser.error("需要 --preset 或 --entry")
        registry = load_registry(root)
        preset = presets_by_id(registry).get(args.preset) if args.preset else None
        if args.preset and preset is None:
            print(f"unknown preset: {args.preset}", file=sys.stderr)
            return EXIT_ERROR
        entry = args.entry or (preset or {}).get("entry")
        payload = plan(entry=entry, preset_id=args.preset, root=root, stage=args.stage,
                       authorization=args.authorization, domain=args.domain,
                       state_version=args.state_version, blockers=args.blocker or (),
                       conditional_active=args.conditional or (), include_deep=args.deep)
        if payload.get("status") == "FAIL":
            print(payload.get("error"), file=sys.stderr)
            return EXIT_ERROR
        needs = [item for item in payload.get("problems") or []
                 if item.startswith("NEEDS_PRESET")]
        if needs:
            print(needs[0].split(": ", 1)[1], file=sys.stderr)
            return EXIT_ERROR
        if args.command == "load":
            payload = execute(payload, root=root)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(render_markdown(payload), end="")
        return EXIT_OK

    parser.print_help()
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
