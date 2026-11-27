# lead-worker-kit 工作区协作规范

所有会话遵守格赖斯语用准则，简明沟通，以可复现验证结果作为交付依据。

<!-- LWK:BEGIN -->
## Lead-Worker 通用协同与记忆避坑协议（LWK 托管段）

- **已挂载领域包**：`core, swe` ｜ **已启用适配层**：`t3, claude, codex`
- **接班第一动作**：任何新会话、压缩恢复或切换模型后，先读 `.lwk/HANDOFF.md` 与 `.lwk/memory/DECISIONS.md`，10 秒对齐当前在途状态与不可推翻决策锚。
- **任务三档分级（严禁小活穿重甲）**：
  1. **Tier S（单点快修/确定性脚本）**：Lead 直接完成 + 本地验证闭环，无需拆多包。
  2. **Tier M（模块开发/单册重构/UI评审）**：`python -X utf8 bin/lwk.py pack` 组装工作包 → 隔离写入（代码用 `worktree`，文档用 `.lwk/sandboxes/`）→ 1 次异构模型 Challenger 独立盲审 → `python -X utf8 bin/lwk.py accept` 强校验回执。
  3. **Tier L（多源取证/跨模块基线战役）**：`open-task` → 内环批处理 Workflow（同构高扇出）+ 外环跨引擎专业主笔 → 异构引擎盲审 → `python -X utf8 bin/lwk.py accept` → 有权人拍板停靠。
- **三权分立铁律**：唯一写入者（Builder）≠ 独立复核者（Challenger，须异构上下文，严禁改稿）≠ 真实范围/预算批准人（Human Authority）。已选与备选必须分列。
- **双层记忆闭环**：派单前由 `lwk pack` 自动扫描注入命中的 `DEC/GPIT/LPIT`；交件回执必须逐条填写 `memoryChecks` 核销证据，新发现的坑或决策随回执填入 `candidatePitfalls` / `candidateDecisions` 自动入 `.lwk/inbox.jsonl`，由 Lead 执行 `inbox approve` 转正；普适经验用 `promote` 回流 `.lwk-kit` 母仓。
<!-- LWK:END -->
