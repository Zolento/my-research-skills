# Research Preset 库与 Intent Router（v3.0）

## 1. 定位与基本原则

Preset 是**可选的科研能力组合**，不是执行流程、授权机制、调度系统或第二套科研事实。Router 只把用户
意图映射到可能合适的科研能力；选中或不选中 Preset，都不改变用户真实任务能否开展。

- 行为遵循 [SKILL.md](../SKILL.md) §1.1 的六条不可回退架构原则 I1—I6。
- `research-state.json` 是唯一科学权威；认知投影、Scheduler、策略记忆、决策轨迹都是可选派生或辅助。
- 元数据以 [preset-registry.json](../preset-registry.json) 为准；每份协议正文在 `presets/<id>.md`；
  共同契约在 [shared-contract.md](../shared-contract.md)。本文件不重复维护第二套权限表。
- Preset 不授予执行权限，也不设置“先选 Preset 才能开始科研”的前置条件。

## 2. 意图选择与操作边界

既有四个语义入口：`start-project` / `continue-research` / `explore` / `audit`。Router 按显式 preset id、
别名、意图词与用户点名入口做字面匹配；没有在线模型依赖。

- 用户自然语言任务已经明确时，Agent 可以直接开展工作，不要求先选择一个 Preset。
- Router 无法唯一匹配意图时，只表示“未选定 Preset”，不表示用户的科研任务无法执行。
- 只读请求不升级为执行；只读结果的 `next_action` 仍是只读步骤。
- 否定按分句作用：匹配点附近出现「不要/别/先不/don't/skip」等表达时，该预设不被触发。
- 真实权限冲突保留：未获用户授权时，不写 canonical 科学状态、不启动 GPU、不改主锚点、不推送/合并/发布。
  这些是真实操作边界，不是管理流程门禁。
- Router 不判定科学结论，也不因“检测到失败”输出任何机制被否证的结论。

## 3. Preset 能力目录

16 个 Preset 按用途分组。详细元数据（入口、trigger、execution_scope、意图示例、context 声明）以
`preset-registry.json` 为准。

- **日常科研**：`research-loop`（自主科研闭环）、`paradigm-escape`（范式逃逸）、`scientific-replanning`
  （科学重规划）、`research-audit`（对抗审查）、`research-review`（科学进展回顾）。
- **恢复与维护**：`research-recovery`（科研状态恢复）、`evidence-conflict-repair`（证据冲突修复）、
  `context-drift-recovery`（上下文漂移恢复）、`memory-consolidation`（认知记忆整合）、
  `resource-recovery`（资源与执行恢复）、`experiment-failure-recovery`（实验失败恢复）、
  `loop-health-check`（Loop 健康检查）、`stagnation-breaker`（停滞打破）。
- **策略评价（可选专项）**：`strategy-evolution`（策略进化）、`hypothesis-rebalance`（假设组合再平衡）、
  `discovery-replay`（发现能力回放评估）。内部设计见 [skill-rsi-policy.md](skill-rsi-policy.md)。

`execution_scope` 只描述协议的操作性质（只读、派生、建议、策略评价等），不授予执行权限。

## 4. 按需加载

默认加载顺序：当前 `SKILL.md` → 项目 `AGENTS.md` / 适用 `CLAUDE.md` → [shared-contract.md](../shared-contract.md)
→ **选中的那一个** `presets/<id>.md` → 当前任务真正需要的 references。不要一次注入 16 份协议。

- [context_planner.py](../scripts/context_planner.py) 只做文档发现与章节定位：报告 `required`、`missing`、
  `loaded`、`referenced`。它不判断执行资格，不产生上下文许可，也不强制加载。
- 缺失某个参考文件如实报告，由调用方决定换来源或继续；不阻塞无关科研。
- 认知投影、Scheduler、策略存储、决策轨迹是可选辅助；当前任务不需要时不读取、不构建、不刷新。
- 历史接管工具是按需维护工具，不是科研接续的默认步骤。

## 5. 可选触发与策略建议

- `signal_snapshot` 可以从机器可读状态算出上下文漂移、证据冲突、工程失败、停滞等信号，`trigger` 命令
  输出候选与原因。**事件监听、后台常驻与派遣由外部运行环境负责**；本 skill 不安装守护进程，也不声称
  无人值守自动执行。环境不调用时只有 `recommendation_only` 建议。
- 触发建议不改变执行权限，也不自动启动实验。用户主动提供的科研任务始终优先于信号推荐。
- 策略建议可以调整建议顺序，但不是唯一合法动作集合。存在策略存储时可以阅读参考；不存在时不要求
  生成。Agent 可根据真实科学问题选择其他动作。
- 未采纳某条策略建议不构成需要人工裁决的管理问题；只有真实科研错误、数据问题或用户授权边界才阻止
  相关工作。
- 策略评价（对照、版本记录、适用范围、独立评价、回滚、专项源码冻结等）只在用户明确开展对应评价时
  适用，内部规则见 [skill-rsi-policy.md](skill-rsi-policy.md)，不作为普通科研义务。

## 6. 使用接口与相关文档

```sh
python3 scripts/preset_router.py list                       # 一览当前 registry
python3 scripts/preset_router.py resolve --text "继续自动科研"  # 自然语言 → 预设建议
python3 scripts/preset_router.py load --preset research-review  # 只加载这一份协议
python3 scripts/preset_router.py inspect --preset research-loop
python3 scripts/preset_router.py check --fixtures            # registry ↔ 协议与 fixtures
python3 scripts/preset_router.py trigger --state <research-state.json>   # 信号 → 建议
python3 scripts/preset_router.py run --preset loop-health-check --state <research-state.json>
```

- 共同科研契约：[shared-contract.md](../shared-contract.md)
- Preset 元数据：[preset-registry.json](../preset-registry.json)
- 协议正文：[presets/](../presets/)
- 路由基准：[router-fixtures.json](../router-fixtures.json)
- 科研状态与证据：[research-state-policy.md](research-state-policy.md)
- 失败与局部化：[operational-autonomy-policy.md](operational-autonomy-policy.md)
- 历史接管（按需）：[legacy-handoff.md](legacy-handoff.md)
- 策略评价专项：[skill-rsi-policy.md](skill-rsi-policy.md)
- 工具：[scripts/preset_router.py](../scripts/preset_router.py)、[scripts/strategy_memory.py](../scripts/strategy_memory.py)

本文件不定义权限系统、实验调度、策略存储格式、状态事务、固定科研工作流、全套恢复机制或科研评价报告。
