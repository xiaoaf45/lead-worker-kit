---
name: lwk-dispatch
description: 通用 Lead-Worker 分级派单、跨引擎编排（T3 MCP / Workflow / CLI）与双层记忆避坑闭环执行技能。当需要拆解多角色任务、派发子代理、组织异构盲审、恢复断点或管理项目踩坑记忆时使用。
---

# LWK 通用分级调度与记忆闭环规程

本工作区已挂载 `lwk` 通用套件（启用领域包：`core, swe`）。所有 CLI 命令均在工作区根目录运行：`python -X utf8 bin/lwk.py <subcommand>`。

## 1. 标准五步执行流

1. **定级与开单**：
   - 先运行 `python -X utf8 bin/lwk.py status`（或读 `.lwk/HANDOFF.md`）确认现场；
   - 用 `python -X utf8 bin/lwk.py tier --files <N> --sources <M> [--cross-module] [--requires-authority]` 判定 Tier S/M/L；
   - Tier M/L 执行 `python -X utf8 bin/lwk.py open-task --task <ID> --title <标题> --goal <目标> --tier <M|L>`。
2. **单源打包与自动召回记忆**：
   - 运行 `python -X utf8 bin/lwk.py pack --pkg <包名> --role <角色> --engine <claude|codex|antigravity|cli> --goal <包目标> [--inputs ...] [--write-globs ...]`；
   - 打包器会自动冻结输入文件 SHA256、扫描注入 Global+Local 命中的 `DEC/PIT`、对原生 Claude 角色自动省去正文重复粘贴，并在 `.lwk/sandboxes/<task>/<pkg>/` 生成 `prompt.md` 与 `work_order.json`。
3. **按当前宿主环境选择投递手段（不锁死单一工具）**：
   - **在 T3 Code 外环跨引擎编排中**：先调一次 `orchestrator_capabilities`；用 `delegate_task(mode='async', isolation='worktree'|'shared', target={providerInstanceId, model}, task=<prompt.md全文>)` 并发派发；**严禁轮询**，直接结束轮次等待完成事件自动唤醒。
   - **在同构高扇出批处理中（>=3 个同结构分片）**：优先调用 `.lwk-kit/workflows/parallel-extract` 或 `matrix-audit`（Claude 用 `.js` 命名并发池版，Antigravity 用 `.py` `run_workflow` 版），在纯代码层完成路径归一、去重与均衡抽样，再把异常汇总交外环处理。
   - **在纯命令行 / CI 无头环境中**：使用 `lwk payload --pkg <包名> --adapter cli` 导出标准命令执行。
4. **异构独立盲审（Challenger）**：
   - Tier M/L 必须新建独立复核包：`python -X utf8 bin/lwk.py pack --pkg review-1 --role challenger --meta-role challenger --engine codex --forbid-engine <主笔引擎> ...`，在洁净上下文中盲审，严禁在原主笔会话自审。
5. **强回执核销与记忆沉淀**：
   - 收件运行 `python -X utf8 bin/lwk.py accept --pkg <包名> [--land <正式目标目录>]`；脚本自动核验写入白名单、磁盘真实 SHA256 与每条注入 `DEC/PIT` 的核销说明，并将回执上报的 `candidatePitfalls` 收入 `.lwk/inbox.jsonl`；
   - 用 `python -X utf8 bin/lwk.py inbox list` / `inbox approve <INB-ID>` 一键转正项目记忆；跨项目通用坑用 `python -X utf8 bin/lwk.py promote <LPIT-ID>` 晋升回母仓。
