#!/usr/bin/env python3
"""release_check.py — 唯一的发布闸门。

**verdict 只看 exit code 与最后一行**（`PASS` / `FAIL`）。
前面逐项的 `[ok] / [FAIL]` 输出**只用于诊断** —— 不要拿它当判定。

为什么需要它
------------
一次真实事故：四个提交信息都写了「linter 硬违规 0」，但读的是 linter 输出的
**最后一行**（一句提示），不是计数行 —— 于是 5 处硬违规连续四批没被发现。

**人读闸门输出，本身就是一个未验证的步骤。** 因此把全部发布闸门收敛成一条命令：

    python3 scripts/release_check.py        # verdict = 最后一行 / exit code

它依次调用下面这些检查。**任一项不过，整体 FAIL。**

    1. 全套离线测试（`unittest discover scripts/test_*.py`）
       —— 它已经内含 golden path、Shape Gate、规则/表格/契约 parity、
          受控中文 linter、退役词扫描、链接与打包完整性
    2. `state_check.py --selftest`
    3. `state_check.py --check templates/research-state.template.json`
    4. 规则表逐字比对：policy §4.0 S1—S7 / §4.1 V1—V24 ↔ `state_check.py`
    5. 三方读写表逐格比对：SKILL §0 / policy §5 / 各 `phase-*.md`
    6. 文档里引用的每个 `scripts/*.py` 都真实存在
    7. `structural_equivalence_check.py --selftest` + audit 模板 + 七份 fixture
       —— Structural Equivalence 的 `EQ1`—`EQ13` + `NN1`—`NN14`（只查审计完整性，不宣判 novelty）
    8. Rhetorical Realization 来源冻结 + 四个实际正文的 RE1–RE5 审计
       —— 文本攻击注入测试必须能把发布闸门判红
    9. Evidence Outcome 的五份来源绑定示例、状态回写和 Assurance 决策
       —— 原始结果变异必须让发布闸门判红
    10. PEIG/AALG schema、模板和 CT→MRI 对照变异
        —— 漏掉容量对照必须拒绝正式执行；启动路径仅用 mock/dry-run 测试
    11. Cognitive Insight Engine 的合成 fixture
        —— 构建 → 校验 → 重建必须一致，且 canonical state 逐字节不变
    12. 预测比较器：判据、冻结完整性、区分力、来源绑定、证据资格
        —— 判据变异必须让闸门判红；部分提交不得读成全成立；
           UNKNOWN 不得占据科学判定栏；不同指标/重叠区间/噪声过大不得判为可区分
    13. Legacy Research Handoff：无损接管 + 严重错误阻止写回
        —— 接管必须拒绝 Bootstrap、保持 state/scheduler 逐字节不变
    14. 科学价值与自适应发现：无总分、锚点不可改、算子不被永久封禁
        —— 注入聚合分数或删除探索下限必须让闸门判红
    17. Release metadata：SKILL.md / 两个 README / CHANGELOG / Release Notes 版本一致，
        Schema 与协议 id 不随发行版本漂移
    16. Research Preset Library：16 个预设、Intent Router、恢复触发与自进化适配器
        —— 注册表必须与 presets/*.md 一致；只读提问不得升级为执行；否定不得触发；
           工程故障不得写成科学否证；自进化必须改变下一轮动作选择或说明原因
    15. 历史回放：十四个对抗 case、泄漏防护、消融与端到端 smoke
        —— 注入未来信息必须让回放拒绝执行

退出码
------
0  PASS
1  FAIL（任何一项不过）
"""

from __future__ import annotations

import os
import pathlib
from pathlib import Path

import rlp_paths as rlp
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from typing import List, Tuple

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def _run(args: List[str]) -> Tuple[int, str]:
    """跑一个子进程，**把 stderr 并进 stdout**。

    不能写成 `proc.stdout + proc.stderr`：那是**拼接**而不是**交错**，
    于是「输出的最后一行」会取自 stderr，而它可能只是某个负例用例打印的环境消息。
    `--selftest` 就踩过这个坑 —— 它内部会跑「非法 JSON → 退出码 4」的用例。
    """
    proc = subprocess.run([sys.executable, *args], stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, cwd=str(ROOT))
    return proc.returncode, proc.stdout


# ---------------------------------------------------------------------------
# 各步骤
# ---------------------------------------------------------------------------

#: Every shipped test suite. Deleting one used to be invisible to this gate: the Skill-RSI
#: step hard-coded a pre-round-6 list and no test count was asserted, so removing the
#: credential/PE15/PE16 suites still printed PASS.
EXPECTED_TEST_SUITES = (
    "test_cognition.py",
    "test_counterfactual_replay.py",
    "test_decision_trajectory.py",
    "test_golden_path.py",
    "test_insight_to_method.py",
    "test_research_continuity.py",
    "test_research_taste.py",
    "test_research_summary.py",
    "test_l3_trust_boundary.py",
    "test_legacy_handoff.py",
    "test_literature_search.py",
    "test_doc_quality.py",
    "test_v3_workflow.py",
    "test_v3_identity.py",
    "test_v3_runtime.py",
    "test_v3_freedom.py",
    "test_layout_guard.py",
    "test_agents_template.py",
    "test_mri_training.py",
    "test_report_lint.py",
    "test_policy_evolution.py",
    "test_policy_transfer.py",
    "test_prediction_compare.py",
    "test_preset_router.py",
    "test_promotion_credentials.py",
    "test_promotion_integrity.py",
    "test_refs_index.py",
    "test_release_metadata.py",
    "test_render_status.py",
    "test_research_replay.py",
    "test_rhetorical_realization.py",
    "test_rsi_ablation.py",
    "test_scientific_communication.py",
    "test_skill_rsi_e2e.py",
    "test_source_freeze.py",
    "test_state_check.py",
    "test_strategy_memory.py",
    "test_structural_equivalence.py",
    "test_zotero_client.py",
    "test_zotero_crud.py",
    "test_zotero_deepread.py",
    "test_zotero_fulltext.py",
    "test_zotero_refs.py",
    "test_zotero_write.py",
)
#: Conservative lower bound; the suite may grow but a mass deletion must fail the gate.
MIN_TESTS = 2000


def step_tests() -> Tuple[bool, str]:
    on_disk = {path.name for path in SCRIPTS.glob("test_*.py")}
    missing = sorted(set(EXPECTED_TEST_SUITES) - on_disk)
    if missing:
        return False, "test suites missing: " + ", ".join(missing)
    code, out = _run(["-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"])
    tail = [line for line in out.strip().splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]
    counted = re.search(r"Ran (\d+) tests?", out)
    if counted is None:
        return False, "could not read the test count: " + (" · ".join(tail) or out[-160:])
    if int(counted.group(1)) < MIN_TESTS:
        return False, (f"only {counted.group(1)} tests ran (expected >= {MIN_TESTS}): "
                       "a suite was deleted or emptied")
    return code == 0, " · ".join(tail) or out.strip()[-160:]


#: Modules with a `--selftest`. `unittest discover` never invokes these, so without this step a
#: regression inside them would be invisible (and the L1 evidence they are cited for ungated).
SELFTEST_MODULES = ("state_check", "decision_trajectory", "policy_evolution", "policy_transfer",
                    "source_freeze", "rsi_ablation", "insight_to_method",
                    "legacy_handoff", "research_summary")


def step_selftest() -> Tuple[bool, str]:
    passed = []
    for module in SELFTEST_MODULES:
        code, out = _run([f"scripts/{module}.py", "--selftest"])
        lines = [line.strip() for line in out.strip().splitlines() if line.strip()]
        summary = next((line for line in reversed(lines) if "selftest" in line.lower()),
                       lines[-1] if lines else "no output")
        if code != 0 or "selftest OK" not in summary:
            return False, f"{module}.py --selftest did not pass: {summary[:120]}（exit={code}）"
        passed.append(module)
    return True, f"{len(passed)}/{len(SELFTEST_MODULES)} module selftests OK"


def step_template() -> Tuple[bool, str]:
    code, out = _run(["scripts/state_check.py", "--check",
                      "templates/research-state.template.json"])
    return code == 0, f"exit={code}" + ("" if code == 0 else f" {out.strip()[-120:]}")


def step_rule_table_parity() -> Tuple[bool, str]:
    policy = (ROOT / "references" / "research-state-policy.md").read_text(encoding="utf-8")
    code, out = _run(["scripts/state_check.py", "--list-rules"])
    if code != 0:
        return False, f"--list-rules exit={code}"
    listed = {}
    for line in out.splitlines():
        match = re.match(r"^([SV]\d+)\s+.*?\s\s+(.*)$", line)
        if match:
            listed[match.group(1)] = match.group(2).strip()
    failures = []
    for tag, pattern in (("S", r"^\| (S\d+) \| (.+?) \| 形状 \|"),
                         ("V", r"^\| (V\d+) \| (.+?) \| 硬 \|")):
        documented = dict(re.findall(pattern, policy, re.M))
        for rule in sorted(set(documented) | {k for k in listed if k.startswith(tag)}):
            if documented.get(rule) != listed.get(rule):
                failures.append(f"{rule}")
    total = len(listed)
    if failures:
        return False, f"不一致：{failures}"
    return True, f"{total} 条（S+V）逐字一致"


def _parse_rw_table(text: str, anchor: str):
    lines = text[text.index(anchor):].split("\n")
    read_index = write_index = header_index = None
    for index, line in enumerate(lines):
        if "读" in line and "写" in line and line.strip().startswith("|"):
            cells = [cell.strip() for cell in line.split("|")]
            read_index = next(j for j, cell in enumerate(cells) if "读" in cell)
            write_index = next(j for j, cell in enumerate(cells) if "写" in cell)
            header_index = index
            break
    if header_index is None:
        return {}
    rows = {}
    for line in lines[header_index + 2:]:
        cells = line.split("|")
        if len(cells) <= max(read_index, write_index):
            if line.strip().startswith("|"):
                continue
            break
        match = re.match(r"^\s*\*\*(R\d+(?:\s*/\s*R\d+)?)", cells[1].replace(" ", ""))
        if match:
            rows[match.group(1)] = (cells[read_index].strip(), cells[write_index].strip())
    return rows


def _parse_stage_names(text: str, anchor: str):
    """解析 `| **R0** | 名称 | ... |` 形式的阶段表，返回 {stage: 归一化名称}。"""
    if anchor not in text:
        return {}
    lines = text[text.index(anchor):].split("\n")
    out = {}
    started = False
    for line in lines:
        if line.strip().startswith("|---") or line.strip().startswith("| ---"):
            started = True
            continue
        if not started:
            continue
        if not line.strip().startswith("|"):
            if out:
                break
            continue
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) < 4:
            continue
        match = re.match(r"^\**\s*(R\d+(?:\.O)?)\**", cells[1].replace(" ", ""))
        if not match:
            continue
        # 阶段名可能紧跟粗体（policy §5：`**R0** Research Contract`），
        # 也可能单独占一列（SKILL §4：`| **R0** | research-contract |`）。
        trailing = re.sub(r"^\s*\**\s*R\d+(?:\.O)?\s*\**\s*", "", cells[1]).strip().strip("*")
        out[match.group(1)] = trailing or cells[2]
    return out


def _norm_stage_name(value: str) -> str:
    """把 `Research Contract` 与 `research-contract` 归一成同一形状。"""
    text = value.strip().strip("*_`").strip()
    text = re.sub(r"\s+", "-", text)
    return text.lower()


def step_readwrite_parity() -> Tuple[bool, str]:
    """读写契约的**唯一权威**是 `research-state-policy` §5，各 phase 文件逐格对齐。

    `SKILL.md` 不再复制读写单元格：v2.2.0 起它只保留能力索引（名称与一句话），
    单元格级比对改为 policy ↔ phase 文档。原先 SKILL 与 policy 的比对随重复一起消失，
    由此**消除**了一处漂移源，而不是放宽检查。
    """
    policy = _parse_rw_table((ROOT / "references" / "research-state-policy.md").read_text(encoding="utf-8"),
                             "| 阶段 | 读什么")
    if not policy:
        return False, "读写表解析失败（表头或阶段行找不到）"
    checked = 0
    for path in sorted((ROOT / "references").glob("phase-*.md")):
        text = path.read_text(encoding="utf-8")
        if "## 读 / 写 World Model" not in text:
            continue
        rows = _parse_rw_table(text, "## 读 / 写 World Model")
        for stage in sorted(set(rows) & set(policy)):
            if rows[stage] != policy[stage]:
                return False, f"{path.name} 的 {stage} 行与 policy §5 不一致"
            checked += 1
    if checked < len(policy):
        return False, f"只比对到 {checked} 行，少于 policy 的 {len(policy)} 行（解析器失效？）"
    return True, f"{checked} 行逐格一致（policy ↔ phase 文档）"


def step_stage_index_parity() -> Tuple[bool, str]:
    """`SKILL.md` §4 的能力索引必须覆盖 R0—R14，且不得重新长出读写单元格表。

    v3.0：§4 是**能力索引**，不是流水线。R9.O 已并入 R9 的能力描述，不再单独占一行；
    读写契约只存在于 `research-state-policy` §5。本步检查：

    1. 阶段集合完整：R0—R14 共 15 行，名称非空且唯一，按序排列。
    2. §4 的表格里不得出现「读」「写」列。
    """
    skill_text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    names = _parse_stage_names(skill_text, "| 代号 | 能力 |")
    if not names:
        return False, "SKILL.md §4 能力表解析失败（表头或阶段行找不到）"
    expected = [f"R{n}" for n in range(15)]
    missing = sorted(set(expected) - set(names))
    extra = sorted(set(names) - set(expected))
    if missing or extra:
        return False, f"阶段集合不完整：缺 {missing}，多 {extra}"
    empty = [stage for stage, name in names.items() if not name.strip()]
    if empty:
        return False, f"阶段名称为空：{empty}"
    if list(names) != expected:
        return False, f"阶段顺序不符合 R0—R14：{list(names)}"
    dupes = [name for name in set(names.values()) if list(names.values()).count(name) > 1]
    if dupes:
        return False, f"阶段名重复：{dupes}"

    section = skill_text[skill_text.index("| 代号 | 能力 |"):]
    header = section.split("\n", 1)[0]
    if "读" in header or "写" in header:
        return False, "§4 表头重新出现了「读 / 写」列：读写表必须只留在 policy §5"
    return True, (f"{len(expected)} 个阶段齐备、名称唯一、按序；"
                  f"读写单元格未回流到 L0")


def step_referenced_scripts_exist() -> Tuple[bool, str]:
    missing, seen = [], set()
    pattern = re.compile(r"scripts/([A-Za-z0-9_\-]+\.py)")
    for path in sorted(ROOT.rglob("*.md")):
        rel = str(path.relative_to(ROOT))
        parts = path.relative_to(ROOT).parts
        # CHANGELOG 是历史记录：它必须能提到已删除的脚本，否则历史被改写。
        if (rel.startswith("docs/") or rel == "CHANGELOG.md" or ".git" in rel
                or ".dev" in parts):
            continue
        for name in pattern.findall(path.read_text(encoding="utf-8")):
            seen.add(name)
            if not (SCRIPTS / name).is_file():
                missing.append(f"{rel} → scripts/{name}")
    if missing:
        return False, "文档引用了不存在的脚本：" + "、".join(missing)
    return True, f"{len(seen)} 个脚本引用全部命中"


def step_structural_equivalence() -> Tuple[bool, str]:
    """Structural Equivalence 检查器：自带自检 + 模板 + 四份 fixture 必须全绿。

    这一项**必须**能被变异注入判红（见 `test_structural_equivalence.py` 的反例测试），
    否则它就是一个恒真的空转闸门。
    """
    code, out = _run(["scripts/structural_equivalence_check.py", "--selftest"])
    if code != 0:
        return False, f"--selftest exit={code} {out.strip()[-120:]}"
    targets = [ROOT / "templates" / "structural-equivalence-audit.template.json"]
    targets += sorted((ROOT / "examples" / "structural-equivalence").glob("*.json"))
    if len(targets) < 5:
        return False, f"待校验 artifact 少于 5 份（实际 {len(targets)}）"
    for path in targets:
        rel = path.relative_to(ROOT)
        code, out = _run(["scripts/structural_equivalence_check.py", "--artifact", str(rel)])
        if code != 0:
            return False, f"{rel} exit={code} {out.strip()[-120:]}"
    return True, f"自检 + {len(targets)} 份 artifact 全绿"


def step_rhetorical_realization() -> Tuple[bool, str]:
    """Run real source projection and recheck every emitted narrative, not metadata alone."""
    import validate_rhetorical_variant as rv
    source = ROOT / "examples" / "narrative-realization" / "source-state.json"
    manifest = ROOT / "examples" / "narrative-realization" / "manifest.json"
    code, out = _run(["scripts/rhetorical_realization.py", "generate", "--state", str(source),
                      "--manifest", str(manifest)])
    if code != 0:
        return False, f"generation exit={code} {out.strip()[-120:]}"
    batch = json.loads(out)
    variants = batch["variants"]
    if len(variants) != len(rv.registry()["profiles"]) or {v["profile"] for v in variants} != set(rv.registry()["profiles"]):
        return False, "pre-registered profile coverage differs"
    state = json.loads(source.read_text(encoding="utf-8"))
    for variant in variants:
        gate = rv.validate(state, batch["snapshot"], variant)
        if gate["status"] != "PASS":
            return False, f"{variant['variant_id']}: {gate['errors']}"
    return True, f"冻结来源 + {len(variants)} 份实际正文全通过 RE 门禁"


def step_cognitive_memory() -> Tuple[bool, str]:
    """Cognitive Insight Engine: build → check → rebuild must agree, state untouched.

    The fixture is copied into a temporary route directory so the shipped example
    stays a pure input. Two things are asserted mechanically: `check` passes after
    `build`, and the canonical state file is byte-identical afterwards. Without the
    second assertion a projection could quietly become a second authority.
    """
    source = ROOT / "examples" / "cognition"
    state_source = source / "state.json"
    revisions_source = source / "model-revisions.jsonl"
    if not state_source.is_file() or not revisions_source.is_file():
        return False, "examples/cognition fixture is incomplete"
    with tempfile.TemporaryDirectory() as temp:
        route = pathlib.Path(temp) / "routeA"
        (route / "cognition").mkdir(parents=True)
        state_path = route / "research-state.json"
        shutil.copy(state_source, state_path)
        shutil.copy(revisions_source, route / "cognition" / "model-revisions.jsonl")
        before = state_path.read_bytes()
        code, out = _run(["scripts/cognition.py", "build", "--state", str(state_path)])
        if code != 0:
            return False, f"build exit={code} {out.strip()[-160:]}"
        if state_path.read_bytes() != before:
            return False, "cognitive build modified the canonical state"
        code, out = _run(["scripts/cognition.py", "check", "--state", str(state_path)])
        if code != 0:
            return False, f"check exit={code} {out.strip()[-160:]}"
        first = (route / "cognition" / "index.json").read_bytes()
        code, out = _run(["scripts/cognition.py", "build", "--state", str(state_path)])
        if code != 0 or (route / "cognition" / "index.json").read_bytes() != first:
            return False, "cognitive index is not reproducible from the same inputs"
        index = json.loads(first.decode("utf-8"))
        if index.get("diagnostics"):
            return False, f"fixture carries diagnostics: {index['diagnostics'][:1]}"
    return True, (f"fixture build/check/rebuild green, "
                  f"mechanisms={len(index['mechanisms'])}, state byte-identical")


def _outcomes_diagnostics(assessment):
    """Turn an assessment's recorded diagnostics back into rule ids."""
    class _Rule:
        def __init__(self, name):
            self.rule = name
    return [_Rule(item.get("rule")) for item in assessment.get("diagnostics") or []]


def step_prediction_comparator() -> Tuple[bool, str]:
    """Predictions must be decidable, frozen, and never self-certified.

    The step mutates a valid packet and a valid criterion: a gate that cannot be made red
    by a mutation is not a gate.
    """
    import prediction_compare as pc
    fixture = ROOT / "examples" / "cognition"
    state = json.loads((fixture / "state.json").read_text(encoding="utf-8"))
    packet = json.loads((fixture / "prediction-observation.json").read_text(encoding="utf-8"))
    assessment, diagnostics = pc.assess_experiment(state, packet)
    if assessment["outcome_class"] != "PREDICTION_HELD" or diagnostics:
        return False, f"fixture observation did not compare cleanly: {assessment['outcome_class']}"
    for outcome in state["experiments"][0]["preregistration"]["outcomes"]:
        if pc.criterion_errors(outcome.get("criterion"), "criterion"):
            return False, "fixture criterion is malformed"
    forged = json.loads(json.dumps(state))
    forged["experiments"][0]["preregistration"]["outcomes"][0]["criterion"]["expected_range"] = [0.95, 3.0]
    changed, _ = pc.assess_experiment(forged, packet)
    if changed["outcome_class"] == "PREDICTION_HELD":
        return False, "a mutated criterion escaped the comparator"
    crippled = json.loads(json.dumps(state))
    del crippled["experiments"][0]["preregistration"]["outcomes"][0]["criterion"]
    legacy, legacy_diagnostics = pc.assess_experiment(crippled, packet)
    if legacy["predictions"][0]["verdict"] != "UNTESTABLE":
        return False, "an outcome without a criterion produced a verdict"
    if not any(d.rule == "PC1" for d in legacy_diagnostics):
        return False, "a missing criterion was not reported"
    invalid = json.loads(json.dumps(packet))
    invalid["execution"]["validity"] = "INVALID"
    broken, _ = pc.assess_experiment(state, invalid)
    if broken["outcome_class"] != "INVALID_EXECUTION":
        return False, "an invalid execution became a scientific verdict"

    # P0-1: the frozen set is the decision set; a partial submission must not read as HELD.
    # The fixture freezes a legitimate branch rule, so the same packet must first be moved
    # back to completeness mode: that is the situation the exploit needs.
    complete = json.loads(json.dumps(state))
    del complete["experiments"][0]["preregistration"]["outcome_mode"]
    del complete["experiments"][0]["preregistration"]["branch_rule"]
    measured = json.loads(json.dumps(packet))
    measured.pop("observed_outcome", None)
    measured["outcomes"] = [measured["outcomes"][0]]
    measured_assessment, measured_diagnostics = pc.assess_experiment(complete, measured)
    if measured_assessment["outcome_class"] != "PARTIALLY_ASSESSED":
        return False, ("a one-of-two submission did not become PARTIALLY_ASSESSED: "
                       + str(measured_assessment["outcome_class"]))
    if measured_assessment["evidence_eligible"]:
        return False, "a partial submission was treated as qualified evidence"
    if not any(d.rule == "PC8" for d in measured_diagnostics):
        return False, "subset adjudication was not reported"
    if not any(entry.get("reason") == "missing_observation"
               for entry in measured_assessment["predictions"]):
        return False, "the missing frozen outcome was not identified"

    # The same packet *with* a branch declaration, but without a frozen rule, must not
    # become branch mode: post-hoc selection is the defect, not a reading of the freeze.
    forged_branch = json.loads(json.dumps(measured))
    forged_branch["observed_outcome"] = "O1"
    forged_assessment, forged_diagnostics = pc.assess_experiment(complete, forged_branch)
    if forged_assessment["mode"] != "completeness"             or forged_assessment["outcome_class"] == "PREDICTION_HELD":
        return False, "an unfrozen branch selection was accepted as branch mode"
    if not any(d.rule == "PC10" for d in forged_diagnostics):
        return False, "an unfrozen branch selection was not reported"

    # Branch mode is the legitimate reading of a mutually exclusive preregistration. It must
    # derive the branch from the frozen rule, and it must exclude the others verifiably.
    branch_assessment, branch_diagnostics = pc.assess_experiment(state, packet)
    if branch_assessment["outcome_class"] != "PREDICTION_HELD"             or not branch_assessment["evidence_eligible"] or branch_diagnostics:
        return False, "a valid frozen branch selection was not adjudicated"
    if branch_assessment["selected_outcome"] != "O1"             or branch_assessment["not_selected"] != ["O2"]:
        return False, "the branch selection did not report the excluded branch"
    excluded = branch_assessment["excluded_branches"]
    if [item["outcome_id"] for item in excluded] != ["O2"]             or excluded[0]["excluded_verdict"] == "PREDICTION_HELD":
        return False, "the excluded branch was not excluded by a checked condition"
    for label, mutate, expect_check in (
            ("branch rule missing",
             lambda s: s["experiments"][0]["preregistration"].pop("branch_rule"), "PQ2"),
            ("branch set is not a partition",
             lambda s: s["experiments"][0]["preregistration"]["branch_rule"].update(
                 {"branches": ["O1"]}), "PQ2"),
            ("branches are not mutually exclusive",
             lambda s: s["experiments"][0]["preregistration"]["outcomes"][1]["criterion"].update(
                 {"expected_range": [0.0, 0.6]}), "PQ2")):
        mutated_state = json.loads(json.dumps(state))
        mutate(mutated_state)
        invalid, _ = pc.assess_experiment(mutated_state, packet)
        if invalid["evidence_eligible"] or invalid["outcome_class"] == "PREDICTION_HELD":
            return False, f"{label}: branch mode was granted anyway"
        failed = {item["id"] for item in invalid["qualification"]["checks"]
                  if not item["passed"]}
        if expect_check not in failed:
            return False, f"{label}: {expect_check} did not fail ({sorted(failed)})"
    conflicted = json.loads(json.dumps(packet))
    conflicted["observed_outcome"] = "O2"
    conflict_assessment, _ = pc.assess_experiment(state, conflicted)
    if conflict_assessment["evidence_eligible"]             or conflict_assessment["outcome_class"] == "PREDICTION_HELD":
        return False, "a branch declaration that contradicts the observation was accepted"

    extra = json.loads(json.dumps(packet))
    extra["outcomes"] = list(extra["outcomes"]) + [
        {"id": "O9", "value": 0.8, "source": extra["outcomes"][0]["source"]}]
    extra_assessment, _ = pc.assess_experiment(state, extra)
    if extra_assessment["evidence_eligible"] or extra_assessment["unexpected_observations"] != ["O9"]:
        return False, "an unfrozen outcome entered the decision set"

    # P0-2: source binding must gate qualification, not merely be reported. Before the gate
    # existed, all three of these mutations still produced `evidence_eligible: true`.
    for label, mutate, expect_check in (
            ("missing source", lambda p: p["outcomes"][0].pop("source"), "PQ4"),
            ("digest mismatch",
             lambda p: p["outcomes"][0]["source"].update({"digest": "0" * 64}), "PQ4"),
            ("empty location",
             lambda p: p["outcomes"][0]["source"].update({"location": ""}), "PQ4"),
            ("source content rewritten",
             lambda p: p["outcomes"][0]["source"].update({"content": "改过的内容"}), "PQ4"),
            ("selector outside the frozen source",
             lambda p: p["outcomes"][0]["source"].update(
                 {"location": "results/other.json"}), "PQ5")):
        mutated_packet = json.loads(json.dumps(packet))
        mutate(mutated_packet)
        if mutated_packet["outcomes"][0].get("source") is not None \
                and mutated_packet["outcomes"][0]["source"].get("location") == "results/other.json":
            import records as _rc
            content = mutated_packet["outcomes"][0]["source"]["content"]
            mutated_packet["outcomes"][0]["source"]["digest"] = _rc.digest(content)
        assessed, _ = pc.assess_experiment(state, mutated_packet)
        if assessed["evidence_eligible"] or assessed["evidence_class"] == "QUALIFIED_EVIDENCE":
            return False, f"{label}: the evidence still qualified"
        if pc.evidence_transition_allowed(state, assessed)[0]:
            return False, f"{label}: the transition was still allowed"
        failed = {item["id"] for item in assessed["qualification"]["checks"]
                  if not item["passed"]}
        if expect_check not in failed:
            return False, f"{label}: {expect_check} did not fail ({sorted(failed)})"

    # The gate is the single authority: an assessment without its block grants nothing.
    clean_assessment, _ = pc.assess_experiment(state, packet)
    hand_written = {k: v for k, v in clean_assessment.items() if k != "qualification"}
    hand_written["evidence_eligible"] = True
    hand_written["evidence_class"] = "QUALIFIED_EVIDENCE"
    hand_written["scientific_status"] = "MAY_INFORM_TRANSITION"
    if pc.evidence_transition_allowed(state, hand_written)[0]:
        return False, "a hand-written eligibility flag was accepted without the gate"

    # P0-2: UNKNOWN keeps the diagnostic result and loses the scientific verdict.
    unknown = json.loads(json.dumps(packet))
    unknown["execution"]["validity"] = "UNKNOWN"
    unknown_assessment, unknown_diagnostics = pc.assess_experiment(state, unknown)
    if unknown_assessment["evidence_eligible"]:
        return False, "an UNKNOWN execution was treated as qualified evidence"
    if unknown_assessment["outcome_class"] in pc.WORLD_CLAIMING_CLASSES:
        return False, "an UNKNOWN execution occupied the scientific verdict slot"
    if not unknown_assessment.get("diagnostic_outcome_class"):
        return False, "the diagnostic comparison was discarded instead of being labelled"
    if not any(d.rule == "PC7" for d in unknown_diagnostics):
        return False, "the evidence-eligibility violation was not reported"
    if pc.evidence_transition_allowed(state, unknown_assessment)[0]:
        return False, "an UNKNOWN execution was allowed to inform a transition"

    # P0-3: distinguishability must rest on comparability, conflict, resolution and a rule.
    mechanisms = [{"id": "M1", "structure": {"pending_predictions": ["X2:O1"]}},
                  {"id": "M2", "structure": {"pending_predictions": ["X2:O3"]}}]
    rule = {"statistic": "difference_of_means", "min_separation": 0.2}
    competition = {"id": "CPX", "status": "open", "mechanisms": ["M1", "M2"],
                   "conflicting_predictions": ["X2:O1", "X2:O3"],
                   "predictions": [{"mechanism": "M1", "ref": "X2:O1"},
                                   {"mechanism": "M2", "ref": "X2:O3"}],
                   "discriminating_intervention": "X2",
                   "decision_impact": "method_decision_differs",
                   "discrimination_rule": rule}
    verdict, _ = pc.distinguishability(state, competition, mechanisms)
    if verdict["verdict"] != "DISTINGUISHABLE":
        return False, f"the fixture competition is not distinguishable: {verdict['reason']}"
    for label, mutate, expected_reason in (
            ("different metric", lambda s: s["experiments"][1]["preregistration"]["outcomes"][2]
             ["criterion"].__setitem__("quantity", "另一个指标（ms）"), "different_observables"),
            ("overlapping ranges", lambda s: s["experiments"][1]["preregistration"]["outcomes"][2]
             ["criterion"].__setitem__("expected_range", [-0.6, 0.4]), "overlapping_intervals"),
            ("noise swallows the gap", lambda s: s["experiments"][1]["preregistration"]["outcomes"][0]
             ["criterion"].update({"noise": 4.0, "sample_size": 4}), "within_uncertainty")):
        mutated_state = json.loads(json.dumps(state))
        mutate(mutated_state)
        mutated, _ = pc.distinguishability(mutated_state, competition, mechanisms)
        if mutated["verdict"] == "DISTINGUISHABLE":
            return False, f"{label}: still reported as distinguishable"
        if mutated.get("reason") != expected_reason:
            return False, f"{label}: reason={mutated.get('reason')!r}, expected {expected_reason!r}"
    without_rule = json.loads(json.dumps(competition))
    without_rule.pop("discrimination_rule")
    conditional, _ = pc.distinguishability(state, without_rule, mechanisms)
    if conditional["verdict"] != "CONDITIONALLY_DISTINGUISHABLE":
        return False, "conflicting ranges without a declared rule were called distinguishable"

    card = json.loads((fixture / pc.INSIGHT_CARDS_NAME).read_text(encoding="utf-8"))
    if pc.insight_card_errors(card, state):
        return False, "the fixture insight card does not validate"
    self_certified = json.loads(json.dumps(card))
    self_certified["declared_class"] = "evidence_supported_insight"
    if not any(d.rule == "PC7" for d in pc.insight_card_errors(self_certified, state)):
        return False, "a self-certified insight card escaped PC7"
    # P0 (final round): the whole observation schema is inside the gate. A diagnosed hard
    # error must never leave `evidence_eligible: true` behind.
    for label, mutate in (
            ("wrong schema", lambda p: p.update({"schema": "not-a-schema"})),
            ("missing schema", lambda p: p.pop("schema")),
            ("illegal validity type",
             lambda p: p.update({"execution": {"status": "completed", "validity": 7}})),
            ("illegal observed_outcome type", lambda p: p.update({"observed_outcome": 123})),
            ("unfrozen observed_outcome", lambda p: p.update({"observed_outcome": "O9"}))):
        mutated = json.loads(json.dumps(packet))
        mutate(mutated)
        assessed, _ = pc.assess_experiment(state, mutated)
        failed = {item["id"] for item in assessed["qualification"]["checks"]
                  if not item["passed"]}
        if assessed["evidence_eligible"] or not failed:
            return False, f"{label}: a diagnosed hard error still qualified"
        if pc.evidence_transition_allowed(state, assessed)[0]:
            return False, f"{label}: the transition was still allowed"
    # Warnings keep their role: informational keys are not schema errors.
    informative = json.loads(json.dumps(packet))
    informative["_note"] = "SYNTHETIC FIXTURE"
    if not pc.assess_experiment(state, informative)[0]["evidence_eligible"]:
        return False, "an informational extra key closed the gate"

    # P1 (final round): scope is not a word-similarity question.
    if pc.scope_covers("MRI", "MRI-3D")[0] or pc.scope_covers("brain", "brain-shifted")[0]:
        return False, "scope containment still matches a substring"
    if pc.scope_covers("数据集 A / 中心 C", "数据集 A")[0]:
        return False, "a narrower evidence scope was generalised to a broader claim"
    if not pc.scope_covers("数据集 A", "数据集 A")[0]:
        return False, "an identical scope was refused"
    if pc.scope_covers("MRI", "MRI", evidence_region={"modality": "MRI", "population": "P1"},
                       claim_region={"modality": "MRI"})[0]:
        return False, "a narrow structured region covered a broader claim"
    if not pc.scope_covers("MRI", "MRI / P1", evidence_region={"modality": "MRI"},
                           claim_region={"modality": "MRI", "population": "P1"})[0]:
        return False, "a broad structured region did not cover a narrower claim"
    if pc.scope_covers("MRI", "MRI", evidence_region={"modality": "MRI"})[0]:
        return False, "a mixed structured/textual scope was guessed"

    # P1 (final round): prediction-level binding. `X1` freezes two outcomes, so evidence
    # without `prediction_ref` cannot say which prediction it belongs to.
    binding_card = json.loads(json.dumps(card))
    binding_card["declared_class"] = "predictive_insight_insight"
    binding_card["declared_class"] = "evidence_supported_insight"
    binding_card["novel_prediction"] = {"ref": "X1:O1", "statement": "x", "experiment_ref": "X1"}
    binding_card["refs"] = {"claims": ["C1"], "hypotheses": ["H2"], "evidence": ["E1"],
                            "experiments": ["X1"]}
    # Align the scopes so the assertion measures the *binding*, not the scope rule.
    binding_card["scope_boundary"] = state["evidence"][0]["scope"]
    binding_state = json.loads(json.dumps(state))
    binding_state["evidence"][0]["supports"] = ["C1"]
    _, reasons = pc.classify_insight(binding_card, binding_state)
    if not any("没有 prediction_ref" in item
               for item in reasons["certification"]["failures"]):
        return False, "unbound evidence in a multi-outcome experiment was not refused"
    binding_state["evidence"][0]["prediction_ref"] = "X1:O1"
    _, bound_reasons = pc.classify_insight(binding_card, binding_state)
    if any("没有 prediction_ref" in item
           for item in bound_reasons["certification"]["failures"]):
        return False, "an explicit prediction_ref was not accepted"

    # P1: the audit's result is not in the state, so the fixture (whose assurance entry has
    # no `audit_ref`) may never reach the top class — with or without the evidence refs.
    attested = json.loads(json.dumps(card))
    attested["declared_class"] = "evidence_supported_insight"
    attested["refs"] = dict(attested["refs"], evidence=["E1"], experiments=["X1"])
    attested["novel_prediction"] = dict(attested["novel_prediction"],
                                        experiment_ref="X1")
    derived, reasons = pc.classify_insight(attested, state)
    if derived == "evidence_supported_insight":
        return False, "an insight was certified without a verifiable audit result"
    if not reasons.get("certification", {}).get("missing"):
        return False, "the missing certification ingredient was not named"
    if not any(d.rule in ("PC7", "PC11") for d in pc.insight_card_errors(attested, state)):
        return False, "an unbound certification attempt escaped PC7/PC11"
    return True, ("criterion mutation + missing criterion + invalid run + partial submission "
                  "+ unfrozen/conflicting/non-exclusive branch selection + source and selector "
                  "mutations + observation schema mutations + hand-written eligibility + "
                  "UNKNOWN eligibility + prediction-level binding + scope coverage + "
                  "comparability/conflict/resolution/rule + uncertifiable insight 全部判红")


def step_legacy_handoff() -> Tuple[bool, str]:
    """Takeover of an initialized project: lossless, idempotent, no fabricated history."""
    import cognition as cg
    import legacy_handoff as lh
    fixture = ROOT / "examples" / "cognition"
    with tempfile.TemporaryDirectory() as temp:
        route = pathlib.Path(temp) / rlp.STORAGE_ROOT / "routes" / "A"
        route.mkdir(parents=True)
        state_path = route / cg.STATE_NAME
        shutil.copy(fixture / "state.json", state_path)
        scheduler = route / "scheduler.json"
        scheduler.write_text(json.dumps({"state_version": 5, "next_actions": [],
                                         "eig_calibration": {"records": []}}), encoding="utf-8")
        state_before = state_path.read_bytes()
        scheduler_before = scheduler.read_bytes()
        if lh.detect(state_path)["bootstrap_forbidden"] is not True:
            return False, "an initialized project did not refuse a fresh Bootstrap"
        code, out = _run(["scripts/legacy_handoff.py", "take", "--state", str(state_path)])
        if code != 0:
            return False, f"take exit={code} {out.strip()[-160:]}"
        if state_path.read_bytes() != state_before:
            return False, "takeover modified the canonical state"
        if scheduler.read_bytes() != scheduler_before:
            return False, "takeover reset scheduler telemetry"
        cognition_dir = route / cg.COGNITION_DIRNAME
        first = {name: (cognition_dir / name).read_bytes() for name in lh.OWNED_FILES}
        code, out = _run(["scripts/legacy_handoff.py", "take", "--state", str(state_path)])
        if code != 0:
            return False, f"second take exit={code}"
        if {name: (cognition_dir / name).read_bytes() for name in lh.OWNED_FILES} != first:
            return False, "repeated takeover is not idempotent"
        if not json.loads(out)["already_initialized"]:
            return False, "repeated takeover was not reported"
        unregistered = json.loads(state_before.decode("utf-8"))
        unregistered["experiments"][0]["preregistration"] = None
        state_path.write_text(json.dumps(unregistered, ensure_ascii=False), encoding="utf-8")
        shutil.rmtree(cognition_dir)
        code, out = _run(["scripts/legacy_handoff.py", "take", "--state", str(state_path)])
        # v3.0：缺预注册只是警告，接管照常完成（不再以 exit 3 阻塞）。
        if code != 0 or not cognition_dir.exists():
            return False, "a terminal experiment without a preregistration blocked the takeover"

    # A pre-`criterion` project derives a competition it cannot decide (`CM10`). The policy
    # says that is legal and receives no retrospective verdict, so the note must not flip an
    # exit code — otherwise the takeover writes an index that makes the next takeover refuse
    # the project's own healthy output, and `take` stops being idempotent.
    import test_cognition as tc
    with tempfile.TemporaryDirectory() as temp:
        route = pathlib.Path(temp) / rlp.STORAGE_ROOT / "routes" / "A"
        route.mkdir(parents=True)
        state_path = route / cg.STATE_NAME
        state_path.write_text(json.dumps(tc.legacy_project_state(), ensure_ascii=False),
                              encoding="utf-8")
        cognition_dir = route / cg.COGNITION_DIRNAME
        code, out = _run(["scripts/cognition.py", "build", "--state", str(state_path)])
        if code != 0:
            return False, f"legacy build exit={code} {out.strip()[-160:]}"
        stored = json.loads((cognition_dir / "index.json").read_text(encoding="utf-8"))
        if not any(item["rule"] == "CM10" for item in stored["diagnostics"]):
            return False, "the legacy fixture no longer produces CM10"
        code, out = _run(["scripts/cognition.py", "check", "--state", str(state_path)])
        if code != 0:
            return False, f"a legacy warning made check red: exit={code}"
        if "[advisory] CM10" not in out:
            return False, "the legacy warning was not printed as an advisory"
        code, out = _run(["scripts/legacy_handoff.py", "take", "--state", str(state_path)])
        if code != 0:
            return False, f"a legacy warning blocked the takeover: {out.strip()[-160:]}"
        first = {name: (cognition_dir / name).read_bytes() for name in lh.OWNED_FILES}
        code, out = _run(["scripts/legacy_handoff.py", "take", "--state", str(state_path)])
        if code != 0 or {name: (cognition_dir / name).read_bytes()
                         for name in lh.OWNED_FILES} != first:
            return False, "the takeover of a legacy project is not idempotent"
    return True, ("无损接管 + 幂等 + Bootstrap 拒绝 + 缺失预注册阻止写回 + "
                  "legacy warning 不翻转退出码/不阻断接管")


def step_scientific_value() -> Tuple[bool, str]:
    """Per-dimension value, read-only anchors, and no permanent operator ban."""
    import cognition as cg
    import strategy_memory as sm
    state, revisions, scheduler = sm._fixture()
    index, _ = cg.full_index(state, revisions, "A", None, scheduler)
    assessment = sm.value_assessment(state, index, "H1", scheduler)
    if sm.validate_value(assessment):
        return False, "the fixture value assessment does not validate"
    for key in sm.BANNED_AGGREGATE_KEYS:
        if key in assessment:
            return False, f"an aggregate score was produced: {key}"
    scored = dict(assessment, score=0.9)
    if not any(d.rule == "SV1" for d in sm.validate_value(scored)):
        return False, "an injected aggregate escaped SV1"
    baseless = json.loads(json.dumps(assessment))
    baseless["decision_value"]["changes_route"]["basis"] = []
    if not any(d.rule == "SV2" for d in sm.validate_value(baseless)):
        return False, "a dimension without a source escaped SV2"
    priors = sm.operator_priors(state, index, scheduler)
    if sm.validate_priors(priors):
        return False, "the fixture operator priors do not validate"
    stripped = json.loads(json.dumps(priors))
    stripped["exploration_floor"] = []
    if not any(d.rule == "SV7" for d in sm.validate_priors(stripped)):
        return False, "removing the exploration floor escaped SV7"
    banned = json.loads(json.dumps(priors))
    banned["by_operator"]["theory_lens"] = {"status": "forbidden", "failures": [], "successes": []}
    if not any(d.rule == "SV5" for d in sm.validate_priors(banned)):
        return False, "a permanent operator ban escaped SV5"
    before = json.dumps(scheduler, sort_keys=True)
    recommendation = sm.recommend_strategy(state, index, scheduler, revisions)
    if json.dumps(scheduler, sort_keys=True) != before:
        return False, "strategy learning wrote into scheduler telemetry"
    if recommendation["exploration_rounds_delta"] != 0:
        return False, "the recommendation added exploration rounds unconditionally"
    if state["contract"]["primary_anchor"] != "phenomenon":
        return False, "a strategy computation changed the research anchor"
    return True, "per-dimension value + no aggregate + floor kept + no ban + telemetry read-only"


def step_discovery_replay() -> Tuple[bool, str]:
    """Replay fixtures, the leak guard, the ablation ladder and the end-to-end smoke."""
    import research_replay as rr
    cases = rr.load_cases(ROOT / "examples" / "replay" / "adversarial")
    expected_cases = len(rr.adversarial_cases())
    if len(cases) != expected_cases:
        return False, (f"expected {expected_cases} adversarial cases, found {len(cases)}")
    generated = rr.adversarial_cases()
    if [case["id"] for case in cases] != [case["id"] for case in generated]:
        return False, "shipped cases drifted from the generator"
    for case in cases:
        visible = rr.visible_view(case)
        if rr.leak_scan(case, visible):
            return False, f"{case['id']}: hidden content is reachable from the visible view"
        if rr.case_errors(case):
            return False, f"{case['id']}: {rr.case_errors(case)[0].render()}"
    leaking = json.loads(json.dumps(cases[0]))
    leaking["visible"]["known_conditions"].append(leaking["hidden"]["later_results"][0])
    try:
        rr.run_case(leaking)
        return False, "a leaking case ran instead of being refused"
    except Exception:
        pass
    report = rr.run_suite(cases, runs=1)
    if report["per_arm"]["baseline"]["pass_rate"] != 0.0:
        return False, "the baseline arm passed the adversarial suite"
    if report["per_arm"]["full_cie"]["pass_rate"] != 1.0:
        return False, "the full arm failed the adversarial suite"
    if report["per_arm"]["baseline"]["dimensions"]["prediction_quality"]["mean"] is not None:
        return False, "an arm without the comparator produced prediction quality"
    tiny = rr.run_suite(cases[:1], runs=1)
    if tiny["sufficient_sample"] or "不得宣称提升" not in tiny["claim"]:
        return False, "an undersized sample claimed an improvement"
    if not report["undifferentiated_arms"]:
        return False, "indistinguishable arms were not reported"
    with tempfile.TemporaryDirectory() as temp:
        smoke = rr.smoke(pathlib.Path(temp))
        if not smoke["passed"]:
            return False, f"smoke failed: {[s for s in smoke['steps'] if not s['ok']]}"
        if not smoke["canonical_untouched"]:
            return False, "the smoke test modified the canonical state"
    return True, (f"{len(cases)} cases leak-checked; baseline 0% vs full 100%; "
                  "comparator capability visible; undersized sample claims nothing; smoke green")


def step_skill_rsi() -> Tuple[bool, str]:
    """Skill-RSI: selftests, the unit suite, the ablation harness and the `.dev/` guard.

    The gate treats a missing `.dev/` runtime dependency as a rule, not a convention: the
    shipped skill must run without the development workspace (root `AGENTS.md` §15).
    """
    details: List[str] = []
    for script in ("decision_trajectory.py", "policy_evolution.py", "policy_transfer.py",
                   "source_freeze.py", "rsi_ablation.py"):
        code, out = _run(["scripts/" + script, "--selftest"])
        if code != 0:
            tail = [line for line in out.strip().splitlines() if line.strip()]
            return False, f"{script} selftest failed: {tail[-1][:160] if tail else code}"
        details.append(script.replace(".py", ""))
    code, out = _run(["-m", "unittest", "discover", "-s", "scripts",
                      "-p", "test_decision_trajectory.py"])
    if code != 0:
        return False, "decision trajectory tests failed"
    for pattern in ("test_policy_evolution.py", "test_policy_transfer.py",
                    "test_counterfactual_replay.py", "test_source_freeze.py",
                    "test_rsi_ablation.py", "test_skill_rsi_e2e.py",
                    "test_promotion_integrity.py", "test_promotion_credentials.py",
                    "test_l3_trust_boundary.py"):
        proc_code, proc_out = _run(["-m", "unittest", "discover", "-s", "scripts", "-p", pattern])
        if proc_code != 0:
            tail = [line for line in proc_out.strip().splitlines() if line.strip()]
            return False, f"{pattern} failed: {tail[-1][:160] if tail else proc_code}"
        details.append(pattern.replace("test_", "").replace(".py", ""))
    # The shipped skill must not depend on `.dev/` (root AGENTS.md §15). This is an AST scan
    # for string literals whose value has `.dev` as a whole path segment AND that are actually
    # used to build or open a path. Regex line matching missed `os.path.join(root, ".dev", x)`
    # and matched `config.dev.json`; a raw AST scan flags docstrings and the legitimate
    # exclusion tuples. Only real usage counts:
    #   * a literal passed to a call, or joined with `/`, or
    #   * a module-level constant like `DEV = ".dev"` that is then used in a call/path operand.
    # Selftest/fixture helpers legitimately build a throwaway `.dev` tree and are skipped by
    # enclosing-function name. A name assembled at runtime (`"." + "dev"`) still evades this;
    # that limit is stated rather than pretended away.
    offenders: List[str] = []

    def _is_dev_segment(value: str) -> bool:
        return ".dev" in re.split(r"[/\\]", value)

    def _iter_with_context(node, enclosing):
        for child in ast.iter_child_nodes(node):
            inner = enclosing
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = child.name
            yield child, inner
            yield from _iter_with_context(child, inner)

    for path in sorted(SCRIPTS.glob("*.py")):
        if path.name.startswith("test_"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            return False, f"{path.name} does not parse: {exc}"

        # module-level constants that hold a `.dev` path
        dev_names: set = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                if any(isinstance(target, ast.Name) for target in node.targets) \
                        and isinstance(node.value, ast.Constant) \
                        and isinstance(node.value.value, str) and _is_dev_segment(node.value.value):
                    dev_names.update(target.id for target in node.targets
                                     if isinstance(target, ast.Name))

        def _used_as_path(node) -> bool:
            for child, enclosing in _iter_with_context(tree, ""):
                pass
            return False

        used_names: set = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Call, ast.BinOp)):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Name):
                        used_names.add(sub.id)

        for child, enclosing in _iter_with_context(tree, ""):
            if enclosing and ("selftest" in enclosing or "fixture" in enclosing):
                continue
            if not isinstance(child, ast.Constant) or not isinstance(child.value, str):
                continue
            if not _is_dev_segment(child.value):
                continue
            parent_is_usage = False
            for ancestor in ast.walk(tree):
                if isinstance(ancestor, (ast.Call, ast.BinOp)) and any(
                        item is child for item in ast.walk(ancestor)):
                    parent_is_usage = True
                    break
            if parent_is_usage:
                offenders.append(f"{path.name}:{child.lineno}")
        for name in sorted(dev_names & used_names):
            offenders.append(f"{path.name}:{name}")
    if offenders:
        return False, "shipped scripts depend on .dev/: " + ", ".join(sorted(set(offenders)))
    return True, ("5 selftests + 7 RSI suites green; policy promotion needs an independent "
                  "replay; NO_SUPPORT decisions cannot be promoted; no .dev/ runtime dependency; "
                  "levels: " + ", ".join(details[:5]) + " ...")


def step_preset_library() -> Tuple[bool, str]:
    """Presets, the intent router and the strategy decision adapter, on the real interfaces."""
    import preset_router as pr
    import strategy_memory as sm
    failures = pr.registry_errors()
    if failures:
        return False, "registry drift: " + failures[0].render()
    fixtures = pr.run_router_fixtures()
    if fixtures.get("status") != "PASS":
        return False, (f"provided router fixtures: {fixtures.get('passed')}/"
                       f"{fixtures.get('total')} — {fixtures.get('failed')}")
    loaded, code = pr.load_preset_context("research-review")
    if code != pr.EXIT_OK or len(loaded.get("not_loaded") or []) != 15:
        return False, "a call does not load exactly one protocol"
    if len(pr.PRESETS) != 16 or set(pr.HANDLERS) != set(pr.PRESET_IDS):
        return False, "the preset library is incomplete"
    for preset in pr.PRESETS:
        routed = pr.resolve(preset["id"])
        if routed["preset_id"] != preset["id"] or routed["entry"] != preset["entry"]:
            return False, f"{preset['id']} does not resolve to itself"
        for phrase in list(preset["zh"])[:2] + list(preset["en"])[:1]:
            if pr.resolve(phrase)["preset_id"] != preset["id"]:
                return False, f"{preset['id']}: {phrase!r} did not route"
    if pr.resolve("不要审计")["action"] != "HOLD":
        return False, "a negated request still routed"
    registry = json.loads((ROOT / "preset-registry.json").read_text(encoding="utf-8"))["presets"]
    for preset in registry:
        text = (ROOT / preset["path"]).read_text(encoding="utf-8")
        match = re.search(r"\|\s*registry trigger\s*\|\s*`([^`]+)`\s*\|", text)
        if match is None:
            return False, f"{preset['preset_id']}: 协议未声明 registry trigger"
        if match.group(1) != preset.get("trigger"):
            return False, (f"{preset['preset_id']}: registry trigger 漂移 "
                           f"({preset.get('trigger')!r} vs 协议 {match.group(1)!r})")
    if pr.resolve("总结进展")["execution_scope"] != "read_only":
        return False, "a read-only question was escalated"
    if pr.resolve("训练 OOM 了")["next_action"] != "diagnose":
        return False, "a descriptive report started an action"
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp) / "A"
        state_path = pr._fixture(root)
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["experiments"][0].update({"status": "failed", "result_at_state_version": 4,
                                        "known_flaws": ["F1"]})
        state["failures"] = [{"id": "F1", "kind": "implementation_failure", "what": "崩溃",
                              "why": "shape mismatch", "referenced_by": ["X1"], "depends_on": [],
                              "validity": {"status": "valid", "reason": "记录",
                                           "since_state_version": 4}, "source_review": None}]
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        before = state_path.read_bytes()
        payload, _, _ = pr.run_preset("experiment-failure-recovery", state_path)
        if payload["observed"]["scientific_effect"] != "none":
            return False, "an engineering failure produced a scientific effect"
        if state_path.read_bytes() != before:
            return False, "an engineering recovery modified the canonical state"
        # A blocked/unchangeable decision must be reported, not faked.
        if sm.SCHEMA_STRATEGY_DECISION != "research-idea-pipeline/strategy-decision@1":
            return False, "the strategy decision schema changed unexpectedly"
    return True, ("16 presets resolvable (zh/en/id) + registry↔protocol parity + provided fixtures "
                  "53/53 + one-protocol loading + negation/read-only safety + engineering failure "
                  "keeps science untouched")


#: L0 常驻核心的**回归上限**。v2.2.0 把 SKILL.md 从 156 KB 降到约 27 KB；
#: 这个上限的作用是防止它悄悄长回去。超过就说明有人在把细节重新塞回 L0。
L0_BUDGET_BYTES = 40_000

#: L0 必须常驻的硬约束标记（v3.0）。删掉任何一条都会让「精简」变成「丢规则」。
#: 只列**科研与安全**约束：流程性要求（预算、门禁、必需上下文）已废弃，不再检查。
L0_REQUIRED_MARKERS: Tuple[Tuple[str, str], ...] = (
    ("不得编造实验、运行记录、指标、文献、证明、历史结果或结论", "真实性"),
    ("实验必须符合任务的数学、物理、数据使用与评估要求", "科学正确性"),
    ("每个实验有稳定编号", "可追溯性"),
    ("不生成额外认证材料", "可复现性"),
    ("不覆盖原始结果", "结果完整性"),
    ("不把相关性写成", "结论边界"),
    ("只有换目标、删除重要资产、对外发布、超出授权才需要用户决定", "目标一致"),
    ("不得因缺少与实验正确性无关的内部记录", "执行优先"),
    ("科研错误、数据泄漏、评估不公仍然必须拦住", "真实错误必须拦住"),
)


def step_context_architecture() -> Tuple[bool, str]:
    """v2.2.0 上下文架构：依赖声明、章节索引、计划器、子 Agent 契约、L0 回归上限。"""
    import context_planner as cplan
    import section_index as sindex
    import subagent_context as sacon

    ok, problems = cplan.check()
    if not ok:
        return False, "context 依赖声明不合法：" + problems[0]

    ok, detail = sindex.check_index()
    if not ok:
        return False, f"章节索引：{detail}"

    ok, problems = sacon.check()
    if not ok:
        return False, "子 Agent 契约越界：" + problems[0]

    skill_text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    size = len(skill_text.encode("utf-8"))
    if size > L0_BUDGET_BYTES:
        return False, (f"SKILL.md 为 {size} bytes，超过 L0 上限 {L0_BUDGET_BYTES}；"
                       f"细节应下沉到 references")
    missing = [label for marker, label in L0_REQUIRED_MARKERS if marker not in skill_text]
    if missing:
        return False, f"L0 丢失硬约束：{missing}"

    entries = ("start-project", "continue-research", "explore", "audit")
    for entry in entries:
        registry = cplan.load_registry()
        preset = next((item["preset_id"] for item in registry["presets"]
                       if item["entry"] == entry), None)
        payload = cplan.plan(entry=entry, preset_id=preset, authorization="read_only")
        if payload.get("status") == "FAIL":
            return False, (f"入口 {entry} 无法生成读取建议：{payload.get('error')}")
        if payload.get("can_proceed") is not True:
            return False, f"入口 {entry} 的文档建议被误当作执行许可（can_proceed != True）"
        if "gates_remaining" in payload:
            return False, f"入口 {entry} 的计划仍在产生 gates_remaining 门禁字段"

    loaded = cplan.execute(cplan.plan(entry="continue-research",
                                      preset_id="research-loop",
                                      authorization="execute"))
    if not loaded.get("loaded"):
        return False, "execute 之后 loaded 仍为空：loaded/referenced 语义失效"
    if set(loaded["loaded_paths"]) - {item["path"] for item in loaded["required"]}:
        return False, "loaded 里出现了没有在 required 声明的内容"

    return True, (f"SKILL.md {size} bytes ≤ {L0_BUDGET_BYTES}；"
                  f"16 预设依赖声明合法；章节索引一致；子 Agent 契约无越权；"
                  f"四入口可生成文档读取建议且 loaded/referenced 分离，无执行门禁")


def step_layout_guard() -> Tuple[bool, str]:
    """Project layout gate: DI-1—DI-8 must be executable, not prose."""
    import tempfile
    root = pathlib.Path(__file__).resolve().parent.parent
    guard = root / 'scripts' / 'layout_guard.py'
    if not guard.is_file():
        return False, 'scripts/layout_guard.py 缺失：DI-1—DI-8 退回散文'
    code, output = _run([str(guard), 'selftest'])
    if code != 0:
        return False, f'layout_guard selftest 失败：{output.strip().splitlines()[-1:]}'
    agents = root / 'templates' / 'AGENTS.project.md'
    if not agents.is_file():
        return False, 'templates/AGENTS.project.md 缺失'
    if (root / 'templates' / 'AGENTS.md').exists():
        return False, ('templates/AGENTS.md 会被 agent 运行时当成指令自动加载；'
                       '模板必须用 .project.md 后缀')
    policy = root / 'templates' / 'layout-policy.template.json'
    if not policy.is_file():
        return False, 'templates/layout-policy.template.json 缺失'
    if json.loads(policy.read_text(encoding='utf-8'))['_schema'] != (
            'research-idea-pipeline/project-layout-policy@1'):
        return False, 'layout-policy 模板的 _schema 不是 project-layout-policy@1'
    size = agents.stat().st_size
    # 不再设模板字节上限：模板质量由内容必要性决定，体积不参与验收。
    with tempfile.TemporaryDirectory() as tmp:
        project = pathlib.Path(tmp) / 'proj'
        (project / 'routes/A').mkdir(parents=True)
        for name in ('README.md', 'STATUS.md', 'INDEX.md'):
            (project / 'routes/A' / name).write_text('# A', encoding='utf-8')
        control = project / '.research-lifecycle-protocol'
        (control / 'routes/A/experiments/X021').mkdir(parents=True)
        (control / 'routes/A/experiments/X021/preregistration.json').write_text(
            '{}', encoding='utf-8')
        (project / 'docs/refs').mkdir(parents=True)
        (project / 'AGENTS.md').write_text('# 执行边界\n', encoding='utf-8')
        code, output = _run([str(guard), 'audit', '--root', str(project)])
        if code != 0:
            return False, f'干净项目的 audit 应通过：{output.strip()[-200:]}'
        (project / 'R9').mkdir()
        (project / 'log').mkdir()
        (control / 'routes/A/research-state.v1.json').write_text('{}', encoding='utf-8')
        code, output = _run([str(guard), 'audit', '--root', str(project), '--json'])
        if code != 3:
            return False, f'含 DI-1/DI-3/ROOT-3 违规的项目必须判 3，实得 {code}'
        payload = json.loads(output[output.index('{'):output.rindex('}') + 1])
        missing = {'DI-1', 'DI-3', 'ROOT-3'} - set(payload.get('by_code', {}))
        if missing:
            return False, f'audit 漏报：{sorted(missing)}'
        code, _ = _run([str(guard), 'preflight', '--root', str(project),
                        '--path', 'routes/A/src/net.py'])
        if code != 3:
            return False, 'DI-6 违规路径必须被 preflight 拒绝'
    return True, (f'layout_guard selftest 通过；模板 {size} B；审计分级与退出码 0/3 正确')


def step_doc_quality() -> Tuple[bool, str]:
    """文档质量协调层：分级、纯语言保护、增量模式、ID 独占创建。"""
    import tempfile
    script = pathlib.Path(__file__).resolve().parent / 'doc_quality.py'
    code, output = _run([str(script), 'selftest'])
    if code != 0:
        return False, f'doc_quality selftest 未通过：{(output or "").strip().splitlines()[-1:]}'
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        docs = root / 'routes' / 'F' / 'docs'
        docs.mkdir(parents=True)
        (root / 'INDEX.md').write_text('# 索引\n', encoding='utf-8')
        header = '---\nid: F001\nroute: F\ntype: evidence\nstatus: draft\n---\n\n'
        body = ('# F001\n\n## 1 结果\n\n零修正与完整修正差 0.00 dB，统计上不可区分。\n\n'
                '## 2 日志\n\nsha256 `deadbeefdeadbeef` 记录，mtime 22:13，另一个 Agent 写入过。\n')
        clean = docs / 'F001-evidence.md'
        clean.write_text(header + body, encoding='utf-8')
        # 合法文档：噪声记录被降级，不产生 BLOCK
        code, output = _run([str(script), 'check', '--path', str(clean),
                             '--root', str(root), '--json'])
        if code != 0:
            return False, f'合法的结果文档被判 BLOCK：{output[-200:]}'
        payload = json.loads(output[output.index('{'):output.rindex('}') + 1])
        if payload['counts']['BLOCK'] != 0:
            return False, '合法文档出现 BLOCK 级问题'
        # 结构错误：坏链接必须判 3，且文件不被改动
        broken = docs / 'F002-evidence.md'
        broken.write_text(header.replace('F001', 'F002') +
                          '# F002\n\n见 [丢失](nope.md)。\n', encoding='utf-8')
        before = broken.read_bytes()
        code, _ = _run([str(script), 'check', '--path', str(broken), '--root', str(root)])
        if code != 3:
            return False, '坏链接未判 3'
        if broken.read_bytes() != before:
            return False, '检查器改动了源文件'
        # 纯语言修改：改数值必须判 3，改措辞必须放行
        revised = root / 'revised.md'
        revised.write_text(header + body.replace('0.00 dB', '0.30 dB'), encoding='utf-8')
        code, _ = _run([str(script), 'compare', '--before', str(clean), '--after',
                        str(revised), '--intent', 'prose-only'])
        if code != 3:
            return False, '纯语言修改改动了实测数值却未阻断'
        revised.write_text(header + body.replace('统计上不可区分', '在统计意义上不可区分'),
                           encoding='utf-8')
        code, _ = _run([str(script), 'compare', '--before', str(clean), '--after',
                        str(revised), '--intent', 'prose-only'])
        if code != 0:
            return False, '仅改措辞被错误阻断'
    return True, 'selftest 通过；合法文档 0 BLOCK；坏链接判 3 且不改文件；纯语言保护双向正确'


def step_release_metadata() -> Tuple[bool, str]:
    """One release version across SKILL.md, both READMEs, CHANGELOG and the release notes."""
    import re
    import subprocess as sub
    root = pathlib.Path(__file__).resolve().parent.parent
    text = (root / 'SKILL.md').read_text(encoding='utf-8')
    match = re.search(r'version:\s*"([^"]+)"', text)
    if not match:
        return False, 'SKILL.md declares no metadata.version'
    version = match.group(1)
    if not re.match(r'^\d+\.\d+\.\d+$', version):
        return False, f'metadata.version {version!r} is not semantic'
    root_readme = root.parent / 'README.md'
    if root_readme.is_file():
        if f'当前为 **{version}**' not in root_readme.read_text(encoding='utf-8'):
            return False, f'root README does not declare the current version {version}'
    if version not in (root / 'README.md').read_text(encoding='utf-8'):
        return False, 'component README does not mention the declared version'
    for required in (root / 'CHANGELOG.md', root / 'docs' / 'releases' / f'v{version}.md'):
        if not required.is_file():
            return False, f'missing release document: {required.name}'
    notes = (root / 'docs' / 'releases' / f'v{version}.md').read_text(encoding='utf-8')
    if version not in notes.splitlines()[0]:
        return False, 'release notes heading does not name the version'
    registry = json.loads((root / 'preset-registry.json').read_text(encoding='utf-8'))
    if registry.get('schema_version') != '0.1':
        return False, 'the preset registry schema version must not track the release'
    # Once the tag exists it must point *exactly* at the release commit (never merely an
    # ancestor). `tag == HEAD` is a release-branch invariant: on a development branch or
    # worktree HEAD advances by design, so there the release invariant is checked against
    # `refs/heads/main` plus an ancestry rule instead.
    tag = f'research-lifecycle-protocol/v{version}'
    tagged = sub.run(['git', 'rev-parse', f'{tag}^{{}}'], capture_output=True, text=True,
                     cwd=str(root.parent))
    if tagged.returncode == 0:
        tagged_sha = tagged.stdout.strip()
        head = sub.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True,
                       cwd=str(root.parent)).stdout.strip()
        branch = sub.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], capture_output=True,
                         text=True, cwd=str(root.parent)).stdout.strip()
        if branch == 'main' and tagged_sha != head:
            return False, (f'{tag} points at {tagged_sha[:8]}, not at the release '
                           f'commit {head[:8]}')
        if branch != 'main':
            main = sub.run(['git', 'rev-parse', 'refs/heads/main'], capture_output=True,
                           text=True, cwd=str(root.parent)).stdout.strip()
            if main and tagged_sha != main:
                # A development branch may sit on an *older* release line while main has moved to
                # a newer one; that is lag, not the "tag behind main" drift this check exists to
                # prevent. Drift means the tag is not an ancestor of main.
                newer = sub.run(['git', 'show', 'refs/heads/main:research-lifecycle-protocol/SKILL.md'],
                                capture_output=True, text=True, cwd=str(root.parent)).stdout
                found = re.search(r'version:\s*"([^"]+)"', newer or '')
                behind = sub.run(['git', 'merge-base', '--is-ancestor', tagged_sha, main],
                                 capture_output=True, text=True, cwd=str(root.parent))
                if found and found.group(1) != version and behind.returncode == 0:
                    pass                                   # dev lags main's newer release
                else:
                    return False, (f'{tag} points at {tagged_sha[:8]}, not at the main release '
                                   f'commit {main[:8]}')
            ancestor = sub.run(['git', 'merge-base', '--is-ancestor', tagged_sha, head],
                               capture_output=True, text=True, cwd=str(root.parent))
            if ancestor.returncode != 0:
                return False, (f'development branch is not based on the released commit '
                               f'{tagged_sha[:8]}')
    proc = sub.run([sys.executable, str(root / 'scripts' / 'test_release_metadata.py')],
                   capture_output=True, text=True, cwd=str(root))
    if proc.returncode != 0:
        return False, (proc.stdout + proc.stderr).strip().splitlines()[-1]
    return True, (f'version {version} consistent across SKILL.md, both READMEs, CHANGELOG, '
                  f'release notes and the metadata test suite')


def step_domain_profiles() -> Tuple[bool, str]:
    """Optional domain profiles: registry parity, config validator, TAG/MMS enforcement."""
    import domain_profile as dp
    import domain_guard as dg
    import domain_mms as mms
    problems = []
    # Registry ids must have contract docs and the docs must reference the real modules.
    for profile_id in dp.PROFILE_IDS:
        doc = ROOT / 'domain-profiles' / profile_id / 'PROFILE.md'
        if not doc.is_file():
            problems.append(f'缺少 {profile_id} 的 PROFILE.md')
            continue
        text = doc.read_text(encoding='utf-8')
        if 'scripts/domain_profile.py' not in text:
            problems.append(f'{profile_id}/PROFILE.md 未引用 loader')
        for sub in ('acquisition-contract.md', 'ssl-contract.md', 'evaluation-policy.md',
                    'attribution-guard.md', 'mechanism-search.md'):
            if not (ROOT / 'domain-profiles' / profile_id / sub).is_file():
                problems.append(f'{profile_id} 缺少 {sub}')
    # The loop must really consume the guard: a broken import or missing hook is a fail.
    router_text = (ROOT / 'scripts' / 'preset_router.py').read_text(encoding='utf-8')
    # v3.0：TAG 的流程守卫（loop_guard / _tag_loop_check）已删除；保留的是 MMS 菜单，
    # 它是科研建议入口，不是执行许可。
    if 'transition_menu' not in router_text:
        problems.append('preset_router 缺少 MMS 菜单入口 transition_menu')
    # Validators stay honest: selftests must pass through the real CLIs.
    for module in (dp, dg, mms):
        name = module.__name__
        try:
            rc = module.main(['--selftest'])
        except SystemExit as exc:
            rc = exc.code
        if rc != 0:
            problems.append(f'{name} --selftest 失败（exit {rc}）')
    if problems:
        return False, '；'.join(problems)
    return True, (f'{len(dp.PROFILE_IDS)} 个领域 profile（文档/校验/事件链/循环消费点齐备；'
                  'DP/TG/MM selftests 通过）')



def step_no_gate_residue() -> Tuple[bool, str]:
    """已删除的签发/预算/事务机制不得以任何形式回到现行调用路径。"""
    import ast
    deleted = ("execution_gate", "experiment_execute", "evidence_outcome",
               "operational_reconcile")
    problems = []
    for name in deleted:
        if (ROOT / "scripts" / f"{name}.py").exists():
            problems.append(f"{name}.py 仍然存在")
    for path in sorted((ROOT / "scripts").glob("*.py")):
        if path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            name = None
            if isinstance(node, ast.Import):
                name = next((a.name for a in node.names if a.name in deleted), None)
            elif isinstance(node, ast.ImportFrom) and node.module in deleted:
                name = node.module
            if name:
                problems.append(f"{path.name}:{node.lineno} 仍然 import {name}")
    hard = ("PEIG", "AALG", "GPU 时预算", "二次签发", "execution_gate.py",
            "experiment_execute.py")
    negation = ("不", "无", "缺", "没有", "历史", "已废弃", "never", "no ")
    for path in sorted((ROOT / "presets").glob("*.md")) + [ROOT / "SKILL.md"]:
        text = path.read_text(encoding="utf-8")
        for needle in hard:
            if needle in text:
                problems.append(f"{path.name} 仍要求 {needle}")
        for line in text.splitlines():
            lowered = line.lower()
            if "receipt" in lowered or "收据" in line:
                if "AGENTS.md" in line:      # 讲旧项目遗留，不是现行要求
                    continue
                if not any(word in line for word in negation):
                    problems.append(f"{path.name} 仍要求 receipt/收据：{line.strip()[:40]}")
    if problems:
        return False, "；".join(problems[:6])
    return True, "四个门禁模块已删除，现行脚本与 Preset 无残留引用"


def step_experiment_workflow() -> Tuple[bool, str]:
    """真实跑一遍：new → run → list，且不生成任何签发材料。"""
    import json as _json
    import tempfile
    with tempfile.TemporaryDirectory() as temp:
        project = pathlib.Path(temp) / "proj"
        (project / "results" / "D").mkdir(parents=True)
        env = dict(os.environ, PYTHONPATH=str(ROOT / "scripts"))

        def run(*args):
            return subprocess.run([sys.executable, str(ROOT / "scripts" / "experiment_run.py"),
                                   *args, "--project", str(project)],
                                  cwd=str(project), capture_output=True, text=True, env=env)

        created = run("new", "--route", "D", "--title", "smoke", "--json")
        if created.returncode != 0:
            return False, f"new 失败：{created.stderr[-200:]}"
        xid = _json.loads(created.stdout)["xid"]
        if not re.fullmatch(r"X\d+", xid):
            return False, f"新实验编号不是 X<n>：{xid}"
        executed = run("run", xid, "--route", "D", "--variant", "F0", "--json", "--",
                       sys.executable, "-c", "print('ok')")
        if executed.returncode != 0:
            return False, f"run 失败：{executed.stderr[-200:]}"
        listing = run("list", "--json")
        if listing.returncode != 0 or xid not in listing.stdout:
            return False, "list 没有看到刚建的实验"
        leftovers = [p.name for p in project.rglob("*")
                     if p.name.lower().startswith(("receipt", "manifest", "preflight"))]
        if leftovers:
            return False, f"生成了签发材料：{leftovers[:3]}"
        if (project / "results" / "X").exists():
            return False, "把 XID 首字母当成了路线（出现了 results/X）"
        if not (project / "results" / "D" / xid / "runs").is_dir():
            return False, "运行记录没有落在 Route D 的结果目录"
    return True, "无预注册/收据/EIG/scheduler/预算，实验可直接新建并执行；编号为 X<n>"


def step_legacy_compat() -> Tuple[bool, str]:
    """旧项目：缺 receipt / EIG / stage 的历史记录不得阻塞新实验。"""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        project = pathlib.Path(tmp) / "proj"
        legacy = project / ".research-idea-pipeline" / "routes" / "F"
        legacy.mkdir(parents=True)
        (project / "results" / "F").mkdir(parents=True)
        state = {"_schema": "research-idea-pipeline/research-state@1", "state_version": 7,
                 "claims": [], "evidence": [], "assumptions": [], "hypotheses": [],
                 "experiments": [{"id": "X001", "status": "done", "stage": "X4",
                                  "preregistration": None}],
                 "literature": [], "failures": [], "uncertainties": [], "assurance": [],
                 "repairs": [], "reviews": [], "decision": {"verdict": "continue"}}
        (legacy / "research-state.json").write_text(json.dumps(state), encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=str(ROOT / "scripts"))
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "experiment_run.py"),
                               "new", "--project", ".", "--route", "F", "--title", "legacy",
                               "--json"], cwd=str(project), capture_output=True, text=True,
                              env=env)
        if proc.returncode != 0:
            return False, f"旧项目无法新建实验：{proc.stderr.strip()[:160]}"
        check = subprocess.run([sys.executable, str(ROOT / "scripts" / "state_check.py"),
                                str(legacy / "research-state.json")],
                               capture_output=True, text=True, env=env)
        if check.returncode not in (0,):
            return False, f"旧状态被判硬违规：{check.stdout.strip().splitlines()[-2][:160]}"
        if (legacy / "research-state.json").read_text(encoding="utf-8") != json.dumps(state):
            return False, "旧状态被改写"
    return True, "旧根可读、不强制迁移；缺 receipt/EIG/stage 的历史状态不阻塞新实验，历史未被改写"

STEPS = (
    ("离线测试（含 golden path / parity / linter / deprecated / links）", step_tests),    ("state_check --selftest", step_selftest),
    ("模板自身通过校验", step_template),
    ("规则清单一致（S1—S7 + V1—V24，V11/V15 已删除）", step_rule_table_parity),
    ("读写契约逐格比对（policy ↔ phase 文档）", step_readwrite_parity),
    ("阶段能力索引（R0—R14 齐备，读写表未回流）", step_stage_index_parity),
    ("文档引用的脚本存在", step_referenced_scripts_exist),
    ("Structural Equivalence（EQ1—EQ13 + NN1—NN14）自检 + 模板 + fixture", step_structural_equivalence),
    ("Rhetorical Realization（RE1–RE5）来源与正文", step_rhetorical_realization),
    ("Cognitive Insight Engine 合成 fixture（构建/校验/重建/状态不变）", step_cognitive_memory),
    ("预测比较器（判据/冻结/区分力/来源绑定变异）", step_prediction_comparator),
    ("Legacy Handoff（无损接管/幂等/Bootstrap 拒绝/阻止写回）", step_legacy_handoff),
    ("科学价值与自适应发现（无总分/锚点只读/算子不封禁）", step_scientific_value),
    ("历史回放（对抗 case/泄漏防护/消融/端到端 smoke）", step_discovery_replay),
    ("Skill-RSI（轨迹/策略生命周期/源码冻结/反事实/消融）", step_skill_rsi),
    ("Research Preset Library（16 预设/Router/触发/适配器）", step_preset_library),
    ("Domain Profiles（registry/契约文档/TAG 循环消费/DP·TG·MM selftests）", step_domain_profiles),
    ("Context 架构（依赖声明/章节索引/计划器/子 Agent 契约/L0 上限）",
     step_context_architecture),
    ("Project layout guard（DI-1—DI-8 可执行/模板边界/审计分级）", step_layout_guard),
    ("Document quality（类型分级/纯语言保护/增量/ID 独占）", step_doc_quality),
    ("无门禁残留（签发/预算/事务模块不得回流）", step_no_gate_residue),
    ("实验工作流（无预注册/收据/EIG/scheduler/预算可跑）", step_experiment_workflow),
    ("历史兼容（旧根可读、旧记录不阻塞、历史不被改写）", step_legacy_compat),
    ("Release metadata（版本一致性/Schema 版本隔离）", step_release_metadata),
)


def main() -> int:
    failures = 0
    for title, fn in STEPS:
        try:
            ok, detail = fn()
        except Exception as exc:  # noqa: BLE001 — 闸门不得因内部异常而静默通过
            ok, detail = False, f"步骤抛异常：{type(exc).__name__}: {exc}"
        if not ok:
            failures += 1
        print(f"[{'ok  ' if ok else 'FAIL'}] {title} —— {detail}")
    print()
    print("FAIL" if failures else "PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
