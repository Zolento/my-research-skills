# Preset: `research-loop` — 自主科研闭环 / Autonomous Research Loop

> 本文件只描述一种**科研能力组合**：如何按科学问题持续推进研究。它不授予执行权限，不是实验启动入口，
> 也不是统一编排系统。加载时先读 `shared-contract.md` 与本 Preset，不一次注入全部预设。

| 字段 | 值 |
|---|---|
| preset id | `research-loop` |
| 顶层入口 | `continue-research` |
| 操作性质 | 在用户既有授权内推进科研（不产生新的执行许可） |
| registry trigger | `manual` |

## 1. 意图与入口

用户要求“继续科研、持续推进”。已初始化项目直接继续，不重新 Bootstrap、不重编号、不补历史材料。
普通科研循环由科学问题驱动：一轮可以只做理论、代码、诊断、文献或结果分析中的合理部分，**不是每轮
都必须完成设计、运行、分析和写回**。

- 中文意图：按研究问题推进——理解问题、读必要历史、选择最有价值的下一步、按需设计/实现/执行、
  分析真实结果、决定下一步。
- English intent: continue the research on the real question; call prediction, evidence, cognition or
  strategy tools only when the science needs them.
- 入口 `continue-research`；共同边界见 [shared-contract.md](../shared-contract.md)。

## 2. 触发条件

- 适用：用户明确要求继续/推进科研，且存在真实的下一步（有科学问题、已有结果或明确瓶颈）。
- 不适用：显式否定、意图歧义、只陈述问题而无执行请求（此时先只读理解，不自动执行）。
- 没有 Scheduler、认知索引、策略存储、handoff 记录或 receipt 时照常适用。

## 3. 必需输入

- canonical `research-state.json`（若存在）与项目 `AGENTS.md` 中的长期约定。
- 当前任务真正需要的研究文档、真实运行记录与实验结果。
- 可选辅助：认知投影、Scheduler 遥测、策略建议、上下文规划器——存在时可参考，缺失时不阻塞。

## 4. 允许与禁止

- 允许：在用户授权范围内直接使用项目原生命令执行；按需调用文献、理论、I2M、Assurance、
  预测竞争、认知记忆等科研能力；按需更新 Research State。
- 允许：同一研究问题失败后修复真实原因并重跑，不因历史尝试次数受限。
- 禁止：越过用户授权（服务器/数据/时间/多 seed）；把进程终止、过期 telemetry 或未验证日志当作
  科学 outcome；把工程故障写成科学否证；把历史预算/配额当作当前限制。
- 禁止：默认自动维护、重建全部认知投影、写决策轨迹、刷新 Scheduler 或生成管理报告。
执行自由、局部故障与废弃机制见
[operational-autonomy-policy.md](../references/operational-autonomy-policy.md)。

## 5. 复用的阶段、脚本与检查器

- 科研阶段不是固定流水线：R0—R14 是**按需能力标签**，不是必经顺序或权限晋升。
- 可按需使用的脚本：`state_check.py`（科学数据结构复核）、`prediction_compare.py`（事前预测）、
  `insight_to_method.py`（机制到方法）、`cognition.py`（认知记忆）、`experiment_run.py`（编号与运行记录）。
- 这些脚本都是可选的；项目原生实现可以独立工作。

## 6. 执行步骤

一轮是一次真实的科研推进，可按实际情况只完成其中一部分：

1. 理解当前科学问题与必要历史（锚点、在途实验、关键结论）；认知投影缺失按需重建即可。
2. 按科学判断选择最有价值的下一步；不要求调度器排序、EIG 分数或“合法动作集合”。
3. 按需设计方法或实验；需要事前预测/竞争假设时调用相应能力。
4. 按实际风险验证受影响的行为与数值；已验证且未实质变化的实现无需重复测试。
5. 需要实验时直接用项目原生命令执行；需要编号与运行记录时用 `experiment_run.py`。
6. 分析真实结果，按需更新重要科研认识；工程失败不写成科学否证。
7. 决定下一步；未实际启动实验不得声称完成执行。

**命令仅为可选示例，不是强制流水线：**

| 步骤 | 可选动作 | 命令 |
|---|---|---|
| Read | 读必要历史 | `python3 scripts/cognition.py recall --state <state>`（可选） |
| Choose | 选择下一步 | 按科学判断；不依赖调度器 |
| Design | 设计 | 按需；需要事前预测时 `prediction_compare.py freeze` |
| Check | 验证 | 按实际风险；需要时 `state_check.py` 复核结构 |
| Run | 执行 | 项目原生命令；需要编号时 `experiment_run.py run <XID>` |
| Analyse | 分析 | 读日志与指标，按需写回 |
| Next | 下一步 | 需要认知投影时 `cognition.py build` |

## 7. 输出契约

面向用户按 [scientific-communication-policy.md](../references/scientific-communication-policy.md)
输出：当前问题、方法或设计、实际进展、重要结果、科学解释、主要局限、下一步。先写科学结论与下一步；
运行状态只在影响进度、成本或有效性时出现。没有新认识就写 `none`。

机器字段 `preset_id` / `status` / `next_action` / `steps` / `writes` 等为接口兼容保留，不构成工作义务，
也不得解释为执行许可。不再要求 `operations`（A/B/C 分类）、`operational_holds` 或门禁计数。

## 8. 状态写回

- 只在获得重要科研认识、发现影响旧结论的错误、形成重要机制认识或作出科学决策时更新 Research State。
- 多个小实验可以集中整理；没有科学知识变化时不必生成虚假 delta。
- 按需写研究文档与结果；不默认写执行账本、决策轨迹、Scheduler、源码完整性事件或全套认知索引。
- canonical `research-state.json` 只经真实科研判断更新；不虚构已更新。

## 9. 停止、失败与恢复

- 停止来自用户要求、研究目标达成、真实资源不可用或需要人类裁决；不由预算、配额或固定轮数触发。
- 工程失败先定位真实原因并修复受影响部分；不依赖该失败的独立科研活动继续。
- 同一失败重复且没有新信息时，用科学或工程判断决定重设计或停止，不因“次数”而禁止继续。
- 不因缺少 Scheduler、认知投影、接管记录或预注册文件而停止科研。
