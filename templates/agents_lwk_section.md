## Lead-Worker 协同（LWK 托管段）

本段由 `${cli} sync` 按套件版本生成，勿手改。

- **套件**：子模块 `${kit_dir}`（跟踪分支 `${kit_ref}`），在工作区根目录以 `${cli}` 调用。套件目录只读：要改套件，去套件仓库改并提交，再更新子模块指针。
- **技能**：只在 `.agents/skills` 维护；`.claude/skills` 是指向它的链接，只服务 Claude Code。
- **入库口径**：记忆（`.lwk/memory`）、候选池（`.lwk/inbox.jsonl`）、派单记录（`.lwk/records`）与配置入库；沙箱、视图、缓存、锁不入库。
- **提交前**：运行 `${cli} doctor`，规程见 `.agents/skills/lwk-dispatch`。
