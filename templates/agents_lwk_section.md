## Lead-Worker 协同（LWK 托管段）

本段由 `${cli} sync` 按套件版本生成，勿手改。

- **套件**：子模块 `${kit_dir}`（跟踪分支 `${kit_ref}`），在工作区根目录以 `${cli}` 调用。
- **发现套件问题就修，不要绕**：Lead 在工作中发现套件的缺陷、缺口，或说明与实际不符（命令出错、自检误报、规程行不通、缺功能），当场修复套件。不在工作区里打补丁绕过去，不手改受管文件，也不只是记下来留到以后。理由：绕过去的做法只对一个工作区有效，问题会在每个工作区重复出现；修在套件里，所有工作区一起受益。worker 发现的，在交件里报给 Lead。步骤：
  1. 切到套件分支并取最新：`git -C ${kit_dir} switch ${kit_ref} && git -C ${kit_dir} pull --ff-only`。子模块平时停在游离 HEAD 上，本地分支也可能落后；在游离 HEAD 或过时的版本上改，提交不属于任何分支，或改在旧代码上。
  2. 在 `${kit_dir}/` 里修：补测试，更新 `CHANGELOG.md`，按套件仓库 `AGENTS.md` 的开发规范验证。
  3. 在套件仓库提交并推送：`git -C ${kit_dir} push origin ${kit_ref}`。提交说明沿用中文 `<类型>: <摘要>`；改了 `templates/skills/` 加 `[skill]`。
  4. 回到工作区收尾：`${cli} sync` 刷新受管文件，`${cli} doctor`，把子模块指针与受管文件一并提交。
  工作区的子模块指针只能指向套件远端上已有的提交，否则别人克隆不了。推送不成功时保留本地提交并如实报告，在推送完成前不要把工作区推送到远端；此时 `${cli} doctor` 会提醒提交未推送。
- **技能**：只在 `.agents/skills` 维护；`.claude/skills` 是指向它的链接，只服务 Claude Code。
- **入库口径**：记忆（`.lwk/memory`）、候选池（`.lwk/inbox.jsonl`）、派单记录（`.lwk/records`）与配置入库；沙箱、视图、缓存、锁不入库。
- **提交前**：运行 `${cli} doctor`，规程见 `.agents/skills/lwk-dispatch`。
