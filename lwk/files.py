"""写文件的统一做法：内容不变不写；写时先落临时文件再改名，改名遇到占用则退避重试。

Windows 上的杀毒或索引服务会短暂占用刚生成的文件，单次改名可能报“拒绝访问”。
"""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

REPLACE_ATTEMPTS = 10
TMP_SUFFIX = ".lwktmp"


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
    # 临时文件名带进程号与随机后缀：多个 worker 同时写同一个文件时各写各的临时文件，
    # 不会打开同一个临时文件互相冲掉对方写了半截的内容。
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}{TMP_SUFFIX}")
    try:
        with tmp.open("wb") as f:
            f.write(data)
        replace_with_retry(tmp, path)
    except BaseException:
        # 写到一半或改名失败都不留临时文件；错误照常抛出。中断（KeyboardInterrupt）也要清理。
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return True


def write_text(path: Path, text: str) -> bool:
    """内容不变不写（UTF-8）。返回是否写入。"""
    return write_bytes(path, text.encode("utf-8"))


def write_text_keep_style(path: Path, text: str) -> bool:
    """内容不变不写（UTF-8）；写回时沿用文件原有的换行风格。返回是否写入。

    读文本时换行被统一成 \\n，照此写回会把 CRLF 文件整篇改成 LF，改动里满屏都是行尾。文件里只要有
    CRLF 就整篇按 CRLF 写回（混合换行的文件因此统一成 CRLF）；新建的文件用 LF。
    """
    try:
        if b"\r\n" in path.read_bytes():
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    except OSError:
        pass
    return write_text(path, text)
