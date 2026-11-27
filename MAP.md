# lead-worker-kit 母仓地图

更新于 2026-11-27（v1.1.0）。

| 路径 | 用途 |
|---|---|
| [README.md](README.md) | 套件架构说明、Git Submodule / Subtree 挂载指南、五大领域包 24 专家矩阵与全生命周期 CLI 速查手册 |
| [bin/lwk.py](bin/lwk.py) · [lwk/](lwk/__init__.py) | 零依赖 Python 3.8+ 核心引擎（分级判据、JSON Schema 回执强校验、无索引双层记忆扫描、单源打包去重、Frontmatter 工具最小权限与模型档位多端投射、`lwk roles` 目录查询） |
| [memory/global_pitfalls.jsonl](memory/global_pitfalls.jsonl) · [可读总表](memory/GLOBAL_PITFALLS.md) | 跨工作区通用避坑库真源与自动渲染 Markdown 视图（预置实战 `GPIT-001`～`GPIT-008`） |
| [packs/core/](packs/core/pack.json) | 必选通用四元角色底座（`lead` / `builder` / `challenger` / `integrator`，共 4 角色） |
| [packs/swe/](packs/swe/pack.json) | 软件研发全栈专家包（`system-architect` / `software-builder` / `frontend-ui-specialist` / `backend-api-specialist` / `debugger-investigator` / `devops-infra-engineer` / `qa-tester` / `security-reviewer`，共 8 角色，默认 Worktree 隔离） |
| [packs/planning/](packs/planning/pack.json) | 通用产品策划与系统工程包（`product-planner` / `product-spec-owner` / `ux-interaction-designer` / `systems-architect` / `hardware-cost-analyst` / `verification-lead`，共 6 角色） |
| [packs/research/](packs/research/pack.json) | 深度调研取证与对抗核查包（`source-collector` / `cross-verifier` / `evidence-synthesizer` / `adversarial-fact-checker`，共 4 角色） |
| [packs/data-ai/](packs/data-ai/pack.json) | 评测基准与智能体工作流工程包（`eval-calibration-designer` / `workflow-prompt-engineer`，共 2 角色） |
| [workflows/](workflows/README.md) | 内环确定性批处理模板库（`parallel-extract` 多源提取时效硬闸 & `matrix-audit` 全分母穿透核查，双引擎 `.js`/`.py`） |
| [tests/test_lwk_suite.py](tests/test_lwk_suite.py) | 全套单元、24 专家结构与权限审计及真实 Git Submodule / Subtree 挂载端到端集成测试 |
