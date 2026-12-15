## Lead-Worker 协同（LWK 托管段）

本段由 `${cli} sync` 按套件版本生成，勿手改。

- **套件**：${kit_where}，在工作区根目录以 `${cli}` 调用${cli_note}。
- **发现套件问题就修，不要绕**：Lead 在工作中发现套件的缺陷、缺口，或说明与实际不符（命令出错、自检误报、规程行不通、缺功能），当场修复套件。不在工作区里打补丁绕过去，不手改受管文件，也不只是记下来留到以后。理由：绕过去的做法只对一个工作区有效，问题会在每个工作区重复出现；修在套件里，所有工作区一起受益。worker 发现的，在交件里报给 Lead。步骤：
  1. 切到套件分支并取最新：`git -C ${kit_dir} switch ${kit_ref} && git -C ${kit_dir} pull --ff-only`。子模块平时停在游离 HEAD 上，本地分支也可能落后；在游离 HEAD 或过时的版本上改，提交不属于任何分支，或改在旧代码上。
  2. 在 `${kit_dir}/` 里修：补测试，更新 `CHANGELOG.md`，按套件仓库 `AGENTS.md` 的开发规范验证。
  3. 在套件仓库提交：`git -C ${kit_dir} commit`。提交说明沿用中文 `<类型>: <摘要>`；改了 `templates/skills/` 加 `[skill]`。**推送前先经用户确认**：把待推送的提交（提交号与摘要）报给用户，同意后再执行 `git -C ${kit_dir} push origin ${kit_ref}`。
  4. 回到工作区收尾：`${cli} sync` 刷新受管文件，`${cli} doctor`，把子模块指针与受管文件一并提交。
  工作区推送到远端之前，套件的提交必须已经在远端上，否则别人克隆不了。用户尚未确认或不同意推送时，提交留在本地并如实报告，不要把工作区推送到远端；此时 `${cli} doctor` 会提醒提交未推送。
- **技能**：只在 `.agents/skills` 维护；`.claude/skills` 是指向它的链接，只服务 Claude Code。
- **入库口径**：记忆（`.lwk/memory`）、候选池（`.lwk/inbox.jsonl`）、派单记录（`.lwk/records`）与配置入库；沙箱、视图、缓存、锁不入库。
- **记忆**：一卡一文件，放 `.lwk/memory/`，分常驻协议、坑卡、决策三类。开始一轮工作时先 `${cli} memory recall --stage <阶段> [--query 词…]`；做出决定或踩坑，当场 `${cli} memory add`；收件带回的候选当场裁定，不积压。阶段停靠时 `${cli} memory review`，按清单整理；问题修进工具后，对应的卡退役并写明由谁接管。
- **派单与执行**：Lead 派单、worker 执行与交件、记忆随派单带出去随交件带回来，规程见 `.agents/skills/lwk-dispatch`。派单 `lwk pkg create`（冻结输入，必交文件用 `--output`。直派用 `--light --host <宿主>`，由 Lead 按真实通知登记 `lwk pkg event`），收件 `lwk pkg check` 通过后 `accept`，候选当场 `lwk inbox` 裁定，进度看 `lwk status`；worker 会话以 `LWK_ACTIVE_PKG=<编号>` 认领包，启用的 hook 只覆盖宿主送达的事件。收件不授予业务批准。
- **工作模式与退修**：`${cli} mode` 查看或切换工作模式——`prototype` 原型探索（单会话快速迭代、按需建包）／`production` 严审交付（缺省）。盲审缺陷按 P0（阻断）／P1（建议）／P2（边缘）分级，仅 P0 允许触发退修；退修超过上限（production 2 轮、prototype 1 轮）自动挂起 `escalated`，交有权人拍板。
- **提交前**：运行 `${cli} doctor`，有失败项先处理再提交。
