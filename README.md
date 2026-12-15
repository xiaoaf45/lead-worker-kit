# Lead-Worker Kit（lwk）

LWK 是给“一个 Lead 带多个 worker 干活”的 git 工作区用的套件。这类工作区有几件事每次都要做：工作区怎么建，活怎么拆、派出去、收回来核验，做过的决定和踩过的坑怎么记住、下次怎么用上。LWK 把它们做成统一的规程和命令。领域无关、执行器无关，Python 3.9 及以上，只用标准库。

## 现状与路线

`v2` 分支在开发 v2，`main` 保留 v1。做 v2 是因为 v1 在实际使用里暴露了三个问题：记忆与踩坑功能没有被有效用起来，派单时不注入、收件时不回收；套件和单个项目耦合得紧，换一个项目就要改套件；单文件的状态随派单不断膨胀。v2 分五个阶段：

| 阶段 | 做什么 | 状态 |
|---|---|---|
| 1 搭框架 | 建工作区、同步受管文件、自检；一键接入脚本；入库与忽略口径 | 已完成 |
| 2 重做存储 | 记忆一卡一文件并带阶段与范围；派单记录按包归档，去掉单文件状态；补“被取代”“已放弃”状态；收件防重 | 已完成 |
| 3 闭合记忆 | 派单时注入、收件时核销；收件带出候选；候选分桶与批量裁定 | 主体已接入（pkg 注入／核销／候选入池可用；候选分桶与批量裁定待做） |
| 4 补约束 | 输入限在工作区内、写入保护名单、异构执行器按宿主目标核验、未声明写入检测 | 主体已接入（`pkg create` 校验输入在工作区内，写入白名单由 hook 与 `pkg check` 把关；异构执行器按宿主目标核验待做） |
| 5 迁移 | 把 v1 工作区迁到 v2 | 未开始 |

**现在能用的**：`init`、`sync`、`doctor`、`version`、`mode`（prototype 原型探索／production 严审交付），`memory` 命令组（见「记忆」），`pkg`／`status`／`inbox` 派单闭环（见「派单与验收」），`adapter`／`hook` 多宿主接入（见「多宿主接入与 Hook」与 [docs/ADAPTER_GUIDE.md](docs/ADAPTER_GUIDE.md)），一键接入脚本，全局安装（`minimal`／`workspace` 双 profile），以及 Antigravity 插件。

## 两个仓库

LWK 涉及两个各自独立的 git 仓库，互不包含：

| | 套件仓库（本仓库） | 工作区仓库 |
|---|---|---|
| 角色 | 产品：通用件 | 用套件干活的地方 |
| 放什么 | 引擎与命令行、初始化与同步脚本、模板、调度技能、跨项目通用坑库、测试与文档 | 协作规范、技能、项目内容、项目记忆（决策卡与踩坑卡）、候选池、派单记录、任务档案、项目地图 |
| 不放什么 | 任何项目的记忆、状态、记录 | 套件代码本身（以子模块引用）、运行态 |

工作区通过 git 子模块 `lwk_v2/` 引用本仓库，子模块指针就是套件版本；也可以不挂子模块，把套件全局安装成 `lwk` 命令（配置里 `installMode` 为 `global`），工作区里只留 LWK 生成的文件。工作区里由套件生成并维护的内容叫**受管文件**：AGENTS.md 的 LWK 托管段、CLAUDE.md、`.gitignore` 受管块、`lwk-dispatch` 技能、`.claude/skills` 链接；启用了宿主 hook 时，还有工作区里的 hook 配置文件。受管文件由 `lwk sync` 刷新，不要手改。其中 `lwk-dispatch` 技能是派单与执行的规程：Lead 怎样派，worker 怎样执行与交件，记忆怎样随派单带出去、随交件带回来。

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

常用参数：`--kit-url <地址>`（套件在内部镜像时替换）、`--kit-ref <分支或标签>`（缺省 `v2`）、`--name`、`--profile minimal|workspace`（缺省 workspace）、`--mode global|submodule`（缺省 submodule；global 要求 `lwk` 已在 PATH）、`--harness <宿主列表>`、`--enable-hooks`、`--no-commit`。`git archive` 的分支只决定脚本版本，工作区跟踪的套件分支由 `--kit-ref` 决定。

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

**全局安装（不建子模块，接入已有项目零侵入）：**

套件还没有发布到 PyPI，发布之前从套件检出安装；发布之后把 `<套件目录>` 换成 `lead-worker-kit` 即可：

```bash
pipx install <套件目录>             # 或 uv tool install <套件目录>
lwk init --mode global --profile minimal --target <已有项目目录>
# minimal 零目录、不强制 MAP.md；要完整伞仓库骨架用 --profile workspace（generic 是它的别名）
```

`pip install`（可编辑与非可编辑）、`pipx`、`uv tool` 四种装法都实机验证过：非可编辑安装时运行资产落在 Python 环境的 `share/lead-worker-kit/`，可编辑安装（`pip install -e`，适合开发套件本身）直接用检出里的。

**Antigravity 插件（技能与四角色，不含 Hook）：**

`integrations/antigravity-plugin/` 打包了 `lwk-dispatch` 技能与 lead／builder／challenger／integrator 四个角色（与套件模板逐字同步，单测锁定）。按其 README 两步安装；Hook 不进插件——按项目级原则（DEC-007）由 `lwk sync` 写到各工作区的 `.agents/hooks.json`。

Windows 上注意三点：命令名是 `python -X utf8`，没有 `python3`；进程替换 `<(...)` 对原生 Windows Python 不可用；PowerShell 5.1 与 cmd 不要在两条原生命令之间用管道传脚本（`irm | python`、`curl.exe | python` 都会把中文换成问号或直接语法错），脚本检测到这种损坏会在动盘之前报错（看到 `SyntaxError` 也是同一个原因）。Git Bash 里可以用 `curl … | python -X utf8 - <目标目录>`。

## 日常命令

命令前缀 `python -X utf8 lwk_v2/bin/lwk.py`，在工作区根目录运行；macOS / Linux 把 `python` 写成 `python3`。全部命令支持 `--json`。在套件检出目录里，`python -m lwk` 等价于安装出来的 `lwk` 命令。

受管文件里写的命令跟着安装方式走：套件作为子模块时是上面的 `python -X utf8 …`；`.lwk/config.json` 的 `installMode` 为 `global` 时是 `lwk`。旧配置没写 `installMode`：记了套件子模块的按子模块方式算，否则按全局安装算。不带 `--workspace` 时，安装出来的 `lwk` 按当前目录向上找工作区，找不到再退回套件所在的工作区；直接运行 `bin/lwk.py` 时反过来（原因见「设计约束」）；套件目录是经由链接（符号链接或目录联接）挂进工作区的，算链接所在的那个工作区。

| 命令 | 作用 |
|---|---|
| `init` | 初始化工作区：`git init`、挂套件子模块、写 `.lwk/config.json`，然后执行 `sync`。可重复运行。`--workflow-mode prototype\|production` 可在初始化时直接定工作模式 |
| `sync` | 按当前套件版本刷新受管文件与技能链接。幂等，再次运行不改任何内容 |
| `doctor` | 自检。失败项让命令以非零退出，提醒项不影响 |
| `version` | 输出版本 |
| `mode [prototype\|production]` | 查看当前工作模式，或切换工作模式（切换后运行 `sync` 刷新受管文件）。缺省 `production` |
| `memory` | 项目记忆：`add`、`list`、`show`、`edit`、`retire`、`recall`、`review`，见「记忆」 |
| `adapter` | 宿主适配器：`list`、`show <名>`、`enable <名>`、`disable <名>`。启用／停用后运行 `sync` |
| `hook` | 宿主 hook 入口：`hook <宿主> <事件> [--dry-run] [--input-file <文件>]`。非 LWK 工作区一律静默放行 |
| `pkg` | 派单与验收：`create`（冻结输入、注入记忆、生成派发卡与回执模板）、`event`、`activate`、`check`（越界／回执／记忆核销／盲审声明／候选入池等核查）、`accept`、`reject`、`abandon`、`supersede`、`list`、`show` |
| `inbox` | 候选池：`list`、`adopt <编号> [--kind pitfall|decision]` 当场入库、`dismiss <编号> --reason` |
| `status` | 看板：当前工作模式、任务包各状态计数、当前激活包、候选池待裁定数、记忆健康摘要 |

`doctor` 核对六类事：

1. 套件：全局安装模式下只报版本；子模块方式下已检出、没有未提交的修改、没有被 `.gitignore` 忽略（多出的未跟踪文件只提醒），提交均已推送、当前分支不落后上游（有遗漏时提醒）。
2. 启用 claude-code 时，`.claude/skills` 是指向 `.agents/skills` 的链接。
3. 受管文件（AGENTS.md 的 LWK 托管段、CLAUDE.md、.gitignore 受管块、lwk-dispatch 技能）与套件一致。
4. 启用了宿主 hook 时，工作区里的 hook 配置与套件生成的一致（只比对 LWK 自己的条目，用户自己加的条目与顺序不参与）。
5. 没有“该忽略却被跟踪”的文件；必备文件已提交；目录骨架齐全；任务档案已登记到 MAP.md（minimal 骨架不强制 MAP.md）。
6. 记忆卡读得出，编号与取代关系对得上（见「记忆」）。

**更新套件**（套件远端有新提交，本工作区只是取用）：

```bash
git submodule update --remote lwk_v2
python -X utf8 lwk_v2/bin/lwk.py sync
```

然后把子模块指针和变动的受管文件一并提交。要改套件，见下一节。

## 多宿主接入与 Hook

同一个工作区可能由不同的宿主来跑：Antigravity、Claude Code，以及不支持 hook 的通用环境。套件把规则和宿主协议分开：规则只在 `lwk/hooks.py` 与 `lwk/pkg.py` 各写一遍；每个宿主一个薄适配器（`lwk/adapters/`），只做两件事——生成这个宿主的 hook 配置与派单指引，把宿主的输入翻译成套件的标准事件、把裁决翻译回去。

| 宿主 | 规则与技能 | Hook 配置 | 只读复核 | 派单原语 |
|---|---|---|---|---|
| `antigravity` | `AGENTS.md` + `.agents/skills` | `.agents/hooks.json` | 角色文件的 `tools` 白名单；动态建的子代理用 `define_subagent(EnableWriteTools=False)` | `invoke_subagent`、`run_workflow` |
| `claude-code` | `CLAUDE.md` 桥接 + `.claude/skills` 链接 | `.claude/settings.json`（只合并 LWK 自己的条目） | 工具白名单，或 `permissionMode: plan` | `Agent(isolation="worktree")` |
| `generic` | `AGENTS.md` + `.agents/skills` | 无（靠 `lwk pkg check` 把关） | 手工的只读环境 | 手工 git worktree |

`lwk adapter list` 看启用了哪些宿主，`lwk adapter show <宿主>` 看这个宿主怎么派单，`lwk adapter enable|disable <宿主>` 改启用列表（改完运行 `lwk sync`）。旧配置没写启用列表时，默认启用 `claude-code` 与 `generic`。

Hook 缺省不启用。要用时在初始化那一步加 `--enable-hooks`（已有工作区把 `.lwk/config.json` 的 `hooksEnabled` 设为 `true`），再运行 `lwk sync`：

- **只注册到项目级**：配置写在工作区里的 `.agents/hooks.json`、`.claude/settings.json`，不碰任何用户级配置；Antigravity 插件也不带 hook。
- **四个事件**，每次都调 `lwk hook <宿主> <事件>`：

| 事件 | 做什么 |
|---|---|
| 会话开始 | 把生效的常驻协议与当前活跃包注入会话 |
| 写文件之前 | 有活跃写包时，写入路径必须落在包的写入白名单内，否则拦下（包自己的目录天然可写） |
| 执行 `git commit` 之前 | 暂存区里有运行态文件（缓存、锁等），或记忆卡有判失败的损坏，就拦下 |
| 收工之前 | 会话用环境变量 `LWK_ACTIVE_PKG` 认领了写包、而回执还没写或还留着占位，就拦下；六节是否齐全由 `lwk pkg check` 核查。宿主已经在续跑时不再拦，防死循环 |

- **不在 LWK 工作区里一律静默放行**：输出为空、退出码 0，单次约 0.1–0.3 秒（主要是 Python 进程启动）。宿主没给目录提示时只按当前目录找，找不到同样放行。
- **排查**：`lwk hook <宿主> <事件> --dry-run` 打印裁决与理由，退出码恒为 0；`--input-file <文件>` 喂一份保存下来的宿主输入。

接入一个新宿主见 [docs/ADAPTER_GUIDE.md](docs/ADAPTER_GUIDE.md)。

## 派单与验收

大任务由 Lead 拆成任务包派给 worker。常规包每包一个目录 `.lwk/records/<包编号>/`：`meta.json`（元数据与审计）、`dispatch.md`（派发卡）、`receipt.md`（回执）。规程在 `lwk-dispatch` 技能，这里只说命令怎么串起来：

| 步骤 | 命令 | 做什么 |
|---|---|---|
| 派单 | `lwk pkg create --id <编号> --tier S\|M\|L --role <角色> --goal "目标与验收判据" --allow "glob,…"` | 冻结输入文件（必须在工作区内，记路径与 SHA256）与基准提交；按阶段、关键词、角色召回记忆，写进派发卡；生成六节回执模板。可加 `--inputs`、`--stage`、`--query`、`--max-rejects N`（退修上限，0 表示不限）。复核包（challenger）必须再给 `--executor` 与 `--review-mode` |
| 激活 | `lwk pkg activate <编号>` | 记下当前活跃的写包；worker 会话以环境变量 `LWK_ACTIVE_PKG=<编号>` 认领，启用了 hook 的宿主据此守界 |
| 自检 | `lwk pkg check <编号> [--receipt <另一份回执>]` | 全部核查，全过才转 `checked`；任一项不过，命令以非零退出 |
| 收件 | `lwk pkg accept <编号>` | 只收 `checked` 的包，防重复收件，自动清掉活跃标记。退修用 `lwk pkg reject <编号> --reason "退修点" --severity P0`，状态回到 `dispatched`；仅 P0 允许退修，P1／P2 记入回执与待办后放行（确需强制退修加 `--force`） |
| 裁定 | `lwk inbox list`，然后 `lwk inbox adopt <候选编号> [--kind pitfall\|decision]` 或 `lwk inbox dismiss <候选编号> --reason "…"` | 回执带回的候选当场裁定：入库成记忆卡，或写明不采纳的理由 |
| 看进度 | `lwk status [--json]` | 各状态的包、当前活跃包、待裁定候选数、记忆健康摘要 |

### 直派、收件复验与历史兼容

常规包继续提供派发卡与六节模板。轻量包只准备元数据和简报，宿主调度仍由 Lead 执行。以下是一次直派的示例，在已初始化的工作区中，假定存在只读的 spec.md 和获准执行的检查脚本。例子中的任务 ID 和型号须替换为宿主实际回报，不能照抄。

```text
lwk pkg create --id demo-01 --tier M --role builder --goal "交付说明并通过检查" --inputs spec.md --allow "tmp/demo/**" --output tmp/demo/body.md --light --host example --require-test
lwk pkg event demo-01 requested --attempt 1
lwk pkg event demo-01 dispatched --attempt 1 --task-id job-01
lwk pkg event demo-01 delivered --attempt 1 --task-id job-01 --actual-model example-model
lwk pkg check demo-01 --run python check_doc.py tmp/demo/body.md
lwk pkg accept demo-01
```

在 requested 与 dispatched 之间实际调用宿主，等宿主完成通知再登记 delivered。请求未确认时先核实是否已启动。失败与取消登记 failed 或 cancelled，已获得任务 ID 时带原 ID。拒绝旧尝试、乱序和身份不符的回报。同一交件重复通知不会重复收件。退修重新派发时，按新 attempt 登记新任务，保留上轮记录。使用 `pkg show` 核对状态、版本与检查记录。未知模型记 unknown，指定模型需核对匹配。独立评审另需 `--executor`、`--review-mode` 及交件时 Lead 核实后的 `--independent`。这些记录来自宿主报告及 Lead 确认，无法证明外部身份真实性或系统级隔离。

直派回执位于 `.lwk/records/demo-01/delivery.json`，只读评审由 Lead 根据原始结论登记，不给评审者开放写权限或设置要求其写回执的停止钩子。常规包可以在 receipt.md 中交同结构 JSON，或使用原六节。下例假定该包只有一条需要核销的常驻协议。

```json
{
  "task": "demo-01",
  "attempt": 1,
  "result": "delivered",
  "artifacts": ["tmp/demo/body.md"],
  "exceptions": [],
  "decisions_needed": [],
  "lessons": [],
  "memory": {"PRO-001": "落实于 tmp/demo/body.md 的边界说明"}
}
```

复核回执再给出 verdict（pass、revise 或 blocked）及 findings 原结论。负面报告也能合格交件。不要据此批准被审对象。异常、待决项与经验不设字符上限。

- `--baseline` 记录已有工作树和暂存变化。直派或显式指定 `--output` 自动开启。每个必交文件单列一个 --output，必须在授权范围内。目录联接、链接、文件缺失和检查后被替换均拒收。原样保留开工或本次退修开始时已存在的文件须由 Lead 逐件核实，在 check 时显式传入 `--reuse 文件`（可重复，放在 --run 前）。用 --inputs 明确保护不能修改的输入。已认领包的 Worker 会话不得使用 --reuse、--run、event 或 accept。这是会话角色约束，不能认证操作系统用户。显式产物缺失时，续跑停止也要先补齐。未登记且被 Git 忽略的文件不在检查范围。净变化无法证明具体进程身份或排除临时写入。
- 允许并行临时交付时，使用同一唯一 `--batch` 编号和各自独占的被忽略目录，各包只授予一个目录（例如 `tmp/demo/**`）。Lead 串行创建和收件。同批包只豁免彼此的 meta.json 与 delivery.json，不豁免其他业务文件。正式源码并行修改用宿主隔离的工作树。工作区级 activate 不适合并发。
- `--require-test` 要求在 check 末尾用 --run 给出可信检查程序及参数。只按本次调用执行，记录命令、退出码、输出摘要。禁止传入秘密、从回执拼接命令或执行未经批准的脚本。会写被审产物的程序应在交件前单独运行。未登记的业务检查仍由 Lead 按合同核对。
- 复检失败撤销上次通过。accept 只读复核，不重新执行程序。输入、回执、产物、规则文件或范围变化需重新 check。共用检查脚本须列入冻结输入。旧包未记录基线时继续按原 Git 范围判定。历史 checked 包缺少有效凭据须复检，已收件历史不批量改写。回退前停止新派发，先在当前版本处理完在途直派包，旧版无法续办新格式。

**工作模式。** `lwk mode` 查看或切换：`prototype` 原型探索，单会话快速迭代，仅在并行协作或高风险改动时按需建包；`production`（缺省）严审交付，Tier M／L 一律建包盲审。两种模式下常驻协议与外部只读红线都生效；`prototype` 的会话开始注入会提示当前处于原型模式。

**盲审分级与退修熔断。** 复核缺陷按 P0（主流程阻断／数据损坏／红线违规）、P1（重要建议）、P2（边缘改进）分级，仅 P0 允许触发退修。每个包记 `rejectCount` 与 `maxRejectRounds`（`prototype` 默认 1 轮、`production` 默认 2 轮，`pkg create --max-rejects` 可改，0 表示不限）；超过上限时自动转 `escalated`（已挂起待裁定）并清除活跃包，交有权人拍板。`escalated` 的包不能直接 `check`／`accept`，可用 `abandon`、`supersede` 收尾，或 `reject --force` 强行重派。

**坑卡防膨胀。** 生效坑卡建议上限 15 条（`PITFALL_CAP`）。超过时 `doctor`、`memory review` 与 `status` 的待整理提示会出现 `warn` 级提醒（不阻断提交）；`inbox adopt` 入库坑卡后若超限也会提醒。坑卡只收跨任务复发的共性坑，单次局部代码细节的 Bug 不要升格为长期坑卡。

没启用 hook 的宿主，越界与回执全靠 `lwk pkg check` 把关；启用了，写文件、提交、收工三处另有硬门禁。包的收尾还有 `lwk pkg abandon <编号> --reason`（放弃）与 `lwk pkg supersede <旧编号> --by <新编号>`（被已创建的新包取代）；`lwk pkg list [--status]` 与 `lwk pkg show <编号>` 看包。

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

## 记忆

记忆是工作区里的卡片，`.lwk/memory/` 下一卡一文件，随工作区入库。它起作用靠六个动作，规程在 `lwk-dispatch` 技能第 4 节：对齐时召回、派单时注入、收件时裁定、决定时即写、重复就变硬检查、停靠时整理。读写、召回、查重与整理已可用；派单时注入与收件时核销由 `lwk pkg` 承担（create 自动注入，check 核销常驻协议，旧包按原注入清单核销）。

| 类型 | 编号 | 放什么 |
|---|---|---|
| 常驻协议 | `PRO-001` | 每次对齐都要读的硬规矩。条数有上限（12 条），多了每次对齐读不完 |
| 坑卡 | `PIT-001` | 踩过的坑：现象、原因、做法。带适用阶段与触发词。只收跨任务复发的共性坑，活跃坑卡建议上限 15 条 |
| 决策 | `DEC-001` | 定了什么、依据什么、取代了哪张 |

套件自带跨项目的通用坑卡（`memory/cards/`，编号 `GPIT-001`），召回时一并参与，在工作区里只读。

卡片是带一段 front matter 的 Markdown。front matter 每行 `键: 值`，列表用逗号分隔，不用 YAML 的嵌套，所以只用标准库就能读写，人也能直接改：

```markdown
---
id: PIT-001
kind: pitfall
title: 克隆后技能链接是断的
status: active
stage: S3, S4
keywords: 克隆, 链接, 子模块
created: 2026-12-04
updated: 2026-12-04
---

## 现象

出了什么事，怎么发现的。

## 原因

为什么会这样。

## 做法

下次怎么做，做到哪一步算落实。
```

| 命令 | 作用 |
|---|---|
| `memory add --kind pitfall --title "…" [--stage S3,S4] [--keywords a,b] [--supersedes 旧编号]` | 新增。写之前查重，疑似与已有的卡重复就不写入，确认是新卡加 `--force`。正文用 `--body` 或 `--body-file` 给；不给就写入按类型的小节骨架，`doctor` 会提醒没填 |
| `memory list [--kind] [--stage] [--origin project] [--all]` | 列出。默认只列生效中的 |
| `memory recall [--stage S3] [--query 词…] [--role builder] [--no-protocols]` | 召回。先按阶段与角色筛，再按触发词、标题、正文匹配，每张卡说明为什么被召回。带关键词时必带生效中的常驻协议并排在最前（`--no-protocols` 可关）。带关键词的召回会记录命中，`--no-record` 不记 |
| `memory show PIT-001` | 看全文 |
| `memory edit PIT-001 [--title] [--stage] [--keywords] [--body-file]` | 改 |
| `memory retire PIT-001 [--note "…"] [--taken-over-by "doctor 的某条检查"]` | 退役。问题修进了工具，就用 `--taken-over-by` 写明由谁接管 |
| `memory review` | 整理清单：疑似重复、长期没命中、可转硬检查、没填阶段，连同 `doctor` 判出的问题 |

什么时候用：开始一轮工作，先 `recall` 当前阶段；做出会影响后续工作的决定，当场 `add --kind decision`；踩了坑，当场 `add --kind pitfall`；收件带回的候选，当场入库或写明不采纳的理由，不积压。

`doctor` 核对卡片：读不出、编号重复或与文件名不一致、取代关系对不上，判失败；正文还是模板、常驻协议超过上限、活跃坑卡超过建议上限（15 条），提醒。读不出的卡不挡 `list` 与 `recall`，会被跳过并单独报出来。

**怎么整理。** 目标不是卡片总数少，而是每次对齐要读的少：常驻协议、当前阶段的坑卡、相关的决策。其余的既不删也不挡路。

| 记忆会在哪里变坏 | 对策 |
|---|---|
| 候选只进不出 | 收件当场裁定；入卡要有“真的踩过”的证据，不收“可能会”的猜想 |
| 同一个坑写了好几张 | `add` 写之前查重，疑似重复就不写入 |
| 阶段过了，卡还在 | 坑卡带阶段，过了阶段自动不再被召回 |
| 问题已经修进工具里，卡还占着位置 | 坑卡在三个以上的日子被召回命中，就做成 `doctor` 或收件检查；检查上线后卡片退役，`--taken-over-by` 写明由谁接管 |
| 决策越积越多 | 只记影响后续工作的决定；新决定用 `--supersedes` 取代旧的；事项结束就退役 |
| 常驻协议膨胀 | 上限 12 条；只放跨阶段、违反了真会出事的规矩 |
| 坑卡膨胀 | 建议上限 15 条；只收跨任务复发的共性坑，单次局部代码细节在任务里修掉；超限按 `memory review` 合并、退役或转硬检查 |
| 没人知道哪些卡没用上 | 带关键词的召回把命中记进 `.lwk/memory/_usage.jsonl`，同一天同一张卡只记一次 |
| 整理没有时点 | 阶段停靠时跑 `memory review`，按清单处理 |

`review` 列四张清单：疑似重复的卡对；生效 60 天以上且最近 60 天没被命中的坑卡；在三个以上的日子被命中的坑卡；没填阶段、每个阶段都会被召回的坑卡。常驻协议每次对齐都要读，决策靠取代关系和事项结束来收敛，它们不拿命中衡量。

## 入库与忽略

归类标准：入库的是人的决定（规范、技能、记忆卡）、只增不改的证据（派单记录）和重建所需的配置；忽略的是每条命令都会改写的、能重建的、体积大的过程文件。

**工作区仓库，入库：**

| 路径 | 说明 |
|---|---|
| `AGENTS.md` `CLAUDE.md` `MAP.md` `.gitignore` `.gitattributes` `.gitmodules` | 协作规范与仓库设置 |
| `lwk_v2/` | 套件子模块（只记录指针） |
| `.agents/skills/**` | 技能唯一维护源 |
| `.lwk/config.json` | 配置 |
| `.lwk/memory/**` | 项目记忆：常驻协议、坑卡、决策，一卡一文件 |
| `.lwk/inbox.jsonl` `.lwk/records/**` | 候选池、派单记录 |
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

**套件仓库，入库：** `bin/` `lwk/` `templates/` `docs/` `memory/` `packs/` `workflows/` `integrations/` `tests/`，以及 `pyproject.toml` `README.md` `MAP.md` `CHANGELOG.md` `VERSION` `AGENTS.md` `CLAUDE.md` `.gitignore` `.gitattributes`。

**套件仓库，忽略：** `.lwk/`（套件仓库里禁止出现运行态）、`tmp/` `tests/.work/`、`__pycache__/` `*.pyc` `.pytest_cache/`、`dist/` `build/` `*.egg-info/`。

工作区的忽略规则分两段：基础段归工作区所有，可自行增删；受管段由 `lwk sync` 维护，来自 `lwk/policy.py`，那里是口径的唯一真源。

**换行规则**：换行转换会改变文件字节与哈希，LWK 生成的文件一律不做转换，规则写在 `.gitattributes` 里，有两种写法，由同一条规则决定：

| 场景 | 写法 | 覆盖范围 |
|---|---|---|
| 凭空新建（工作区里只有 LWK 自己建的东西） | `* -text` | 全仓库 |
| 接入已有项目 | 只列出 LWK 生成的文件（`.lwk/config.json`、`.lwk/memory/`、`lwk-dispatch` 技能目录） | 仅这些文件 |

接入已有项目时不能套用全仓库规则：Windows 上开着 `core.autocrlf=true` 的项目，原有的 CRLF 文件会在时间戳变化后显示为“已修改”，下次提交会把整个文件的行尾改掉。项目已有 `.gitattributes` 时原样保留，LWK 不碰。

## 仓库结构

```
bin/lwk.py       命令入口（免安装的调用方式）
pyproject.toml   零依赖打包：全局安装产出 lwk 命令，运行资产装到 share 目录
docs/setup.py    一键接入脚本：从远端取来执行，建伞仓库或用全局 lwk 接入、初始化并自检
docs/ADAPTER_GUIDE.md   新增宿主适配器的指南
docs/legacy-packs/      v1 的 20 个细分角色存档（仅作灵感参考）
lwk/
  __init__.py    版本、运行资产根目录、工作区定位
  __main__.py    python -m lwk 的入口，等价于安装出来的 lwk 命令
  policy.py      入库与忽略口径（唯一真源）：忽略项、目录骨架（minimal／workspace）、必备文件、换行规则
  render.py      模板渲染
  install.py     init / sync / doctor
  files.py       写文件的统一做法：内容不变不写，先落临时文件再改名，沿用原有换行风格
  memory.py      项目记忆：卡片读写、核对、召回与整理
  hooks.py       统一 Hook 内核：四个标准事件的门禁判断
  adapters/      宿主适配层：契约与 Antigravity／Claude Code／通用三个薄适配器
  pkg.py         常规派单、轻量直派、收件与候选池
  scope.py       工作区和暂存区基线、子模块、文件指纹
  cli.py         命令行
templates/       工作区模板：协作规范通用段（workspace 与 minimal 两版）、LWK 托管段、CLAUDE.md、MAP.md、配置、调度技能
memory/cards/    跨项目通用坑卡（GPIT-001 起），召回时一并参与，工作区里只读
packs/core/      对齐 v2 的四个核心角色：lead、builder、challenger、integrator
workflows/       高扇出工作流模板（.js 与 .py 双运行时）
integrations/antigravity-plugin/   Antigravity 插件：技能与四角色，不含 hook
tests/           测试
```

## 设计约束

- 不写项目专属的路径、词汇或模型名；项目约定一律由工作区 `AGENTS.md` 的「项目派单约定」承载。
- 套件在工作区里就地修复：Lead 发现套件问题，在该工作区的子模块里修、验证、提交；推送前经用户确认；再提交工作区的子模块指针。子模块里只放套件自己的改动。
- 定位工作区看命令是怎么调用的：安装出来的 `lwk` 命令按当前目录向上找，找不到再退回套件所在的工作区；直接运行套件检出里的 `bin/lwk.py` 时反过来，套件所在的工作区优先（命令常以绝对路径从别处调用）；套件目录经由链接挂进来的，算链接所在的那个工作区。要指向别的工作区，显式传 `--workspace`。
- 规则只写一遍：宿主适配器只做配置生成与格式翻译，白名单、召回、回执核查都在内核里。
- Hook 只注册到项目级配置，不写用户级；没有显式启用（配置的 `hooksEnabled` 不为 true）就不生成任何 hook 配置。
- 不改动其他版本的工作区：`.lwk/config.json` 的 `schemaVersion` 不是 2 时，`init` 与 `sync` 在动盘之前直接拒绝。
- 写文件先落临时文件再改名，改名遇占用则退避重试；内容不变不写。临时文件名带进程号与随机后缀，多个 worker 并发写同一个文件互不干扰；写失败不留临时文件。
- 写回已存在的受管文件时沿用它的换行风格：CRLF 文件不会因为一次 `sync` 整篇变成 LF。
- 不改变项目原有的换行处理：全仓库不做换行转换只用于凭空新建的仓库；接入已有项目时只约束 LWK 生成的文件。
- 技能只在 `.agents/skills` 维护。ZCode 直接读取该目录；`.claude/skills` 是给 Claude Code 用的链接。

## 开发

```bash
python -X utf8 -m compileall -q bin lwk tests docs/setup.py   # 不用通配符，cmd 与 PowerShell 下也能跑；workflows/ 下是宿主脚本，不参与
python -X utf8 -m unittest discover -s tests -v
```

全量测试约 6 分钟。只跑一组用例：`python -X utf8 -m unittest discover -s tests -p test_pkg.py -k <用例名关键字>`。

测试在临时目录里建工作区，不触碰真实仓库。在工作区的子模块里修复套件时，上面的命令在子模块目录下运行。
