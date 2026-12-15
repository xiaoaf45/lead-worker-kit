"""对账使用工作树内容和暂存区两种凭据。只读输入和必交文件不依赖 Git 跟踪。"""
from __future__ import annotations

import hashlib
import json
import stat
import subprocess
from pathlib import Path

from . import sha256_file
from .hooks import glob_match
from .policy import runtime_violation


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def checked_path(ws, name):
    """逐级拒绝链接和目录联接，含末端不存在但父目录已重定向的路径。"""
    root = Path(ws).resolve()
    rel = Path(str(name).replace("\\", "/"))
    if not rel.parts or rel.anchor or ".." in rel.parts or any(
        ":" in seg or seg.endswith((" ", ".")) for seg in rel.parts
    ):
        raise ValueError(f"要求工作区内规范相对路径：{name}")
    p = root
    for part in rel.parts:
        p /= part
        try:
            info = p.lstat()
        except FileNotFoundError:
            break
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"路径含链接或重解析点：{name}")
    p = root / rel
    if p.resolve() != p:
        raise ValueError(f"路径别名：{name}")
    return p


def manifest(ws, names, globs=None, *, initial=False):
    files = {}
    for name in names:
        path = checked_path(ws, name)
        key = path.relative_to(ws.resolve()).as_posix()
        if globs is not None and not any(glob_match(key, g) for g in globs):
            raise ValueError(f"产物超出授权范围：{key}")
        if initial and not path.exists():
            files[key] = None
        elif not path.is_file():
            raise ValueError(f"必需文件缺失或类型不符：{key}")
        else:
            files[key] = sha256_file(path)
    return files


def git(ws, *args):
    res = subprocess.run(["git", "-C", str(ws), *args], capture_output=True)
    if res.returncode:
        raise ValueError(f"无法核对改动：git {args[0]} 失败（不是 git 仓库或基准不可用）")
    return res.stdout.decode("utf-8")


def _changes(ws, base):
    # 禁用改名检测，两端独立核算。包括 HEAD 后续提交、脏文件恢复、纯暂存变化。
    flags = ("--no-renames", "--ignore-submodules=none", "-z")
    status = git(ws, "status", "--porcelain", "--untracked-files=all", *flags)
    paths = {line[3:] for line in status.split("\0") if line}
    if base:
        paths.update(git(ws, "diff", "--name-only", *flags, base, "--").strip("\0").split("\0"))
    raw = git(ws, "diff", "--cached", "--raw", "--no-abbrev", *flags, *([base] if base else []), "--")
    parts = raw.rstrip("\0").split("\0")
    index = dict(zip(parts[1::2], parts[::2]))
    paths.update(index)
    return sorted(paths - {""}), index


def snapshot(ws, base, prefix=""):
    paths, index = _changes(ws, base)
    result = {}
    links = None
    for name in paths:
        key = prefix + name
        if runtime_violation(name) or key == ".lwk/inbox.jsonl":
            continue
        path = checked_path(ws, name)
        if path.is_dir():
            if links is None:
                entries = git(ws, "ls-tree", "-rz", base or "HEAD").split("\0")
                links = {s.split("\t", 1)[1]: s.split("\t", 1)[0].split()[2]
                         for s in entries if s.startswith("160000 ")}
            if name in links:
                if not (path / ".git").exists():
                    raise ValueError(f"无法核对改动：子模块不可读 {key}")
                head = git(path, "rev-parse", "HEAD").strip()
                # 暂存 gitlink 若另指一个提交，内部工作树的差异不能证明它合法。
                staged = index.get(name)
                kind = "gitlink" if staged and staged.split()[3] != head else "submodule"
                result[key] = [kind, head, staged]
                result.update(snapshot(path, links[name], key + "/"))
                continue
            raise ValueError(f"无法核对改动：未登记的嵌套仓库 {key}")
        try:
            mode = path.stat().st_mode
        except FileNotFoundError:
            result[key] = ["deleted", index.get(name)]
            continue
        if not stat.S_ISREG(mode):
            raise ValueError(f"无法核对改动：非普通文件 {key}")
        result[key] = [sha256_file(path), mode, index.get(name)]
    return result


def delta(ws, meta):
    before = meta.get("dirtyBaseline", {})
    now = snapshot(ws, meta.get("baseCommit", ""))
    own = f".lwk/records/{meta['id']}/"
    changes = {}
    for key in sorted(before.keys() | now.keys()):
        if key.startswith(own) or before.get(key) == now.get(key):
            continue
        changes[key] = now.get(key)
    return changes
