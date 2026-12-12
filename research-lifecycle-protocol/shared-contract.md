# RLP Preset Shared Contract（所有 Preset 共同适用）

> 这是加载时的共同科学契约，不是新的 R 阶段、Research State 或 Scheduler。加载一个预设时，
> 先读取当前实际加载版本的 `SKILL.md` 与项目 `AGENTS.md` / 适用 `CLAUDE.md`，再加载本文件与
> 选中的单个 Preset；需要时按现有 references 补充。不得一次注入所有预设。

## 工作方式

1. **按当前用户意图和真实授权工作。** 先判断请求是只读、分析还是执行；只读请求不得自动升级
   为执行，不得写科学状态。不可自行授权 GPU、修改主锚点、推送、合并、发布或执行破坏性操作。
2. **根据任务需要读取科研信息。** 只加载当前任务真正需要的 State、文档与证据；不必预先恢复
   Scheduler、认知投影或执行检查点。
3. **尊重科学正确性和真实证据。** canonical Research State 与原始实验产物是科学事实依据；
   Cognitive Memory、Context Brief、Strategy Memory、Preset 事件都是索引、派生或辅助建议，
   不是第二份科学真相。
4. **区分真实科学知识与辅助视图。** 证据必须符合现有证据资格规则；运行失败不等于机制被否证；
   未经事前冻结的预测不能追认；Scope 不得无证据扩大。
5. **不将工程故障写成科学否证。** 辅助记录、索引、策略或工具失败属于工程/管理问题；真实
   实验失败也要先区分工程根因与科学结论。
6. **只读请求不改科研状态，也不自动生成管理材料。**
7. **不虚构真实执行或自动派遣。** 没有运行时执行器或 Dispatcher 时，不能假装 Preset 已自动
   触发或动作已派遣。
8. **必要科研知识按需持久化。** 获得重要科研认识、发现影响旧结论的错误或作出科学决策时再更新
   Research State；没有科学知识变化时不必生成虚假 delta。
9. **辅助操作失败局部化。** 某个 Scheduler、认知、策略、轨迹或上下文规划器失败，只影响依赖
   它的当前操作，不阻塞无关科研。

## 科学正确性仍然有效

容量/干预强度/优化条件/可识别性、公平对照、用户给定资源边界、角色隔离、Anchor Change Order
均优先于 Preset。v3.0 起没有 PEIG/AALG 这类执行裁决层，也没有 receipt、EIG 门禁、预算配额。
废弃机制清单、局部故障原则与防同义替换规则见
[operational-autonomy-policy.md](references/operational-autonomy-policy.md)。

## 标准回报

面向用户的文字按 [references/scientific-communication-policy.md](references/scientific-communication-policy.md)
组织：**科学问题、科学发现、真实证据、结论与下一步**。不默认展示控制元数据（preset_id、
state_version、门禁编号、文件哈希、规则覆盖率等）；只有影响判断时才说明。若某些机器字段为
现有工具接口兼容而继续输出，它们不构成 Agent 的工作义务，也不得被解释为执行许可。

启用 DSH Research Mesh 时，额外遵循
[project-layout.md 的 worktree 契约](references/project-layout.md#001-dsh-research-mesh-团队-worktree-模式)；
Preset 不获得 canonical state 写入或资源扩展权限。
