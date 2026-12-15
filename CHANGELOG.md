# 变更记录

本文件记录 lead-worker-kit 各版本的变更。`main` 为 v1，`v2` 分支的开发从 2.0.0a0 开始。

## [2.0.0a0] - 未发布（框架阶段）

### 新增

- 同步 Lead 八步组织规程和插件角色。复用原主任务档案记录授权、分波和停止点。子模块暂存指针单独核对，旧产物原样保留须显式逐件确认，停止钩子复核必交文件。

- 直派包通过 `pkg create --light` 和 `pkg event` 关联宿主通知，按尝试编号拒绝迟到交件。同批任务可在独占的忽略目录交付。常驻协议完整核销，经验只列索引，普通包与直派包共用简式交件核验，停止钩子按包型识别回执。

- 包验收支持 `--baseline`、可重复的 `--output` 和 `--require-test`。输入、产物、回执、检查规则及改动范围在收件前复核，复检失败撤销旧通过。只在 Lead 明确传入 `pkg check … --run` 时运行检查。旧包无基线时仍按原范围判定，缺版本凭据的旧 checked 包须复检。

- 工作模式开关：`lwk/policy.py` 新增 `WORKFLOW_MODES = ("prototype", "production")` 与 `DEFAULT_WORKFLOW_MODE = "production"`，`workflow_mode(cfg)` 读取配置并安全回退；`lwk init --workflow-mode` 初始化时直接定模式，新增顶层 `lwk mode [prototype|production]` 查看或切换（切换后提示 `sync`）；`doctor` 的 config 检查与 `lwk status` 都显示当前模式；`session-start` 在 `prototype` 模式下向会话注入「原型探索免建包、常驻协议与外部只读红线仍生效」的提示，`production` 与旧配置不追加。
- 盲审缺陷分级：`lwk/pkg.py` 新增 `DEFECT_SEVERITIES = ("P0", "P1", "P2")`；`lwk pkg reject --severity` 仅允许 P0（主流程阻断／数据损坏／红线违规）触发退修，P1／P2 拦下并提示记录到回执与待办后放行，确需强制退修用 `--force`；复核包派发卡增加「复核分级与熔断」要点。
- 退修次数熔断：包元数据新增 `rejectCount` 与 `maxRejectRounds`，`PKG_STATUSES` 新增 `escalated`（已挂起待裁定）；默认上限 prototype 1 轮、production 2 轮，`lwk pkg create --max-rejects` 可改（0 表示不限，配置 `maxRejectRounds` 亦可）；超过上限自动转 `escalated` 并清除活跃锁，`check`／`accept` 不允许直接通过，`abandon`／`supersede` 或 `reject --force` 可收尾。
- 坑卡防膨胀：`lwk/memory.py` 新增 `PITFALL_CAP = 15`，活跃坑卡超过软上限时 `validate` 给出 `warn`（不阻断 `doctor` 与提交），`doctor`、`memory review` 与 `status` 的待整理提示都会带出；`inbox adopt` 入库坑卡后超限时在返回值 `pitfallWarning` 与命令行输出中提醒。
- Antigravity 插件：`integrations/antigravity-plugin/` 打包 `lwk-dispatch` 技能与四个核心角色（与套件模板逐字同步，`tests/test_plugin.py` 锁定防漂移）；按评审裁定**不含 hooks.json**——Hook 严格走项目级 `.agents/hooks.json`（DEC-007），插件 README 写明两步安装与 `hooksEnabled` 启用方式。打包清单并入 pyproject 的 data-files。
- 全局安装与双 profile：零依赖 `pyproject.toml`（`pipx install lead-worker-kit` 或 `uv tool install` 产出全局 `lwk` 命令，免安装的 `python -X utf8 bin/lwk.py` 保持可用）；运行资产（templates／memory／workflows／packs/core）装到 `<sys.prefix>/share/lead-worker-kit/`，`lwk.assets_root()` 按检出与安装两种位置回退解析。目录骨架拆为 `minimal`（零目录侵入、不强制 MAP.md、中性通用段模板）与 `workspace`（原完整骨架；`generic` 保留为别名）；`lwk init` 新增 `--mode global|submodule`、`--harness`、`--enable-hooks`；doctor 在全局模式跳过子模块检查并输出「全局模式（版本 X）」；必备文件按宿主与骨架动态计算。`docs/setup.py` 新增 `--mode`／`--profile`／`--harness`／`--enable-hooks`，global 模式用 PATH 上的 `lwk` 完成接入。
- 派单与验收引擎：`lwk/pkg.py` 与 `lwk pkg`／`lwk status`／`lwk inbox` 命令组。包级存储 `.lwk/records/<编号>/{meta.json,dispatch.md,receipt.md}`（拒绝单文件状态）；`pkg create` 冻结输入（工作区内校验 + SHA256）与基准提交，按阶段、关键词与角色自动注入记忆，生成派发卡（含当前宿主的派单指引）与六节回执模板；`pkg check` 五项核查（越界改动、回执占位、记忆逐条核销——拒绝“已阅读”、复核包盲审声明、候选按指纹入池），全过转 `checked`；`accept` 防重复收件，`reject` 退修、`abandon`、`supersede` 收尾；`pkg activate` 写被忽略的 `.lwk/cache/active_pkg`，worker 会话以环境变量 `LWK_ACTIVE_PKG` 认领，由 Hook 内核拦越界与未完成回执；`inbox` 候选池只追加（裁定不改原行），`adopt` 当场入库为记忆卡、`dismiss` 写明理由；`status` 聚合看板（--json）。调度技能第 5 节与 AGENTS.md 托管段同步接入。
- 多 Harness 适配层与统一 Hook 内核：`lwk/adapters/`（Antigravity、Claude Code、generic 三个薄适配器，业务判断零重复）与 `lwk/hooks.py`（四个标准事件——session-start 注入协议与活跃包、pre-write 白名单守界、pre-commit 运行态与记忆核查、pre-stop 回执核查，非 LWK 工作区一律静默放行）。`lwk adapter list|show|enable|disable` 管理宿主，`lwk hook <harness> <event> [--dry-run] [--input-file]` 是宿主 hook 的统一入口。配置扩展 `harnesses`（旧配置缺省 claude-code+generic）与 `hooksEnabled`（缺省 false，显式启用才生成 hook 配置）；`sync` 生成与清理 hook 条目时只动 LWK 自己的、用户内容与其顺序原样保留、CRLF 不漂移；`doctor` 的 `hooks` 检查按 LWK 条目语义比对。Hook 只注册到工作区内的项目级配置，不写用户级。快速接入新宿主见 `docs/ADAPTER_GUIDE.md`。
- `docs/setup.py`：一键接入脚本，可从远端直接取来执行（`git archive --remote … | tar -x -O | python3 - <目标目录>`，或 GitHub 的原始文件地址）。三种用法：凭空新建伞仓库（自动建初始化提交点）、接入已有项目（不自动提交，给出建议的 `git add`）、克隆已有伞仓库（`--workspace-repo`，含子模块检出与 `lwk sync`）。脚本只负责建仓库、挂子模块，初始化工作交给子模块里的 `lwk init`。脚本启动时自检是否在传输中被损坏（Windows PowerShell 5.1 的管道会把中文换成问号，实机复现：提示变问号，连自动创建的提交说明都成了乱码），被损坏就在动盘之前报错退出。
- `lwk init`：一条命令建工作区——`git init`、挂套件子模块、写 `.lwk/config.json`，然后同步受管文件。可重复运行；套件已在工作区内时不重复添加子模块；可预期的错误在动盘之前报出。
- `lwk sync`：按当前套件版本刷新受管内容。幂等，受管内容之外一律不碰。受管内容为：AGENTS.md 的 LWK 托管段、CLAUDE.md、`.gitignore` 受管块、`lwk-dispatch` 技能、`.claude/skills` 链接与目录骨架。
- `lwk doctor`：核对套件子模块、技能链接、受管文件是否最新，以及有没有“该忽略却被跟踪”的文件、必备文件是否入库、任务档案是否登记地图。失败项非零退出。
- `lwk memory`：项目记忆的读写与召回。一卡一文件，放工作区 `.lwk/memory/`，分常驻协议、坑卡、决策三类；卡片是带 front matter 的 Markdown，每行 `键: 值`，列表用逗号分隔，只用标准库读写。命令：`add`、`list`、`show`、`edit`、`retire`、`recall`。`recall` 先按阶段筛，再按触发词、标题、正文匹配，并说明每张卡为什么被召回。
- `doctor` 新增 `memory` 检查：卡片读不出、编号重复或与文件名不一致、取代关系对不上，判失败；正文还是模板、常驻协议超过上限（12 条），提醒。读不出的卡不挡 `list` 与 `recall`，会被跳过并单独报出来。
- 通用坑库迁成卡片：`memory/global_pitfalls.jsonl` 的 8 条通用坑迁为 `memory/cards/GPIT-001…008.md`，触发词全部保留；点名 v1 命令与字段的三处说法换成 v2 的。召回时通用坑卡一并参与，在工作区里只读。
- `lwk/files.py`：写文件的统一做法（内容不变不写，先落临时文件再改名）从 `install.py` 抽出，安装与记忆共用。
- 记忆的整理：`memory add` 写之前查重（标题相似或触发词重合，通用卡片也参与），疑似重复就不写入，`--force` 才写；带关键词的 `memory recall` 把命中记进 `.lwk/memory/_usage.jsonl`，同一天同一张卡只记一次，不带关键词的罗列不算；`memory review` 列出疑似重复、长期没命中（生效 60 天以上且最近 60 天没被命中）、可转硬检查（在三个以上的日子被命中）、没填阶段的坑卡，连同 `doctor` 判出的问题；`memory retire --taken-over-by` 写明由哪条检查接管，坑的来历留在卡里，召回时不再占位置。
- 技能的记忆一节从五个动作扩为六个，新增“停靠时整理”；`AGENTS.md` 托管段的“记忆”一条同步。
- `lwk/policy.py`：工作区入库与忽略口径的唯一真源，同时驱动 `.gitignore` 受管块的渲染和 `doctor` 的核对。
- `templates/`：工作区协作规范通用段、LWK 托管段、CLAUDE.md、MAP.md、配置与调度技能模板。
- `tests/`：196 项测试。`test_install.py` 41 项，覆盖首次生成、幂等、恢复、用户内容保护、工作模式的查看／切换／初始化与 `doctor` 显示、v1 技能副本迁移、口径违规检出、标记异常拒绝、命令行两种输出模式、直接运行套件脚本时套件所在工作区优先、安装出来的命令按当前目录定位、套件目录经链接挂入时定位到持有链接的工作区、拒绝其他版本配置的工作区、接入已有项目时的换行规则、多子模块时按套件目录取条目、受管文件的换行风格保留、命令按安装方式渲染、hook 配置随 `hooksEnabled` 生成与清理、claude-code 停用后跳过相关核对、资产根的安装回退、global+minimal 接入已有项目、workspace 别名、packs／workflows 的 v1 词汇清零与领域包归档、就地修复套件的流程与 `doctor` 对未推送和落后上游的提醒；`test_setup.py` 14 项，覆盖一键接入脚本的三种用法与 global+minimal 模式、结尾提示按安装方式与骨架给出并跟着实际用过的入口走、重复运行、经标准输入调用、占位目录拒绝、传输中被损坏的脚本在动盘前被拒、接入时保留项目原有的换行处理；`test_memory.py` 46 项，覆盖卡片的增、列、看、改、退役与取代关系、召回的阶段筛选与排序、不带关键词时逐卡给理由、带关键词时必含常驻协议、短词按整词匹配、按角色筛选、通用卡片只读、坏卡不挡其余结果、`doctor` 对卡片的核对、v1 通用坑迁移后的可读性，以及写之前查重（含短标题与单字符的误报防护）、按天去重的命中记录、原子写的临时文件、`review` 的四张清单、退役时写明接管、坑卡软上限只在超限时提醒且不阻断 `doctor`；`test_adapters.py` 24 项与 `test_hooks.py` 36 项，见上（后者另覆盖 prototype 模式提示注入与 production／旧配置不注入）；`test_pkg.py` 29 项，覆盖输入冻结与越界拦截、按阶段与角色注入、越界与改名检测（中文路径、反斜杠、基准后的提交、已提交与未提交的改名、删除、子模块按内部文件判定与清单去重、配置隐藏子模块、读不到 git 状态判失败）、回执占位与缺节拒收、记忆核销的敷衍拒收与不适用放行（根目录文件名也算落点，纯数字章节号不算）、盲审声明（创建时校验，被手改掉时 check 把关）、候选去重、生命周期防重复收件、候选裁定防重复与看板、派发卡的宿主提示按配置与注入顺序、盲审 P0／P1／P2 分级与 `--force`、退修轮数熔断与 `escalated` 生命周期、坑卡入库超限提醒、`inbox list` 空结果提示跟着筛选条件给；`test_plugin.py` 5 项，见上（challenger 只读由单独用例锁定）；`test_entry.py` 1 项，覆盖 `python -m lwk` 与 `python -m lwk.cli` 入口。

### 变更

- `pkg check` 对子模块的越界清单去重：子模块里一处未提交的已跟踪文件在 `git status` 与 `git diff` 两路里都出现，此前合并时不去重，越界消息把同一处列两遍、计数也多算（2 处改动报成「3 处」）。判定口径不变，只是消息不再重复。修复轮预检时发现。
- `memory recall` 不带关键词时，列出的每张卡都说明为什么被召回：除了原有的「常驻协议」与「适用阶段 …」，其余卡补「未给关键词：按阶段与角色筛选后生效」。此前不带关键词召回时，除常驻协议与带阶段且传了阶段的卡，其余被列出的卡 `reasons` 都是空列表，与 README「每张卡说明为什么被召回」的承诺不符；带关键词的召回、排序、条数上限与命中记录都不变。
- `lwk inbox list` 的空结果提示跟着筛选条件走：不带 `--status` 或 `--status pending` 仍说「候选池没有待裁定的条目」，`--status adopted` 说「候选池没有已入库的条目」，`--status dismissed` 说「候选池没有已不采纳的条目」。此前三种情况一律说「候选池没有待裁定的条目」，筛选已入库或已不采纳的条目时看着像候选池空了，实际只是筛选条件没命中。
- 模板与角色同步：`templates/agents_lwk_section.md` 补充 `lwk mode` 与「仅 P0 退修＋超限挂起」；`templates/skills/lwk-dispatch/SKILL.md` 与 Antigravity 插件副本字节级一致，补工作模式边界、P0／P1／P2 分级与熔断、坑卡防膨胀；`packs/core/roles/challenger.md` 明确仅 P0 判退修，`lead.md` 明确模式切换、退修熔断后停下请示与坑卡上限，正文同步进插件 `agents/`；README 与 CHANGELOG 同步到改造后的状态。
- 版本号改由 `VERSION` 文件读取。
- 技能入口统一为 `.agents/skills`；`.claude/skills` 是指向它的链接（符号链接，无权限时降级为目录联接）。
- 写文件先落临时文件再改名，改名遇占用退避重试；内容不变不写。临时文件名带进程号与随机后缀：此前固定为 `<文件名>.lwktmp`，多个 worker 并发写同一个文件时会打开同一个临时文件互相冲掉半截内容，Windows 上一半的 worker 报 `PermissionError` 或 `FileNotFoundError`。写到一半或改名失败时删掉临时文件再抛出错误，此前会留下 `.lwktmp`。
- `sync` 写回 AGENTS.md、CLAUDE.md、.gitignore 时沿用文件原有的换行风格（文件里有 CRLF 就整篇按 CRLF 写回，新建的仍用 LF）。此前读文本时换行被统一成 LF 再照此写回，Windows 上用 CRLF 保存的工作区一次同步就是满屏的行尾改动。混合换行的文件会统一成 CRLF。
- 状态锚点改为配置项 `stateAnchor`，不再渲染进托管段。
- 命令定位工作区时，套件所在的工作区优先于当前目录：命令常以绝对路径被调用，当前目录可能在另一个无关的工作区里。此前按“当前目录向上”优先，一次不带 `--workspace` 的 `sync` 因此改到了别的工作区（已原样恢复）。
- 上一条只管直接运行 `bin/lwk.py` 的调用。安装出来的 `lwk` 命令按当前目录定位工作区：当前目录向上找到的工作区优先，找不到再退回套件所在的工作区。此前不分调用方式，一律套件所在的工作区优先；`pip install -e` 的可编辑安装下套件代码仍在某个工作区的检出里，在别的 LWK 工作区里不带 `--workspace` 的命令会改到套件所在的工作区去（收尾时实测复现）。
- `pkg check` 遇到子模块条目时按子模块内部的文件判定：以包创建时登记的子模块指针为基准，把子模块里此后的改动（含未提交与未跟踪）换成工作区路径，再对写入白名单；子模块目录不可用或指针对不上时保留原条目，宁可误报。此前子模块里一有改动就报「越界：lwk_v2」，白名单写 `lwk_v2/**` 也不认——在子模块方式的工作区里没法给「改套件」派单（收尾评审时实测复现）。删除文件同样算改动，补了用例。
- `pkg check` 与基准提交的 diff 关掉改名检测（`--no-renames`），工作区与子模块两处都改：此前已提交的改名只列新路径，把白名单外的文件改名挪进白名单再提交，检查判为全部落在白名单内（收尾评审时实测复现）。未提交的改名由 `git status` 的 R 条目覆盖，原路径原本就查得到。
- 一键接入脚本结尾的「下一步」按安装方式与目录骨架给：全局安装时提示 `lwk doctor`，minimal 骨架不再提示去写 MAP.md；找不到全局 `lwk` 时的提示不再让人去装尚未发布的包。此前这两处写死成子模块方式的命令，global + minimal 实跑时都不对。
- README 同步到改造后的状态：新增「多宿主接入与 Hook」「派单与验收」两节；路线表里阶段 4 的状态、`doctor` 的核对清单、快速开始的参数、全局安装（套件尚未发布到 PyPI，发布前从检出安装）、仓库结构、入库口径与开发命令一并更新。Antigravity 插件 README 的安装说明同步。
- 独立评审（第二道复核）后的收紧：`pkg check` 读不到 git 状态（不是仓库、基准提交解析不了）时越界一项判失败，此前静默判“通过”；工作区与子模块的 `status`、`diff` 都带 `--ignore-submodules=none`，`submodule.<名>.ignore`、`diff.ignoreSubmodules` 这些配置不再能把子模块藏起来造成假绿；复核包（challenger）创建时就必须给 `--executor` 与 `--review-mode`（此前到 `pkg check` 才拦，事后没有命令能补），`--review-mode` 的帮助不再显示空选项。
- hook 事件不带目录提示时只按当前目录向上找工作区，找不到就放行，不再回落到套件所在的工作区：直接运行套件脚本时命令的默认定位是“套件所在的工作区优先”，hook 沿用它的话，那边有活跃写包时无关目录里的写入会被误拦。
- 套件目录经由链接（符号链接或目录联接）挂进工作区时，`bin/lwk.py` 定位到持有链接的那个工作区，而不是链接目标真正所在的；新增 `python -m lwk` 入口，`python -m lwk.cli` 不再静默退出。
- 一键接入脚本结尾的自检命令跟着实际用过的入口走：克隆模式、global 模式下目录里已有套件入口这两种情况，此前提示的命令并不存在或不是实际用的那个；`lwk()` 的说明改为与代码一致（目录里有套件入口优先）。
- README 按评审意见修正：命令表里 `pkg check` 的五项核查列全；“收工之前”的 hook 如实写成只认 `LWK_ACTIVE_PKG`、只查回执在不在与有无占位；越界一条补上读不到 git 状态判失败与两处边界；开发命令改用 `compileall`（通配符在 cmd／PowerShell 下不展开）；hook 耗时写为约 0.1–0.3 秒。
- 终审复核的四处收口：派发卡的宿主提示先看配置里记的 `harnesses`（配置没记再探测文件系统）——minimal + antigravity 没开 hook 时文件系统里没有宿主痕迹，此前派发卡会退回通用提示；回执的记忆核销认不带斜杠的根目录文件（README.md、pyproject.toml 这类带常见后缀的文件名，纯数字的“3.5”章节号不算），拦住“已阅读”的口径不变；Antigravity 插件的 challenger 角色在 frontmatter 写明只读工具白名单（只放 `read_file`，不放 `write_file`／`edit_file`／`run_command`），插件测试改为“正文逐字一致 + challenger 不含写工具”；派发卡的“注入的记忆全文”按注入顺序输出（常驻协议 PRO-* 在最前），不按编号字母序。
- `.lwk/config.json` 的 `schemaVersion` 不是 2 时，`init` 与 `sync` 在动盘之前拒绝运行，v2 不改动其他版本的工作区。
- `--json` 与 `--workspace` 既可放在子命令前，也可放在子命令后。
- `doctor` 判断套件目录是否被改动时只看已跟踪的文件（改动即失败）；多出的未跟踪文件只提醒，不再把运行产生的缓存当成改动。
- 被忽略的 `tmp` 目录清掉后，`doctor` 不再报目录缺失。
- 接入已有项目时，建议的 `git add` 补上 `.lwk/config.json`；此前漏了它，照着执行会让工作区配置留在版本库之外。
- 接入已有项目时，`.gitattributes` 只约束 LWK 生成的文件，不再套用全仓库的 `* -text`。实机发现：全仓库规则会改变项目原有文件的处理方式，开着 `core.autocrlf=true` 的项目里，原有 CRLF 文件在时间戳变化后显示为“已修改”，下次提交会改掉整个文件的行尾。凭空新建的仓库仍全仓库不转换；项目已有的 `.gitattributes` 原样保留。
- 一键脚本在凭空新建时改为初始化提交之后再自检并回显结果。此前在提交前自检，如实提醒“必备文件尚未提交”，而脚本紧接着就把它提交了，用户看到的是一条误报。
- README 与技能模板里的 Windows 写法改正：PowerShell 与 cmd 不能用管道传脚本，改用“让 Python 自己取脚本”的命令。
- 套件不再对工作区只读：Lead 在工作区里发现套件问题（缺陷、缺口、说明与实际不符）就当场在子模块里修复，不打补丁绕过去。规程写进各工作区 `AGENTS.md` 的 LWK 托管段，分四步：切到套件分支并取最新，在子模块里修，在套件仓库提交（推送前先经用户确认），回工作区提交子模块指针。
- 推送套件分支前先经用户确认：Lead 报上待推送的提交号与摘要，同意后再推送。未确认时提交留在本地，`doctor` 的 `kit:remote` 提醒未推送；套件推送完成前不把工作区推送到远端。
- `lwk-dispatch` 技能只讲派单与执行：移出安装与同步、提交前自检、发现套件问题三节，它们本来就在 README 与 `AGENTS.md` 托管段里。技能改为规程本身：五条铁律，Lead 派单的顺序与派发卡必填项，worker 执行与回执必填项，记忆的五个动作，以及接入命令之前怎么用。`AGENTS.md` 托管段新增“派单与执行”一条指向它。
- README 重写：开头补“它是什么”与“现状与路线”（五个阶段）；快速开始按“你想要什么”重排，克隆已有工作区给出完整命令。修正此前快速开始的代码块围栏错位：克隆与更新两段掉在代码块外，没有一条完整可复制的克隆命令。
- `doctor` 随上一条调整：子模块里有未提交的修改仍判失败，但说明从“应保持只读”改为“提交并推送，或撤销”；新增 `kit:remote` 检查，套件有未推送的提交、当前分支落后上游、或两者分叉时提醒。实机发现：子模块里的本地套件分支可能停在很早的提交上，只切分支不取最新就会改在过时的版本上；漏了推送，工作区指针会指向远端没有的提交，别人克隆不了。
- `doctor` 的记忆检查把总数与生效数分开写：“12 张卡片，生效 8（常驻协议 1、坑卡 1、决策 6）”。此前写作“12 张卡片（常驻协议 1、坑卡 1、决策 6）”，括号里只数生效中的卡，总数却把已退役的也算进去，两处对不上。在伞仓库上整理完首批卡片后自检时发现。
- `doctor` 按套件目录取 `.gitmodules` 的条目：`read_gitmodules` 改用 `configparser` 按 section 解析，返回 `{路径: {name, url, branch, path}}`。此前逐行取值，工作区里有多个子模块时后一个条目覆盖前一个，别的子模块的分支、地址被算到套件头上。
- `memory recall` 带关键词时必含阶段内生效中的常驻协议，排在最前，理由标“常驻协议（必读）”，不受条数上限挤占；`--no-protocols` 可关。只因“必读”带上的协议不计入关键词命中。此前带关键词的召回把没命中关键词的协议过滤掉了。
- `memory recall` 的触发词匹配收严：纯 ASCII 的词不足 3 个字符（如 `id`、`go`）只在完全相等时算命中，够长的也要作为整词出现在对方里；中文仍按互相包含匹配。此前 `id` 命中 `width`、`go` 命中 `good`。
- `memory recall` 新增 `--role`：只召回写给该角色的卡（卡片 front matter 的 `roles`），没写 `roles` 或含 `*` 的卡对所有角色适用。通用坑卡已有的 `roles` 字段由此生效。
- `load_usage` 按（编号、日期）去重计算命中天数。此前按行累加，并发追加或 git 合并出的同日重复行会把只用过一天的坑卡凑成“可转硬检查”。命中记录里出现合法 JSON 但不是对象的行（如 `123`）时，带关键词的召回此前直接崩溃，现在跳过。
- 受管文件里的命令按安装方式渲染：配置 `installMode` 为 `global` 时是 `lwk`，子模块方式（含没写这一项的旧配置）仍是 `python -X utf8 <套件目录>/bin/lwk.py`。AGENTS.md 托管段补一句 macOS／Linux 上命令里的 `python` 写作 `python3`。
- 中期评审修补：Claude Code 不再生成宿主不读的 `.claude/hooks.lwk.json` 留底（`.claude/` 目录保持干净，条目合并与语义比对不变）；Antigravity 的 hook 命令按其工作目录（hooks.json 所在的 `.agents/`）写成 `../<套件目录>/bin/lwk.py` 相对路径，子模块模式此前会找不到文件；派单指引修正 `share`／`branch`／`inherit` 的工作区语义并补上 `define_subagent(EnableWriteTools=False)` 与 `run_workflow`；`pkg check` 只豁免当前包自己的目录、候选池与运行态（记忆卡与别的包目录须显式进白名单）；改名的原路径一并算改动，堵住“把白名单外文件改名挪进白名单”的逃逸。
- packs 收敛为四个对齐 v2 的核心角色（lead／builder／challenger／integrator，frontmatter 只留 name／description，命令全部换成 `lwk pkg`／`inbox`／`memory`）；20 个旧细分角色移到 `docs/legacy-packs/` 存档并注明非活跃契约。workflows 去掉本机硬编码路径，`agent()` 支持 `model`／`typeName` 调档位，README 写明 `parallel()` 的 fail-fast 边界与分批容错建议；`lwk accept` 等 v1 词汇清零（有测试锁定）。

### 移除（v2 分支；v1 实现保留在 `main`）

- v1 引擎（`memory.py`、`packer.py`、`schema.py`、`adapters.py`）与其测试：派单、收件、记忆引擎将按新设计移植。
- `bootstrap` 命令及它写出的角色投射与技能副本。
- 仓库内自带的 `.lwk/` 运行态、`.claude/agents/` 角色文件、`.agents/skills/` 技能副本。
- v1 格式的通用坑库（`memory/global_pitfalls.jsonl` 与由它渲染的 `GLOBAL_PITFALLS.md`），已迁成 `memory/cards/` 下的卡片。
