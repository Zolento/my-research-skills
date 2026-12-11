# R8 — 证据契约（evidence-contract）

**R8 把一条 claim 变成可判定的观测问题。** 它写清「什么样的观测支持它」「什么样的观测反驳它」
「哪个最小实验能把它和最简替代解释分开」。

**契约是科研方法，不是启动许可。** 写完契约可以直接跑实验。没有契约、没有预注册、没有审查
摘要，都不阻止执行。契约的价值在于让你在**看到结果之前**想清楚观察条件，从而不把事后解释
写成事前预测。

---

## 1. 定位与边界

| 项 | R8 做 | R8 不做 |
|---|---|---|
| 定义 | 定义什么算成功、什么算失败 | 不执行实验，不写结果 |
| claim | 为**已存在**的 claim 建契约 | 不创建 claim（claim 由 R3—R6 创建） |
| 新颖性 | 引用 R7 的碰撞结论 | 不重做检索，不派 venue 角色 |
| 审计 | 审「计划中的证据契约」 | 不要求 artifact |
| 状态 | 只做证据驱动的**单向升级** | 不降级，不写 `killed` / `contradicted` |

**R8 期没有实验结果。** 契约里的每个 outcome 都是预测。不得把预测写成已观察到的结论。

**锚点约束。** 贡献类型要与主锚点一致。**理论**锚点要含证明、反例、边界条件。**性能**锚点
要含同算力、同数据、同调参的公平比较。**基准**锚点要含基准构造与失败模式分析。锚点与契约
不一致时显式指出。

---

## 2. 输入

| 输入 | 必填 | 说明 |
|---|---|---|
| `claims[]` | ✅ | seed claim，`status: ungrounded` |
| `evidence[]` | ✅ | 已有证据台账，`supporting_required` 引用它 |
| `assurance[]` | 建议 | R7 的攻击面结论，契约必答项的来源 |
| 候选方法 | ✅ | 来自 R3—R6，或用户直接给 |
| 资源条件 | ❌ | 算力、数据、人力、时间 |

**开工前检查：** 每条 central claim 有非空 `falsifier`（`V1`）。写不出 `falsifier` 的 claim
不是科学主张，先回 R3—R6 或 R7 想清楚，不在 R8 补造。

---

## 3. claim 与观测的对应

### 3.1 契约十键

契约写在 `claims[].contract`。键名逐字取自
[templates/research-state.template.json](../templates/research-state.template.json)。键存在时
`state_check.py` 的 `S5` 要求十个键齐全且无多余键。

| 键 | 类型 | 说明 |
|---|---|---|
| `statement` | 字符串 | 该 claim 的一句话主张 |
| `scope` | 字符串 | 结论成立的范围 |
| `critical_assumptions` | `AS` id 数组，可为 `[]` | claim 成立所依赖的假设 |
| `supporting_required` | `E` id 数组 | 什么样的证据才算支持 |
| `refuting` | 字符串 | 什么样的观测构成反驳 |
| `nearest_alternative` | 字符串 | 最简替代解释 |
| `minimal_discriminating_experiment` | `X` id 或 `TBD` | 能区分 claim 与替代解释的最小实验 |
| `expected_outcomes` | 对象：`O<k>` → 文本 | 预测的观测 → 它支持谁 |
| `kill_rule` | 字符串 | 观察到什么就降级或杀掉 |
| `expansion_rule` | 字符串 | 什么条件下可扩大 `scope` |

**只为 central claim 建契约。** 子 claim 继承父契约的 `scope` 与 `refuting`。

### 3.2 判据必须可判定

`kill_rule` 与 `expansion_rule` 都写成「**若观察到 `O2` 则 `X`**」，观察条件和后果都要写出来。

| 不合格写法 | 为什么不合格 |
|---|---|
| 「如果实验失败就降级」 | 「失败」没有定义 |
| 「视结果而定」 | 没有观察条件 |
| 「若 O1 不成立则降级」 | `O1` 是支持性预测，否定它仍是空话 |
| 「然后我们再评估」 | 后果不是状态变更 |

写不出可判定 `kill_rule` 的 claim，`falsifier` 大概也没写清。先修 claim，再谈实验。

**`falsifier` 与 `kill_rule` 不是同一件事。** `falsifier` 说「什么算错」，`kill_rule` 说
「观察到什么就把它降级或杀掉」。

### 3.3 证据驱动的状态迁移

| 迁移 | 门槛 | 谁做 |
|---|---|---|
| `ungrounded` → `partially-supported` | 支持证据 ≥ `T1` | R8 |
| `partially-supported` → `supported` | 支持证据 ≥ `T2` | R8 |
| 任一 → `contradicted` | 反驳证据 ≥ `T2` | 仅 R10 |
| `*` → `killed` | — | 仅 R10 |
| 任何降级 | — | 仅 R10 |

**硬规则：**

- 无证据仍是 `ungrounded`。挂了证据却写 `ungrounded` 同样违规（`V3`）。
- 升级由证据驱动，不由收窄 `scope` 或改措辞驱动。门槛由 `V20` 机械核对。
- 达不到门槛时保持原状态，把缺口写进 `uncertainties[]`。
- LLM reviewer 的产物上限是 `T0`。它不能把 claim 升到 `partially-supported` 以上。

**R8 看到强反驳证据时的动作：** 写 `claims[].refuting_evidence` 与对应 `evidence[]` 条目，
然后转 R10。`V22` 要求 `contradicted` / `killed` 被一条 `repairs[]` 覆盖，而 R8 不写
`repairs[]`。所以 R8 直接改会造出一个补不回来的 state。

> **证据检测 ≠ 认识论状态突变。** 「我看到了反驳证据」是 R8 的职责，「这条 claim 是假的」是
> R10 的判决。

---

## 4. 预注册：可选的事前预测记录

预注册是**方法工具**，不是执行条件。想用就用，不用也能跑实验。两种用法：

- **不写预注册。** 直接在实验记录里写下预期与判据。
- **写预注册。** 把「观察 → 状态变化」的映射冻结在某个 `state_version`，事后逐条对照。

```jsonc
{"frozen_at_state_version": 7,
 "outcomes": [
   {"id": "O1", "observation": "<观察到什么>",
    "update": [{"target": "C0", "op": "strengthen"}]}
 ]}
```

`op` 只有七个值：`strengthen` / `weaken` / `falsify` / `kill` / `retain` /
`retain-with-alternative` / `inconclusive`。写了预注册时 `V21` 核对它的结构：
`frozen_at_state_version` 是非负整数，`outcomes` 是数组，`op` 在七值内。**没写不报错。**
实验进入 `done` / `failed` 且记了 `result_at_state_version` 时，`frozen_at_state_version`
不得晚于它。

**用法纪律（不是机器规则）：**

- 冻结之前把判据写完整。冻结之后改 `outcomes` 要留痕，写明改了什么、为什么。
- `expected_outcomes` 的键与 `preregistration.outcomes[].id` 对得上，事后才不用现编解释。
- 预注册不是宣誓。实验条件变了就如实记录变化，不为了「保持预注册一致」而扭曲真实做法。
- 没有预注册的实验照样能产生有效证据。事后解释要标明是事后，不能写成事前预测（`SKILL.md` §1.6）。

---

## 5. 派生 planned 实验条目

从契约派生 `experiments[]` 的 `planned` 条目，写清 `claim_targeted`、
`alternative_targeted`、`metric`。`stage` 可选，只用来标注实验目的（`X1`—`X6`），
不是权限分级，也不影响能否执行。

R8 只登记，不执行。实验怎么跑见
[phase-r9-r11-experiment-loop.md](phase-r9-r11-experiment-loop.md)。

---

## 6. 提案（`proposal.md`）

提案是契约的人读视图。按六节写：

| # | 章节 | 要求 |
|---|---|---|
| 1 | 背景 | 问题是什么、为什么重要、当前状态 |
| 2 | 核心贡献 | 每条标 `K<n>`、贡献类型、方法来源（原创 / 部分原创 / 迁移） |
| 3 | 相关工作 | 含精确差异，引用 R7 结论，不自造 |
| 4 | 动机 | 回答「为什么之前没人这么做」，给出至少一条具体原因，并说明它为什么现在不成立了 |
| 5 | 证据契约摘要 | 每条 central claim 一行：`C<n>` + `nearest_alternative` + 最小判别实验 + `kill_rule` |
| 6 | 预期结论与替代解释 | 预期结论 + 支持替代解释的分支 |

第 5 节不得省略。第 4 节不接受「因为没人想到」与「因为我们首次提出」。

---

## 7. novelty claim 绑定 structural delta

R8 不重新判断 novelty。R8 只让 central novelty claim 明确绑定四件事，并落在既有契约键上：
closest priors → `nearest_alternative`，structural delta 与后果 → `statement` +
`expected_outcomes`，判别实验 → `minimal_discriminating_experiment`，会反驳 delta 的证据 →
`refuting`。按 SENA 结论收窄 claim 的上限，见
[structural-equivalence-policy.md](structural-equivalence-policy.md)。

强 novelty claim 要能指回一份 SENA-1 artifact（`EQ1` / `EQ12` 核对）。`minimal_discriminating_experiment`
不留 `TBD` 进入执行。

---

## 8. 派遣

| 角色 | 派遣 | 职责 |
|---|:--:|---|
| `A-Author` | ● | 落盘 `proposal.md` |
| `A-Experimenter` | ● | 登记 `planned` 实验条目 |
| `S-Lit` | ● | 引用 R7 结论，不重做检索 |
| `S-Theory` | ● | 理论型 claim 的前提、边界条件、反例 |
| `S-Feas` | ◐ | 可行性，产出落 `uncertainties[]` |
| 六个攻击面审稿人 | — | 那是 R7 的职责 |

venue 角色（`R-CVPR` / `R-ICML` / `R-NeurIPS` / `R-MICCAI`）只在 R12 / R13 的 calibration 出
现，不参与 R8。`S-Lit` 产物的上限是 `T0`。

---

## 9. 交付物

| 交付物 | 落盘 |
|---|---|
| 论文提案 | `routes/<R>/docs/<R>NNN-proposal.md` |
| 证据契约 | `claims[].contract`（机器状态） |
| planned 实验 | `experiments[]` |
| 证据综合 | `routes/<R>/docs/<R>NNN-evidence.md`，按需 |
| 理论分析 | `routes/<R>/docs/<R>NNN-theory.md`，按需 |

frontmatter 写 `phase: R8` / `type: proposal` / `status` / `created`。更新路线 `INDEX.md`
与 `STATUS.md`（先写回 state，再用 `render_status.py` 生成）。

**`experiment-plan.md` 不属于 R8。** 实验规划文档由 R9—R11 落盘，见
[project-layout.md](project-layout.md) §2.2。

---

## 10. 自检

- [ ] 每条 central claim 都有 `contract`，十键齐全
- [ ] 每条 `kill_rule` 写成「若观察 `O` 则 `X`」，后果是状态变更
- [ ] `expected_outcomes` 与 `preregistration.outcomes[].id` 对得上，或没有写预注册
- [ ] 没有把 `TBD` 留在 `minimal_discriminating_experiment` 里
- [ ] 没有创建 claim，没有执行实验，没有写结果
- [ ] 状态升级有 `T1` / `T2` 证据支撑，没有降级
- [ ] `state_check.py` 硬违规为 0

## 读 / 写 World Model

| 阶段 | 读什么（state 字段） | 写什么（state 字段） |
|---|---|---|
| **R8** | `claims` / `evidence` / `assurance` | `claims[].contract` / `claims[].status`（**仅证据驱动的单向升级**：`ungrounded` → `partially-supported` / `supported`） / `evidence` / `claims[].supporting_evidence` / `refuting_evidence` / `uncertainties` / `experiments`（**创建 `planned` 条目；预注册是可选的预测记录**） |
