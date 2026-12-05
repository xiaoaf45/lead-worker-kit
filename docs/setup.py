#!/usr/bin/env python3
"""LWK 工作区一键接入脚本（lead-worker-kit，v2 分支）。

把套件仓库以 git 子模块挂进项目仓库，并初始化工作区。协作规范、忽略规则、技能链接等
受管文件不在本脚本里生成，而是调用子模块里的 `bin/lwk.py init`，由套件按它自己的版本生成。

注意：git archive 的分支参数只决定本脚本的版本，不决定工作区跟踪的套件分支；
后者由 --kit-ref（缺省 v2）控制。

用法：
    凭空新建一个空的伞仓库（目标目录不存在或为空）：
        python3 setup.py ~/work/my-project

    接入已有项目（目标目录已是 git 仓库，或已有文件但还不是仓库）：
        python3 setup.py ~/work/existing-project

    克隆已存在的伞仓库（含子模块）并恢复受管文件：
        python3 setup.py ~/work/ws --workspace-repo <URL> [--workspace-branch <分支>]

    目标目录缺省为当前目录；不存在则创建（含父目录）。
    套件仓库地址缺省为 DEFAULT_KIT_URL；用内部镜像时加 --kit-url <地址>。

管道执行（无需先 clone 套件仓库）：
    托管端支持 git archive --remote（如 GitLab）时，二选一：
        git archive --remote=<套件仓库地址> v2 docs/setup.py | tar -x -O | python3 - ~/work/my-project
        python3 <(git archive --remote=<套件仓库地址> v2 docs/setup.py | tar -x -O) ~/work/my-project

    GitHub 不支持 git archive --remote，改用原始文件地址：
        curl -fsSL https://raw.githubusercontent.com/xiaoaf45/lead-worker-kit/v2/docs/setup.py \\
            | python3 - ~/work/my-project
        或让 Python 自己取脚本（不经 shell 管道，Windows 的 PowerShell 与 cmd 用这条）：
        python -X utf8 -c "import urllib.request as u;exec(u.urlopen('https://raw.githubusercontent.com/xiaoaf45/lead-worker-kit/v2/docs/setup.py').read())" F:\\work\\my-project

    Windows / Git Bash 注意：
        - 进程替换 <(...) 对原生 Windows Python 不可用（它收到的 /dev/fd 路径打不开），用上面
          “经标准输入喂给 python”的写法，命令名用 python 而不是 python3。
        - Windows PowerShell 5.1 不要用 irm | python，也不要在两条原生命令之间用管道传脚本
          （curl.exe | python 同样不行）：它会把字节按控制台编码解码一遍，中文要么被替换成问号，
          要么直接语法错。用上面“让 Python 自己取脚本”的写法，或先把脚本下载成文件再运行。
        脚本启动时会自检是否在传输中被损坏；被损坏就在动盘之前报错。

流程（新建与接入模式）：
    1. 目标目录不存在则创建；不是 git 仓库则 git init
    2. 套件子模块不存在则 git submodule add -b <套件分支>；已存在则跳过
    3. lwk init 生成受管文件与技能链接；lwk doctor 自检，有失败项即停
    4. 凭空新建时创建初始化提交点（--no-commit 可跳过），提交后再自检一次并回显结果；
       接入已有项目时不自动提交，只给出建议的 git add 命令，避免把项目里无关的改动一并提交

流程（克隆模式）：
    1. git clone --branch <分支>（缺省默认分支）→ 目标目录
    2. git submodule update --init
    3. lwk sync 恢复技能链接与受管文件；lwk doctor 自检

前置要求：Python 3.9 及以上、git。
"""

from __future__ import annotations

import argparse
import configparser
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# ─── 常量 ────────────────────────────────────────────────

DEFAULT_KIT_URL = "https://github.com/xiaoaf45/lead-worker-kit.git"
RAW_SETUP_URL = "https://raw.githubusercontent.com/xiaoaf45/lead-worker-kit/v2/docs/setup.py"
DEFAULT_KIT_REF = "v2"
DEFAULT_KIT_NAME = "lwk_v2"
MIN_PYTHON = (3, 9)

# ─── 传输自检 ────────────────────────────────────────────


def source_intact() -> bool:
    """脚本经某些管道传来时，中文会被替换成问号（Windows PowerShell 5.1 的 irm | python 即如此）。

    一侧写字面量、一侧写转义：字面量会跟着被损坏，转义不会。两者不等即脚本已损坏。
    那样跑下去提示信息和提交说明都会是乱码，必须在动盘之前停下。
    """
    return "套件" == "\u5957\u4ef6"

# ─── 输出工具 ────────────────────────────────────────────


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if sys.stdout.isatty() else text


def info(msg: str) -> None:
    print(_c("36", f"ℹ {msg}"))


def warn(msg: str) -> None:
    print(_c("33", f"⚠ {msg}"))


def error(msg: str) -> None:
    print(_c("31", f"✖ {msg}"))


def step(msg: str) -> None:
    print(_c("32", f"✔ {msg}"))


def run(cmd: list[str], cwd: Path | None = None, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    print(_c("2", f"  $ {' '.join(cmd)}"))
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"命令失败 (rc={proc.returncode}): {' '.join(cmd)}" + (f"\n{detail}" if detail else ""))
    return proc


# ─── git 小工具 ──────────────────────────────────────────


def is_local_url(url: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:[\\/]", url)) or url.startswith(("./", "../")) or os.path.isabs(url)


def git_prefix(url: str) -> list[str]:
    """本机路径的仓库需要放开 file 协议限制（Git 2.38+ 默认禁止）。"""
    return ["-c", "protocol.file.allow=always"] if is_local_url(url) else []


def declared_submodules(repo_root: Path) -> dict[str, tuple[str, str, str]]:
    """解析 .gitmodules：path → (name, url, branch)。"""
    gm = repo_root / ".gitmodules"
    if not gm.is_file():
        return {}
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(gm, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        return {}
    decl: dict[str, tuple[str, str, str]] = {}
    for sec in cp.sections():
        name = sec.split('"')[1] if '"' in sec else sec
        decl[cp.get(sec, "path", fallback="")] = (
            name,
            cp.get(sec, "url", fallback=""),
            cp.get(sec, "branch", fallback=""),
        )
    return decl


def find_kit(target: Path, default_name: str) -> str:
    """在 .gitmodules 里找含 bin/lwk.py 的子模块；找不到用缺省名。"""
    for sub_path in declared_submodules(target):
        if (target / sub_path / "bin" / "lwk.py").is_file():
            return sub_path
    return default_name


# ─── 步骤 1：仓库 ────────────────────────────────────────


def ensure_repo(target: Path) -> bool:
    """目标不是 git 仓库则 git init。返回本次是否为“凭空新建”（目标原先不存在或为空）。"""
    fresh = not target.exists() or not any(target.iterdir())
    target.mkdir(parents=True, exist_ok=True)

    if not (target / ".git").exists():
        parent = run(["git", "-C", str(target), "rev-parse", "--show-toplevel"], check=False, capture=True)
        if parent.returncode == 0 and parent.stdout.strip():
            info(f"目标目录位于另一个 git 仓库之内（{parent.stdout.strip()}），在此建立独立仓库")
        init = run(["git", "-C", str(target), "init", "-b", "main"], check=False)
        if init.returncode != 0:  # Git 2.28 之前不支持 -b
            run(["git", "-C", str(target), "init"])
            run(["git", "-C", str(target), "symbolic-ref", "HEAD", "refs/heads/main"])
        step("git 仓库已初始化（分支 main）")
    return fresh


# ─── 步骤 2：套件子模块 ──────────────────────────────────


def ensure_submodule(target: Path, url: str, ref: str, name: str) -> None:
    kit = target / name
    if (kit / ".git").exists():
        info(f"套件子模块 {name}/ 已存在，跳过添加")
        return

    decl = declared_submodules(target)
    if name in decl:
        # .gitmodules 已声明但尚未检出（例如克隆后没有初始化子模块）
        run(["git", "-C", str(target), *git_prefix(decl[name][1]), "submodule", "update", "--init", name])
        step(f"套件子模块 {name}/ 已检出")
        return

    if kit.exists() and any(kit.iterdir()):
        error(f"{kit} 是非空目录但不是子模块。请先移走或删除它，再运行本脚本。")
        sys.exit(1)

    run(["git", "-C", str(target), *git_prefix(url), "submodule", "add", "-b", ref, url, name])
    step(f"套件子模块 {name}/ 已添加（跟踪分支 {ref}）")


# ─── 步骤 3：交给套件初始化与自检 ────────────────────────


LAST_ENTRY = ""  # lwk() 最近一次实际用的命令前缀；结尾的“下一步”提示跟着它走


def lwk(target: Path, kit_name: str, *args: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    """调用 lwk：目录里有套件入口就用它（子模块方式，或 global 模式下就地初始化），否则用 PATH 上全局安装的 lwk。"""
    global LAST_ENTRY
    python = sys.executable or "python3"
    cli = target / kit_name / "bin" / "lwk.py"
    if cli.is_file():
        LAST_ENTRY = f"python -X utf8 {kit_name}/bin/lwk.py"
        return run([python, "-X", "utf8", str(cli), *args], cwd=target, check=check, capture=capture)
    global_lwk = shutil.which("lwk")
    if global_lwk:
        LAST_ENTRY = "lwk"
        return run([global_lwk, *args], cwd=target, check=check, capture=capture)
    error(f"找不到套件入口 {cli}，也没有全局安装的 lwk 命令。")
    sys.exit(1)


# ─── 步骤 4：初始化提交点（仅凭空新建） ──────────────────


def initial_commit(target: Path, kit_ref: str) -> None:
    ident = run(["git", "-C", str(target), "config", "user.email"], check=False, capture=True)
    if ident.returncode != 0 or not ident.stdout.strip():
        warn("未配置 git user.email，跳过初始化提交。配置后执行：git add -A && git commit")
        return
    run(["git", "-C", str(target), "add", "-A"])
    staged = run(["git", "-C", str(target), "diff", "--cached", "--quiet"], check=False, capture=True)
    if staged.returncode == 0:
        info("无待提交内容，跳过初始化提交")
        return
    run(["git", "-C", str(target), "commit", "-q", "-m", f"chore: 初始化工作区（LWK {kit_ref}）"])
    step("初始化提交点已创建")


def init_and_check(
    target: Path,
    kit_name: str,
    name: str | None,
    profile: str,
    show_check: bool,
    mode: str = "submodule",
    harnesses: list[str] | None = None,
    enable_hooks: bool = False,
) -> list[str]:
    """运行 lwk init --json 与 doctor。返回本次新生成或改动的受管文件。

    show_check 为假时不回显自检输出：凭空新建紧接着会创建初始化提交，提交前自检里的“尚未提交”
    提醒是多余的；提交之后再自检一次，那才是最终状态。
    """
    args = ["init", "--json", "--profile", profile, "--mode", mode]
    if name:
        args += ["--name", name]
    if harnesses:
        args += ["--harness", ",".join(harnesses)]
    if enable_hooks:
        args += ["--enable-hooks"]
    res = lwk(target, kit_name, *args, capture=True)
    try:
        changed = json.loads(res.stdout).get("changed", [])
    except ValueError:
        changed = []
    check = lwk(target, kit_name, "doctor", check=False, capture=True)
    if check.returncode != 0:
        print(check.stdout.rstrip())
        error("自检未通过，见上方 [FAIL] 项")
        sys.exit(1)
    if show_check:
        print(check.stdout.rstrip())
    return changed


# ─── 克隆模式 ────────────────────────────────────────────


def clone_workspace(target: Path, repo: str, branch: str | None) -> None:
    if target.exists() and any(target.iterdir()):
        error(f"目标目录非空：{target}（克隆模式要求目标为空，请换目录或先清理）")
        sys.exit(1)
    target.parent.mkdir(parents=True, exist_ok=True)

    cmd = ["git", "clone"]
    if branch:
        cmd += ["-b", branch]
    cmd += [repo, str(target)]
    run(cmd)
    step(f"伞仓库已克隆{f'（branch={branch}）' if branch else '（默认分支）'}")

    decl = declared_submodules(target)
    if not decl:
        info("伞仓库没有 .gitmodules（无子模块）")
        return
    for sub_path, (_, sub_url, _) in decl.items():
        run(["git", "-C", str(target), *git_prefix(sub_url), "submodule", "update", "--init", sub_path])
    step(f"子模块已检出（{len(decl)} 个：{', '.join(sorted(decl))}）")


# ─── main ────────────────────────────────────────────────


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # 输出被重定向到非 UTF-8 管道时不因符号编码失败
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="LWK 工作区一键接入：挂套件子模块并初始化工作区")
    parser.add_argument("target", nargs="?", default=".", help="目标目录（缺省当前目录）；不存在则创建")
    parser.add_argument("--kit-url", default=DEFAULT_KIT_URL, help=f"套件仓库地址（缺省 {DEFAULT_KIT_URL}）")
    parser.add_argument("--kit-ref", default=DEFAULT_KIT_REF, help=f"工作区跟踪的套件分支或标签（缺省 {DEFAULT_KIT_REF}）")
    parser.add_argument("--kit-name", default=DEFAULT_KIT_NAME, help=f"套件子模块目录名（缺省 {DEFAULT_KIT_NAME}）")
    parser.add_argument("--name", default=None, help="工作区名称（缺省目录名）")
    parser.add_argument("--profile", default="generic", help="目录骨架（缺省 generic＝workspace；可选 minimal）")
    parser.add_argument("--mode", default="submodule", choices=("submodule", "global"), help="安装方式：挂子模块（缺省）或用全局 lwk 命令（要求 lwk 已在 PATH）")
    parser.add_argument("--harness", action="append", default=None, help="启用的宿主，可多次或逗号分隔（缺省 claude-code,generic）")
    parser.add_argument("--enable-hooks", action="store_true", help="生成宿主 hook 配置（hooksEnabled=true）")
    parser.add_argument("--no-commit", action="store_true", help="凭空新建时不创建初始化提交点")
    parser.add_argument("--workspace-repo", default=None, help="克隆已存在的伞仓库 URL；指定后进入克隆模式")
    parser.add_argument("--workspace-branch", default=None, help="伞仓库分支（缺省用远端默认分支）")
    args = parser.parse_args()

    target = Path(args.target).resolve()
    clone_mode = bool(args.workspace_repo)
    mode_label = f"克隆已有伞仓库 {args.workspace_repo}" if clone_mode else "新建或接入工作区"

    if not source_intact():
        # 这段只用 ASCII：脚本被损坏时，中文提示本身也会变成问号。
        error("Script corrupted in transit: non-ASCII characters were replaced with '?'. Nothing has been changed.")
        error("Do not pipe this script between native commands on Windows PowerShell 5.1 (irm | python, curl.exe | python).")
        error("Use one of these instead:")
        error(f'  python -X utf8 -c "import urllib.request as u;exec(u.urlopen(\'{RAW_SETUP_URL}\').read())" <target>')
        error("  or download the script to a file first, then run: python -X utf8 setup.py <target>")
        return 1

    print(_c("1", f"=== LWK 工作区接入 → {target}（{mode_label}，套件分支={args.kit_ref}）==="))

    if sys.version_info < MIN_PYTHON:
        error(f"Python 版本过低：{sys.version.split()[0]}（套件要求 {MIN_PYTHON[0]}.{MIN_PYTHON[1]} 及以上）")
        return 1
    if shutil.which("git") is None:
        error("未找到 git。请先安装 git 并加入 PATH。")
        return 1

    try:
        if clone_mode:
            clone_workspace(target, args.workspace_repo, args.workspace_branch)
            kit_name = find_kit(target, args.kit_name)
            lwk(target, kit_name, "sync")
            if lwk(target, kit_name, "doctor", check=False).returncode != 0:
                error("自检未通过，见上方 [FAIL] 项")
                return 1
            uncommitted = False
        else:
            fresh = ensure_repo(target)
            if args.mode == "submodule":
                ensure_submodule(target, args.kit_url, args.kit_ref, args.kit_name)
            else:
                # global 模式不挂子模块：要求 lwk 命令已在 PATH（或子模块式套件已在本目录，便于就地初始化）
                if not shutil.which("lwk") and not (target / args.kit_name / "bin" / "lwk.py").is_file():
                    error("global 模式要求 lwk 命令已在 PATH：从套件目录安装（pipx install <套件目录>；"
                          "套件发布到 PyPI 后改为 pipx install lead-worker-kit），或改用缺省的 submodule 模式")
                    return 1
                info("global 模式：不挂套件子模块，统一用全局 lwk 命令")
            harness_list = [h for chunk in (args.harness or []) for h in chunk.split(",") if h.strip()] or None
            commit_now = fresh and not args.no_commit
            changed = init_and_check(
                target,
                args.kit_name,
                args.name,
                args.profile,
                show_check=not commit_now,
                mode=args.mode,
                harnesses=harness_list,
                enable_hooks=args.enable_hooks,
            )
            if commit_now:
                initial_commit(target, args.kit_ref)
                if lwk(target, args.kit_name, "doctor", check=False).returncode != 0:
                    error("自检未通过，见上方 [FAIL] 项")
                    return 1
                uncommitted = False
            else:
                uncommitted = not fresh
    except KeyboardInterrupt:
        error("用户中断")
        return 130
    except PermissionError as e:
        error(f"目标目录不可写：{e}")
        error("命令末尾的路径需要替换为实际可写目录，例如 ~/work/my-project（请勿照抄示例占位路径）")
        return 1
    except (OSError, RuntimeError) as e:
        error(str(e))
        return 1

    print()
    step("完成。下一步：")
    info(f"  1. cd {target}")
    # 提示里的自检命令跟着实际用过的入口走：目录里有套件入口就是它，否则是全局安装的 lwk
    doctor_cmd = f"{LAST_ENTRY} doctor" if LAST_ENTRY else (
        "lwk doctor" if args.mode == "global" else f"python -X utf8 {args.kit_name}/bin/lwk.py doctor"
    )
    if clone_mode:
        info(f"  2. 开始工作；提交前运行 {doctor_cmd}")
    elif uncommitted:
        if args.mode == "global":
            paths = " ".join(sorted(set(changed)))
        else:
            paths = " ".join([".gitmodules", args.kit_name, ".lwk/config.json", *sorted(changed)])
        info("  2. LWK 生成的文件尚未提交（项目里若有其他未提交改动，不会被带上）：")
        info(f"     git add {paths}")
        info("     git commit -m \"chore: 接入 LWK 套件\"")
        info(f"  3. 提交之后运行 {doctor_cmd}")
    else:
        n = 2
        if args.profile != "minimal":  # minimal 骨架不强制 MAP.md
            info(f"  {n}. 在 MAP.md 写明工作区的用途与当前在途事项")
            n += 1
        info(f"  {n}. 提交前运行 {doctor_cmd}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
