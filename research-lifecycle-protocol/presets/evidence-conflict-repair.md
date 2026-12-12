# Preset: `evidence-conflict-repair` — 证据冲突修复 / Evidence Conflict Repair

> 本文件描述一种独立的科研能力。它不授予执行权限，也不是编排系统。加载时先读 `shared-contract.md` 与本 Preset，不一次注入全部预设。

| 字段 | 值 |
|---|---|
| preset id | `evidence-conflict-repair` |
| 顶层入口 | `audit` |
| 操作性质 | 在用户既有授权内使用科研能力（不产生新的执行许可）|
| registry trigger | `event_or_manual` |
| 分组 / 优先级 | `recovery` / 10（越小越优先）|
| 协议来源 | 提供版 `presets/evidence-conflict-repair.md` 正文 + 本仓库 9 节契约 |

## 1. 意图与入口

预测、观测、Evidence、Claim、Insight、认知记忆间存在不同版本、缺失引用、失效来源或相互矛盾的合法性标记。

- 中文意图：定位 Evidence/Claim/Prediction/Memory 的不一致，给出只能经 R10/R11 与统一证据判据执行的修复路径；本预设自身不改 canonical
- English intent: locate evidence/claim/prediction/memory conflicts and route the R10/R11 repair
- 入口 `audit`；共同约束见 [shared-contract.md](../shared-contract.md)。

## 2. 触发条件

- 适用条件：
  - state_check 引用/失效/可信度违规
  - 支持列表与状态矛盾
  - 证据已失效仍被引用
- 自动触发（`recover`）：信号 `evidence_conflict`, `state_integrity`；前提：conflict_present。同一失败可以自由重试；只有反复失败且无新信息时才建议换方法。
- registry 声明：`event_or_manual`；自然语言示例：「实验结果和 evidence 对不上」、「修复 claim 和 memory 冲突」、「repair evidence conflict」
- 不触发的情形：显式否定、意图歧义、只陈述问题而无执行请求（先只读诊断并要求确认）。

## 3. 必需输入

- `research-state.json`
- 加载顺序见 `shared-contract.md`：当前 `SKILL.md` → 项目 `AGENTS.md` → `shared-contract.md` → **本 Preset** → 必要 references。

## 4. 允许与禁止

- 允许：
  - 列出冲突与最小修复步骤
  - 指出应走 R10 还是 R11
- 禁止：
  - 自行改 claim 状态
  - 绕过统一证据资格门
  - 为了让状态变绿而删除证据
- 共同硬边界见 `shared-contract.md`：canonical state 是唯一科学事实、只读请求不得触发执行、工程故障不得写成否证、容量与公平对照优先于 Preset；执行不需要授权，对外发布仍需用户同意。

## 5. 复用的阶段、脚本与检查器

- 阶段：R10/R11（唯一有权改 claim 状态的两条路径）
- 脚本 / 检查器：
  - `scripts/state_check.py`
  - `scripts/prediction_compare.py`
  - `scripts/cognition.py`
- 规则号：本仓库自身产生 `PR1`—`PR10`；科学判定仍由既有规则号给出。

## 6. 执行步骤

**执行协议：**

1. 将相关实验和预测升级链临时置于不得提升科学支持的状态；保存冲突清单和原始来源。
2. 逐级核对保留已写下的事前判据、结果结构/原始摘要、执行有效性、统一 Evidence Qualification、R9.O、R10/R11 及 Scope。
3. 区分观察错误、元数据错误、无效证据、真正冲突预测；不能用猜测补齐历史 prediction_ref 或事后改变冻结规则。
4. 按真实证据进行修复/失效传播；按需重建认知投影。未解决的冲突限制相关结论被引用，不阻塞无关实验。
5. 验证没有通过其他入口间接认证 Insight，且同一冲突不反复重试。

**在本仓库中实际执行的命令：**

| # | 步骤 | 命令 |
|---|---|---|
| 1 | 1 定位冲突 | `python3 scripts/state_check.py <state>` |
| 2 | 2 判定冲突范围 | 人工读证据，列出生效范围与失效条件 |
| 3 | 3 重放判断 | `python3 scripts/prediction_compare.py assess --state <state> --packet <packet.json>` |
| 4 | 4 写回结论 | 直接更新 `research-state.json` 的对应 claim / evidence（不需要事务） |

> 上表由 `preset_router.py run --preset evidence-conflict-repair` 实际返回，文档与代码由 `test_preset_router` 断言一致。

## 7. 输出契约

**产出：**

冲突来源、资格判断、合法修复或 HOLD、受影响的 Claim / Insight / Memory 引用及复核结果。

- 机器可读字段：
  - `conflicts`
  - `route`
  - `blocked_transitions`
  - `next_action`
  - 统一字段：`preset_id` / `status` / `entry` / `execution_scope` / `protocol` / `reused` / `observed` / `decision` / `steps` / `writes` / `changed_decision` / `next_action` / `canonical_untouched`。

## 8. 状态写回

- 允许写入：
  - 诊断报告
- canonical `research-state.json`：只经 R10/R11 写 claim/hypothesis 状态。
- 不默认写恢复日志或调度遥测；需要时按实际科研需要生成，缺失不构成阻塞。

## 9. 停止、失败与恢复

**边界与退出：**

（提供版未给出边界）

- 机器可读停止条件：
  - 需要用户确认研究目标变更时交人裁决
- 失败处理：该专项操作无法完成时如实报告原因；不阻塞无关科研，不放宽科学判据。
- 恢复条件：状态变化后可再次尝试；同一失败连续多次没有新信息时，建议重新设计而不是继续重试
