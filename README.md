# Lead-Worker Kit (`lwk`)

**领域无关 · 执行器无关 · 纯文本双层记忆与踩坑闭环 · Git Submodule / Subtree 即插即用套件**

[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B%20Stdlib%20Only-3776AB?logo=python&logoColor=white)](#8-仓库目录结构与开发自检)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20pip%20%2F%20Zero%20.db-success)](#2-核心设计理念)
[![Multi-Harness](https://img.shields.io/badge/Adapters-T3%20Code%20%7C%20Claude%20%7C%20Codex%20%7C%20Antigravity%20%7C%20CLI-6366F1)](#5-多执行器与内环批处理工作流联动)

`lead-worker-kit`（简称 **`lwk`**）是一套完全基于 **Python 3.8+ 标准库** 构建的多 Agent 工程协同底座。它不绑定特定业务领域，也不绑定单一 IDE 或命令行工具，旨在一次性解决多 Agent 协作中最常见的四大顽疾：

1. **小活穿重甲、大活缺复核**：缺乏客观分级，改一行配置也要走繁琐派单，而复杂跨模块改造却由同一模型“自写自审”放水过关。
2. **记忆流水账化与跨会话失忆**：上下文压缩、切换模型或跨天续跑后，新会话不得不重读几十份文档猜测当前进度与已拍板边界。
3. **踩坑记录只写不用、跨项目清零**：手工维护避坑文档摩擦极高，检索召回率低，新开一个工作区又要从零把老坑重踩一遍。
4. **工具迁移即推倒重写**：把业务治理规则硬编码进某款终端分屏器或私有脚本，换工具时全套资产断链失效。

---

## 目录

- [1. 30 秒快速接入任意工作区](#1-30-秒快速接入任意工作区)
- [2. 核心设计理念](#2-核心设计理念)
- [3. 总体架构与记忆闭环图解](#3-总体架构与记忆闭环图解)
- [4. 端到端实战工作流（五步闭环）](#4-端到端实战工作流五步闭环)
- [5. 多执行器与内环批处理工作流联动](#5-多执行器与内环批处理工作流联动)
- [6. 内置五大领域包与 24 个生产级专家矩阵](#6-内置五大领域包与-24-个生产级专家矩阵)
- [7. CLI 全命令速查表](#7-cli-全命令速查表)
- [8. 仓库目录结构与开发自检](#8-仓库目录结构与开发自检)

---

## 1. 30 秒快速接入任意工作区

`lwk` 原生针对 **Git Submodule** 与 **Git Subtree** 设计，不含任何二进制 `.db` 索引文件，跨分支合并 100% 纯文本零冲突。

### 方式 A：Git Submodule 挂载（推荐多项目联动升级与经验回流）

```bash
# 1. 在业务仓库根目录挂载 .lwk-kit 子模块（支持 HTTPS 或 SSH）
git submodule add https://github.com/xiaoaf45/lead-worker-kit.git .lwk-kit

# 2. 按项目类型选择领域包（core / swe / planning / research / data-ai）一键初始化
python -X utf8 .lwk-kit/bin/lwk.py bootstrap --packs core,swe --adapters t3,claude,codex
```

> **本地磁盘挂载提示**：若直接从本机路径（如 `F:/lead-worker-kit`）挂载测试，Git 2.38+ 需加 `-c protocol.file.allow=always`：
> `git -c protocol.file.allow=always submodule add F:/lead-worker-kit .lwk-kit`

### 方式 B：Git Subtree 挂载（单仓自包含，团队克隆免 `--recurse-submodules`）

```bash
git subtree add --prefix=.lwk-kit https://github.com/xiaoaf45/lead-worker-kit.git main --squash
python -X utf8 .lwk-kit/bin/lwk.py bootstrap --packs core,planning,research --adapters t3,claude,codex
```

### 后续升级套件与跨仓共享经验

```bash
# 拉取母仓最新引擎、角色包与全局避坑库，随后幂等刷新本地投射（不覆盖项目历史记忆与自定义规范）
git submodule update --remote .lwk-kit
python -X utf8 .lwk-kit/bin/lwk.py bootstrap --packs core,swe --adapters t3,claude,codex
```

---

## 2. 核心设计理念

### 2.1 `.lwk-kit/` 与 `.lwk/` 读写物理隔离（根治脏子模块痛点）

挂载并执行 `bootstrap` 后，工作区自动形成清晰的**只读套件层 vs 项目状态层**边界：

```text
<你的业务工作区>/
├── .lwk-kit/                 # [只读挂载层] 锁死精确 Git SHA，日常任务绝不改写，子模块永远干净
│   ├── bin/lwk.py            # 统一命令行入口
│   ├── lwk/                  # 协议校验、无索引记忆扫描、单源打包去重、多端适配器
│   ├── packs/                # 可插拔领域包 (core / swe / planning / research)
│   ├── workflows/            # 通用高扇出批处理模板 (Claude .js & Antigravity .py)
│   └── memory/               # 跨工作区通用避坑库 (global_pitfalls.jsonl + GLOBAL_PITFALLS.md)
├── .lwk/                     # [项目私有层] 随业务仓库自身 Git 提交管理
│   ├── config.json           # 本项目启用的领域包与执行器配置
│   ├── state.json            # 在途任务状态机（含全局坑在本项目的命中统计叠加层）
│   ├── HANDOFF.md            # 自动生成的 <=100 行在途断点交接单（换模型/压缩后秒级接棒）
│   ├── inbox.jsonl           # 执行者与红审随回执上报的候选新坑/新决策收件箱
│   ├── memory/               # decisions.jsonl (DEC-xxx) · pitfalls.jsonl (LPIT-xxx) · roles/*.md
│   └── sandboxes/<task>/<p>/ # 隔离沙箱（存放 work_order.json · prompt.md · receipt.json）
├── AGENTS.md / CLAUDE.md     # 由 bootstrap 在托管标记内幂等更新，100% 保留项目原有业务说明
└── .agents/ & .claude/       # 自动投射启用包的角色定义与 lwk-dispatch 调度技能
```

### 2.2 纯 `JSONL + Markdown` 双态四维记忆（零 `.db` 索引，毫秒级精准召回）

- **机器写 JSONL、人类读 Markdown**：单行一条记录的 `.jsonl` 作为唯一写入真源（分支追加极少合并冲突），每次 CLI 变更自动重渲同目录的 `HANDOFF.md`、`DECISIONS.md`、`PITFALLS.md`。
- **四维职责分离**：
  1. **在途断点（`HANDOFF.md`）**：当前目标、已锁授权、在途包映射、待拍板阻塞点，10 秒恢复上下文；
  2. **决策与不变量锚（`DEC-xxx`）**：已拍板的架构/接口/数据口径与明确否决的备选方案，命中路径时强制注入，杜绝翻旧账；
  3. **双层踩坑经验（`GPIT-xxx` 全局 & `LPIT-xxx` 本地）**：派单打包时按**路径通配符 + 角色匹配 + 中英双语触发词与词元重合度**流式计分（千条规模 `< 5 ms`），硬截断注入 `≤3 DEC + ≤5 PIT`，既不漏检也不撑爆上下文；
  4. **角色项目微调（`.lwk/memory/roles/<role>.md`）**：为通用角色附加 `≤30` 行项目专属测试命令或代码风格，不污染母仓角色模板。
- **三次命中转硬闸（Three-Strikes Graduation）**：当某条可自动检测的避坑卡累计生效 `≥ 3` 次，`lwk status` 自动提示将其固化为代码门禁脚本，随后执行 `pitfall-mark <ID> --status automated` 移出提示词窗口。

### 2.3 三档弹性分级与单源角色去重

- **Tier S / M / L 按需配重**：单点快修走 **Tier S** 直做；跨文件模块开发走 **Tier M**（隔离写入 + 1 次异构盲审）；多源取证或架构基线重建走 **Tier L**（外环跨引擎主持 + 内环 Workflow 批处理 + 异构盲审 + 有权人审批停靠）。
- **单源角色按需注入**：当目标引擎为 `claude` 且工作区已投射 `.claude/agents/<role>.md` 原生角色时，`lwk pack` 自动省去提示词内的角色全文重贴（每包节省 500～1,500 Tokens）；当跨引擎派往 `codex` / `antigravity` / `cli` 时自动内联完整角色定义与项目微调层。

---

## 3. 总体架构与记忆闭环图解

```mermaid
flowchart TB
    subgraph L4["Layer 4 · 执行器适配层（Runtime Adapters）"]
        A_T3["T3 Code MCP 跨引擎编排<br/>delegate_task · 持久线程 · preview"]
        A_WF["内环动态批处理工作流<br/>Claude JS Workflow · Antigravity Python"]
        A_CLI["纯命令行 / CI 无头模式<br/>claude -p · codex exec · 自定义脚本"]
    end

    subgraph L3["Layer 3 · 可插拔五大领域包（24 个生产级专家 SOP）"]
        P_CORE["core（必选四元角色底座 · 4）"]
        P_SWE["swe（全栈研发/调试/运维/安全 · 8）"]
        P_PLAN["planning（产品/交互/软硬架构/成本/验证 · 6）"]
        P_RES["research（取证/去重/综合/对抗核查 · 4）"]
        P_AI["data-ai（盲测校准题本/工作流门禁 · 2）"]
    end

    subgraph L2["Layer 2 · 双层四维纯文本记忆引擎"]
        MG[".lwk-kit/memory/global_pitfalls.jsonl<br/>跨项目通用避坑种子 GPIT-xxx"]
        ML[".lwk/memory/<br/>断点 HANDOFF · 决策 DEC · 本地坑 LPIT · 角色微调"]
        MG <-->|"只读继承 / lwk promote 脱敏回流"| ML
    end

    subgraph L1["Layer 1 · 零依赖核心协议与门禁（Python Stdlib）"]
        C1["Tier S/M/L 自动分级 · WorkOrder 冻结打包 · WorkReceipt 强校验（SHA256 / 越界拦截 / 异构盲审）"]
    end

    L4 --> L3 --> L2 --> L1
```

```mermaid
sequenceDiagram
    participant Lead as Lead 主控会话
    participant LWK as lwk CLI 内核
    participant Builder as Builder 唯一写入者
    participant Red as Challenger 异构红审

    Lead->>LWK: 1. open-task & pack (传入目标、角色、输入文件、允许写路径)
    LWK->>LWK: 冻结输入 SHA256 + 扫描 Global/Local 命中 DEC/PIT + 单源角色组装
    LWK-->>Lead: 生成沙箱 work_order.json + prompt.md + 执行器调用载荷
    Lead->>Builder: 2. 派发执行（共享沙箱或独立 Git Worktree）
    Builder-->>Lead: 3. 落盘产物 + 提交 receipt.json（含记忆核销与 candidatePitfalls[]）
    Lead->>Red: 4. 新建异构引擎洁净上下文盲审（forbidEngine 防止同源放水）
    Red-->>Lead: 返回结构化问题单与红审复验回执
    Lead->>LWK: 5. accept 强校验（核对磁盘真实 SHA256、白名单与核销项，新坑自动入 inbox）
    Lead->>LWK: 6. inbox approve 一键转正 LPIT（普适坑可 promote 晋升母仓 GPIT）
```

---

## 4. 端到端实战工作流（五步闭环）

以下演示在接入 `lwk` 的软件研发项目中完成一次 **Tier M** 模块重构与异构盲审：

```bash
# Step 1 · 评估档位并开启任务上下文
python -X utf8 .lwk-kit/bin/lwk.py tier --files 3 --cross-module
python -X utf8 .lwk-kit/bin/lwk.py open-task \
  --task T01 --title "重构鉴权中间件" --goal "统一返回 RFC7807 错误结构并补齐跨平台路径兼容" --tier M

# Step 2 · 锁定架构决策锚（后续涉及 src/auth/** 的工作包均会自动强制注入）
python -X utf8 .lwk-kit/bin/lwk.py decide \
  --title "统一鉴权错误格式" \
  --must "所有 401/403 响应必须返回 application/problem+json 结构" \
  --forbid "禁止直接返回裸字符串或透传底层异常栈" \
  --globs "src/auth/**" --tags "auth,error"

# Step 3 · 打包主笔工作单并导出 T3 delegate_task（或 CLI）调用载荷
python -X utf8 .lwk-kit/bin/lwk.py pack \
  --pkg auth-impl --role software-builder --engine claude \
  --goal "按契约实现 src/auth 中间件与跨平台路径解析单测" \
  --inputs "docs/auth_spec.md" --write-globs "src/auth/**,tests/auth/**"

python -X utf8 .lwk-kit/bin/lwk.py payload --pkg auth-impl --adapter t3 --model claude-opus-5-5

# Step 4 · 打包异构模型独立盲审单（显式禁止复用主笔引擎 claude，强制路由至 codex）
python -X utf8 .lwk-kit/bin/lwk.py pack \
  --pkg auth-audit --role security-reviewer --meta-role challenger \
  --engine codex --forbid-engine claude \
  --goal "独立审查 src/auth 越权绕过、路径穿越与异常泄露风险" \
  --inputs "docs/auth_spec.md"

# Step 5 · 强校验验收回执、审批一线新坑并结项
python -X utf8 .lwk-kit/bin/lwk.py accept --pkg auth-impl
python -X utf8 .lwk-kit/bin/lwk.py accept --pkg auth-audit
python -X utf8 .lwk-kit/bin/lwk.py inbox list
python -X utf8 .lwk-kit/bin/lwk.py inbox approve INB-001
python -X utf8 .lwk-kit/bin/lwk.py close-task --summary "鉴权模块实现与异构安全盲审全部通过"
```

---

## 5. 多执行器与内环批处理工作流联动

`lwk` 明确划分**外环跨引擎编排**与**内环确定性批处理**的职责边界，详见 [workflows/README.md](workflows/README.md)：

| 场景类型 | 推荐执行层 | 对应工具与模板 |
|---|---|---|
| **跨模型异构盲审、多轮架构取舍、Worktree 独立开发** | 外环编排层 | T3 Code `delegate_task`（事件驱动唤醒，禁轮询）或无头 CLI |
| **多源资料并行抽取 + POSIX 路径归一 + 时效硬闸 + 均衡反驳** | 内环批处理 | [workflows/parallel-extract.js](workflows/parallel-extract.js)（Claude）<br>[workflows/parallel-extract.py](workflows/parallel-extract.py)（Antigravity） |
| **数十至上百个模块/接口/需求条款的全分母分片穿透核查** | 内环批处理 | [workflows/matrix-audit.js](workflows/matrix-audit.js)（Claude 命名并发池）<br>[workflows/matrix-audit.py](workflows/matrix-audit.py)（Antigravity） |

---

## 6. 内置五大领域包与 24 个生产级专家矩阵

每个角色均采用统一的**五层生产级 SOP 解剖结构**（零空洞人设废话，融合开源最佳实践与高强度工程防呆红线）：
1. **扩展 YAML Frontmatter**：声明 `meta_role`、`t3_role`（精准映射 T3 `implementation / design / research / test / review / general`）、`model_tier`（`deep / balanced / fast` 自动映射 `opus / sonnet / haiku`）及最小工具权限（审查/取证类物理禁用 `Edit/MultiEdit` 防止原地改稿）；
2. **核心使命与不可妥协铁律（Critical Invariants）**：4～5 条 Fail-Closed 业务与工程硬边界（如未知不填零、硬限制前置一票否决、运行前预注册独立真值、无复现不改码）；
3. **标准四步执行工序（Sequential SOP）**：规定必经阶段与阶段产物，杜绝跳步盲写；
4. **反合理化与防偷懒拦截表（Anti-Rationalization）**：直接拦截模型高频偷懒借口并绑定强制阻断动作；
5. **岗位专属交付契约（Deliverable Contract）**：规定业务正文必填结构，与外层 `receipt.json` 强校验回执正交互补。

| 领域包 | 角色数 | 默认隔离 | 内置专家角色清单 | 典型适用项目 |
|---|:---:|---|---|---|
| **`core`**（必选底座） | 4 | `sandbox` / `shared` | `lead` · `builder` · `challenger` · `integrator` | 任何工程、脚本、文档治理与跨模型协作 |
| **`swe`**（软件研发） | 8 | `worktree` | `system-architect` · `software-builder` · `frontend-ui-specialist` · `backend-api-specialist` · `debugger-investigator` · `devops-infra-engineer` · `qa-tester` · `security-reviewer` | 全栈应用、API 服务、疑难排障、CI/CD 与安全红审 |
| **`planning`**（产品与系统工程） | 6 | `sandbox` | `product-planner` · `product-spec-owner` · `ux-interaction-designer` · `systems-architect` · `hardware-cost-analyst` · `verification-lead` | 产品取舍、PRD 规格契约、HMI 状态机、系统预算倒排、BOM 核算与 DVP&R 追溯 |
| **`research`**（深度调研取证） | 4 | `sandbox` | `source-collector` · `cross-verifier` · `evidence-synthesizer` · `adversarial-fact-checker` | 多源资料采集、同源转载去重、全景综述与对抗事实核验 |
| **`data-ai`**（评测与工作流） | 2 | `sandbox` / `worktree` | `eval-calibration-designer` · `workflow-prompt-engineer` | 黄金评测集/红审盲测题本构造、多 Agent 编排与门禁加固 |

预置跨项目通用避坑种子（`GPIT-001` ～ `GPIT-008`）详见 [memory/GLOBAL_PITFALLS.md](memory/GLOBAL_PITFALLS.md)。

---

## 7. CLI 全命令速查表

所有子命令均支持 `--workspace <路径>` 指定目标仓库，支持 `--json` 输出机器可读 JSON：

| 子命令 | 核心参数 | 说明 |
|---|---|---|
| `bootstrap` | `--target --packs --adapters --name` | 初始化或幂等刷新目标工作区的 `.lwk/`、角色最小权限投射与 `AGENTS.md` 托管段 |
| `roles` | `[--pack --role --json]` | 查询母仓五大领域包 24 个专家角色的触发边界、工具策略与推荐模型档位 |
| `tier` | `--files --sources --cross-module --requires-authority --new-arch` | 根据客观指标给出 Tier S / M / L 定级与推荐编排路径 |
| `status` | `[--json]` | 查看当前在途任务、已派/已收工作包、待审 Inbox 数量与“三次命中转硬闸”提醒 |
| `handoff` | `[--json]` | 刷新并打印精简在途断点交接单（`.lwk/HANDOFF.md`） |
| `open-task` | `--task --title --goal --tier [--authority]` | 开启在途任务并创建 `.lwk/tasks/<task>.md` 台账 |
| `close-task` | `[--summary]` | 结项当前在途任务并归档至历史状态 |
| `decide` | `--title --must [--forbid --globs --tags --by]` | 登记一条项目级决策与不变量锚（`DEC-xxx`） |
| `pitfall-add` | `--title --symptom --action --verify [--roles --triggers --globs]` | 直接新增一条项目私有踩坑记录（`LPIT-xxx`） |
| `pitfall-mark` | `<ID> --status active\|automated\|deprecated` | 更新避坑卡生命周期状态（如转为自动化脚本后移出提示词池） |
| `recall` | `--query [--role --meta-role --paths --pin]` | 预览针对指定任务描述与路径的双层记忆召回结果 |
| `pack` | `--pkg --goal [--role --engine --forbid-engine --inputs --write-globs]` | 冻结输入哈希、召回记忆、单源组装提示词并生成沙箱 `work_order.json` |
| `payload` | `--pkg --adapter t3\|cli [--provider --model]` | 导出可直接用于 T3 `delegate_task` 或命令行调用的标准化参数 |
| `accept` | `--pkg [--receipt --land <目标目录>]` | 严格校验交件回执、累加命中计数、收集新候选坑并可选原子落位交付物 |
| `inbox` | `list` / `approve <INB-ID>` / `reject <INB-ID>` | 查看或一键审批执行期回流的候选避坑与候选决策 |
| `promote` | `<LPIT-ID> [--keep-paths]` | 将验证有效的项目私有坑脱敏晋升至 `.lwk-kit` 母仓全局库（`GPIT-xxx`） |
| `sync-views` | `[--include-kit]` | 重新从 `.jsonl` 真源渲染全部 Markdown 可读视图 |
| `schema` | `--kind receipt` | 导出标准交件回执 JSON Schema（可直接传给 `outputSchema`） |

---

## 8. 仓库目录结构与开发自检

完整文件导航见 [MAP.md](MAP.md)。修改母仓源码或领域包后，在母仓根目录运行以下命令完成静态编译与端到端回归测试（含真实临时 Git Submodule & Subtree 挂载演练）：

```bash
python -X utf8 -m py_compile bin/lwk.py lwk/__init__.py lwk/schema.py lwk/memory.py lwk/packer.py lwk/adapters.py lwk/cli.py tests/test_lwk_suite.py
python -X utf8 -m unittest discover -s tests -v
```
