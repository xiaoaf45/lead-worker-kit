"""Lead-Worker Kit (lwk) v2：领域无关、执行器无关的多 Agent 派单与记忆闭环套件。

仓库分工：套件仓库（本仓库）只保存通用件；工作区仓库以 git 子模块引用本仓库，
并保存自己的记忆、状态与记录。入库与忽略口径见 lwk/policy.py。
"""

from __future__ import annotations

import hashlib
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

# 套件仓库（或工作区内的子模块）根目录
KIT_ROOT: Path = Path(__file__).resolve().parent.parent

ASSETS_DIR = "share/lead-worker-kit"  # pipx／uv 全局安装时运行资产落在 sys.prefix 下的这个目录


def assets_root() -> Path:
    """运行资产（VERSION、templates、memory、workflows、packs）的根目录。

    仓库检出与子模块方式下就是 KIT_ROOT；全局安装时套件代码在 site-packages 里，
    资产由打包落在 `<sys.prefix>/share/lead-worker-kit`。
    """
    if (KIT_ROOT / "VERSION").is_file():
        return KIT_ROOT
    return Path(sys.prefix) / ASSETS_DIR


def kit_version() -> str:
    """读取仓库根的 VERSION 文件；缺失时返回 unknown。"""
    for root in (KIT_ROOT, Path(sys.prefix) / ASSETS_DIR):
        try:
            return (root / "VERSION").read_text(encoding="utf-8").strip() or "unknown"
        except OSError:
            continue
    return "unknown"


__version__ = kit_version()


def norm_posix(path_like) -> str:
    """把路径规范化为 POSIX 正斜杠形式（消除 Windows 反斜杠差异）。"""
    raw = str(path_like).strip().replace("\\", "/")
    while raw.startswith("./"):
        raw = raw[2:]
    while "//" in raw:
        raw = raw.replace("//", "/")
    return raw.rstrip("/") if raw != "/" else raw


def now_iso() -> str:
    """带本地时区偏移的 ISO-8601 时间戳，精确到秒。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    """文件 SHA256，大写十六进制。"""
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _invoked_as_kit_script() -> bool:
    """是不是直接运行套件检出里的 bin/lwk.py（而不是安装出来的 lwk 命令，或在进程里调用）。"""
    try:
        script = Path(sys.argv[0]).resolve()
    except (TypeError, ValueError, OSError, IndexError):
        return False
    return script == (KIT_ROOT / "bin" / "lwk.py").resolve()


def _kit_holder_workspace() -> Optional[Path]:
    """套件脚本经由链接（符号链接或目录联接）挂进某个工作区时，持有链接的那个工作区。

    按调用时写的路径往上两级找 `.lwk/config.json`，中间不解析链接：一解析就落到链接目标
    真正所在的目录，而不是使用它的那个工作区。找不到返回 None。
    """
    try:
        script = Path(sys.argv[0])
    except (TypeError, ValueError, IndexError):
        return None
    kit_dir = Path(os.path.normpath(script.absolute())).parent.parent
    holder = kit_dir.parent
    return holder if (holder / ".lwk" / "config.json").is_file() else None


def resolve_workspace_root(explicit: Optional[str] = None) -> Path:
    """定位工作区根目录（含 .lwk/config.json 的目录）。

    显式传入的路径最优先。之后看命令是怎么被调用的：

    - 直接运行套件检出里的 bin/lwk.py：套件所在的工作区优先于当前目录。套件副本与它的工作区的
      配置、版本绑定在一起，而命令常以绝对路径被调用，调用时的当前目录可能在完全无关的另一个
      工作区里。套件目录是经由链接挂进来的，算持有链接的那个工作区。
    - 安装出来的 lwk 命令：当前目录向上找到的工作区优先，找不到再退回套件所在的工作区。敲的是
      全局命令，人在哪个工作区里，指向的就该是那个工作区。pip install -e 的可编辑安装下套件代码
      仍在某个工作区的检出里，不按这个顺序，在别的 LWK 工作区里不带 --workspace 的命令会改到
      套件所在的工作区去。

    两处都找不到时用当前目录。
    """
    if explicit:
        return Path(explicit).resolve()

    cwd = Path.cwd().resolve()
    from_cwd = next((c for c in (cwd, *cwd.parents) if (c / ".lwk" / "config.json").is_file()), None)
    own = KIT_ROOT.parent
    own_is_ws = (own / ".lwk" / "config.json").is_file()
    if own_is_ws:
        own = own.resolve()

    if _invoked_as_kit_script():
        holder = _kit_holder_workspace()
        if holder is not None:
            return holder
        return own if own_is_ws else (from_cwd or cwd)
    return from_cwd or (own if own_is_ws else cwd)
