# skills

我的 agent skill 集合。**每个子目录 = 一个独立的 skill**，入口是它自己的 `SKILL.md`；
子目录里可以各带 `references/`、`scripts/`、`templates/`、`examples/` 与自己的 `.gitignore`。

## 子目录

| 目录 | 是什么 |
|---|---|
| [`research-lifecycle-protocol/`](research-lifecycle-protocol/) | 科研搜索系统：R0—R14 双循环由 24 条硬规则强制，含证据资格与对抗审查；认知引擎维护机制/异常/竞争记忆，可跨会话重建；16 个 Preset 支持自然语言调用与自动恢复；I2M 把机制洞见转成方法草案/设计契约，科研品味以四轴偏好（无评分）参与候选选择。 |
| [`scientific-manuscript-reviser/`](scientific-manuscript-reviser/) | 科学论文架构、审计与修改：提供 Coherence Audit、Compact/Full Blueprint、suggestion bank 与风格门禁；可独立安装。 |
| [`academic-figure-draft-architect/`](academic-figure-draft-architect/) | 学术示意图字符草稿：读代码/论文/配置产出多份 Markdown 字符示意图，供 SVG/TikZ/Figma 绘制；强制四级证据与 train/inference/frozen 区分，不补造模块。 |

## 约定

- 一个子目录一个 skill，互不依赖。
- skill 之间不共享代码；公共约定写在各子目录自己的文档里。

---

## 安装

`npx skills` 按 `SKILL.md` frontmatter 里的 **`name`** 定位并安装 skill。目录名不参与匹配；
本仓库约定两者字面值一致。

```bash
# 先列有什么（只列不装）
npx skills add Zolento/my-research-skills -l

# 逐个装（source 相同，便于统一更新）
npx skills add Zolento/my-research-skills -g -s research-lifecycle-protocol -y
npx skills add Zolento/my-research-skills -g -s academic-figure-draft-architect -y
npx skills add Zolento/my-research-skills -g -s scientific-manuscript-reviser -y

# 或一次装全部
npx skills add Zolento/my-research-skills -g -s '*' -y
```

| 参数 | 含义 |
|---|---|
| `Zolento/my-research-skills` | source：本仓库的 `owner/repo` |
| `-s <name>` | 只装指定 skill（`<name>` = frontmatter 的 `name`）；`'*'` 表示全部 |
| `-g` | 装到**全局**（`~/.agents/skills/` + 各 agent 软链）；不加则装到当前项目的 `.agents/skills/` |
| `-y` | 跳过交互确认 |
| `-l` | 只列出仓库里有哪些 skill，不安装 |

分支名含 `/`（本仓库约定 `<skill>/<主题>`）时，**不要**用
`github.com/<owner>/<repo>/tree/<分支>/<子目录>`——CLI 用 `[^/]+` 取 ref，斜杠会被当成路径。
改用片段语法（ref 可含斜杠）；分支版会**覆盖**同名 main 版：

```bash
npx skills add "Zolento/my-research-skills#<分支>@<skill>" -g -y
```

## 版本与发布

每个 skill 的版本写在它自己 `SKILL.md` frontmatter 的 `metadata.version`（`research-lifecycle-protocol`
当前为 **3.0.0**）。2.0.0 = 正式更名（原 `research-idea-pipeline`）+ MRI 重建领域协议；2.0.1 = 领域证据资格与执行链路修复；2.1.0 = 项目存储规范统一与安全迁移工具；2.1.1 = 迁移事务安全补丁（维护锁/源一致性/全量回滚守卫/文档提交事务）；2.2.0 = 上下文与架构优化（SKILL.md 156 KB→28 KB、三级加载、章节级加载、子 Agent 最小契约；科研规则不变）；2.3.0 = MRI 重建训练硬约束、项目 AGENTS.md 同步与执行前检查。2.3.1 = 统一 MRI 线圈合并口径，明确自监督训练与选模的边界。2.4.0 = 执行边界与目录合规分离（AGENTS.md 只写执行边界、`layout_guard.py` 执行 DI-1—DI-8、四层分工定稿）。2.4.1 = 历史保留迁移与迁移证据强制（存储完整性与科研合规解耦、四路 `verify` 信号、迁移证明材料强制）。2.5.0 = 中文科研文档的类型感知质量检查（`doc_quality.py` 三档分级、纯语言修改的受保护内容比对、文档 ID 独占创建）。3.0.0 = 科研优先重构（删除实验签发/预算/次数限制/实验等级/强制证据事务，统一实验流程，`experiment_run.py` 只记录不许可）。
机器协议 id 与旧项目运行目录保持兼容，见
`research-lifecycle-protocol/references/identity-and-compatibility.md`。发布以**注释 tag** 标记，命名 `<component>/vX.Y.Z`，打在 merge 进 `main`
的提交上；tag 消息里写清 merge commit、升级注意、验收读数与安装结果。
1.0.0 = 首个正式稳定版：完整能力说明见 `research-lifecycle-protocol/docs/releases/v1.0.0.md`，
历史迭代（v1.2.0—v2.3.3）见 `research-lifecycle-protocol/CHANGELOG.md`。

```bash
git tag -l 'research-lifecycle-protocol/v*'          # 看已发布版本
git show research-idea-pipeline/v2.3.0          # 看该版本的发布说明
```

## 日常维护

```bash
npx skills list -g                              # 看已装
npx skills update -g -y                         # 全部更新
npx skills update research-lifecycle-protocol -g -y  # 单独更新
npx skills remove research-lifecycle-protocol -g -y  # 卸载
```

改动请改本仓库，不要改 `~/.agents/skills/` 下的安装副本；新增子 skill 后要重新 `add`，
`update` 不会发现它。

---

## 分支与开发产物

`main` 的职责是**可安装的 skill 集合** —— 它的根目录只有本文件、`AGENTS.md` 与各 skill 子目录。

开发规范以根 [AGENTS.md](AGENTS.md) 为准，所有分支遵循同一套目录和合并规则。

- 组件开发记录统一放在 `<component>/.dev/`。只有仓库级、跨组件记录使用根 `.dev/`。
- 原根 `docs/` 中的开发计划、实现笔记和临时审查报告应迁入所属组件的 `.dev/`。
  不再新建其他临时目录。正式文档、运行所需文献库和测试 fixture 保留正式位置。
- `.dev/` 可提交到开发分支，默认不得进入 `main`。合并前逐项执行
  `PROMOTE`、`KEEP_BRANCH_ONLY` 或 `DELETE`。提升为正式文档时先整理内容，再放入组件 README、references 或 docs。
- 正式代码、测试和发布流程不得依赖 `.dev/`。删除它不能影响构建、测试或运行。
- 从开发分支安装或手动复制时，应排除 `.dev/`，只保留正式 skill 文件。
  不要整体忽略 `.dev/`，大型缓存或临时生成物可单独忽略。

---

## 仓库结构

```
my-research-skills/
├── AGENTS.md                          # 仓库开发规范：worktree / 分支 / 开发产物隔离
├── README.md                          # 本文件：子目录索引 + 安装与维护
├── research-lifecycle-protocol/            # skill 1（自带 README.md、docs/、.gitignore）
│   ├── SKILL.md                       # 入口（frontmatter: name / description / argument-hint）
│   └── references/ scripts/ templates/ examples/
├── academic-figure-draft-architect/   # skill 2（自带 README.md）
│   ├── SKILL.md                       # 入口；description 内含触发词，供 skills 发现
│   └── references/ scripts/ templates/ examples/
└── scientific-manuscript-reviser/     # skill 3（独立论文架构、审计与修改）
    ├── SKILL.md                       # 入口；按模式渐进读取 references
    └── references/ scripts/ templates/ examples/ tests/
```
1.1.0 = Skill-RSI 集成版（I2M 产物交接、Research Resume、科研选择质量、只读深度总结、启动期与账本完整性修复）：见 `research-lifecycle-protocol/docs/releases/v1.1.0.md`。
