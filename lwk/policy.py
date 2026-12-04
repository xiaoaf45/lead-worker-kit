"""工作区仓库的入库与忽略口径（唯一真源）。

`lwk sync` 据此渲染工作区 `.gitignore` 的受管块，`lwk doctor` 据此核对已跟踪文件。
改本文件的列表，两处同时生效。
"""

from __future__ import annotations

import fnmatch
from typing import Optional, Tuple

AGENTS_BEGIN = "<!-- lwk:begin -->"
AGENTS_END = "<!-- lwk:end -->"
GITIGNORE_BEGIN = "# >>> lwk managed >>>"
GITIGNORE_END = "# <<< lwk managed <<<"

CONFIG_SCHEMA = 2
DEFAULT_KIT_REF = "v2"
DEFAULT_KIT_NAME = "lwk_v2"
DEFAULT_PROFILE = "generic"

# 工作区仓库必须入库的 LWK 相关文件（相对工作区根）。
REQUIRED_ASSETS = (
    "AGENTS.md",
    "CLAUDE.md",
    "MAP.md",
    ".gitignore",
    ".lwk/config.json",
)

# 运行态：由 lwk 重建，或每条命令都会改写。既渲染进受管忽略块，也用于 doctor 核对。
IGNORED: Tuple[Tuple[str, str], ...] = (
    (".lwk/sandboxes/", "过程文件：提示词模板、worker 草稿"),
    (".lwk/views/", "派生视图：交接单与台账，每条命令重写"),
    (".lwk/cache/", "缓存"),
    (".lwk/writer.lock", "写入锁"),
    (".lwk/config.local.json", "本机覆盖配置"),
    (".claude/skills", "指向 .agents/skills 的链接，只服务 Claude Code"),
)

# 与 LWK 无关的通用忽略项。写进工作区 .gitignore 的基础段，归工作区所有；doctor 对已跟踪的此类文件给出提醒。
BASE_IGNORED: Tuple[Tuple[str, str], ...] = (
    ("tmp/", "临时文件"),
    ("**/harness/tmp/", "项目内临时文件"),
    ("__pycache__/", "Python 缓存"),
    ("*.pyc", "Python 字节码"),
    (".zcode/workflow-runs/", "ZCode 运行记录"),
    (".zcode/workflow-drafts/", "ZCode 运行草稿"),
    (".claude/settings.local.json", "Claude Code 本机设置"),
    ("Thumbs.db", "系统缩略图"),
    ("Desktop.ini", "系统文件夹设置"),
    (".DS_Store", "系统文件夹设置"),
    (".vscode/", "编辑器设置"),
    (".idea/", "编辑器设置"),
)

# 目录骨架。dirs 为工作区根下建立的目录；keep 中的空目录用 .gitkeep 保留，使克隆后结构可见。
PROFILES = {
    "generic": {
        "dirs": ("doc", "harness", "task", "tmp"),
        "keep": ("doc", "harness", "task"),
    },
}


def match_pattern(rel: str, pat: str) -> bool:
    """判断 POSIX 相对路径是否命中 gitignore 风格的模式（支持 `目录/`、`**/目录/`、`*.扩展名`）。"""
    rel = rel.strip("/")
    if pat.startswith("**/"):
        seg = pat[3:].rstrip("/")
        parts = rel.split("/")
        n = len(seg.split("/"))
        return any("/".join(parts[i : i + n]) == seg for i in range(len(parts) - n + 1))
    if pat.endswith("/"):
        d = pat.rstrip("/")
        return rel == d or rel.startswith(d + "/")
    if "*" in pat:
        return fnmatch.fnmatchcase(rel.rsplit("/", 1)[-1], pat)
    return rel == pat or rel.startswith(pat + "/")


def _first_hit(rel: str, rules: Tuple[Tuple[str, str], ...]) -> Optional[str]:
    for pat, why in rules:
        if match_pattern(rel, pat):
            return f"{pat}（{why}）"
    return None


def runtime_violation(rel: str) -> Optional[str]:
    """已跟踪路径落在 LWK 运行态范围内时返回命中的规则，否则返回 None。"""
    return _first_hit(rel, IGNORED)


def base_violation(rel: str) -> Optional[str]:
    """已跟踪路径落在通用忽略项内时返回命中的规则，否则返回 None。"""
    return _first_hit(rel, BASE_IGNORED)


def gitignore_base_text() -> str:
    lines = ["# 基础忽略项：归工作区所有，可自行增删。", ""]
    for pat, why in BASE_IGNORED:
        lines += [f"# {why}", pat, ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def gitignore_managed_body() -> str:
    """.gitignore 受管块的正文（不含起止标记；标记由写入方添加）。"""
    lines = [
        "# 由 lwk sync 维护，勿手改；要调整请到套件仓库的 lwk/policy.py。",
        "# 运行态：由 lwk 重建，或每条命令都会改写。",
        "",
    ]
    for pat, why in IGNORED:
        lines += [f"# {why}", pat]
    return "\n".join(lines)
