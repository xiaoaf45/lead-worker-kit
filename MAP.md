# lead-worker-kit 仓库地图

更新时间：2026-12-15（轻量直派与收件复核）

| 路径 | 内容 |
|---|---|
| [README.md](README.md) | 它是什么、现状与路线（五个阶段）、两个仓库的分工、快速开始（按场景，含全局安装与 Antigravity 插件）、日常命令、多宿主接入与 Hook、派单与验收、发现套件问题就修、记忆、入库与忽略口径、仓库结构、设计约束与开发 |
| [bin/lwk.py](bin/lwk.py) · [lwk/__init__.py](lwk/__init__.py) · [lwk/__main__.py](lwk/__main__.py) | 命令入口（`bin/lwk.py` 免安装；`python -m lwk` 等价于安装出来的命令）；版本读取、路径与哈希小工具、运行资产根目录、工作区定位（安装出来的命令按当前目录找，直接运行 bin/lwk.py 时套件所在的工作区优先，套件目录是链接时算持有链接的工作区） |
| [pyproject.toml](pyproject.toml) | 零依赖打包：pipx／uv 全局安装产出 `lwk` 命令；运行资产装到 share 目录，`lwk.assets_root()` 回退解析 |
| [docs/setup.py](docs/setup.py) | 一键接入脚本：从远端取来执行；凭空新建伞仓库、接入已有项目（`--mode`／`--profile`／`--harness`／`--enable-hooks`，结尾的下一步按安装方式与骨架给出、自检命令跟着实际用过的入口走）、克隆已有伞仓库 |
| [docs/ADAPTER_GUIDE.md](docs/ADAPTER_GUIDE.md) | 新增一个宿主适配器的 10 分钟指南：四步清单、最小骨架、标准事件与裁决的字段对照、契约测试 |
| [lwk/policy.py](lwk/policy.py) | 工作区入库与忽略口径的唯一真源：受管忽略项、基础忽略项、目录骨架、必备文件、安装方式（`installMode`，旧配置按是否记了套件子模块推断）、换行规则（凭空新建全仓库不转换，接入已有项目只约束 LWK 生成的文件） |
| [lwk/render.py](lwk/render.py) | 读取 `templates/` 并按工作区配置渲染受管内容（命令按安装方式渲染） |
| [lwk/install.py](lwk/install.py) | `init`（建工作区）、`sync`（刷新受管文件与技能链接，沿用文件原有的换行风格）、`doctor`（自检：套件与未推送提交、技能链接、受管文件、宿主 hook 配置、入库口径、记忆卡；全局安装模式下不查子模块；按套件目录取 `.gitmodules` 条目） |
| [lwk/files.py](lwk/files.py) | 写文件的统一做法：内容不变不写，先落临时文件再改名（临时文件名带进程号与随机后缀，写失败清理残留），改名遇占用退避重试；写回时沿用原有换行风格 |
| [lwk/memory.py](lwk/memory.py) | 项目记忆：卡片的读写、核对与召回（常驻协议、坑卡、决策；`recall` 先按阶段与角色再按触发词，带关键词时必含常驻协议，短 ASCII 词按整词匹配）；整理——写之前查重、按天去重记录召回命中、`review` 清单、退役时写明由谁接管 |
| [lwk/adapters/](lwk/adapters/) · [lwk/hooks.py](lwk/hooks.py) | 多宿主适配层与统一 Hook 内核：三个薄适配器（Antigravity、Claude Code、generic）只做配置生成与 JSON 翻译；四个标准事件的门禁判断（非 LWK 工作区静默放行；事件按宿主给的目录或当前目录定位工作区，不回落到套件自己的工作区）。接入新宿主见 [docs/ADAPTER_GUIDE.md](docs/ADAPTER_GUIDE.md) |
| [lwk/pkg.py](lwk/pkg.py) | 常规派单、轻量直派、宿主尝试和回执，冻结输入与必交文件复验、候选池与收件状态 |
| [lwk/scope.py](lwk/scope.py) | 工作区与暂存区基线、子模块指针、真实路径及显式文件指纹 |
| [tests/test_scope.py](tests/test_scope.py) · [tests/test_direct.py](tests/test_direct.py) | 隔离回归覆盖脏基线、换件、复用、停止钩子、并发、宿主回报和交接 |
| [lwk/cli.py](lwk/cli.py) | 命令行解析与输出（`init`／`sync`／`doctor`／`memory`／`adapter`／`hook`／`pkg`／`inbox`／`status`） |
| [templates/agents.md](templates/agents.md) | 工作区协作规范通用段（提交规范、任务管理、目录与数据规范、临时文件、项目派单约定占位）；`agents_minimal.md` 是 minimal 骨架用的中性版（无中文 commit 强约束、无目录强约束） |
| [templates/agents_lwk_section.md](templates/agents_lwk_section.md) | AGENTS.md 的 LWK 托管段：套件、就地修复套件的规程（四步，推送前经用户确认）、技能、入库口径、记忆、派单与执行、提交前自检 |
| [templates/claude.md](templates/claude.md) | CLAUDE.md 入口桥接 |
| [templates/map.md](templates/map.md) | 工作区地图初稿 |
| [templates/config.json](templates/config.json) | `.lwk/config.json` 初稿 |
| [templates/skills/lwk-dispatch/SKILL.md](templates/skills/lwk-dispatch/SKILL.md) | 安装到工作区的派单与执行规程（技能模板）：任务分级、Lead 八步、Worker 交件、按需记忆、轻量直派与停靠 |
| [memory/cards/](memory/cards/) | 跨项目通用坑卡 `GPIT-001…008`，由 v1 的 `global_pitfalls.jsonl` 迁来；召回时一并参与，工作区里只读 |
| [packs/core/](packs/core/) | 对齐 v2 命令闭环的四元角色（lead／builder／challenger／integrator） |
| [docs/legacy-packs/](docs/legacy-packs/) | v1 的 20 个细分角色存档（仅作灵感参考，非活跃契约） |
| [workflows/](workflows/) | 内环批处理工作流模板（`.js` 与 `.py` 双运行时）：高扇出采集与全分母核查，`agent()` 支持 `model`／`typeName` 调档位 |
| [integrations/antigravity-plugin/](integrations/antigravity-plugin/) | Antigravity 插件：lwk-dispatch 技能与四角色（与套件模板逐字同步，单测锁定）；不含 hooks.json（Hook 只走项目级，DEC-007） |
| [tests/test_install.py](tests/test_install.py) · [tests/test_setup.py](tests/test_setup.py) · [tests/test_memory.py](tests/test_memory.py) · [tests/test_adapters.py](tests/test_adapters.py) · [tests/test_hooks.py](tests/test_hooks.py) · [tests/test_pkg.py](tests/test_pkg.py) · [tests/test_plugin.py](tests/test_plugin.py) · [tests/test_entry.py](tests/test_entry.py) | init / sync / doctor 行为测试（39 项）；一键接入脚本行为测试（14 项）；项目记忆行为测试（44 项）；适配器契约与协议测试（24 项）；Hook 内核测试（34 项）；派单引擎测试（22 项）；插件结构与同步测试（5 项）；模块入口测试（1 项） |
| [CHANGELOG.md](CHANGELOG.md) | 版本变更记录 |
