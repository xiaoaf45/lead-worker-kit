# 跨工作区通用避坑总表（GLOBAL PITFALLS）

> 本文件由 `lwk` 从同目录 `.jsonl` 真源自动渲染生成，请通过 `lwk` CLI 更新条目，勿手改表结构。

| ID | 状态 | 适用角色 | 标题 | 注入/生效/拦截 |
|---|---|---|---|---|
| `GPIT-001` | active | lead, * | 异步子任务超时或状态滞后不等于未送达 | 0/0/0 |
| `GPIT-002` | active | builder, product-spec-owner, product-planner, system-architect, * | 草案与备选方案严禁混同为已批准生效行为 | 0/0/0 |
| `GPIT-003` | active | source-collector, cross-verifier, product-planner, builder | 同源转载与二次引用不得重复计为独立观测样本 | 0/0/0 |
| `GPIT-004` | active | source-collector, cross-verifier, hardware-cost-analyst, product-planner, challenger | 时效敏感数据须核定指标所属期而非采集或转载日期 | 0/0/0 |
| `GPIT-005` | active | software-builder, integrator, lead, * | 跨平台工作流对账前须统一做 POSIX 正斜杠路径归一化 | 0/0/0 |
| `GPIT-006` | active | lead | 禁止在临时 Scratch 会话中充当正式项目 Lead 派发共享目录任务 | 0/0/0 |
| `GPIT-007` | active | lead, integrator, adversarial-fact-checker, challenger | 多源批处理抽样复核严禁按展平顺序直接 slice(0, N) 截断 | 0/0/0 |
| `GPIT-008` | active | lead, challenger, security-reviewer, adversarial-fact-checker | 正式独立复核须保持作者与红审上下文隔离且优先异构模型 | 0/0/0 |

## GPIT-001 · 异步子任务超时或状态滞后不等于未送达

- **状态**：active
- **适用角色**：lead, *
- **触发词**：timeout, stalled, delegate, subagent, 超时, 重发, 派发, 轮询
- **路径范围**：*
- **现象**：异步派发子任务在短窗口内未显示运行中或返回等待超时，盲目重发导致两个实例同时写同一目标文件产生覆盖冲突。
- **处置**：严禁盲目重发或循环轮询；先检查子任务真实状态、会话记录及分配沙箱目录内是否已有落盘痕迹，确认未送达或已取消后再重派。
- **核对判据**：重派操作前须附原任务状态核查记录或调用取消接口确认旧实例终止。
- **证据来源**：实战提炼自多代理并发调度 PIT-001

## GPIT-002 · 草案与备选方案严禁混同为已批准生效行为

- **状态**：active
- **适用角色**：builder, product-spec-owner, product-planner, system-architect, *
- **触发词**：draft, alternative, backup, option, 草案, 初稿, 备选, 授权, 立项, 采购
- **路径范围**：*
- **现象**：上游仅批准起草方案或保留多条备选路线，执行者在规格或代码中把未采纳备选写成已启用默认回退，甚至越权派下游改实现。
- **处置**：正文与回执必须将已选定项、备选项、待有权人裁决项严格分列；授权不随交接自动放大，仅执行本工作包明示允许动作。
- **核对判据**：交件回执 selectedVsAlternativesSeparated 为 true，待批事项全部单列于 pendingDecisions。
- **证据来源**：实战提炼自多角色交接审计 PIT-002

## GPIT-003 · 同源转载与二次引用不得重复计为独立观测样本

- **状态**：active
- **适用角色**：source-collector, cross-verifier, product-planner, builder
- **触发词**：source, citation, repost, duplicate, sample, 转载, 引用, 样本, 去重, 信源
- **路径范围**：*
- **现象**：多篇二手报告或文档引用同一底层公告/实验记录，直接累加计数造成样本充足假象，或把引用关系写成全文核对一致。
- **处置**：分开登记原始发布主体、底层记录标识与独立观测批次；同源转载归并为一条底层证据，未核实原件之处显式标未说明。
- **核对判据**：每条核心证据可追溯至底层原始出处与行号定位，无二手转载重复充数。
- **证据来源**：实战提炼自多库取证审计 PIT-003

## GPIT-004 · 时效敏感数据须核定指标所属期而非采集或转载日期

- **状态**：active
- **适用角色**：source-collector, cross-verifier, hardware-cost-analyst, product-planner, challenger
- **触发词**：price, cost, bom, financial, year, expired, 价格, 报价, 财报, 成本, 年份, 所属期
- **路径范围**：*
- **现象**：新近网页或汇总表重述多年前的旧报价、旧财报均价，执行者按网页发布日期误判为最新行情，甚至用新分母配过期分子做派生计算。
- **处置**：财报看指标所属报告期、价格看实际报价/成交时点、统计看测量期；超出项目有效时间窗或所属期不明的数值一律标缺口并封存，禁止据此估价或排序。
- **核对判据**：所有核心数值与派生公式输入均标明真实所属期间，无跨期错配计算。
- **证据来源**：实战提炼自商业与BOM成本复核 PIT-004

## GPIT-005 · 跨平台工作流对账前须统一做 POSIX 正斜杠路径归一化

- **状态**：active
- **适用角色**：software-builder, integrator, lead, *
- **触发词**：path, backslash, windows, missing, workflow, 路径, 反斜杠, 漏件
- **路径范围**：**/*.js, **/*.py, **/*.ts
- **现象**：Windows 环境下输入参数含反斜杠 `\` 而子代理返回正斜杠 `/`，脚本直接用 `===` 比较字符串导致已交文件被误判为缺失。
- **处置**：所有文件路径进入集合比对、白名单匹配或回执登记前，统一转换为相对项目根的 POSIX 正斜杠格式（去除前导 `./`）。
- **核对判据**：路径比对逻辑在 Windows 反斜杠与 POSIX 正斜杠混合输入下均零误报。
- **证据来源**：实战提炼自 13-Agent 动态工作流实跑复盘

## GPIT-006 · 禁止在临时 Scratch 会话中充当正式项目 Lead 派发共享目录任务

- **状态**：active
- **适用角色**：lead
- **触发词**：scratch, workspace, worktree, cwd, 工作区, 目录错位
- **路径范围**：*
- **现象**：在未绑定业务仓库的 Scratch 临时会话中发起子任务，导致相对路径解析与子代理产物全部落入临时目录而非目标项目仓。
- **处置**：派单前先通过 lwk status 核验解析到的 workspace 根路径与目标项目一致；共享检出任务必须在绑定该项目的正式线程内发起。
- **核对判据**：work_order.json 记录的工作区根路径与目标 Git 仓库一致。
- **证据来源**：实战提炼自 T3 多项目线程调度复盘

## GPIT-007 · 多源批处理抽样复核严禁按展平顺序直接 slice(0, N) 截断

- **状态**：active
- **适用角色**：lead, integrator, adversarial-fact-checker, challenger
- **触发词**：slice, sample, cap, truncate, parallel, 抽样, 截断, 配额, 多源
- **路径范围**：workflows/**, **/*.js, **/*.py
- **现象**：多份文件合并后直接取前 N 条送审，导致配额被排在第一位的文档完全垄断，后续文档零条受检却看似已完成抽检。
- **处置**：设复核上限时必须按来源文件或模块分桶均衡分配配额（或轮询交错抽样），并将未覆盖条数显式记入日志与回执，严禁静默截断。
- **核对判据**：抽样结果覆盖全部非空输入分片，且未检余量显式披露。
- **证据来源**：实战提炼自三库并行工作流实跑复盘

## GPIT-008 · 正式独立复核须保持作者与红审上下文隔离且优先异构模型

- **状态**：active
- **适用角色**：lead, challenger, security-reviewer, adversarial-fact-checker
- **触发词**：review, audit, red-team, blind, 复核, 红审, 盲审, 自检
- **路径范围**：*
- **现象**：在原作者同一会话或完全同构模型上顺向审稿，极易顺着生成惯性放过隐蔽逻辑漏洞，或将未做校准的普通读审包装为全面通过。
- **处置**：每次复核均新建独立洁净上下文并优先路由至异构模型引擎（如 Claude/Gemini 主笔交 Codex 盲审）；未执行基准校准或实机测试的项一律如实标入 notRunChecks。
- **核对判据**：challenger 回执引擎与主笔引擎满足异构隔离要求，且未执行项零隐瞒。
- **证据来源**：实战提炼自跨模型红蓝复核制度
