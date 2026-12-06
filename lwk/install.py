"""工作区初始化、受管文件同步与入库口径自检。

- init：建工作区（git init、挂套件子模块、写配置），随后执行 sync。
- sync：只写工作区里的受管内容——AGENTS.md 的 LWK 托管段、CLAUDE.md 受管块、.gitignore 受管块、
  lwk-dispatch 技能、.claude/skills 链接与目录骨架；受管内容之外一律不碰。
- doctor：核对套件子模块、技能链接、受管文件是否最新，以及有没有“该忽略却被跟踪”的文件。

写入约定见 lwk/files.py：内容不变不写；写时先落临时文件再改名，改名遇到占用则退避重试。
"""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import KIT_ROOT, __version__, norm_posix
from .adapters import get_adapter, list_adapters
from .files import write_text, write_text_keep_style
from .memory import KINDS, Problem, load_cards, validate
from .policy import (
    AGENTS_BEGIN,
    AGENTS_END,
    CONFIG_SCHEMA,
    DEFAULT_KIT_NAME,
    DEFAULT_KIT_REF,
    DEFAULT_PROFILE,
    GITATTRIBUTES_FRESH,
    GITIGNORE_BEGIN,
    GITIGNORE_END,
    base_violation,
    gitattributes_scoped_text,
    gitignore_base_text,
    harnesses,
    hooks_enabled,
    install_mode,
    profile_of,
    profile_requires_map,
    profile_spec,
    required_assets,
    runtime_violation,
    workflow_mode,
    WORKFLOW_MODES,
)
from .render import SKILL, managed_blocks, render, workspace_context

SKILL_PATH = ".agents/skills/lwk-dispatch/SKILL.md"


# ───────────────────────── 受管段 ─────────────────────────


def _check_markers(text: str, begin: str, end: str) -> bool:
    """标记要么都没有，要么各有一处且开头在结尾之前。返回是否已存在受管段。"""
    nb, ne = text.count(begin), text.count(end)
    if nb != ne or nb > 1 or (nb == 1 and text.index(begin) > text.index(end)):
        raise ValueError(f"受管标记不成对：{begin} / {end}（应各有一处，且开头在结尾之前）")
    return nb == 1


def replace_block(text: str, begin: str, end: str, block: str) -> str:
    """把 begin/end 之间的内容换成 block；没有标记时在末尾追加带标记的受管段。"""
    wrapped = f"{begin}\n{block.rstrip(chr(10))}\n{end}"
    if not _check_markers(text, begin, end):
        head = text.rstrip("\n")
        return (head + "\n\n" if head else "") + wrapped + "\n"
    head, rest = text.split(begin, 1)
    _, tail = rest.split(end, 1)
    head = head.rstrip("\n")
    tail = tail.lstrip("\n")
    return (head + "\n\n" if head else "") + wrapped + ("\n\n" + tail if tail.strip() else "\n")


def extract_block(text: str, begin: str, end: str) -> str:
    if not _check_markers(text, begin, end):
        raise ValueError(f"缺少受管段（{begin} … {end}）：运行 lwk sync")
    return text.split(begin, 1)[1].split(end, 1)[0].strip()


# ───────────────────────── git 与链接 ─────────────────────────


def _git(cwd: Path, *args: str, check: bool = True) -> str:
    res = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败：{res.stderr.strip()}")
    return res.stdout


def _git_ok(cwd: Path, *args: str) -> bool:
    res = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return res.returncode == 0


def _is_link_like(path: Path) -> bool:
    """符号链接或目录联接（Windows 重解析点）。不跟随链接。"""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return os.path.islink(path) or bool(
        getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _same_dir(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def ensure_skills_link(ws: Path) -> str:
    """让 .claude/skills 指向 .agents/skills。返回 symlink / junction / kept。"""
    link = ws / ".claude" / "skills"
    target = ws / ".agents" / "skills"
    target.mkdir(parents=True, exist_ok=True)

    if _is_link_like(link):
        if not _same_dir(link, target):
            raise ValueError(f".claude/skills 是链接但不指向 .agents/skills，请先手动处理")
        return "kept"
    if link.exists():
        names = {p.name for p in link.iterdir()}
        if names <= {"lwk-dispatch"}:
            shutil.rmtree(link)  # v1 留下的受管副本，sync 会重建
        else:
            raise ValueError(
                ".claude/skills 是普通目录且含其他技能：请先把它们移到 .agents/skills，再运行 lwk sync"
            )

    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(os.path.relpath(target, link.parent), link, target_is_directory=True)
        return "symlink"
    except OSError:
        pass
    if os.name == "nt":
        try:
            import _winapi  # Windows 专用；无需管理员权限

            _winapi.CreateJunction(str(target), str(link))
            return "junction"
        except (ImportError, OSError):
            pass
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True
        )
        return "junction"
    raise OSError(f"无法创建技能链接：{link}")


def read_gitmodules(ws: Path) -> Dict[str, Dict[str, str]]:
    """解析 .gitmodules，返回 {路径: {"name", "url", "branch", "path"}}。

    按 section 逐个取值：工作区里有多个子模块时，各条目互不覆盖，调用方按路径精准取用。
    文件缺失或读不出时返回空字典。
    """
    path = ws / ".gitmodules"
    if not path.is_file():
        return {}
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        return {}
    out: Dict[str, Dict[str, str]] = {}
    for section in parser.sections():
        sub_path = norm_posix(parser.get(section, "path", fallback=""))
        if sub_path:
            out[sub_path] = {
                "name": section.split('"')[1] if '"' in section else section,
                "url": parser.get(section, "url", fallback=""),
                "branch": parser.get(section, "branch", fallback=""),
                "path": sub_path,
            }
    return out


def _is_local_url(url: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:[\\/]", url)) or url.startswith(("./", "../")) or os.path.isabs(url)


# ───────────────────────── 配置 ─────────────────────────


def config_path(ws: Path) -> Path:
    return ws / ".lwk" / "config.json"


def load_config(ws: Path) -> Dict[str, Any]:
    path = config_path(ws)
    if not path.is_file():
        raise FileNotFoundError("缺少 .lwk/config.json：请先运行 lwk init")
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError(".lwk/config.json 必须是 JSON 对象")
    if cfg.get("schemaVersion") != CONFIG_SCHEMA:
        # 其他版本的工作区有自己的受管文件和运行态，v2 不去改动它。
        raise ValueError(
            f"{norm_posix(path)} 的 schemaVersion 为 {cfg.get('schemaVersion')!r}，不是 v2 配置"
            f"（应为 {CONFIG_SCHEMA}）。lwk v2 不改动其他版本的工作区。"
        )
    return cfg


def _write_config(ws: Path, *, name: str, profile: str, kit_name: str, kit_ref: str, mode: str = "submodule") -> Dict[str, Any]:
    path = config_path(ws)
    if not path.is_file():
        if mode == "global":
            # 全局安装没有子模块：配置里不写 kit，installMode 显式记 global。
            cfg = {
                "schemaVersion": CONFIG_SCHEMA,
                "workspace": name,
                "profile": profile,
                "installMode": "global",
                "stateAnchor": None,
            }
            write_text(path, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
        else:
            write_text(path, render("config.json", name=name, profile=profile, kit_dir=kit_name, kit_ref=kit_ref))
    return load_config(ws)


def update_config(
    ws: Path,
    *,
    harness_list: Optional[List[str]] = None,
    hooks_on: Optional[bool] = None,
    workflow_mode_val: Optional[str] = None,
) -> Dict[str, Any]:
    """改工作区配置里的扩展字段（harnesses、hooksEnabled、workflowMode），其余键原样保留。"""
    cfg = load_config(ws)
    if workflow_mode_val is not None and workflow_mode_val not in WORKFLOW_MODES:
        raise ValueError(f"未知的工作模式 {workflow_mode_val!r}，可用：{'、'.join(WORKFLOW_MODES)}")
    if harness_list is not None:
        cfg["harnesses"] = list(harness_list)
    if hooks_on is not None:
        cfg["hooksEnabled"] = bool(hooks_on)
    if workflow_mode_val is not None:
        cfg["workflowMode"] = workflow_mode_val
    write_text(config_path(ws), json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    return cfg


# ───────────────────────── init 与 sync ─────────────────────────


def _gitattributes_text(ws: Path, kit_dir: str) -> str:
    """工作区里只有 LWK 自己建的东西时，全仓库不做换行转换；否则只约束 LWK 生成的文件。

    接入已有项目时不能套用全仓库规则，理由见 policy.GITATTRIBUTES_FRESH 的说明。
    """
    own = {".git", ".gitmodules", ".lwk", kit_dir}
    fresh = all(p.name in own for p in ws.iterdir())
    return GITATTRIBUTES_FRESH if fresh else gitattributes_scoped_text()


@dataclass
class SyncResult:
    changed: List[str] = field(default_factory=list)
    link: str = "kept"


def sync_workspace(ws: Path) -> SyncResult:
    """按当前套件版本刷新受管文件。幂等：再次运行不改任何内容。"""
    ws = Path(ws).resolve()
    cfg = load_config(ws)
    profile = profile_of(cfg)
    spec = profile_spec(cfg)
    if not spec:
        raise ValueError(f"未知目录骨架 {profile!r}，可用：generic（=workspace）、workspace、minimal")

    ctx = workspace_context(cfg)
    blocks = managed_blocks(ctx)
    enabled = harnesses(cfg)
    changed: List[str] = []
    link = "kept"

    def mark(name: str) -> None:
        """同一文件在一次同步里只记一次。"""
        if name not in changed:
            changed.append(name)

    ga = ws / ".gitattributes"
    # 先判断再建目录骨架：骨架目录也是 LWK 自己建的，出现在判断之后才不会被当成本就有的内容。
    ga_text = None if ga.exists() else _gitattributes_text(ws, ctx["kit_dir"])

    for d in spec["dirs"]:
        (ws / d).mkdir(parents=True, exist_ok=True)
    for d in spec["keep"]:
        if not any((ws / d).iterdir()) and write_text(ws / d / ".gitkeep", ""):
            mark(f"{d}/.gitkeep")

    if ga_text is not None and write_text(ga, ga_text):
        mark(".gitattributes")

    # 三个文件可能带着用户自己的内容、在 Windows 上以 CRLF 保存：刷新受管内容时沿用原有的换行风格。
    agents = ws / "AGENTS.md"
    if not agents.exists() and write_text(agents, render(spec.get("agents_template", "agents.md"), **ctx)):
        mark("AGENTS.md")
    text = agents.read_text(encoding="utf-8")
    new = replace_block(text, AGENTS_BEGIN, AGENTS_END, blocks["agents_section"])
    if new != text and write_text_keep_style(agents, new):
        mark("AGENTS.md")

    if "claude-code" in enabled:
        claude = ws / "CLAUDE.md"
        text = claude.read_text(encoding="utf-8") if claude.exists() else ""
        new = replace_block(text, AGENTS_BEGIN, AGENTS_END, blocks["claude_md"])
        if new != text and write_text_keep_style(claude, new):
            mark("CLAUDE.md")

    gi = ws / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.exists() else gitignore_base_text()
    new = replace_block(text, GITIGNORE_BEGIN, GITIGNORE_END, blocks["gitignore_block"])
    if new != text and write_text_keep_style(gi, new):
        mark(".gitignore")

    if profile_requires_map(cfg) and not (ws / "MAP.md").exists() and write_text(ws / "MAP.md", render("map.md", **ctx)):
        mark("MAP.md")

    if write_text(ws / SKILL_PATH, blocks["skill"]):
        mark(SKILL_PATH)

    if "claude-code" in enabled:
        link = ensure_skills_link(ws)

    # 宿主 hook 配置：显式启用才生成；未启用或宿主不在启用列表的，清掉 LWK 自己的条目，用户内容不动。
    # 设置文件与用户共用且常用 CRLF 保存：沿用原有换行风格，不做行尾漂移。
    for adapter in list_adapters():
        name = adapter.capabilities.name
        if hooks_enabled(cfg) and name in enabled and adapter.capabilities.supports_hooks:
            for rel, text in adapter.hook_config_files(ws, ctx["cli"]).items():
                if write_text_keep_style(ws / rel, text):
                    mark(rel)
        else:
            for rel, content in adapter.removed_hook_files(ws).items():
                path = ws / rel
                if content is None:
                    if path.exists():
                        path.unlink()
                        mark(rel)
                elif write_text_keep_style(path, content):
                    mark(rel)

    return SyncResult(changed, link)


def init_workspace(
    target: Path,
    *,
    name: Optional[str] = None,
    profile: str = DEFAULT_PROFILE,
    mode: str = "submodule",
    kit_url: Optional[str] = None,
    kit_ref: str = DEFAULT_KIT_REF,
    kit_name: Optional[str] = None,
    harnesses_list: Optional[List[str]] = None,
    enable_hooks: bool = False,
    workflow_mode_val: Optional[str] = None,
    use_git: bool = True,
) -> Dict[str, Any]:
    """建工作区：git init、挂套件子模块（submodule 方式）、写配置，然后 sync。可重复运行。

    mode 为 global 时不挂子模块也不写 kit：命令用全局安装的 lwk。
    """
    ws = Path(target).resolve()
    if mode not in ("submodule", "global"):
        raise ValueError(f"未知的安装方式 {mode!r}，可用：submodule、global")
    here = KIT_ROOT.resolve()
    # 套件本身就在目标工作区里（以子模块或克隆形态挂在根目录下）时，不再添加子模块。
    kit_inside = here.parent == ws
    kit_name = here.name if kit_inside else (kit_name or DEFAULT_KIT_NAME)
    if mode == "submodule" and not kit_inside and not kit_url and not (ws / kit_name / ".git").exists():
        # 先检查再动手：可预期的错误不应留下半初始化的目录或仓库。
        raise ValueError(
            f"工作区里没有套件子模块 {kit_name}/。"
            f"请先 git submodule add -b {kit_ref} <套件地址> {kit_name}，或传 --kit-url；"
            "套件以全局命令安装时传 --mode global"
        )

    name = (name or ws.name).strip()
    if config_path(ws).is_file():
        # 动盘之前先确认这是 v2 工作区；其他版本的配置不接管。
        load_config(ws)
    ws.mkdir(parents=True, exist_ok=True)
    if use_git and not (ws / ".git").exists():
        _git(ws, "init", "-b", "main")
    if mode == "submodule" and not kit_inside and not (ws / kit_name / ".git").exists():
        _git(ws, "-c", "protocol.file.allow=always", "submodule", "add", "-b", kit_ref, kit_url, kit_name)

    config_created = not config_path(ws).exists()
    _write_config(ws, name=name, profile=profile, kit_name=kit_name, kit_ref=kit_ref, mode=mode)
    if harnesses_list or enable_hooks or workflow_mode_val is not None:
        update_config(
            ws,
            harness_list=harnesses_list or None,
            hooks_on=True if enable_hooks else None,
            workflow_mode_val=workflow_mode_val,
        )
    result = sync_workspace(ws)
    return {
        "workspace": norm_posix(ws),
        "configCreated": config_created,
        "changed": result.changed,
        "link": result.link,
    }


# ───────────────────────── doctor ─────────────────────────


def map_unregistered(ws: Path) -> List[str]:
    """task/ 下没有在 MAP.md 中登记的任务档案。"""
    map_text = (ws / "MAP.md").read_text(encoding="utf-8") if (ws / "MAP.md").is_file() else ""
    return [p.name for p in sorted((ws / "task").glob("*.md")) if p.name not in map_text]


def _kit_remote_state(kit_path: Path) -> Optional[Tuple[int, int]]:
    """套件子模块与远端的关系：(HEAD 上未推送的提交数, 当前分支落后上游的提交数)。

    就地修复套件的流程是改、提交、推送，再提交工作区的子模块指针。漏了推送，指针就指向远端
    没有的提交，别人克隆不了。子模块平时停在游离 HEAD 上，所以不比“当前分支是否领先上游”，
    而数 HEAD 上不在任何远端分支上的提交。游离 HEAD 没有上游，落后数记 0。
    套件没有远端分支时返回 None，不作判断。
    """
    if not _git(kit_path, "for-each-ref", "--format=%(refname)", "refs/remotes", check=False).strip():
        return None

    def count(*args: str) -> int:
        out = _git(kit_path, "rev-list", "--count", *args, check=False).strip()
        return int(out) if out.isdigit() else 0

    upstream = _git(kit_path, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}", check=False).strip()
    behind = count("HEAD..@{upstream}") if upstream and upstream != "HEAD" else 0
    return count("HEAD", "--not", "--remotes"), behind


def doctor_workspace(ws: Path) -> Dict[str, Any]:
    """自检。fail 会让命令以非零退出；warn 只是提醒。"""
    ws = Path(ws).resolve()
    checks: List[Dict[str, str]] = []

    def add(name: str, status: str, detail: str = "") -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    add("python", "ok" if sys.version_info >= (3, 9) else "fail", f"{sys.version.split()[0]}（要求 3.9 及以上）")

    is_repo = (ws / ".git").exists()
    add("git", "ok" if is_repo else "warn", "" if is_repo else "不是 git 仓库，入库口径检查已跳过")
    tracked = set(filter(None, _git(ws, "ls-files", "-z", check=False).split("\0"))) if is_repo else set()

    try:
        cfg = load_config(ws)
    except (OSError, ValueError) as exc:
        add("config", "fail", str(exc))
        return _report(ws, checks)
    profile = profile_of(cfg)
    add(
        "config",
        "ok",
        f"工作区 {cfg.get('workspace') or '-'}，目录骨架 {profile}，安装方式 {install_mode(cfg)}，模式 {workflow_mode(cfg)}",
    )

    kit = cfg.get("kit") or {}
    kit_dir = kit.get("submodule") or DEFAULT_KIT_NAME
    kit_ref = kit.get("ref") or DEFAULT_KIT_REF

    if install_mode(cfg) == "global":
        # 全局安装：命令来自 PATH，工作区里没有子模块，kit 与 .gitmodules 的检查全部跳过。
        add("kit", "ok", f"全局模式（版本 {__version__}）")
    else:
        kit_path = ws / kit_dir
        if not (kit_path / ".git").exists():
            add("kit", "fail", f"套件子模块 {kit_dir}/ 未检出：运行 git submodule update --init")
        else:
            head = _git(kit_path, "rev-parse", "--short", "HEAD", check=False).strip()
            modified = _git(kit_path, "status", "--porcelain", "--untracked-files=no", check=False).strip()
            untracked = [
                line[3:]
                for line in _git(kit_path, "status", "--porcelain", check=False).splitlines()
                if line.startswith("?? ")
            ]
            if modified:
                # 套件可以就地修复，但修改必须走完：提交并推送，再提交工作区的子模块指针。
                add("kit", "fail", f"{kit_dir}@{head} 有未提交的修改：在套件仓库提交并推送，或撤销后再提交工作区")
            elif untracked:
                # 多出的未跟踪文件：可能是有人往套件目录里写了东西，也可能只是没被忽略的缓存。
                add("kit", "warn", f"{kit_dir}@{head}（跟踪 {kit_ref}）有未跟踪文件：{', '.join(untracked[:4])}")
            else:
                add("kit", "ok", f"{kit_dir}@{head}（跟踪 {kit_ref}）")

            remote_state = _kit_remote_state(kit_path)
            if remote_state is not None:
                unpushed, behind = remote_state
                if unpushed and behind:
                    add(
                        "kit:remote",
                        "warn",
                        f"{kit_dir} 与远端分叉：本地有 {unpushed} 个提交未推送，分支落后上游 {behind} 个提交。"
                        f"先 git -C {kit_dir} pull --rebase，再推送",
                    )
                elif unpushed:
                    add(
                        "kit:remote",
                        "warn",
                        f"{kit_dir} 有 {unpushed} 个提交未推送：经用户确认后执行 git -C {kit_dir} push origin {kit_ref}。"
                        "工作区推送之前，套件的提交必须先在远端上",
                    )
                elif behind:
                    add(
                        "kit:remote",
                        "warn",
                        f"{kit_dir} 的分支落后上游 {behind} 个提交：git -C {kit_dir} pull --ff-only，在最新版本上改",
                    )
                else:
                    add("kit:remote", "ok", "提交均已推送，分支不落后上游")

        gm = read_gitmodules(ws).get(norm_posix(kit_dir))
        if gm:
            if _is_local_url(gm["url"]):
                add("kit:url", "warn", "套件地址是本机路径，其他机器无法克隆；推送套件分支后用 git submodule set-url 换成远端地址")
            if gm["branch"] and gm["branch"] != kit_ref:
                add("kit:ref", "warn", f".gitmodules 跟踪 {gm['branch']}，配置为 {kit_ref}")
            if is_repo and _git_ok(ws, "check-ignore", "--no-index", "-q", gm["path"]):
                add("kit:ignored", "fail", f"套件子模块 {kit_dir}/ 被 .gitignore 忽略，提交后其他人拿不到套件")

    ctx = workspace_context(cfg)
    blocks = managed_blocks(ctx)
    enabled = harnesses(cfg)

    agents = ws / "AGENTS.md"
    if not agents.exists():
        add("agents", "fail", "缺少 AGENTS.md：运行 lwk sync")
    else:
        try:
            current = extract_block(agents.read_text(encoding="utf-8"), AGENTS_BEGIN, AGENTS_END)
        except ValueError as exc:
            add("agents", "fail", str(exc))
        else:
            same = current == blocks["agents_section"].strip()
            add("agents", "ok" if same else "warn", "LWK 托管段与套件一致" if same else "LWK 托管段与套件不一致：运行 lwk sync")

    if "claude-code" in enabled:
        claude = ws / "CLAUDE.md"
        if not claude.exists():
            add("claude_md", "warn", "缺少 CLAUDE.md：运行 lwk sync")
        else:
            try:
                current = extract_block(claude.read_text(encoding="utf-8"), AGENTS_BEGIN, AGENTS_END)
            except ValueError as exc:
                add("claude_md", "fail", str(exc))
            else:
                add("claude_md", "ok" if current == blocks["claude_md"].strip() else "warn", "" if current == blocks["claude_md"].strip() else "与套件不一致：运行 lwk sync")

    gi = ws / ".gitignore"
    if not gi.exists():
        add("gitignore", "fail", "缺少 .gitignore：运行 lwk sync")
    else:
        try:
            current = extract_block(gi.read_text(encoding="utf-8"), GITIGNORE_BEGIN, GITIGNORE_END)
        except ValueError as exc:
            add("gitignore", "fail", str(exc))
        else:
            add("gitignore", "ok" if current == blocks["gitignore_block"].strip() else "warn", "" if current == blocks["gitignore_block"].strip() else "受管块与套件不一致：运行 lwk sync")

    skill = ws / SKILL_PATH
    if not skill.exists():
        add("skill", "warn", f"缺少 {SKILL_PATH}：运行 lwk sync")
    else:
        same = skill.read_text(encoding="utf-8") == blocks["skill"]
        add("skill", "ok" if same else "warn", "" if same else "lwk-dispatch 技能与套件不一致：运行 lwk sync")

    if "claude-code" in enabled:
        link = ws / ".claude" / "skills"
        if _is_link_like(link):
            if _same_dir(link, ws / ".agents" / "skills"):
                add("skills_link", "ok", ".claude/skills 指向 .agents/skills")
            else:
                add("skills_link", "fail", ".claude/skills 是链接但不指向 .agents/skills")
        elif link.exists():
            add("skills_link", "fail", ".claude/skills 是普通目录；技能应只维护在 .agents/skills")
        else:
            add("skills_link", "warn", "缺少 .claude/skills 链接：运行 lwk sync")

    if hooks_enabled(cfg):
        problems: List[str] = []
        failed = False
        for adapter in list_adapters():
            name = adapter.capabilities.name
            if name in enabled and adapter.capabilities.supports_hooks:
                try:
                    adapter.hook_config_files(ws, ctx["cli"])  # 与用户共用的文件读不出时在这里报失败
                except ValueError as exc:
                    add("hooks", "fail", str(exc))
                    failed = True
                    break
                problem = adapter.hook_entries_ok(ws, ctx["cli"])
                if problem:
                    problems.append(problem)
            else:
                leftovers = sorted(adapter.removed_hook_files(ws))
                if leftovers:
                    problems.append(f"{'、'.join(leftovers)} 里还有 LWK 的 hook 条目（{name} 未启用）：运行 lwk sync 清理")
        if not failed:
            if problems:
                add("hooks", "warn", "；".join(problems))
            else:
                add("hooks", "ok", "宿主 hook 配置与套件一致（" + "、".join(enabled) + "）")
    else:
        leftovers = sorted(rel for adapter in list_adapters() for rel in adapter.removed_hook_files(ws))
        if leftovers:
            add("hooks", "warn", f"LWK 的 hook 条目还在（hooksEnabled 未启用）：{'、'.join(leftovers)}。运行 lwk sync 清理")
        else:
            add("hooks", "ok", "未启用宿主 hook（config 的 hooksEnabled）")

    if is_repo:
        bad = [f for f in sorted(tracked) if runtime_violation(f)]
        if bad:
            add("policy:runtime", "fail", f"{len(bad)} 个运行态文件被跟踪：{', '.join(bad[:5])}")
        else:
            add("policy:runtime", "ok", "没有运行态文件被跟踪")

        bad = [f for f in sorted(tracked) if base_violation(f)]
        if bad:
            add("policy:temp", "warn", f"{len(bad)} 个临时或缓存文件被跟踪：{', '.join(bad[:5])}")
        else:
            add("policy:temp", "ok", "没有临时或缓存文件被跟踪")

        missing = [a for a in required_assets(cfg) if not (ws / a).exists()]
        untracked = [a for a in required_assets(cfg) if (ws / a).exists() and norm_posix(a) not in tracked]
        if missing:
            add("assets", "fail", f"缺少必备文件：{', '.join(missing)}")
        elif untracked:
            add("assets", "warn", f"尚未提交：{', '.join(untracked)}")
        else:
            add("assets", "ok", "必备文件均已入库")

    # 记忆卡：读不出的文件与核对出的问题一起算。通用卡片属于套件仓库，不在这里核对。
    cards, broken = load_cards(ws, strict=False, origin="project")
    problems = [Problem("fail", "读不出的文件", p) for p in broken] + validate(cards)
    fails = [p for p in problems if p.level == "fail"]
    warns = [p for p in problems if p.level == "warn"]
    active = [c for c in cards if c.status == "active"]
    summary = "、".join(
        f"{label} {n}" for n, label in ((sum(1 for c in active if c.kind == k), KINDS[k]) for k in KINDS) if n
    )
    state = f"{len(cards)} 张卡片，生效 {len(active)}" + (f"（{summary}）" if summary else "")
    if fails:
        add("memory", "fail", f"{len(fails)} 处问题：{'；'.join(f'{p.card_id} {p.message}' for p in fails[:3])}")
    elif warns:
        add(
            "memory",
            "warn",
            f"{state}；{len(warns)} 处提醒：" + "；".join(f"{p.card_id} {p.message}" for p in warns[:2]),
        )
    elif cards:
        add("memory", "ok", state)
    else:
        add("memory", "ok", "还没有卡片：做出决定或踩坑时用 lwk memory add 写一张")

    spec = profile_spec(cfg)
    if not spec:
        add("skeleton", "warn", f"未知目录骨架 {profile!r}")
    else:
        # 被忽略的目录（如 tmp）不入库，清空或删除是正常操作，不当作缺失。
        expected = [
            d
            for d in spec["dirs"]
            if not runtime_violation(d + "/") and not base_violation(d + "/")
        ]
        missing = [d for d in expected if not (ws / d).is_dir()]
        if missing:
            add("skeleton", "warn", f"缺少目录：{', '.join(missing)}（运行 lwk sync 重建）")
        else:
            add("skeleton", "ok", f"目录骨架 {profile} 齐全" + ("（零目录侵入）" if not spec["dirs"] else ""))

    if profile_requires_map(cfg):
        unregistered = map_unregistered(ws)
        if unregistered:
            add("map", "warn", f"{len(unregistered)} 个任务档案未登记到 MAP.md：{', '.join(unregistered[:4])}")
        else:
            add("map", "ok", "任务档案均已登记到 MAP.md")
    else:
        add("map", "ok", "骨架不强制 MAP.md")

    return _report(ws, checks)


def _report(ws: Path, checks: List[Dict[str, str]]) -> Dict[str, Any]:
    return {"workspace": norm_posix(ws), "ok": not any(c["status"] == "fail" for c in checks), "checks": checks}
