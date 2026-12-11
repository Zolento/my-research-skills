# R7 Post-update Assurance 审查

> **定位：** 结果写回后，由 R7 reviewer 实际阅读 Research State、结果记录、证据与适用规范，
> 完成四项检查并给出有来源依据的结论。
>
> **审查是科研判断，不是启动许可。** 它回答「这次结果能不能当作证据」。它不决定能不能跑
> 下一个实验，也不涉及资源分配。
>
> 相关文件：[phase-r7-r10-r13-assurance-repair-review.md](phase-r7-r10-r13-assurance-repair-review.md)、
> [phase-r9-r11-experiment-loop.md](phase-r9-r11-experiment-loop.md)、
> [evidence-policy.md](evidence-policy.md)。

## 1. 谁写，写完意味着什么

| 问题 | 答案 |
|---|---|
| 谁写 | 以 R7 reviewer 身份工作的 Agent |
| 代码能不能替 Agent 写 | **不能**。脚本不生成任何审查结论，也不替 reviewer 填 PASS |
| 结论 | `PASS` / `FAIL` / `UNKNOWN`，由真实审查结果决定 |
| tier | 恒为 `T0`。LLM reviewer 的上限，**不升级** Claim / Evidence / Verification Tier |
| PASS 的意思 | 这次结果在四项检查上站得住，可以作为证据使用 |
| PASS 不表示 | 结论一定成立，也不表示可以继续占用资源 |
| 格式对 | **不等于**判断对。格式只保证四项齐全、理由可追溯 |

## 2. 审查前要读什么

1. 本次结果记录：运行状态、退出码、日志与结果文件位置、配置与种子。
2. `experiments[]` 里该实验的条目：`result`、`unexpected`、`known_flaws`、`status`。
3. 受影响的 claim / hypothesis：`status`、`supporting_evidence` / `refuting_evidence`、
   `known_flaws`，以及 `evidence[]`、`failures[]`、`uncertainties[]`。
4. `state_version` 与本次结果写入的版本，确认读的是同一份状态。
5. 适用规范：[evidence-policy.md](evidence-policy.md)、
   [phase-r9-r11-experiment-loop.md](phase-r9-r11-experiment-loop.md)。

## 3. 四项检查

| 检查 | 审什么 | 典型来源 | 典型 FAIL | 典型 UNKNOWN |
|---|---|---|---|---|
| `integrity` | 记录完整性：结果文件真实存在、来源可追溯、日志与报告一致、来源未被改写 | 运行记录、日志、结果文件 | 摘要不符、来源文件被替换或缺失 | 来源不可访问，需外部系统核验 |
| `claim_calibration` | 状态迁移与证据强度是否相称：证据 tier 与 scope 能否支撑新 `status`，有没有越界外推 | `claims[]` / `hypotheses[]` / `evidence[]` | 用无效执行升级 claim、把 `UNKNOWN` 当支持、范围外推 | 缺独立校准证据，需复现实验 |
| `reproducibility` | 可复现性：协议、种子、数据划分、配置与实际运行一致，对照与容量条件成立 | 配置、运行记录、实验 README | 配置与声称不符、没做公平对照却声明对比 | 复现产物未归档，需重跑确认 |
| `stop_rule_compliance` | 失败记忆是否被尊重：已知失败条件有没有被重复触发，`negative_knowledge` 与新结果是否冲突 | `failures[]`、`uncertainties[]`、`repairs[]` | 明知已失败还按同一协议重跑并宣称结果 | 澄清条件是否满足需进一步证据 |

**每条理由必须可追溯。** 写清依据对象与判据。例如
`claims[C1].supporting_evidence` 与 `evidence[E3].verification_tier`。不要写 `TBD`、空白或单字。

## 4. 结论怎么用

| 结论 | 含义 | 后续 |
|---|---|---|
| `PASS` | 四项站得住 | 证据可以进 `evidence[]`，状态可按 R10 / R11 迁移 |
| `FAIL` | 至少一项不成立 | 转 R10 处置（`repairs[]`），不把结果当证据 |
| `UNKNOWN` | 现有材料无法判定 | 记录阻断原因与复审条件，等新信息再说 |

**`UNKNOWN` 不是失败，也不是通过。** 不重复送审同一份材料。只有材料变了、相关证据变了，
或用户明确要求复审，才重新审。

**`STALE`：** 状态版本或证据版本变了，旧审查不得复用，按新任务重做。

**旧审查不得被当作永久结论。** 后续证据改变判断时，重审并写明变化。

## 5. 边界

- 审查不改 canonical state。写回仍是 R10 / R11 的事。
- 审查不生成新的科学结论，只判断现有结论有没有证据支撑。
- 审查失败不改变实验的执行权限。工程问题与科学问题分开记录。
- 汇报时只说结论与阻塞原因。具体产物路径与摘要细节只在用户要求审计时展开。
