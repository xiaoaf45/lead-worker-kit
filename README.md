# Lead-Worker Kit（lwk）v2

领域无关、执行器无关的多 Agent 派单与记忆闭环套件。Python 3.9 及以上，只用标准库。

> 当前状态：`v2` 分支处于框架阶段，可用的命令是 `init`、`sync`、`doctor`。派单、收件与记忆引擎按新设计移植中。v1 的完整实现保留在 `main`。

## 两个仓库

LWK 涉及两个各自独立的 git 仓库，互不包含：

| | 套件仓库（本仓库） | 工作区仓库 |
|---|---|---|
| 角色 | 产品：通用件 | 用套件干活的地方 |
| 放什么 | 引擎与命令行、初始化与同步脚本、模板、调度技能、跨项目通用坑库、测试与文档 | 协作规范、技能、项目内容、项目记忆（决策卡与踩坑卡）、候选池、派单记录、任务档案、项目地图 |
| 不放什么 | 任何项目的记忆、状态、记录 | 套件代码本身（以子模块引用）、运行态 |

工作区通过 git 子模块引用本仓库，子模块指针就是套件版本。

## 快速开始

```bash
# 新建工作区：一条命令完成 git init、挂子模块、写配置与受管文件
git clone -b v2 https://github.com/xiaoaf45/lead-worker-kit.git
python -X utf8 lead-worker-kit/bin/lwk.py init --target <工作区目录> \
  --kit-url https://github.com/xiaoaf45/lead-worker-kit.git

# 或者分步做
mkdir <工作区目录> && cd <工作区目录>
git init -b main
git submodule add -b v2 https://github.com/xiaoaf45/lead-worker-kit.git lwk_v2
python -X utf8 lwk_v2/bin/lwk.py init

# 克隆已有工作区后：恢复技能链接与受管文件
git submodule update --init
python -X utf8 lwk_v2/bin/lwk.py sync

# 更新套件：先移子模块指针，再刷新受管文件，然后一并提交
git submodule update --remote lwk_v2
python -X utf8 lwk_v2/bin/lwk.py sync
```

命令前缀 `python -X utf8 lwk_v2/bin/lwk.py` 在工作区根目录运行；全部命令支持 `--json`。

| 命令 | 作用 |
|---|---|
| `init` | 初始化工作区：`git init`、挂套件子模块、写 `.lwk/config.json`，然后执行 `sync`。可重复运行 |
| `sync` | 按当前套件版本刷新受管文件与技能链接。幂等，再次运行不改任何内容 |
| `doctor` | 自检。失败项让命令以非零退出，提醒项不影响 |
| `version` | 输出版本 |

`doctor` 核对四类事：

1. 套件子模块已检出、工作区干净、没有被 `.gitignore` 忽略。
2. `.claude/skills` 是指向 `.agents/skills` 的链接。
3. 受管文件（AGENTS.md 的 LWK 托管段、CLAUDE.md、.gitignore 受管块、lwk-dispatch 技能）与套件一致。
4. 没有“该忽略却被跟踪”的文件；必备文件已提交；任务档案已登记到 MAP.md。

## 入库与忽略

归类标准：入库的是人的决定（规范、技能、记忆卡）、只增不改的证据（派单记录）和重建所需的配置；忽略的是每条命令都会改写的、能重建的、体积大的过程文件。

**工作区仓库，入库：**

| 路径 | 说明 |
|---|---|
| `AGENTS.md` `CLAUDE.md` `MAP.md` `.gitignore` `.gitattributes` `.gitmodules` | 协作规范与仓库设置 |
| `lwk_v2/` | 套件子模块（只记录指针） |
| `.agents/skills/**` | 技能唯一维护源 |
| `.lwk/config.json` | 配置 |
| `.lwk/memory/**` `.lwk/inbox.jsonl` `.lwk/records/**` | 项目记忆、候选池、派单记录（引擎接入后写入） |
| `doc/**` `task/**` `harness/**` 及项目目录 | 文档、任务档案、工具、项目内容 |

**工作区仓库，忽略：**

| 路径 | 原因 |
|---|---|
| `.lwk/sandboxes/` | 过程文件：提示词模板、worker 草稿 |
| `.lwk/views/` | 派生视图：交接单与台账，每条命令重写 |
| `.lwk/cache/` `.lwk/writer.lock` `.lwk/config.local.json` | 缓存、锁、本机覆盖配置 |
| `.claude/skills` | 指向 `.agents/skills` 的链接 |
| `tmp/` `**/harness/tmp/` | 临时文件 |
| `__pycache__/` `*.pyc` `.zcode/workflow-runs/` `.zcode/workflow-drafts/` 等 | 缓存与宿主运行时 |

**套件仓库，入库：** `bin/` `lwk/` `templates/` `memory/` `packs/` `workflows/` `tests/`，以及 `README.md` `MAP.md` `CHANGELOG.md` `VERSION` `AGENTS.md` `CLAUDE.md` `.gitignore` `.gitattributes`。

**套件仓库，忽略：** `.lwk/`（套件仓库里禁止出现运行态）、`tmp/` `tests/.work/`、`__pycache__/` `*.pyc` `.pytest_cache/`、`dist/` `build/`。

工作区的忽略规则分两段：基础段归工作区所有，可自行增删；受管段由 `lwk sync` 维护，来自 `lwk/policy.py`，那里是口径的唯一真源。

## 仓库结构

```
bin/lwk.py       命令入口
lwk/
  policy.py      入库与忽略口径（唯一真源）
  render.py      模板渲染
  install.py     init / sync / doctor
  cli.py         命令行
templates/       工作区模板：协作规范通用段、LWK 托管段、CLAUDE.md、MAP.md、配置、调度技能
memory/          跨项目通用坑库（v1 格式，待迁移为一卡一文件）
packs/ workflows/  v1 的可选角色包与批处理模板（去留待定，v2 引擎尚未使用）
tests/           测试
```

## 设计约束

- 不写项目专属的路径、词汇或模型名；项目约定一律由工作区 `AGENTS.md` 的「项目派单约定」承载。
- 套件目录对工作区只读：不在子模块里写任何文件；要改套件，在本仓库改并提交，再更新子模块指针。
- 套件所在的工作区优先：命令以绝对路径从别处调用时，定位到套件所在的工作区，而不是当前目录所在的工作区。要指向别的工作区，显式传 `--workspace`。
- 不改动其他版本的工作区：`.lwk/config.json` 的 `schemaVersion` 不是 2 时，`init` 与 `sync` 在动盘之前直接拒绝。
- 写文件先落临时文件再改名，改名遇占用则退避重试；内容不变不写。
- 技能只在 `.agents/skills` 维护。ZCode 直接读取该目录；`.claude/skills` 是给 Claude Code 用的链接。

## 开发

```bash
python -X utf8 -m py_compile bin/lwk.py lwk/__init__.py lwk/policy.py lwk/render.py lwk/install.py lwk/cli.py tests/test_install.py
python -X utf8 -m unittest discover -s tests -v
```

测试在临时目录里建工作区，不触碰真实仓库。
