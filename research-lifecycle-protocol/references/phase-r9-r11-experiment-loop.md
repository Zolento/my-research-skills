# R9 / R10 / R11 — 实验 · 修复 · 状态回写

**实验是一个循环，不是一个审批流程。** R9 跑实验，R10 把发现的问题变成状态改变，R11 把结果
写回长期记忆。三步之间没有审批，没有配额，也没有分级。

> **权威声明：** 本文档是**统一实验流程**与 **R10 修复语义**的唯一权威落点。
> [phase-r7-r10-r13-assurance-repair-review.md](phase-r7-r10-r13-assurance-repair-review.md)
> 只登记「R7 发现的问题必须交给 R10」，不在那里另立一套处置规则。

---

## 1. 统一实验流程

所有实验一个流程。没有正式 / 预跑 / sanity 分级，也没有权限差异。

### Step 1 明确目标

写清当前问题、要拿到的信息、要验证或比较的方法、评价指标、要注意的科研条件。简单实验几行字
就够。**不强制** claim / hypothesis / EIG / 风险矩阵 / 实验卡模板。

有明确 claim 时，顺手把「什么算支持、什么算反驳」写好，见
[phase-r8-evidence-contract.md](phase-r8-evidence-contract.md)。这提高事后判断的质量，不是
执行前提。

### Step 2 写实验代码

在项目已有代码体系里开发。优先复用已有的训练框架、数据加载、前向算子、评估代码、配置体系、
模型实现、日志与结果管理。**不要为了满足 RLP 重复实现项目已有功能。**

### Step 3 基本复核

复核七件事：设计是否合理、代码是否实现预期方法、公式与代码是否一致、数据使用是否正确、
评估是否公平、结果能否正确保存、已知严重错误是否修复。

深度按改动大小决定。重大理论或架构创新可以用子 Agent 做独立复核。普通超参变化、复用已验证
代码、简单诊断与重复运行不要求独立审查。

### Step 4 必要预跑

用真实代码跑几步，检查数据加载、形状、前向、梯度、数值稳定性、显存、日志、指标、checkpoint
存取。步数与资源自己定。

预跑不是分级，不占额度，不需要预注册或授权。同一稳定实现的重复实验与参数扫描可以沿用已有
预跑结论，只有影响正确性的实质变化才补检查。

### Step 5 直接执行

复核与预跑之后直接跑。允许本地、远程、多机、多卡、批量扫描、排队、断点续跑、checkpoint 迁移、
崩溃重试、补实验、历史权重重评、独立重复。

```bash
python train.py --config configs/X40.yaml
bash scripts/run_experiment.sh
torchrun --nproc_per_node=2 train.py
```

**RLP 不强制所有实验经过自己的 wrapper。** 需要编号、结果目录、运行元数据或日志汇总时，用
`scripts/experiment_run.py`（§4）。它只记录与启动，不做许可判断。

### Step 6 记录与分析

1. 保存实际结果与必要运行信息。
2. 比较预期与观测。
3. 总结有效发现、负结果与局限。
4. 在合适的科研节点更新 Research State（§7）。
5. 自主提出下一步。

**后续实验不必等前一个实验分析完。** 只要不依赖未得结果，就可以并行或继续。

### 1.1 什么能拦，什么不能拦

**可以拦（会直接损坏数据或无法正确执行）：**

- 配置文件不存在、数据不可访问、目标进程无法启动。
- 输出路径会覆盖别的实验或原始结果。
- 明确的训练信息泄漏、评估不公平。
- GPU 已被别的任务占用造成的运行冲突。
- 用户当前明确禁止的操作。

**不能拦（以下均属已废弃机制，历史）：** 缺 receipt、缺 scheduler、缺 EIG、缺预注册、
缺审查摘要、缺证据事务、状态版本不一致、历史实验未认证、该实验历史运行次数过多、
GPU 小时超出某个内部额度、换了服务器或换了卡。见
[operational-autonomy-policy.md](operational-autonomy-policy.md) §6。

---

## 2. 实验身份：XID / Variant / Run

| 层 | 含义 | 稳定性 |
|---|---|---|
| **Experiment ID（XID）** | 一个相对独立的研究问题或实验设计 | 稳定。换机器、重试、调超参都不新建 |
| **Variant** | 配置或方法变体，例如 `e03` | 可选。同一 XID 下可有很多个 |
| **Run ID** | 单次真实运行的标识 | 每次运行唯一。可沿用项目已有的时间戳、任务号或日志名 |

- 同一 XID 可以含多变体、多配置、多种子、多次运行、多机运行、多次预跑与重试。
- 研究问题变了才开新 XID。换 GPU、换服务器、换集群不改变身份。
- **同一次实验的多次运行必须能区分，结果不得互相覆盖。**
- XID 形式：`X` + 数字，例如 `X73`、`X1`、`X10000`。历史零填充写法（`X040`）照旧可读。
- **路线（A/D/F）是独立编号空间，绝不出现在实验编号里。** 历史遗留的 `F040` 只读、可续用，
  但新编号不再生成同类名字。

---

## 3. 结果目录

沿用项目既有结构，通常是 `experiments/<route>/<XID>/` 与 `results/<route>/<XID>/`。正式训练、
预跑、重复实验使用同一套规则，**没有分级差异**。不强制重命名历史目录。

```text
results/F/X73/
├── experiment.json          # 实验级记录：编号、标题、备注（不再复制运行列表）
└── runs/
    ├── 20261211T101500-a1b2/   # 一次运行一个目录，从不覆盖
    │   ├── run.json
    │   └── run.log
    └── 20261211T114200-c3d4/
```

**两条防覆盖规则：**

1. 结果目录已存在时，`experiment_run.py new` 拒绝复用，除非显式 `--reuse` 追加变体。
2. 运行目录已存在时拒绝写入。同一个 run id 不会覆盖旧记录。

---

## 4. 运行记录

需要编号、结果路径或日志汇总时用 `scripts/experiment_run.py`：

```bash
python3 scripts/experiment_run.py new --project . --route F --title "zero-correction sweep"
python3 scripts/experiment_run.py run X73 --route F --variant F3 -- python train.py --config configs/X73.yaml
python3 scripts/experiment_run.py list --project . --route F
python3 scripts/experiment_run.py mark X73 20261211T101500-a1b2 --route F --status stopped --note "手动停止"
```

`run` 不带命令时只登记一次 `planned` 运行，命令之后补。

**一条运行记录回答这些：**

| 字段 | 回答什么 |
|---|---|
| `experiment` / `run_id` / `variant` | 哪次实验、哪次运行、哪个变体 |
| `status` | `planned` / `queued` / `running` / `completed` / `failed` / `stopped` / `interrupted` / `unknown` |
| `command` | 实际跑了什么 |
| `code` | commit、是否 dirty、dirty 文件、diff 摘要 |
| `config` / `seed` | 配置与随机种子 |
| `environment` | 主机、Python、平台、可见 GPU |
| `checkpoint.from` | 从哪个 checkpoint 恢复 |
| `started_at` / `finished_at` / `duration_seconds` / `exit_code` | 时间与退出码 |
| `logs.run` / `result_dir` | 日志与结果在哪 |
| `notes` | 失败原因、手动停止等补充 |

**记录方式是选择，不是义务。** 信息可以来自配置、日志、目录结构、Git 或一份简单 JSON。
**不要在多处重复记录同一件事。** 代码没提交时记 commit + dirty diff 或存一份快照。
**不为启动实验强制先提交 Git。**

---

## 5. 执行完成 ≠ 分析完成

**这是两件事，不要合并。**

- 训练进程结束只说明执行状态变化。它不产生科学结论。
- 允许实验已跑完但还没分析。允许部分完成。允许失败后重试。
- 停掉的训练不得继续显示为 `running`。状态词优先复用项目已有的说法。
- 不要在结果没看之前写 `done` 加一句「有效」。也不要把无效执行写成科学否证。

**负结果与失败执行要分开：** 有效负结果是一条科学结论。工程失败（OOM、NaN、路径错）只说明
这次运行没跑成，它不否证任何假设。

---

## 6. 失败不得消失

执行失败的实验必须双写：`experiments[]` 里保留 `status: failed` 的条目，`failures[]` 里记一条。

```jsonc
// experiments[]：{"id":"X9", …, "status":"failed"}
// failures[]：   {"id":"F4","kind":"inconclusive|falsified|failed-to-reproduce|engineering-failure|unsupported|deprioritized",
//                 "what":"…","why":"…","referenced_by":["X9","C17"]}
```

`state_check.py` 强制两条：`V12` 要求 `failed` 的实验被某条 `failures[].referenced_by` 引用，
`V4` 要求每条 `F` 被某个 `claims[].known_flaws` 或 `experiments[].known_flaws` 引用。
**失败不得在叙事里消失**，R12 的视图也要带上它们。

**失败记忆的写法：** 写清哪个方向、什么条件下、因为什么失败。`kind` 用冻结六值，碰撞类原因
写在 `what` / `why` 里，不新造枚举值。

---

## 7. 选下一个实验：看信息量，不看指标涨幅

```
下一个实验 = argmax  预期减少的不确定性 / 成本
```

- 优先做能改变判断的实验：能分开两条解释的、能推翻当前结论的、能定边界的。
- **不把「预期能提升多少指标」当排序依据。** 那是调参驱动的入口。
- 写下三件事：这次实验改变哪条 `uncertainties[]` 条目、预期往哪个方向变、成本口径
  （GPU 小时、数据、人力，写明单位）。
- 排序是方法，不是审批。写完就去做。

---

## 8. R10 修复：critical flaw ⇒ 状态必须改变

### 8.1 核心规则

> **检测到 critical flaw ⇒ Research State 必须改变。**
> **不允许**「发现问题 → 写进 review → 流程结束」。

每轮走一遍一致性审计链：

```
Claim ↔ Method ↔ Code ↔ Result ↔ Conclusion
```

**要防的失效模式：** Agent 已经发现自己有问题，但没有真正修改，最后照旧提交原结论。只写一条
Warning 就收工属于此类。

### 8.2 处置枚举（五个）

`REPAIR_CLAIM` | `RUN_TEST` | `FIX_IMPLEMENTATION` | `NARROW_SCOPE` | `KILL_BRANCH`

| 情形 | 处置 |
|---|---|
| 结论对，措辞或范围过了 | `REPAIR_CLAIM` |
| 缺一条判别证据 | `RUN_TEST` |
| 代码与所声称方法不一致 | `FIX_IMPLEMENTATION` |
| claim 只在更窄条件下成立 | `NARROW_SCOPE` |
| 分支被证伪或不值得继续 | `KILL_BRANCH` |

### 8.3 关闭枚举（两个）

`RESOLVED` | `ACCEPTED_LIMITATION`

`ACCEPTED_LIMITATION` 必须同时写进 `C.scope` 或 `C.known_flaws`。否则那不是接受，只是忽略。

### 8.4 落盘四字段（`V10` 强制）

```jsonc
{"flaw":"C17 not supported",
 "disposition":"RUN_TEST",
 "state_delta":"U3→X18 已排队；C17.status→partially-supported",
 "closure":"RESOLVED"}
```

- 只写 `flaw` 而无 `disposition` 或 `state_delta` = 状态没变。
- `closure` 为空 = 该轮不得结束。
- `disposition` / `closure` 取枚举外的值 = 硬违规。
- `RUN_TEST` 的 `state_delta` 要指向一个已登记的 `X`，不写「以后补实验」。

### 8.5 机制保真测试

对「方法有效**因为**机制 M」的 claim，构造两个条件：`RS1`（机制应成立）与 `RS2`（机制应失效）。
若 `RS1 ≈ RS2`，机制 claim 降级为 `partially-supported`，并按 §8.2 选处置。

> `RS1` / `RS2` 是 regime shift，不是阶段号 `R1` / `R2`。

### 8.6 artifact 审计的时机

| 阶段 | 有什么 | 能审什么 |
|---|---|---|
| R7 首轮 | 没有代码、日志、失败运行，也没有契约 | 只审 R3—R6 落盘的 seed claim / hypothesis / assumption |
| R8 | 没有 artifact | 只审自己刚建的契约，那是预测不是结果 |
| R9 之后 / R13 | 有完整 trace | code ↔ method、logs ↔ result、失败运行是否被隐藏、指标与数据选择历史 |

**禁止在无 artifact 的阶段要求 artifact 审计。** 那会产出一条永远只能填「待补」的规则。

### 8.7 novelty 碰撞不等于科学命题错误

prior collision 判出结构等价时，不自动把 claim 改成 `contradicted`。

> **novelty claim 失败 ≠ scientific proposition false.**

处置映射到既有枚举：`NARROW_CLAIM` → `NARROW_SCOPE`，`REFRAME` → `REPAIR_CLAIM`，
`MERGE_WITH_PRIOR` → `REPAIR_CLAIM` 且 `state_delta` 指向最近前作，`ARCHIVE_BRANCH` →
`KILL_BRANCH`，`ACCEPT_LIMITATION` → `closure: ACCEPTED_LIMITATION`。
只有 prior 真正提供反驳科学命题的证据时，才走 `contradicted`，且必须经 R10（`V22`）。
完整定义见 [structural-equivalence-policy.md](structural-equivalence-policy.md) §10.6。

---

## 9. R11 状态回写

**写回时机由科研节点决定，不由运行次数决定。** 不需要每次运行前刷新，不需要每跑完一次就全量
回写，也不需要生成全部派生报告才能汇报用户。参数扫描不必造大量 claim 与 evidence 条目。

一个合适的节点是：一组实验有了能改变判断的结论，或一条 claim 的状态真的要变。

### 9.1 五步

| 步 | 动作 | 写哪里 |
|---|---|---|
| 1 | 登记有效可推断的结果 | `evidence[]` 新增有 scope 的 `E<n>`。无效执行只进 `failures[]` |
| 2 | 把证据连到 claim / hypothesis | `supporting_evidence` / `refuting_evidence`，`status` 按 §8 更新 |
| 3 | 更新不确定性（允许部分下降） | `uncertainties[]`：`uncertainty` 可 `high → medium → low`，`status` 可保持 `open` |
| 4 | 登记意外观察 | `experiments[].unexpected`，引出的新问题落 `U<n>` |
| 5 | 生成下一步 | 新 `planned` 节点，`parent` 指向本次。也可以写进 `next_branches` |

**`status` 变更只能在这里（经 R10）**，或由 R8 做证据驱动的单向升级。Discovery 与 Assurance
**不得**直接改 `claims[].status`。这是防「自己给自己判分」的结构性措施。

**信息量判据是「有没有有意义的 state delta」，不是「有没有关掉一条 `U`」。** 下列任意一条成立
即算有信息：claim 状态或证据引用变了、某条 `U` 下降一级、某条 `U` 转 `closed`、hypothesis 状态
变了、新增由 `unexpected` 引出的 `U`、登记了 `unexpected`、本次判 `inconclusive` 并写入
`failures[]`。全不成立才判无信息量。

**`uncertainty` 与 `status` 是两个维度。** `high → medium` 而仍 `open` 是合法状态，不为凑
「关闭」而关。

### 9.2 收尾

写完跑一次校验：

```bash
python3 scripts/state_check.py --check .research-lifecycle-protocol/routes/<R>/research-state.json
```

它检查数据是否自洽：JSON 合法、ID 重复、悬空引用、关系冲突、可能丢数据的地方。**它不要求
预注册，也不检查事务或阶段权限。** 缺可选字段时报告并修，不连带阻塞无关的新实验。

---

## 10. 自检

- [ ] 每个实验有稳定 XID，运行目录互不覆盖
- [ ] 运行记录能回答「跑的哪份代码、什么配置、什么数据、结果在哪」
- [ ] 执行完成与科学分析完成分开记录
- [ ] 失败实验在 `experiments[]` 与 `failures[]` 双写，且被 `known_flaws` 引用
- [ ] 有效负结果与工程失败分开
- [ ] 实验排序理由写的是减少哪条不确定性，不是指标涨幅
- [ ] 每条 `repairs[]` 四字段齐备，枚举合法
- [ ] `ACCEPTED_LIMITATION` 已同时写进 `C.scope` 或 `C.known_flaws`
- [ ] 机制型 claim 做过 `RS1` / `RS2` 对比
- [ ] `state_check.py` 硬违规为 0

## 读 / 写 World Model

| 阶段 | 读什么（state 字段） | 写什么（state 字段） |
|---|---|---|
| **R9** | `uncertainties`(critical, high 且 high) / `claims` | `experiments`（**执行**）/ `experiments[].status` / `assurance[].discriminating_test` / `failures` / `known_flaws`（把新 `F` 挂上） |
| **R10** | 全 state + artifact | `repairs` + **执行 `state_delta`** |
| **R11** | 全 state | 归并去重 + **失效传播至不动点** + `state_version` +1 + 跑 `state_check.py` |
