"""写文件的统一做法：内容不变不写；写时先落临时文件再改名，改名遇到占用则退避重试。

Windows 上的杀毒或索引服务会短暂占用刚生成的文件，单次改名可能报“拒绝访问”。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

REPLACE_ATTEMPTS = 10


def replace_with_retry(src: Path, dst: Path) -> None:
    """改名；目标被短暂占用时退避重试。"""
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def write_bytes(path: Path, data: bytes) -> bool:
    """字节不变则不写。返回是否写入。"""
    try:
        if path.read_bytes() == data:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".lwktmp")
    with tmp.open("wb") as f:
        f.write(data)
    replace_with_retry(tmp, path)
    return True


def write_text(path: Path, text: str) -> bool:
    """内容不变则不写（UTF-8）。返回是否写入。"""
    return write_bytes(path, text.encode("utf-8"))
