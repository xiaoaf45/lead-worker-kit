# LWK 的 Antigravity 插件

只打包两样东西：**`lwk-dispatch` 派单与执行规程技能**和 **四个核心角色**（lead／builder／challenger／integrator，与 `packs/core/roles/` 逐字同步）。**不含 `hooks.json`**——按项目决策（工作区记忆卡 DEC-007），宿主 Hook 只注册到项目级配置，由 `lwk sync` 写到各工作区的 `.agents/hooks.json`，绝不进入用户级。

## 安装（两步）

1. 安装全局 CLI（Hook 与命令都需要它）。套件还没有发布到 PyPI，发布之前从套件检出安装；发布之后把 `<套件目录>` 换成 `lead-worker-kit`：

   ```bash
   pipx install <套件目录>          # 或 uv tool install <套件目录>
   pipx install lead-worker-kit     # 发布后的写法
   ```

2. 把本目录复制或链接到 Antigravity 的插件目录：

   ```bash
   # Windows PowerShell（链接）
   New-Item -ItemType Junction -Path "$env:USERPROFILE\.gemini\config\plugins\lwk" -Target "<本目录>"
   # 或直接复制
   Copy-Item -Recurse "<本目录>" "$env:USERPROFILE\.gemini\config\plugins\lwk"
   ```

   重启 Antigravity 后，`lwk-dispatch` 技能与四个角色即可用。

## 在工作区里启用 Hook（项目级，随仓库走）

```bash
cd <你的工作区>
lwk adapter enable antigravity     # 写 .lwk/config.json 的 harnesses
lwk sync                           # 维护 .agents/hooks.json 里的 lwk 组（别的组不动）
lwk adapter disable antigravity    # 停用；之后运行 lwk sync，会清掉 LWK 的条目
```

要生成 hook 配置，把 `.lwk/config.json` 的 `hooksEnabled` 设为 `true`（或 `lwk init --enable-hooks`）。
非 LWK 工作区里这些 hook 一律静默放行。

## 与套件的同步

本目录的 `SKILL.md` 与 `agents/*.md` 是套件模板的同步副本，由套件仓库的单测（`tests/test_plugin.py`）锁定逐字一致；
改了 `templates/skills/lwk-dispatch/SKILL.md` 或 `packs/core/roles/*.md`，请同步更新这里的副本（测试会拦住漂移）。
