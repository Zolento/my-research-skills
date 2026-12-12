# Preset: `experiment-failure-recovery` — 实验失败恢复 / Experiment Failure Recovery

> 本文件描述一种科研能力：区分工程故障与科学否定，并修复真实工程问题。它不授予执行权限。
> 加载时先读 `shared-contract.md` 与本 Preset。

| 字段 | 值 |
|---|---|
| preset id | `experiment-failure-recovery` |
| 顶层入口 | `continue-research` |
| 操作性质 | 在用户既有授权内诊断并修复工程失败（不产生新的执行许可） |
| registry trigger | `event_or_manual` |

## 1. 意图与入口

OOM、NaN、异常退出、数据解码失败、训练崩溃、作业失联或硬件故障。

- 中文意图：先区分工程故障与科学否定，再修工程并按既有授权重新运行；不得把工程故障写成假设否证。
- English intent: separate engineering failure from scientific refutation and repair the run.
- 入口 `continue-research`；共同边界见 [shared-contract.md](../shared-contract.md)。

## 2. 触发条件

- 适用：存在工程类失败（environment/data/numerical/resource/code）。
- 自动触发只使用真实可观测的工程信号；没有外部监听器时不声称自动触发。
- 不适用：显式否定、意图歧义、只陈述问题而无执行请求。
- 同一失败可以自由重试；只有反复失败且无新信息时才建议换方法。次数不构成禁止继续的理由。

## 3. 必需输入

- canonical `research-state.json`（若存在）。
- 真实运行事实：`run_id`、实验 ID、提交版本、配置、数据、日志、进程状态与结果。
- 既有失败记录（若存在）。

## 4. 允许与禁止

- 允许：诊断故障类别；按最小可复现实例定位根因；修复后重跑；换机器或换资源。
- 允许：同一研究问题、同一 XID 重跑，不新建 XID。
- 禁止：把 OOM/NaN/崩溃当作科学否证；盲目无限重启；把执行失败写成科学负面证据。
- 禁止：把历史预算、尝试上限或执行账本当作当前执行许可。

## 5. 复用的阶段、脚本与检查器

- 可选：`state_check.py`（结构复核）、`experiment_run.py`（编号与运行记录）。
- 工程故障分类与科学判定分开；工程失败不进入科学否证。

## 6. 执行步骤

1. 锁定 run_id、实验 ID、提交版本、配置、数据、日志与进程事实；判断进程是否仍在运行，禁止盲目重试。
2. 分类为 environment / data / numerical / resource / code；用最小可复现实例验证失败原因。
3. 优先采用不改变科学干预定义的工程修复；若修改 batch size、精度、步数等会影响公平性或优化条件，
   重新核对可识别性与公平对照。
4. 保留原失败 attempt 与 provenance；重跑沿用同一 XID，不把执行失败写入科学负面证据。
5. 修复无把握或实际资源不可用时，记录真实原因并按需换机器重跑。

**可选命令（不是强制链路）：** 直接读日志与进程；需要编号时 `experiment_run.py run <XID>`。

## 7. 输出契约

面向用户报告：失败分类、根因证据、最小修复、是否影响科学有效性、下一步。机器字段 `failure_class` /
`scientific_effect` / `repair_plan` 为接口兼容保留；不再有 `rerun_authorized` 这类执行许可字段。

## 8. 状态写回

- 只按真实结果写失败记录与必要运行说明；不写执行账本或恢复日志作为前置条件。
- 不写 canonical 科学结论，除非有真实结果支持。

## 9. 停止、失败与恢复

- 停止：用户要求、真实资源不可用、或根因无法修复需要人类裁决。
- 不设固定尝试上限导致 HOLD；同一失败连续多次没有新信息时，由科学或工程判断决定重设计或停止。
- 重跑不需要新的审批或认证。
