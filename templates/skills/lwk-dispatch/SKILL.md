---
name: lwk-dispatch
description: LWK 套件在工作区的使用规程，涵盖安装与同步、提交前自检，以及派单、收件与记忆闭环的入口。需要初始化或同步工作区、提交前自检，或使用 LWK 的派单与记忆功能时使用。
---

# LWK 规程

本工作区以 git 子模块 `${kit_dir}`（跟踪分支 `${kit_ref}`）使用 LWK。命令前缀是 `${cli}`，在工作区根目录运行。项目专属的派单约定见 `AGENTS.md`「项目派单约定」；与本文冲突时，以项目约定为准。本文件由 `lwk sync` 生成，勿手改。

## 1 安装与同步

- **克隆工作区后**：`git submodule update --init`，再运行 `${cli} sync`，恢复技能链接与受管文件。
- **更新套件**：套件仓库有新提交后，`git submodule update --remote ${kit_dir}`，运行 `${cli} sync`，把子模块指针和受管文件一并提交。
- **新建工作区或接入已有项目**：运行套件仓库的一键接入脚本 `docs/setup.py`，不用先 clone 套件。目标目录不存在则凭空新建伞仓库，已存在则只接入。
  - Linux / macOS，托管端支持 `git archive --remote`（如 GitLab）：`git archive --remote=<套件仓库地址> ${kit_ref} docs/setup.py | tar -x -O | python3 - <目标目录>`
  - GitHub 不支持 `git archive --remote`：`curl -fsSL <原始文件地址> | python3 - <目标目录>`
  - Windows：命令名用 `python -X utf8`，没有 `python3`；Git Bash 可用上面的管道写法。PowerShell 与 cmd 不要用管道传脚本（会把脚本里的中文换成问号），改让 Python 自己取：`python -X utf8 -c "import urllib.request as u;exec(u.urlopen('<原始文件地址>').read())" <目标目录>`
  - 也可以分步：`git init -b main` 后 `git submodule add -b ${kit_ref} <套件仓库地址> ${kit_dir}`，再运行 `${cli} init`。

## 2 提交前自检

运行 `${cli} doctor`。它核对四类事：套件子模块是否检出、有没有未提交的修改和未推送的提交；技能链接是否指向 `.agents/skills`；受管文件是否与套件一致；有没有“该忽略却被跟踪”的文件。有失败项先处理再提交。

## 3 发现套件问题

规程见 `AGENTS.md` 的 LWK 托管段「发现套件问题就修，不要绕」：切到套件分支并取最新，在 `${kit_dir}/` 里修，在套件仓库提交（推送前先经用户确认），再回到工作区提交子模块指针。验证命令在 `${kit_dir}/` 目录下运行：`python -X utf8 -m py_compile <改动的文件>`、`python -X utf8 -m unittest discover -s tests`。

## 4 派单、收件与记忆闭环

v2 的派单与记忆引擎尚未接入（框架阶段）。当前只使用第 1–3 节；不要按 v1 的用法运行 `pack`、`accept`、`inbox` 等命令。
