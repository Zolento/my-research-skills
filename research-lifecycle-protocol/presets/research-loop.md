# Preset: `research-loop` — 自主科研闭环 / Autonomous Research Loop

> 提供版协议正文（逐字保留）+ 本仓库的机器可校验章节。加载时先读 `shared-contract.md`与选中的**这一个** Preset，不要一次注入全部 16 份。

| 字段 | 值 |
|---|---|
| preset id | `research-loop` |
| 顶层入口 | `continue-research` |
| 执行方式 | 直接运行（无需授权）|
| registry trigger | `manual` |
| 分组 / 优先级 | `user` / 100（越小越优先）|
| 协议来源 | 提供版 `presets/research-loop.md` 正文 + 本仓库 9 节契约 |

## 1. 意图与入口

用户要求“继续科研、自动运行、持续 Loop”。已初始化项目直接继续，绝不重新 Bootstrap。只在已经授权的范围内持续推进。

- 中文意图：按科研需要循环推进——读当前问题与必要历史 → 选下一步 → 设计/实现 → 基本复核与预跑 → 直接执行 → 分析结果 → 下一轮。预测竞争、证据认证、认知投影都是**按需**能力，不要求每轮走完整 R0—R14
- **I2M 分支（默认启用）**：当诊断连续零信息增益或 `diagnosis_switch` 不再返回
  `CONTINUE_ATTRIBUTION` 时，本轮不是再写一份解释，而是走
  `Insight 就绪 → 方法合成 → 设计契约（R8 冻结）→ 最小干预测试（科研判据不变）→ 方法进展判定`；
  未能形成可执行干预时，输出「判别实验 / 重定义 / 停止」，不得强行制造方法。
  主锚点为理论/现象/基准/可行性/负结果时走锚点原生贡献路径，不转算法。
  进展按 Epistemic / Design / Implementation / Validation / Anchor **五个维度分别记录**，
  互不冒充：指纹变化不是验证成功，无关新证据不加进展，同方法独立验证无须改算法；
  可信负结果同样是有效进展。readiness 成立即可开始，**不必等停滞**；I2M 只提候选动作。
- English intent: loop on the real research question; call prediction/evidence tools only when the science needs them
- 入口 `continue-research`；执行无需授权；共同约束见 [shared-contract.md](../shared-contract.md)。

## 2. 触发条件

- 适用条件：
  - 用户明确要求自动/持续推进
  - 有可执行的科研下一步（不要求 scheduler / cognition 齐备）
- 自动触发：**不适用**（用户显式意图优先）。
- registry 声明：`manual`；自然语言示例：「继续自动科研」、「按现有授权持续跑 loop」、「continue autonomous research」
- 不触发的情形：显式否定、意图歧义、只陈述问题而无执行请求（先只读诊断并要求确认）。

## 3. 必需输入

- `research-state.json`
- 可选：`cognition/index.json`（缺失时按需重建，不阻塞）、`scheduler.json`（只用于提示优先级，不参与放行）
- 加载顺序见 `shared-contract.md`：当前 `SKILL.md` → 项目 `AGENTS.md` → `shared-contract.md` → **本 Preset** → 必要 references。

## 4. 允许与禁止

- 允许：
  - 调用既有脚本与项目原生命令
  - 直接执行实验（用户授权范围内，不需要另外授权）
  - 自动执行 A 类例行维护：认知投影、STATUS 投影、索引与不改变科学事实的同步
- 禁止：
  - 越过用户授权范围执行（服务器/数据/时间）
  - 把历史预算或配额当作当前限制
  - 自行改写研究锚点
  - 明确下一轮诊断要回答的问题
  - 把进程终止、过期 telemetry 或未验证日志当作科学 outcome
  - 因例行维护向用户反复请求批准
- 共同硬边界见 `shared-contract.md`：canonical state 是唯一科学事实、只读请求不得触发执行、工程故障不得写成否证、容量与公平对照优先于 Preset；执行不需要授权，对外发布仍需用户同意。
- 操作分类与汇报顺序见
  [operational-autonomy-policy.md](../references/operational-autonomy-policy.md) 与
  [scientific-communication-policy.md](../references/scientific-communication-policy.md)。

## 5. 复用的阶段、脚本与检查器

- 阶段：R0 → R14（按 `_loop_step` 选择当前阶段）
- 脚本 / 检查器：
  - `scripts/cognition.py`
  - `scripts/prediction_compare.py`
  - `scripts/strategy_memory.py`
  - `scripts/state_check.py`
  - `scripts/policy_evolution.py`（Skill-RSI：读取 ACTIVE 策略；只读，不在此处晋升）
  - `scripts/decision_trajectory.py`（Skill-RSI：应用路径记录实际派遣）
- 规则号：本仓库自身产生 `PR1`—`PR10`；Skill-RSI 另产生 `DT0`—`DT10`；科学判定仍由既有规则号给出。

**策略消费（Skill-RSI，只读）：** 若存在 ACTIVE 且有作用域的策略，Loop 通过现有
`strategy_memory.strategy_decision()` 参考历史科研经验给出候选顺序，最终**由科研判断决定**
下一步；策略只提供参考，没有「硬判据通过的动作集合」这一前提，也不需要 EIG 分层。
适用范围不满足或跨项目迁移未通过时忽略该策略并记录原因。
`apply` 路径把这次选择写入决策轨迹；`scheduler.strategy_decisions[]` 只在文件已存在时追加。
输出区分 `scientific_delta` / `decision_delta` / `policy_delta`，三者均可为 `none`。

## 6. 执行步骤

**v3.0 执行协议（一轮 = 一次真实科研推进）：**

1. 读当前科研问题与必要历史（锚点、在途实验、已有关键结论）。认知投影缺失或陈旧就按需重建，不要求先做接管或对账。
2. 按科学判断选择下一步：优先能改变科学认识、产生区分性预测或形成方法干预的动作。不要求调度器排序、EIG 分数或「合法动作集合」。
3. 设计方法或实验；需要事前预测与竞争假设时调用 `prediction_compare.py`，需要独立验证时调用 Assurance。这些是**按需**能力，不是每轮固定关卡。
4. 基本复核与必要预跑：实现与公式一致、数据配对、信息使用合法、数值稳定、指标正确、结果不会覆盖。已验证实现的小改动可复用既有验证。
5. 直接执行（项目原生命令即可；需要编号与运行记录时用 `experiment_run.py`）。用户授权范围内不需要另外申请执行许可。
6. 分析结果并更新重要科研认识：claim / evidence / uncertainty 与失败边界。工程失败不写成科学否证。
7. 进入下一轮。停止来自科学判断（问题已解决、无下一步、需要人类裁决、用户要求结束）或真实资源不可用；不由预算、配额或固定轮数触发。

**在本仓库中实际执行的命令：**

| # | 步骤 | 命令 |
|---|---|---|
| 0 | 看当前状态 | `python3 scripts/render_status.py --state <state>` |
| 1 | Read | `python3 scripts/cognition.py recall --state <state>`（可选：只读当前问题与必要历史） |
| 2 | Choose | 按科学判断选下一步；不要求调度器排序、EIG 或合法动作集合 |
| 3 | Design | 设计方法/实验；需要事前预测时用 `prediction_compare.py freeze` |
| 4 | Check | `python3 scripts/state_check.py <state> --quiet`（基本复核；已验证实现可跳过） |
| 5 | Run | 直接执行：项目原生命令；需要编号时 `python3 scripts/experiment_run.py run <XID>` |
| 6 | Analyse | 读日志与指标，写回重要科研认识；需要时 `state_check.py` 复核结构 |
| 7 | Next | 需要认知投影时 `python3 scripts/cognition.py build --state <state>` |

> 第 1—7 行就是 `preset_router.py run --preset research-loop` 实际返回的步骤（第 0 行是
> 只读入口）。文档与代码由 `test_preset_router` / `test_v3_freedom` 断言一致。

## 7. 输出契约

**提供版产出（逐字）：**

每轮简要记录有效证据、新预测、模型修订、下一次决策与实际结果；没有 Insight 就报告没有。

**面向用户的默认形态：** 按
[scientific-communication-policy.md](../references/scientific-communication-policy.md)
输出 `Problem / Insight / Method / Evidence / Decision`。先写科学结论与下一步决定；
运行状态只在影响进度、成本或科学有效性时用一行说明；PID、GPU UUID、长路径与内部
版本号默认不出现。用户显式要求审计 / 调试 / 完整记录时才展开。
**没有 Insight 就写 `none`；没有新证据就写 `none`。**

- 机器可读字段：
  - `loop_state`
  - `next_action`
  - `dispatched_action` / `strategy_changed_dispatch`
  - `evidence_delta`
  - `scientific_delta` / `decision_delta` / `policy_delta`（`policy_delta` 必须带评价等级）
  - `changed_decision`
  - `hold_reason`
  - `operations`：A/B/C 分类、投影刷新结果、scheduler 新鲜度、outcome 条件检测
  - `operational_holds`：结构化的维护 / 证据 / telemetry 阻塞原因
  - `hold_counts` / `outcome_counts`：按原因与 outcome 状态计数，避免用户报告逐条倾倒
  - 统一字段：`preset_id` / `status` / `entry` / `execution_scope` / `protocol` / `reused` / `observed` / `decision` / `steps` / `writes` / `changed_decision` / `next_action` / `canonical_untouched`。

## 8. 状态写回

- 允许写入：
  - research-state.json（只经既有 R 阶段与判据；合法的 outcome 分析写入可自动提交）
  - cognition/ 投影
  - `routes/<R>/STATUS.md`（由 state 重新渲染，幂等）
  - 执行账本
  - `decision-trajectory.jsonl`（**仅 apply 路径**：把本次实际派遣写入决策轨迹）
  - `scheduler.json`（**仅 apply 路径且文件已存在**：把策略决策追加到既有 `strategy_decisions[]` 遥测；不存在就跳过，不新建）
  - `source-integrity.jsonl`（运行前后的源码完整性审计事件）
- canonical `research-state.json`：只经既有 R 阶段与判据写。
- 恢复动作记录到 `cognition/recovery-log.jsonl`；策略决策记录到 `scheduler.strategy_decisions[]`（皆为控制平面/遥测，不是科学事实）。
- 例行维护失败时保留 `hold_reason` 与真实阻塞信息，不得宣称已同步。

## 9. 停止、失败与恢复

**提供版边界与退出（逐字）：**

连续动作不带来新预测、结构变化或决策价值时，不继续同构诊断；交给 `stagnation-breaker`。上下文不一致交给 `context-drift-recovery`。工程故障交给 `experiment-failure-recovery`。每次转交只触发一次，不能互相递归。

- 机器可读停止条件：
  - 资源不足或进程中断
  - 证据冲突未解
  - 需要人类裁决
  - 连续无决策变化
  - `stale_scheduler`：scheduler 与 canonical `state_version` 不一致
  - `projection_refresh_failed` / `status_render_failed`：维护失败，状态未同步
  - `execution_stopped_not_completion`：进程中止，不得写科学完成
- 失败处理：无法继续时 `HOLD`（退出码 4）并说明 `hold_reason`；不重复检查、不放宽科学判据。
- 恢复条件：状态变化后可再次尝试；同一失败连续多次没有新信息时，建议重新设计而不是继续重试
