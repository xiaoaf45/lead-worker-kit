# lead-worker-kit 母仓地图

更新于 2026-11-27。

| 路径 | 用途 |
|---|---|
| [README.md](README.md) | 套件架构说明、Git Submodule / Subtree 挂载指南与全生命周期 CLI 速查手册 |
| [bin/lwk.py](bin/lwk.py) · [lwk/](lwk/__init__.py) | 零依赖 Python 3.8+ 核心引擎（分级判据、JSON Schema 回执强校验、无索引双层记忆扫描、单源打包去重、多端适配器） |
| [memory/global_pitfalls.jsonl](memory/global_pitfalls.jsonl) · [可读总表](memory/GLOBAL_PITFALLS.md) | 跨工作区通用避坑库真源与自动渲染 Markdown 视图（预置实战 `GPIT-001`～`GPIT-008`） |
| [packs/core/](packs/core/pack.json) | 必选通用四元角色底座（`lead` / `builder` / `challenger` / `integrator`） |
| [packs/swe/](packs/swe/pack.json) | 软件研发领域包（架构师 / 开发工程师 / 测试工程师 / 代码安全红审员，默认 Worktree 隔离） |
| [packs/planning/](packs/planning/pack.json) | 通用产品策划与系统工程包（策划 / 规格主笔 / 系统架构 / 器件成本 / 验证追溯总工） |
| [packs/research/](packs/research/pack.json) | 深度调研取证包（分片采集 / 跨源去重对账 / 对抗式事实核查） |
| [workflows/](workflows/README.md) | 内环确定性批处理模板库（`parallel-extract` 多源提取时效硬闸 & `matrix-audit` 全分母穿透核查，双引擎 `.js`/`.py`） |
| [tests/test_lwk_suite.py](tests/test_lwk_suite.py) | 全套单元与真实 Git Submodule 挂载端到端集成测试 |
