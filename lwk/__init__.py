"""Lead-Worker Kit (LWK): 领域无关、执行器无关的多 Agent 派单与双层记忆避坑套件。"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Optional

__version__ = "1.1.0"

# 套件母仓（或业务仓内 .lwk-kit 子模块/子树）根目录
KIT_ROOT: Path = Path(__file__).resolve().parent.parent


def norm_posix(path_like: str | Path) -> str:
    """将任意路径规范化为相对友好的 POSIX 正斜杠格式（消除 Windows 反斜杠对账差异）。"""
    raw = str(path_like).strip().replace("\\", "/")
    while raw.startswith("./"):
        raw = raw[2:]
    while "//" in raw:
        raw = raw.replace("//", "/")
    return raw.rstrip("/") if raw != "/" else raw


def now_iso() -> str:
    """返回带本地时区偏移的 ISO-8601 时间戳（精确到秒）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    """计算文件大写十六进制 SHA256 指纹。"""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def resolve_workspace_root(explicit: Optional[str | Path] = None) -> Path:
    """解析目标业务工作区根目录。

    优先级：
    1. 显式传入的 --workspace / --target；
    2. 当前进程工作目录向上查找包含 .lwk/config.json 的目录；
    3. 若套件挂载在 <repo>/.lwk-kit 下，自动取其父目录 <repo>；
    4. 回退至当前工作目录。
    """
    if explicit:
        return Path(explicit).resolve()

    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".lwk" / "config.json").is_file():
            return candidate

    if KIT_ROOT.name == ".lwk-kit" or (KIT_ROOT.parent / ".lwk" / "config.json").is_file():
        return KIT_ROOT.parent.resolve()

    return cwd
