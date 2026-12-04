# Lead-Worker Kit（lwk）

LWK 是给“一个 Lead 带多个 worker 干活”的 git 工作区用的套件。这类工作区有几件事每次都要做：工作区怎么建，活怎么拆、派出去、收回来核验，做过的决定和踩过的坑怎么记住、下次怎么用上。LWK 把它们做成统一的规程和命令。领域无关、执行器无关，Python 3.9 及以上，只用标准库。

## 现状与路线

`v2` 分支在开发 v2，`main` 保留 v1。做 v2 是因为 v1 在实际使用里暴露了三个问题：记忆与踩坑功能没有被有效用起来，派单时不注入、收件时不回收；套件和单个项目耦合得紧，换一个项目就要改套件；单文件的状态随派单不断膨胀。v2 分五个阶段：

| 阶段 | 做什么 | 状态 |
|---|---|---|
| 1 搭框架 | 建工作区、同步受管文件、自检；一键接入脚本；入库与忽略口径 | 已完成 |
| 2 重做存储 | 记忆一卡一文件并带阶段与范围；派单记录按包归档，去掉单文件状态；补“被取代”“已放弃”状态；收件防重 | 未开始 |
| 3 闭合记忆 | 收件带出候选；候选分桶与批量裁定；常驻协议与阶段坑卡分离；召回先按阶段再词面 | 未开始 |
| 4 补约束 | 输入限在工作区内、写入保护名单、异构执行器按宿主目标核验、未声明写入检测 | 未开始 |
| 5 迁移 | 把 v1 工作区迁到 v2 | 未开始 |

**现在能用的**：`init`、`sync`、`doctor`、`version` 四个命令，以及一键接入脚本。派单、收件与记忆引擎在阶段 2–3 移植；在那之前，不要按 v1 的用法运行 `pack`、`accept`、`inbox`。

## 两个仓库

LWK 涉及两个各自独立的 git 仓库，互不包含：

| | 套件仓库（本仓库） | 工作区仓库 |
|---|---|---|
| 角色 | 产品：通用件 | 用套件干活的地方 |
| 放什么 | 引擎与命令行、初始化与同步脚本、模板、调度技能、跨项目通用坑库、测试与文档 | 协作规范、技能、项目内容、项目记忆（决策卡与踩坑卡）、候选池、派单记录、任务档案、项目地图 |
| 不放什么 | 任何项目的记忆、状态、记录 | 套件代码本身（以子模块引用）、运行态 |

工作区通过 git 子模块 `lwk_v2/` 引用本仓库，子模块指针就是套件版本。工作区里由套件生成并维护的内容叫**受管文件**：AGENTS.md 的 LWK 托管段、CLAUDE.md、`.gitignore` 受管块、`lwk-dispatch` 技能、`.claude/skills` 链接。受管文件由 `lwk sync` 刷新，不要手改。其中 `lwk-dispatch` 技能是派单与执行的规程：Lead 怎样派，worker 怎样执行与交件，记忆怎样随派单带出去、随交件带回来。

## 快速开始

一条脚本 `docs/setup.py` 覆盖三种场景。不用先 clone 套件仓库：脚本从远端取来直接执行。

**取脚本并执行**（按平台选一条，把 `<目标目录>` 换成你的路径）：

```bash
# Linux / macOS，套件在支持 git archive --remote 的托管端（如 GitLab）
python3 <(git archive --remote=<套件仓库地址> v2 docs/setup.py | tar -x -O) <目标目录>

# Linux / macOS / Windows Git Bash，套件在 GitHub
curl -fsSL https://raw.githubusercontent.com/xiaoaf45/lead-worker-kit/v2/docs/setup.py | python3 - <目标目录>
#   Windows Git Bash：把 python3 - 换成 python -X utf8 -

# Windows PowerShell / cmd
python -X utf8 -c "import urllib.request as u;exec(u.urlopen('https://raw.githubusercontent.com/xiaoaf45/lead-worker-kit/v2/docs/setup.py').read())" <目标目录>
```

**`<目标目录>` 怎么写，决定脚本做什么：**

| 你想要 | 怎么写 | 脚本做什么 |
|---|---|---|
| 新建一个空工作区 | 填一个不存在或为空的目录 | `git init`、挂套件子模块、生成受管文件与目录骨架、自检、建初始化提交 |
| 把套件接进已有项目 | 填项目根目录 | 挂子模块、生成受管文件、自检；不自动提交，给出一行建议的 `git add` |
| 克隆一个已有的工作区 | `<目标目录> --workspace-repo <工作区地址>`，可加 `--workspace-branch <分支>` | `git clone`、检出子模块、恢复受管文件、自检 |

常用参数：`--kit-url <地址>`（套件在内部镜像时替换）、`--kit-ref <分支或标签>`（缺省 `v2`）、`--name`、`--profile`、`--no-commit`。`git archive` 的分支只决定脚本版本，工作区跟踪的套件分支由 `--kit-ref` 决定。

**克隆已有工作区的另一条路**（不走脚本）：

```bash
git clone <工作区地址> <工作区目录> && cd <工作区目录>
git submodule update --init
python -X utf8 lwk_v2/bin/lwk.py sync
```

**不用脚本、手工新建：**

```bash
mkdir <工作区目录> && cd <工作区目录>
git init -b main
git submodule add -b v2 https://github.com/xiaoaf45/lead-worker-kit.git lwk_v2
python -X utf8 lwk_v2/bin/lwk.py init
```

Windows 上注意三点：命令名是 `python -X utf8`，没有 `python3`；进程替换 `<(...)` 对原生 Windows Python 不可用；PowerShell 5.1 与 cmd 不要在两条原生命令之间用管道传脚本（`irm | python`、`curl.exe | python` 都会把中文换成问号或直接语法错），脚本检测到这种损坏会在动盘之前报错（看到 `SyntaxError` 也是同一个原因）。Git Bash 里可以用 `curl … | python -X utf8 - <目标目录>`。

## 日常命令

命令前缀 `python -X utf8 lwk_v2/bin/lwk.py`，在工作区根目录运行；macOS / Linux 把 `python` 写成 `python3`。全部命令支持 `--json`。

| 命令 | 作用 |
|---|---|
| `init` | 初始化工作区：`git init`、挂套件子模块、写 `.lwk/config.json`，然后执行 `sync`。可重复运行 |
| `sync` | 按当前套件版本刷新受管文件与技能链接。幂等，再次运行不改任何内容 |
| `doctor` | 自检。失败项让命令以非零退出，提醒项不影响 |
| `version` | 输出版本 |

`doctor` 核对四类事：

1. 套件子模块已检出、没有未提交的修改、没有被 `.gitignore` 忽略（多出的未跟踪文件只提醒）；套件的提交均已推送、当前分支不落后上游（有遗漏时提醒）。
2. `.claude/skills` 是指向 `.agents/skills` 的链接。
3. 受管文件（AGENTS.md 的 LWK 托管段、CLAUDE.md、.gitignore 受管块、lwk-dispatch 技能）与套件一致。
4. 没有“该忽略却被跟踪”的文件；必备文件已提交；任务档案已登记到 MAP.md。

**更新套件**（套件远端有新提交，本工作区只是取用）：

```bash
git submodule update --remote lwk_v2
python -X utf8 lwk_v2/bin/lwk.py sync
```

然后把子模块指针和变动的受管文件一并提交。要改套件，见下一节。

## 发现套件问题就修

套件不是只读的。Lead 在工作区里发现套件的缺陷、缺口或说明与实际不符，当场在工作区的子模块里修复，不在工作区里打补丁绕过去。修在套件里，所有工作区一起受益。规程随 `lwk sync` 写进各工作区 `AGENTS.md` 的 LWK 托管段，步骤：

```bash
# 1. 切到套件分支并取最新。子模块平时停在游离 HEAD 上，本地分支可能落后很多
git -C lwk_v2 switch v2 && git -C lwk_v2 pull --ff-only

# 2. 在 lwk_v2/ 里修：补测试，更新 CHANGELOG.md，验证
cd lwk_v2
python -X utf8 -m py_compile <改动的文件>
python -X utf8 -m unittest discover -s tests
cd ..

# 3. 在套件仓库提交。推送前先经用户确认：报上提交号与摘要，同意后再 push
git -C lwk_v2 commit -am "fix: <摘要>"
git -C lwk_v2 push origin v2

# 4. 回到工作区收尾：刷新受管文件，自检，把子模块指针与受管文件一并提交
python -X utf8 lwk_v2/bin/lwk.py sync
python -X utf8 lwk_v2/bin/lwk.py doctor
git add lwk_v2 <变动的受管文件>
git commit -m "chore: 套件子模块移到 <提交号>（<摘要>）"
```

两步不能省：第 1 步不取最新，会改在过时的版本上；第 3 步不推送，工作区的子模块指针就指向远端没有的提交，别人克隆不了。用户尚未确认推送时，提交留在本地并如实报告，在推送完成前不要把工作区推送到远端。`doctor` 会提醒这些情况：套件有未提交的修改判失败，有未推送的提交或分支落后上游则提醒。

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

**套件仓库，入库：** `bin/` `lwk/` `templates/` `docs/` `memory/` `packs/` `workflows/` `tests/`，以及 `README.md` `MAP.md` `CHANGELOG.md` `VERSION` `AGENTS.md` `CLAUDE.md` `.gitignore` `.gitattributes`。

**套件仓库，忽略：** `.lwk/`（套件仓库里禁止出现运行态）、`tmp/` `tests/.work/`、`__pycache__/` `*.pyc` `.pytest_cache/`、`dist/` `build/`。

工作区的忽略规则分两段：基础段归工作区所有，可自行增删；受管段由 `lwk sync` 维护，来自 `lwk/policy.py`，那里是口径的唯一真源。

**换行规则**：换行转换会改变文件字节与哈希，LWK 生成的文件一律不做转换，规则写在 `.gitattributes` 里，有两种写法，由同一条规则决定：

| 场景 | 写法 | 覆盖范围 |
|---|---|---|
| 凭空新建（工作区里只有 LWK 自己建的东西） | `* -text` | 全仓库 |
| 接入已有项目 | 只列出 LWK 生成的文件（`.lwk/config.json`、`lwk-dispatch` 技能目录） | 仅这些文件 |

接入已有项目时不能套用全仓库规则：Windows 上开着 `core.autocrlf=true` 的项目，原有的 CRLF 文件会在时间戳变化后显示为“已修改”，下次提交会把整个文件的行尾改掉。项目已有 `.gitattributes` 时原样保留，LWK 不碰。

## 仓库结构

```
bin/lwk.py       命令入口
docs/setup.py    一键接入脚本：从远端取来执行，建伞仓库、挂子模块、初始化并自检
lwk/
  policy.py      入库与忽略口径（唯一真源）：忽略项、目录骨架、必备文件、换行规则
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
- 套件在工作区里就地修复：Lead 发现套件问题，在该工作区的子模块里修、验证、提交；推送前经用户确认；再提交工作区的子模块指针。子模块里只放套件自己的改动。
- 套件所在的工作区优先：命令以绝对路径从别处调用时，定位到套件所在的工作区，而不是当前目录所在的工作区。要指向别的工作区，显式传 `--workspace`。
- 不改动其他版本的工作区：`.lwk/config.json` 的 `schemaVersion` 不是 2 时，`init` 与 `sync` 在动盘之前直接拒绝。
- 写文件先落临时文件再改名，改名遇占用则退避重试；内容不变不写。
- 不改变项目原有的换行处理：全仓库不做换行转换只用于凭空新建的仓库；接入已有项目时只约束 LWK 生成的文件。
- 技能只在 `.agents/skills` 维护。ZCode 直接读取该目录；`.claude/skills` 是给 Claude Code 用的链接。

## 开发

```bash
python -X utf8 -m py_compile bin/lwk.py lwk/__init__.py lwk/policy.py lwk/render.py lwk/install.py lwk/cli.py docs/setup.py tests/test_install.py tests/test_setup.py
python -X utf8 -m unittest discover -s tests -v
```

测试在临时目录里建工作区，不触碰真实仓库。在工作区的子模块里修复套件时，上面的命令在子模块目录下运行。
