# Preset: `research-recovery` — 科研状态恢复 / Research Recovery

> 本文件描述一种科研能力：从磁盘恢复当前研究上下文。它不授予执行权限，也不强制接管流程。
> 加载时先读 `shared-contract.md` 与本 Preset，不一次注入全部预设。

| 字段 | 值 |
|---|---|
| preset id | `research-recovery` |
| 顶层入口 | `continue-research` |
| 操作性质 | 只读恢复；用户只要求恢复时不启动实验 |
| registry trigger | `manual` |

## 1. 意图与入口

用户换会话、换 Agent、上下文遗失或请求恢复当前科研工作。目标是恢复理解，而不是扩大为新实验。

- 中文意图：读取当前目标、相关 Research State、必要研究文档与真实运行记录，恢复科研上下文。
- English intent: restore the current research context from disk — goal, state, documents and real run
  records — without starting new experiments.
- 入口 `continue-research`；共同边界见 [shared-contract.md](../shared-contract.md)。

## 2. 触发条件

- 适用：上下文被压缩或丢失、新会话开始、需要重新载入项目科研背景。
- 不适用：显式否定、意图歧义、只陈述问题而无恢复请求。
- 有 canonical State 且项目已初始化时直接恢复，不因缺少认知索引、接管报告或历史 Scheduler 而额外操作。

## 3. 必需输入

- canonical `research-state.json`（若存在）。
- 当前研究目标、必要的路线文档、真实运行记录与最近结果。
- 认知投影、handoff 记录、Scheduler 都是可选辅助；缺失不构成阻塞。

## 4. 允许与禁止

- 允许：读取 State、文档、日志与结果；按需重建认知投影；确实需要时调用 `legacy_handoff.py detect/audit`
  做兼容性检查。
- 禁止：修改 canonical 科学事实、重置 state_version/锚点、补造历史预测或接管报告。
- 用户只要求恢复上下文时，不得自动启动实验或写科研状态；任何后续动作都在用户既有授权内。

## 5. 复用的阶段、脚本与检查器

- 可选能力：`cognition.py`（认知投影/摘要）、`legacy_handoff.py`（按需兼容性检查）、
  `state_check.py`（结构复核）。
- R 阶段是能力标签，恢复不要求完成任何固定阶段。

## 6. 执行步骤

1. 读取当前研究目标、相关 Research State 与必要研究文档。
2. 读取真实运行记录与最近结果；区分已完成、在途与未开始。
3. 若 State 可读且项目已初始化，直接恢复科研上下文。
4. 只有确实需要时才调用认知投影或兼容性工具；不默认执行 detect/audit/build/brief 全套。
5. 用户只要求恢复时，报告恢复结果并停止；用户同时明确要求继续时，再按科研需要推进。

**可选命令（不是必做链路）：**

| # | 可选动作 | 命令 |
|---|---|---|
| 1 | 读取状态 | 直接读 `research-state.json`（或 `legacy_handoff.py detect` 按需） |
| 2 | 兼容性检查 | 仅在真实结构问题时 `legacy_handoff.py audit --state <state>` |
| 3 | 认知投影 | 仅在需要时 `cognition.py build --state <state>` |
| 4 | 恢复摘要 | 按需 `cognition.py brief --state <state>` |

## 7. 输出契约

面向用户报告：恢复的研究问题、可信机制、关键异常、被否证方向、在途任务、下一个动作及无法恢复项。
没有恢复到的信息如实说明。机器字段 `recovered` / `unrecovered` / `in_flight` / `next_action` 为接口兼容，
不构成工作义务。

## 8. 状态写回

- 默认不写 canonical `research-state.json`。
- 认知投影、context brief、恢复日志都是可选辅助；按需生成，不默认写全套。
- 不将缺失的派生文件当作状态损坏。

## 9. 停止、失败与恢复

- 停止：恢复完成、用户只要求恢复、或出现真实结构损坏（如 State 不可解析、控制根歧义）。
- 真实损坏应报告具体问题并建议专项修复；不通过重建 state 绕过。
- 不因缺少 handoff 记录、认知索引或 Scheduler 而要求额外操作或停止。
