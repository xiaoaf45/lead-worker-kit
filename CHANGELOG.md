# 变更记录

本文件记录 lead-worker-kit 各版本的变更。`main` 为 v1，`v2` 分支的开发从 2.0.0a0 开始。

## [2.0.0a0] - 未发布（框架阶段）

### 新增

- `lwk init`：一条命令建工作区——`git init`、挂套件子模块、写 `.lwk/config.json`，然后同步受管文件。可重复运行；套件已在工作区内时不重复添加子模块；可预期的错误在动盘之前报出。
- `lwk sync`：按当前套件版本刷新受管内容。幂等，受管内容之外一律不碰。受管内容为：AGENTS.md 的 LWK 托管段、CLAUDE.md、`.gitignore` 受管块、`lwk-dispatch` 技能、`.claude/skills` 链接与目录骨架。
- `lwk doctor`：核对套件子模块、技能链接、受管文件是否最新，以及有没有“该忽略却被跟踪”的文件、必备文件是否入库、任务档案是否登记地图。失败项非零退出。
- `lwk/policy.py`：工作区入库与忽略口径的唯一真源，同时驱动 `.gitignore` 受管块的渲染和 `doctor` 的核对。
- `templates/`：工作区协作规范通用段、LWK 托管段、CLAUDE.md、MAP.md、配置与调度技能模板。
- `tests/test_install.py`：13 项测试，覆盖首次生成、幂等、恢复、用户内容保护、v1 技能副本迁移、口径违规检出、标记异常拒绝。

### 变更

- 版本号改由 `VERSION` 文件读取。
- 技能入口统一为 `.agents/skills`；`.claude/skills` 是指向它的链接（符号链接，无权限时降级为目录联接）。
- 写文件先落临时文件再改名，改名遇占用退避重试；内容不变不写。
- 状态锚点改为配置项 `stateAnchor`，不再渲染进托管段。

### 移除（v2 分支；v1 实现保留在 `main`）

- v1 引擎（`memory.py`、`packer.py`、`schema.py`、`adapters.py`）与其测试：派单、收件、记忆引擎将按新设计移植。
- `bootstrap` 命令及它写出的角色投射与技能副本。
- 仓库内自带的 `.lwk/` 运行态、`.claude/agents/` 角色文件、`.agents/skills/` 技能副本。
