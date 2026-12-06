"""工作区仓库的入库与忽略口径（唯一真源）。

`lwk sync` 据此渲染工作区 `.gitignore` 的受管块，`lwk doctor` 据此核对已跟踪文件。
改本文件的列表，两处同时生效。
"""

from __future__ import annotations

import fnmatch
from typing import Any, Dict, List, Optional, Tuple

AGENTS_BEGIN = "<!-- lwk:begin -->"
AGENTS_END = "<!-- lwk:end -->"
GITIGNORE_BEGIN = "# >>> lwk managed >>>"
GITIGNORE_END = "# <<< lwk managed <<<"

CONFIG_SCHEMA = 2
DEFAULT_KIT_REF = "v2"
DEFAULT_KIT_NAME = "lwk_v2"
DEFAULT_PROFILE = "generic"  # workspace 的旧别名，见下面的 PROFILE_ALIASES
INSTALL_MODES = ("submodule", "global")  # 套件的安装方式：作为工作区的子模块，或全局安装的 lwk 命令
DEFAULT_HARNESSES = ("claude-code", "generic")  # 旧配置没写 harnesses 时的兼容默认：保持生成 CLAUDE.md 与技能链接

# 工作模式：prototype 是原型探索（单会话快速迭代，按需建包），production 是严审交付（缺省）。
# 只影响提示与退修轮数等软约束；常驻协议与外部只读红线在两种模式下都生效。
WORKFLOW_MODES = ("prototype", "production")
DEFAULT_WORKFLOW_MODE = "production"

# 工作区仓库必须入库的 LWK 相关文件（相对工作区根）。必备清单按 profile 与宿主动态算，见 required_assets。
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

# 工作区 .gitattributes。换行转换会改变文件字节与哈希，LWK 生成的文件一律不做转换。
# 凭空新建的仓库由 LWK 定规矩，全仓库不转换（GITATTRIBUTES_FRESH）。接入已有项目时只约束
# LWK 生成的文件（gitattributes_scoped_text）：全仓库规则会改变项目原有文件的处理方式——
# Windows 上 core.autocrlf=true 时，原有的 CRLF 文件在时间戳变化后显示为“已修改”，
# 下次提交会把整个文件的行尾改掉。
GITATTRIBUTES_FRESH = "# 不做换行转换，保证文件字节与哈希在各平台一致。\n* -text\n"

# LWK 生成并维护的文件。接入已有项目时只有它们不做换行转换。
KIT_OWNED: Tuple[str, ...] = (
    ".lwk/config.json",
    ".lwk/memory/**",
    ".agents/skills/lwk-dispatch/**",
    ".agents/hooks.json",
)


def gitattributes_scoped_text() -> str:
    lines = ["# LWK 生成的文件不做换行转换，保证各平台字节与哈希一致；其余文件沿用仓库原有设置。"]
    lines += [f"/{path} -text" for path in KIT_OWNED]
    return "\n".join(lines) + "\n"


# 目录骨架。dirs 为工作区根下建立的目录；keep 中的空目录用 .gitkeep 保留，使克隆后结构可见。
# minimal 零目录侵入，接入已有项目时不建目录、不强制 MAP.md；workspace 是完整伞仓库骨架；
# generic 是 workspace 的旧别名，保留它保证既有配置与测试零破坏。
PROFILES = {
    "minimal": {"dirs": (), "keep": (), "requires_map": False, "agents_template": "agents_minimal.md"},
    "workspace": {
        "dirs": ("doc", "harness", "task", "tmp"),
        "keep": ("doc", "harness", "task"),
        "requires_map": True,
        "agents_template": "agents.md",
    },
}
PROFILE_ALIASES = {"generic": "workspace"}


def profile_of(cfg: Dict[str, Any]) -> str:
    """配置里的目录骨架名（别名不展开，展示用）。"""
    return str(cfg.get("profile") or DEFAULT_PROFILE)


def profile_spec(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """骨架定义（别名展开后的 PROFILES 条目）。不认识的名字由调用方报错。"""
    name = profile_of(cfg)
    return PROFILES.get(name) or PROFILES.get(PROFILE_ALIASES.get(name, "")) or {}


def profile_requires_map(cfg: Dict[str, Any]) -> bool:
    """该骨架是否强制 MAP.md。minimal 不强制。"""
    return bool(profile_spec(cfg).get("requires_map", False))


KNOWN_PROFILES: Tuple[str, ...] = tuple(sorted(set(PROFILES) | set(PROFILE_ALIASES)))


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


def install_mode(cfg: Dict[str, Any]) -> str:
    """套件的安装方式，决定受管文件里写的命令。

    配置写了 installMode 就用它（不认识的值按没写处理）。旧配置没有这一项：记了套件子模块的按子模块
    方式算（命令是 python -X utf8 <套件目录>/bin/lwk.py），否则按全局安装算（命令是 lwk）。看配置而
    不看目录：子模块还没检出时目录不存在，按目录判断会让命令在两种方式之间来回变。
    """
    mode = cfg.get("installMode")
    if mode in INSTALL_MODES:
        return mode
    kit = cfg.get("kit")
    return "submodule" if isinstance(kit, dict) and kit.get("submodule") else "global"


def harnesses(cfg: Dict[str, Any]) -> List[str]:
    """启用的宿主列表。没写（旧配置）时按兼容默认：claude-code 与 generic，保持原有生成行为。"""
    value = cfg.get("harnesses")
    names = [str(h).strip() for h in value if str(h).strip()] if isinstance(value, list) else []
    return names or list(DEFAULT_HARNESSES)


def hooks_enabled(cfg: Dict[str, Any]) -> bool:
    """是否生成宿主 hook 配置。旧配置没写时按 false：只有显式启用才往工作区装 hook。"""
    return bool(cfg.get("hooksEnabled"))


def workflow_mode(cfg: Dict[str, Any]) -> str:
    """工作模式：prototype（原型探索）或 production（严审交付，缺省）。

    配置写了 workflowMode 且是已知值就用它；没写、写错或旧配置都回退 production，保持原有行为。
    """
    value = cfg.get("workflowMode")
    return value if value in WORKFLOW_MODES else DEFAULT_WORKFLOW_MODE


def required_assets(cfg: Dict[str, Any]) -> Tuple[str, ...]:
    """必备文件按宿主列表与目录骨架计算：CLAUDE.md 只在启用 claude-code 时必备，MAP.md 只在骨架要求时必备。"""
    assets = ["AGENTS.md", ".gitignore", ".lwk/config.json"]
    if "claude-code" in harnesses(cfg):
        assets.insert(1, "CLAUDE.md")
    if profile_requires_map(cfg):
        assets.append("MAP.md")
    return tuple(assets)
