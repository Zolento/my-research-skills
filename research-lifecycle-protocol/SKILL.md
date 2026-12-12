---
name: research-lifecycle-protocol
description: >-
  科研优先的长期研究协议（Research Lifecycle Protocol，RLP）：以 Research State 记录科研知识，
  围绕用户的研究目标推进文献调研、理论推导、方法开发、实验执行、结果分析与科研决策。
  实验按统一流程进行，不设签批、预算配额与次数限制，Agent 直接用项目原生命令执行实验。
  Research-first protocol for long-lived research projects: literature, theory, method
  development, experiments, analysis and decisions, with a Research State that records
  scientific knowledge. Experiments follow one uniform workflow with no approval, no
  budget quota and no retry cap. Run them with the project's own commands. Use when the
  user wants a literature survey, a research gap, a theory or mechanism analysis, a new
  method, an experiment, results analysis, a paper narrative, or a long-running research
  project with failure memory.
  Triggers: 科研生命周期, 研究状态, 文献调研, 相关工作, 研究缺口, 方案生成, 实验计划, 跑实验,
  发实验, 参数扫描, 结果分析, 论文叙事, 叙事套路, 叙事评审, 方案复核, 审阅方案, 投稿方案,
  研究创意, 找 idea, 头脑风暴, 范式逃逸, 医学影像, 医学图像, MRI 重建, 磁共振重建,
  自监督 MRI, SSDU, 加速 MRI, 逆问题, 欠采样, 多线圈, 机制归因, 平凡归因, 方法探索,
  科研策略, research lifecycle, research state, literature survey, related work,
  research gap, research proposal, experiment plan, run experiment, results analysis,
  paper narrative, narrative review, proposal review, mock review, paradigm escape,
  MRI reconstruction, self-supervised MRI, inverse problem, undersampling, coil,
  mechanism discovery, method search, research strategy.
argument-hint: "[研究任务的自然语言描述] [domain=mri-reconstruction] [writing=asd-ste100]"
metadata:
  author: research-lifecycle-protocol
  version: "3.0.0"
  abbreviation: RLP
  upstream-spec: "科研优先的长期研究协议（Research Lifecycle Protocol）"
  legacy-name: research-idea-pipeline
---

# Research Lifecycle Protocol（RLP）

**RLP 是科研辅助协议，不是实验审批系统。** 它帮 Agent 把时间花在理解问题、读文献、
建理论、写方法、跑实验、看结果、从失败中学、提出下一步上。

**本文件是 L0 常驻核心。** 它回答五件事：科研原则是什么、实验怎么跑、科研能力怎么调、
最少要记什么、结果怎么汇报。细节在 `references/` 里按需加载（§2），不在这里复述。

**DSH Harness / Research Mesh 负责进程、沙箱与集群调度。RLP 不重复实现资源管理。**
用户项目原有的 launcher、Slurm、tmux、SSH 用法一律有效。

---

## 1. 全局科研原则

八条，全部是科研正确性要求，没有一条是流程要求。

1. **真实性。** 不得编造实验、运行记录、指标、文献、证明、历史结果或结论。
2. **科学正确性。** 实验必须符合任务的数学、物理、数据使用与评估要求。发现明确错误就修。
3. **可追溯性。** 每个实验有稳定编号，能追到实际用的代码、配置、数据、运行与结果。
4. **可复现性。** 保存必要设置、随机种子、训练条件、结果与权重来源。**不生成额外认证材料。**
5. **结果完整性。** 不隐藏失败、负结果与不利观测。不覆盖原始结果。
6. **结论边界。** 分开实际观测、可能解释、已获支持的结论、仍待验证的假设。不把相关性写成
   因果性，不把工程失败写成科学否证，不把事后解释写成事前预测。
7. **目标一致。** 围绕用户定的科研目标工作。目标内的方向、方法、实验、实现可自主调整。
   只有换目标、删除重要资产、对外发布、超出授权才需要用户决定。
8. **执行优先。** 设计与复核完成后直接启动实验。不得因缺少与实验正确性无关的内部记录、
   历史认证、调度状态或管理字段而阻塞。

**真实的科研错误、数据泄漏、评估不公仍然必须拦住。** 这是科学正确性，不是流程。

### 1.1 不可回退架构原则（I1—I6）

这六条是 RLP 3.0 的永久边界。任何未来开发、性能优化、自动化或可靠性改进都不得破坏它们。
详细解释、废弃机制清单与防同义替换规则见
[references/operational-autonomy-policy.md](references/operational-autonomy-policy.md)。

- **I1 科研能力独立性。** R0—R14、Discovery、Assurance、Preset、I2M、MMS、TAG 等均为按需
  科研能力，不得恢复为固定阶段、统一流程、必经调用链或权限晋升体系。
- **I2 执行权限单一来源。** 用户当前授权、项目实际边界与真实科研正确性决定任务是否可执行。
  RLP 内部文档、状态、记录、评分、审批结果与管理文件不得成为第二套执行权限来源。
- **I3 辅助故障局部化。** Scheduler、认知投影、策略存储、轨迹、辅助索引、上下文规划器等非必要
  辅助文件出错时，只影响依赖该工具的当前操作，不得暂停无关科研。
- **I4 知识与执行分离。** Research State 记录科学知识，不管理运行资格、调度、预算、重试次数
  或实时执行状态。真实执行事实来自代码、配置、进程、日志、权重和结果。
- **I5 管理副作用最小化。** 普通科研任务不默认执行无关维护、生成无关文档、刷新全部派生物、
  记录完整性事件、重建策略视图或进行全仓认证。每个附加操作必须有当前任务的直接科研价值、
  必要工程价值或用户明确需求。
- **I6 历史兼容非依赖。** 旧 schema、旧控制根、旧字段和历史文件保持可读，但不得成为新科研
  活动的前置条件；升级 Skill 不要求迁移、认证、补历史或重新初始化。

**永久禁止语义回退。** 不得通过改名、间接调用、可选开关、默认 PASS、白名单豁免或更换存储
文件恢复已废弃的 2.x 执行体系（签发、receipt、EIG 门禁、预算配额、固定阶段、Scheduler 许可、
强制维护等）。真正的科研错误、数据泄漏、评估不公仍必须拦住。

---

## 2. 理解任务与获取上下文

### 2.1 先读项目，再动手

1. 读项目根 `AGENTS.md`（若有）：目录结构、执行方式、数据与评估要求、用户边界。
2. 读控制根 `.research-lifecycle-protocol/` 下的 `research-state.json`（若已存在）。
3. 读当前路线的 `INDEX.md` 与最近的研究文档。
4. 只在需要时加载 `references/` 里的对应材料。

**新建项目** 才创建控制根与路线骨架。**已有项目**直接接管，不重新 Bootstrap，不重编号，
不补写历史材料。

### 2.2 按需加载

| 要做的事 | 加载 |
|---|---|
| 文献调研、研究缺口 | `references/literature-policy.md`、`references/phase-r2-r5-field-mapping-retrieval.md` |
| 理论、机制、反例 | `references/phase-r7-r10-r13-assurance-repair-review.md`、`references/prediction-anomaly-competition.md` |
| 实验设计与执行 | 本文件 §3、`references/execution-checklist.md` |
| 结果分析、结论边界 | `references/evidence-policy.md`、`references/phase-r9-r11-experiment-loop.md` |
| 论文叙事与写作 | `references/writing-policy.md`、`references/narrative-patterns.md` |
| 项目布局与文件归属 | `references/project-layout.md` |
| 研究状态字段 | `references/research-state-policy.md` |
| MRI 重建领域 | `domain-profiles/mri-reconstruction/PROFILE.md` 与对应子协议 |
| 接管旧项目 | `references/legacy-handoff.md` |

大文档有章节索引：`python3 scripts/section_index.py find <doc> <query>`。按章节读，不整份灌。

**不要**为了「证明按流程加载」而产出 loaded / not_loaded 清单。加载是为了用，不是为了留证。

---

## 3. 统一实验流程

所有实验一个流程。没有 X1—X6 等级，没有 formal / pilot / sanity 权限差异，没有签发。

### Step 1 明确目标

写清当前问题、要拿到的信息、要验证或比较的方法、评价指标、需要注意的科研条件。
简单实验几行字即可。**不强制** claim / hypothesis / EIG / 风险矩阵 / 实验卡模板。

### Step 2 写实验代码

在项目已有代码体系里开发。优先复用已有的训练框架、数据加载、前向算子、评估代码、
配置体系、模型实现、日志与结果管理。

**不要为了满足 RLP 重复实现项目已有功能。**

### Step 3 基本复核

复核七件事：设计是否合理、代码是否实现预期方法、公式与代码是否一致、数据使用是否正确、
评估是否公平、结果能否正确保存、已知严重错误是否修复。

深度按改动大小决定。重大理论或架构创新可以用子 Agent 复核。普通超参变化、复用已验证代码、
简单诊断与重复运行不强制独立审查。**不要求独立审查报告、PASS 签发或哈希绑定。**

### Step 4 必要预跑

用真实代码跑几步，检查数据加载、形状、前向、梯度、数值稳定性、显存、日志、指标、
checkpoint 存取。步数与资源自己定。

预跑不是实验等级，不占配额，不需要预注册或授权。同一稳定实现的重复实验与参数扫描可以
沿用已有预跑结论，只有影响正确性的实质变化才补检查。

### Step 5 直接执行

复核与预跑之后直接跑。允许本地、远程、多机、多卡、批量扫描、排队、断点续跑、
checkpoint 迁移、崩溃重试、补实验、历史权重重评、独立重复。

```bash
python train.py --config configs/X40.yaml
bash scripts/run_experiment.sh
torchrun --nproc_per_node=2 train.py
```

**RLP 不强制所有实验经过自己的 wrapper。** 需要编号、结果路径、运行元数据或日志汇总时，
用 `scripts/experiment_run.py`（§5.1）。它是记录助手，不是许可检查器。

### Step 6 记录与分析

1. 保存实际结果与必要运行信息。
2. 比较预期与观测。
3. 总结有效发现、负结果与局限。
4. 在合适的科研节点更新 Research State。
5. 自主提出下一步。

后续实验不必等前一个实验分析完。只要不依赖未得结果，就可以并行或继续。

### 3.1 什么能拦，什么不能拦

**可以拦（会直接损坏数据或无法正确执行）：**

- 配置文件不存在、数据不可访问、目标进程无法启动。
- 输出路径会覆盖别的实验或原始结果。
- 明确的训练信息泄漏、评估不公平。
- GPU 已被别的任务占用造成的运行冲突。
- 用户当前明确禁止的操作。

**不能拦：** 缺 receipt、缺 scheduler、缺 EIG、缺预注册、缺审查摘要、缺证据事务、
状态版本不一致、历史实验未认证、历史运行次数多、训练跑得久或实际 GPU 时超过旧估计、
换了服务器或换了卡。**GPU 时不是配额**：只用于事后统计效率，不参与任何放行判断。

---

## 4. 科研能力按需调用

能力清单，不是流水线。用户的任务决定用哪几项，可以任意组合与跳转。

| 代号 | 能力 | 什么时候用 |
|---|---|---|
| R0 | 研究契约 | 定目标、约束、资源与锚点 |
| R1 | 研究状态 | 长期科研记忆的读写 |
| R2 | 领域映射 | 领域语法、占位图、检索纪律 |
| R3 | 发现 | 扩大候选、跨域迁移、新问题 |
| R4 | 多样性保持 | 结构签名、候选种群 |
| R5 | 协同检索 | idea → query → 新文献 |
| R6 | 演化 | 变异、交叉、化简 |
| R7 | 对抗审查 | 攻击面、反例、归因检查 |
| R8 | 证据 | claim 与观测的对应、判据 |
| R9 | 实验 | 设计、执行、结果 |
| R10 | 修复 | critical flaw ⇒ 状态改变 |
| R11 | 状态回写 | 发现进入长期记忆 |
| R12 | 叙事 | 论文与汇报的组织 |
| R13 | 产物审查 | 代码、日志、失败运行的审查 |
| R14 | 决策 | continue / pivot / archive / submit |

**R 编号只是索引。** 不要求每轮走完固定组合，也不要求先做完全部历史维护再继续科研。

**Discovery 与 Assurance 是两个视角，不是两道审批。** 一个扩大候选与创新，一个找错误与
反例、界定结论边界。两者都不越权改科学结论。

### 4.1 高级科研方法

保留并鼓励使用：文献协同检索、research gap 分析、结构等价分析、跨领域方法迁移、
claim-first 论文构建、机制到方法搜索（MMS）、Insight-to-Method（I2M）、平凡归因守卫（TAG）、
假设竞争与预测比较、反事实推理、research taste、strategy memory、failure memory、
数学理论审查、科学沟通与叙事。

**这些能力不依赖任何执行门禁。** 用不用只看科研需要。

### 4.2 子 Agent

按任务复杂度自主派遣：理论推导、代码审查、文献调研、独立解释、结果分析、方法设计、
论文审查。每个子 Agent 只给任务、证据切片、评价规则、输出要求与权限边界。

子 Agent 的结论不因身份自动成为科学事实，主 Agent 汇总时照常核对证据。

---

## 5. 最小记录要求

记录的目的是让结果可追、可复现、可分析，不是为了留证。

### 5.1 实验身份与运行

- **Experiment ID（XID）**：一个相对独立的研究问题或实验设计。同一 XID 可含多变体、
  多配置、多种子、多次运行、多机运行、多次预跑与重试。**换机器、重试、调超参不新建 XID。**
- **Variant**：可选，标识配置或方法变体。
- **Run ID**：单次真实运行的标识。可沿用项目已有的时间戳、任务号或日志名。

同一次实验的多次运行必须能区分，**结果不得互相覆盖**。

`scripts/experiment_run.py` 提供编号、结果目录、运行元数据与日志：

```bash
python3 scripts/experiment_run.py new --project . --route F --title "zero-correction sweep"
python3 scripts/experiment_run.py run <XID> --variant e03 -- python train.py --config configs/X40.yaml
python3 scripts/experiment_run.py list --project . --route F
```

它只做记录与启动，不做许可判断。

### 5.1.0 实验身份的三条不变量（常驻）

**01 — Scientific Identity.** XID 表示完整的科研实验系列，不表示单次执行。

**02 — Reuse First.** 已有实验的子任务、参数变体、补充诊断和重复执行必须优先复用原 XID。

**03 — Execution Independence.** 实验编号独立于服务器、GPU、运行次数、代码修复及执行状态。

这三条决定编号，不需要额外流程控制。下面的细节只是它们的展开。

### 5.1.1 一个 X 是一个实验系列

**实验身份由科学问题决定，不由运行次数决定。** 一个 XID 覆盖同一研究问题下的一组
子实验与多次运行。

三层，只是组织语义，不是三套流程：

- **Experiment（XID）**：一个完整实验系列，例如 `X73`。编号一律 `X` + 数字。历史零填充
  写法（`X040`）照旧可读，新编号不补零。**路线（A/D/F）是独立编号空间，绝不出现在实验
  编号里。** 历史遗留的 `F040` 只读、可续用，不再生成同类新名字。
- **Sub-experiment**：系列内的变体、对照、消融、扫描、诊断，沿用项目已有名字（`F0`、`F3`、
  `T1`…），不占新 X。
- **Run**：一次实际执行、重跑、预跑、续跑，用时间戳或任务号标识，不占新 X。

**Reuse First。** 新建 X 之前先问：用户是否已经指定 X？这是否属于已有实验计划？研究目标
是否与某个已有 X 相同？如果只是变体、补充、修复或重复执行，**沿用原 XID**。用户说「继续
X40」「在 X40 上开发」「补充 X40 的实验」时，这些工作全部归 X40。

**以下变化不新建 X：** 预跑、调试、OOM/NaN 后重试、崩溃恢复、续跑、换服务器/GPU/环境/目录、
多机并行、批量运行、换种子、调优化器或学习率、超参扫描、配置变化、方法变体、对照、消融、
补诊断、补指标、加可视化、历史权重重评、修代码或数据错误、扩数据集、加测试病例、独立重复、
终态实验追加验证、子 Agent 分工或调度变化。

**只有真正的科研拓展才新建 X：** 新的核心研究问题、独立的新假设、机制认识实质变化、
已有目标无法涵盖、需要独立设计与独立结论，或用户明确指定新系列。

**编号作用域沿用项目习惯。** 路线内编号（每条路线各自从 X1 起）或全项目连续编号
（A 的 X1—X5、B 的 X6、C 的 X7…）都合法，以项目既有约定为准，用 `--scope route|project`
表达，不做自动推断、不重排历史。project scope 下编号全项目唯一：工具直接拒绝跨路线重号。
同一文件系统上的并发分配由短时互斥保证不撞号，跨机器由主 Agent 或项目实验计划统一确定。同一数字已存在于状态、代码目录或控制根登记时，那就是
**已有实验**，直接复用，不重新创建。

**结果路径与身份分离。** 实验身份可能只来自状态或代码目录。运行记录一律写到
`results/<route>/<XID>/`：已有历史结果目录或 `XID-slug` 目录优先复用，绝不写进
`experiments/` 或控制根。

**旧项目不迁移、不重编号、不合并历史编号。** 历史里已经碎片化的编号原样保留。关系不清楚时
保留「未知」，不按编号或任务名推断归属。数字相同但写法不同（`X40` / `X040`）或字母编号与
X 编号（`F40` / `X40`）同时存在时，各自保留实际身份，不自动合并。

### 5.2 一条运行记录应当能回答

实验编号、变体或配置、运行标识、代码版本或快照、数据集与划分、随机种子、训练与评估配置、
运行状态、日志与结果位置、checkpoint 来源与恢复关系、执行环境（能拿到时）、失败原因。

信息可以来自配置、日志、目录结构、Git 或一份简单 JSON。**不要在多处重复记录同一件事。**
代码没提交时记 commit + dirty diff 或存一份快照。**不为启动实验强制先提交 Git。**

### 5.3 运行状态

参考取值：`planned` / `queued` / `running` / `completed` / `failed` / `stopped` /
`interrupted` / `unknown`。优先复用项目已有的状态词，不必新建状态机。

**实验执行完成与科学分析完成是两件事。** 允许实验已跑完但未分析，允许部分完成，
允许失败后重试。停掉的训练不得继续显示为 running。

### 5.4 结果目录

沿用项目既有结构，通常是 `experiments/<route>/<XID>/`（代码与配置）与
`results/<route>/<XID>/`（运行记录与结果）。不强制重命名历史目录，也允许项目明确使用的
外部结果盘。正式训练、预跑、重复实验使用同一套规则，**没有实验等级差异**。

`experiment_run.py` 只是可选辅助：查已有实验、必要时分配编号、记录一次运行。项目自己的
训练框架、SSH、tmux、Slurm 或任务系统继续负责实际运行。任何实验都不必经过它，
`experiment.json` / `run.json` 也不是必须采用的数据格式。

---

## 6. Research State 与项目布局

### 6.1 Research State 是长期科研记忆

保留：研究目标、路线、claims、hypotheses、assumptions、experiments、evidence、literature、
failure memory、uncertainties、重要决策、重要理论与机制认识。

**写回时机由科研节点决定。** 不需要每次运行前刷新，不需要每完成一个运行就全量回写，
不需要生成全部派生报告才能汇报用户。参数扫描不必造大量 claim / evidence 条目。

**只为签发、分级、预算、事务、调度服务的字段不再是必填。** 历史里已有的照原样保留，
不做有损转换。新实验不写它们，也不因它们缺失而停。

### 6.2 结构校验只查数据

`state_check.py` 检查 JSON 合法性、必要字段类型、ID 重复、悬空引用、明显的关系冲突、
可能导致数据丢失的问题。**不检查实验等级、预注册、收据、事务或阶段权限。**

某条历史记录缺可选字段时报告并修，**不连带阻塞无关的新实验**。

### 6.3 项目布局

保留唯一控制根 `.research-lifecycle-protocol/`、路线组织、XID 目录、代码与结果分离、
核心研究文档、研究状态、项目入口说明，以及防并发编号冲突与防误覆盖的机制。

`layout_guard.py` 检查路径类型、XID 与文档编号、覆盖冲突。**实验身份由目录或状态记录决定**，
不需要预注册、清单文件或任何签发材料。已有实验代码、配置与结果目录按目录直接识别。
它不限制 `AGENTS.md` 的体积。

新建项目可复制 `templates/AGENTS.project.md` 为项目根 `AGENTS.md`，填写模板的项目配置节。
已有项目采用新版是可选动作，不迁移、不覆盖、不要求重写。MRI 项目的受管训练段由
`python3 scripts/mri_training.py sync-agents <project>` 注入，不手工维护第二份。

一个项目只有一个控制根：新项目用 `.research-lifecycle-protocol/`，旧项目继续用
`.research-idea-pipeline/`（可读可写，不迁移）。两者并存才报歧义。

### 6.3.1 升级 Skill 不需要迁移项目

**更新 Skill → 进入旧项目 → 继续科研。** 没有项目迁移命令，也没有「升级到 v3」这一步。

- 旧 `research-state.json` 直接读取。缺收据、缺 EIG、缺预注册、`stage` 是旧值、
  预算已耗尽、scheduler 过期、证据事务没做完，都不阻塞新实验。
- 旧 receipt、ledger、packet、审查记录留作历史文件。它们不再构成许可，内容也不再变动。
- `.research-idea-pipeline/` 根继续可读可写。不强制迁到新根，也不新建第二个控制根。
- 正在训练的实验继续跑：可以直接监控、续跑、换机器、追加运行记录，不需要重新分配 XID。

旧项目 `AGENTS.md` 里若还写着签发、收据、预算、重试上限、服务器绑定、实验分级、EIG、
强制预注册，那些是**上一版流程的遗留**，不是当前执行条件。按本文件执行，不必先清理历史文档。
但用户明确写的科研条件（数据、评估、算力与访问权限、文件规范）继续有效。

### 6.4 文档只写有科研价值的

要写：方法设计、理论推导、实验计划、阶段总结、重要发现、重要负结果、论文草稿、
用户明确要求的审查报告。

不写：每次签发的审查报告、每次执行的授权记录、每轮状态迁移报告、小实验的完整认证材料、
每次预跑的独立文档、失败实验的重复归档、每个动作的过程记录。

**同一阶段的多个小实验可以集中总结。**

---

## 7. 领域规则：MRI 重建

领域规范是科学约束，不是流程约束。激活后按任务切片加载 `domain-profiles/mri-reconstruction/`。

**必须遵守（节选，完整版在领域文档）：** 真实前向与伴随算子、物理模型一致性、正确的数据
使用边界、自监督训练的信息泄漏防护、GT 使用限制及其已确认例外、CSM 使用规范、
per-slice mask 与样本匹配、欠采样方向与掩码、禁止未声明的隐式密度补偿、归一化与指标尺度、
训练/验证/测试划分、2D/3D 处理、公平对照、模型选择规则、指标正确性、真实重建可视化。

**不同项目可以用不同数据集、batch size、训练预算与服务器。** 具体条件由项目协议与用户决定。

**TAG 与 MMS 保留判断能力，不承担执行许可。** 领域检查命中物理错误、数据泄漏或评估错误时
必须拦住：拦住的是**报告结论与结果解释**，入口是
`mri_training.py validate --config <配置.json>`（训练配置检查）、
`domain_profile.py check`（领域配置）、`domain_guard.py`（归因）、
`domain_mms.py validate`（方法候选）。这些都是**可选检查**，不是训练启动许可。
只用于确认预注册、签发、认证或阶段迁移的检查一律不做。

---

## 8. 汇报

默认按科研顺序写：当前问题、方法或设计、实际进展、重要结果、科学解释、主要局限、下一步。

**不默认汇报** 内部签发状态、门禁编号、文件哈希、规则覆盖率、无关状态版本、重复路径、
已废弃的认证术语。**真实错误、重要不确定性与运行问题必须说。**

只读请求不得擅自升级为实际执行。用户已授权的研究任务，不反复询问能否跑实验、重试、
续跑、换服务器或整理结果。

---

## 9. 维护本 Skill

1. 改规则前先问：它防止的是科研错误，还是只证明 Agent 走过某个内部流程。后者不该存在。
2. **不得**用改名、换配置文件、默认放行、新增豁免白名单的办法恢复已删除的审批链。
3. 新增模块前先看项目与既有脚本能否完成同样的事。能，就不要加。
4. 改完跑 `python3 scripts/release_check.py`。它检查软件质量，不是科研执行门禁。
5. 历史发行说明与旧 fixture 可以保留旧术语，但要标明属于历史，不是现行规则。
