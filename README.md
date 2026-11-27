# Lead-Worker Kit (`lwk`) v1.0

> **领域无关 · 执行器无关 · 双层四维记忆与避坑闭环 · Git Submodule / Subtree 一键挂载套件**

`lead-worker-kit` 是一套纯 Python 3.8+ 标准库实现（**零第三方 pip 依赖、零二进制 `.db` 缓存文件**）的多 Agent 工程编排底座。它将经过实战检验的 **「三档任务分级 + 唯一写入隔离 + 跨模型异构盲审 + 双层记忆与踩坑自动闭环」** 封装为可插拔套件，3 秒即可挂载到软件研发、产品策划、深度调研等任意新工作区，并无缝适配 **T3 Code（MCP 跨引擎调度）**、**Claude / Antigravity 动态 Workflow** 及 **纯命令行无头模式**。

---

## 1. 为什么采用 `.lwk-kit/` + `.lwk/` 分离架构？

业务工作区通过 `git submodule` 或 `git subtree` 将本仓库挂载为 `.lwk-kit/` 后，形成严格的**只读套件层 vs 读写状态层**分离：

```text
<任意业务工作区>/
├── .lwk-kit/                 # [只读套件层] 锁死精确 Git SHA，日常任务绝不改写（零脏子模块烦恼）
│   ├── bin/lwk.py            # 统一命令行入口
│   ├── lwk/                  # 核心协议、无索引多维扫描器、单源打包器、多端适配器
│   ├── packs/                # 四大可插拔领域包 (core / swe / planning / research)
│   ├── workflows/            # 标准化批处理流水线模板 (JS Workflow & Python run_workflow)
│   └── memory/               # 跨项目通用避坑库 (global_pitfalls.jsonl + GLOBAL_PITFALLS.md)
├── .lwk/                     # [项目私有层] 随业务仓自身 Git 提交管理，100% 纯文本 JSONL + MD
│   ├── config.json           # 本项目启用的 packs 与 adapters
│   ├── state.json            # 在途任务与工作包状态机（含全局坑在本项目的命中计数叠加层）
│   ├── HANDOFF.md            # 自动渲染的 <=100 行断点交接单（换模型/压缩上下文秒级接班）
│   ├── inbox.jsonl           # Worker / 红审随回执自动上报的新坑与新决策候选收件箱
│   ├── memory/               # decisions.jsonl (DEC-xxx) / pitfalls.jsonl (LPIT-xxx) / roles/*.md
│   └── sandboxes/<task>/<p>/ # 共享检出模式下的隔离沙箱（含 work_order.json / prompt.md / receipt.json）
├── AGENTS.md / CLAUDE.md     # 由 bootstrap 幂等维护协议托管段（完整保留项目原有自定义段落）
└── .agents/ & .claude/       # 自动投射启用包的角色定义与 lwk-dispatch 调度技能
```

---

## 2. 三步挂载到任意新工作区（快速上手）

### 方式 A：Git Submodule 挂载（推荐多项目共享演进）

```powershell
# 1. 在目标业务仓挂载子模块（若从本机磁盘路径克隆，加 -c protocol.file.allow=always）
git -C D:\my-project -c protocol.file.allow=always submodule add F:/lead-worker-kit .lwk-kit

# 2. 一键初始化（任选领域包：core / swe / planning / research；任选适配器：t3 / claude / codex / antigravity / cli）
python -X utf8 D:\my-project\.lwk-kit\bin\lwk.py bootstrap --target D:\my-project --packs core,swe --adapters t3,claude,codex
```

### 方式 B：Git Subtree 挂载（单仓自包含，克隆免 `--recurse-submodules`）

```powershell
git -C D:\my-project subtree add --prefix=.lwk-kit F:/lead-worker-kit master --squash
python -X utf8 D:\my-project\.lwk-kit\bin\lwk.py bootstrap --target D:\my-project --packs core,planning,research --adapters t3,claude,codex
```

---

## 3. 核心工作流与 CLI 速查表

在挂载后的业务工作区根目录运行 `python -X utf8 .lwk-kit/bin/lwk.py <命令>`：

| 阶段 | 命令示例 | 作用说明 |
|---|---|---|
| **1. 复杂度定级** | `tier --files 4 --sources 3 --requires-authority` | 自动判定 **Tier S（直做）/ Tier M（单包+点审）/ Tier L（多包双层战役）** |
| **2. 开启在途任务** | `open-task --task T01 --title "接口重构" --goal "..." --tier M` | 建立在途上下文、生成任务台账并刷新 `.lwk/HANDOFF.md` |
| **3. 锁定决策锚** | `decide --title "统一返回码" --must "错误一律返回 RFC7807" --globs "src/api/**"` | 写入 `DEC-001`，后续命中 `src/api/**` 的工作包**强制自动注入** |
| **4. 组装工作包** | `pack --pkg impl-api --role software-builder --engine claude --goal "..." --inputs "docs/spec.md" --write-globs "src/api/**"` | 冻结输入 SHA256、扫描注入 Global+Local 命中的 `DEC/PIT`、对原生 Claude 角色自动省去正文重贴 |
| **5. 导出执行载荷** | `payload --pkg impl-api --adapter t3 --model claude-opus-5-5` | 导出可直接传给 T3 `delegate_task` 或命令行 CLI 的标准调用载荷 |
| **6. 异构独立盲审** | `pack --pkg red-audit --role security-reviewer --meta-role challenger --engine codex --forbid-engine claude --goal "..."` | 强制异构模型盲审（若回执使用了被禁用的主笔同一引擎将被直接拒收） |
| **7. 验收与落位** | `accept --pkg impl-api [--land src/api]` | 校验磁盘真实 SHA256、白名单边界与每条 `DEC/PIT` 核销说明；自动把新坑收入 `inbox.jsonl` |
| **8. 审批与跨仓晋升** | `inbox list` → `inbox approve INB-001` → `promote LPIT-001` | 一键将一线踩坑转正为本地 `LPIT`，普适经验脱敏晋升至母仓 `GPIT` 供所有工作区复用 |
| **9. 断点交接与结项** | `handoff` / `close-task --summary "全量单测通过"` | 随时输出 `<=100` 行断点简报，结项归档历史状态 |

---

## 4. 母仓自检命令

```powershell
python -X utf8 -m py_compile bin/lwk.py lwk/__init__.py lwk/schema.py lwk/memory.py lwk/packer.py lwk/adapters.py lwk/cli.py tests/test_lwk_suite.py
python -X utf8 -m unittest discover -s tests -v
```
