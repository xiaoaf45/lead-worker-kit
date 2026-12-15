"""统一 Hook 语义内核：四个标准事件的业务判断只在这里写一遍，宿主适配器只负责翻译进出。

安全第一：目录里没有 `.lwk/config.json`（或配置读不出、版本不对）时，一切事件静默放行——空输出、退出码 0。
用户可能全局启用了 hook，绝不能因此干扰普通项目的编辑与提交。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import norm_posix
from .adapters import CanonicalHookDecision, CanonicalHookEvent, get_adapter, json_text
from .install import load_config
from .memory import load_cards, validate
from .policy import runtime_violation, workflow_mode

RECEIPT_NAME = "receipt.md"
PLACEHOLDER_MARKS = ("（待填写）", "TODO")  # 回执还是模板时算没写
COMMIT_RE = re.compile(r"(?:^|[\s;&|(])git\b(?:\s+-\S+|\s+--\S+(?=\s))*\s+.*\bcommit\b")
STOP_HINT = "已经因为停止检查在续跑"


# ───────────────────────── 工作区与活跃包 ─────────────────────────


def resolve_hook_workspace(explicit: Optional[str], hint: Optional[str] = None) -> Optional[Path]:
    """hook 事件发生在哪个工作区。

    显式指定优先；其次从宿主给的目录提示（cwd 或 workspacePaths[0]）向上找 `.lwk/config.json`；
    没有提示就按当前目录向上找。找不到返回 None：事件与 LWK 工作区无关，静默放行。

    不回落到套件所在的工作区：事件发生在哪个目录是事实，套件自己的工作区里有没有活跃包与它无关。
    回落的话，那边有活跃写包时，无关目录里的写入会被误拦。
    """
    if explicit:
        return Path(explicit).resolve()
    start = Path(hint or Path.cwd()).resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".lwk" / "config.json").is_file():
            return candidate
    return None


def active_pkg_id(ws: Path) -> str:
    """当前激活的派发包：环境变量 LWK_ACTIVE_PKG 优先，其次 `.lwk/cache/active_pkg`。都没有返回空。"""
    env = os.environ.get("LWK_ACTIVE_PKG", "").strip()
    if env:
        return env
    cache = ws / ".lwk" / "cache" / "active_pkg"
    try:
        return cache.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def read_pkg_meta(ws: Path, pkg_id: str) -> Optional[Dict[str, Any]]:
    """派发包的 meta.json。缺失、读不出或不是对象时返回 None（调用方决定放行还是拦下）。"""
    path = ws / ".lwk" / "records" / pkg_id / "meta.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# ───────────────────────── 路径与白名单 ─────────────────────────


def normalize_target(ws: Path, raw: str) -> Optional[str]:
    """待写入的路径 → 工作区内的 POSIX 相对路径；工作区外返回 None。消除 Windows 反斜杠差异。"""
    p = Path(str(raw).replace("\\", "/").strip())
    try:
        resolved = p.resolve() if p.is_absolute() else (ws / p).resolve()
        return norm_posix(resolved.relative_to(Path(ws).resolve()))
    except (ValueError, OSError):
        return None


@lru_cache(maxsize=256)
def _glob_re(pattern: str) -> "re.Pattern[str]":
    """白名单 glob → 正则：`**/` 跨任意层目录，`**` 跨任意字符，`*` 不跨目录分隔符，`?` 单字符。"""
    out: List[str] = []
    i, n = 0, len(pattern)
    while i < n:
        c = pattern[i]
        if c == "*":
            if pattern[i : i + 3] == "**/":
                out.append("(?:[^/]+/)*")
                i += 3
            elif pattern[i : i + 2] == "**":
                out.append(".*")
                i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("^(?:" + "".join(out) + ")$")


def glob_match(rel: str, pattern: str) -> bool:
    """POSIX 相对路径是否命中白名单 glob。模式末尾的 `/` 表示目录及其全部内容。"""
    pat = pattern.strip()
    if pat.endswith("/"):
        return rel.startswith(pat) or _glob_re(pat.rstrip("/") + "/**").match(rel) is not None
    return _glob_re(pat).match(rel) is not None


# ───────────────────────── 四个事件 ─────────────────────────


def memory_failures(ws: Path) -> List[str]:
    """工作区记忆卡里失败级的问题：读不出的文件与核对不过的卡。doctor 对它们判失败。"""
    cards, broken = load_cards(ws, strict=False, origin="project")
    return broken + [f"{p.card_id} {p.message}" for p in validate(cards) if p.level == "fail"]


def _staged_files(ws: Path) -> List[str]:
    """暂存区里将要提交的文件（不含删除）。不是 git 仓库时返回空。"""
    res = subprocess.run(
        ["git", "-C", str(ws), "diff", "--cached", "--name-only", "-z", "--diff-filter=d"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return [f for f in res.stdout.split("\0") if f] if res.returncode == 0 else []


def _session_start(ws: Path, ev: CanonicalHookEvent) -> CanonicalHookDecision:
    """把常驻协议与活跃派发包注进会话。协议卡正文还是骨架时只念标题。"""
    cards, _ = load_cards(ws, strict=False)
    lines: List[str] = []
    for c in sorted((c for c in cards if c.kind == "protocol" and c.status == "active"), key=lambda c: c.id):
        point = next(
            (line.strip() for line in c.body.splitlines() if line.strip() and not line.lstrip().startswith(("#", "（"))),
            "",
        )
        lines.append(f"- {c.id} {c.title}" + (f"：{point}" if point else ""))
    text = "LWK 常驻协议（每次对齐都要遵守）：\n" + ("\n".join(lines) if lines else "（还没有常驻协议）")
    pkg = active_pkg_id(ws)
    if pkg:
        meta = read_pkg_meta(ws, pkg)
        if meta:
            text += f"\n\n活跃派发包 {pkg}（{meta.get('tier', '?')}／{meta.get('status', '?')}）：{meta.get('goal', '')}"
            globs = meta.get("allowedWriteGlobs") or []
            if globs:
                text += f"\n只许写：{', '.join(map(str, globs))}"
        else:
            text += f"\n\n活跃派发包 {pkg}（meta.json 读不出）"
    try:
        cfg = load_config(ws)
    except (OSError, ValueError):
        cfg = {}
    if workflow_mode(cfg) == "prototype":
        text += (
            "\n\n当前工作模式：prototype（原型探索：单会话快速迭代免建包，"
            "仅在并行协作或高风险改动时按需建包；常驻协议与外部只读红线仍生效）。"
        )
    return CanonicalHookDecision(allow=True, inject_text=text)


def _pre_write(ws: Path, ev: CanonicalHookEvent) -> CanonicalHookDecision:
    """写入白名单守界：没有活跃包就是日常操作，直接放行；有活跃包时，白名单外的路径一律拦下。"""
    pkg = active_pkg_id(ws)
    if not pkg:
        return CanonicalHookDecision(allow=True, metadata={"note": "没有活跃派发包：按日常操作放行"})
    meta = read_pkg_meta(ws, pkg)
    if meta is None:
        return CanonicalHookDecision(
            allow=False,
            reason=f"活跃派发包 {pkg} 的 meta.json 读不出：先修复它或取消激活（lwk pkg activate --clear），拒绝盲写",
        )
    globs = [str(g) for g in (meta.get("allowedWriteGlobs") or []) if str(g).strip()]
    own = f".lwk/records/{pkg}/"
    denied: List[str] = []
    for raw in ev.target_paths:
        rel = normalize_target(ws, raw)
        if rel is None:
            denied.append(f"{raw}（不在工作区内）")
        elif rel.startswith(".lwk/records/") and (not rel.startswith(own) or rel == own + "meta.json"):
            denied.append(rel)
        elif not rel.startswith(own) and not any(glob_match(rel, g) for g in globs):
            denied.append(rel)
    if denied:
        return CanonicalHookDecision(
            allow=False,
            reason=f"越界写入（活跃包 {pkg}）：{'、'.join(denied)}。授权白名单：{', '.join(globs) or '（空）'}；"
            "要扩大范围，请 Lead 改派发包的 allowedWriteGlobs",
        )
    return CanonicalHookDecision(allow=True, metadata={"pkg": pkg})


def _pre_commit(ws: Path, ev: CanonicalHookEvent) -> CanonicalHookDecision:
    """提交前核查：暂存区不得有运行态文件，记忆卡不得有失败级问题。只在真的要提交时触发。"""
    cmd = ev.command_line.strip()
    if not COMMIT_RE.search(cmd) or "--dry-run" in cmd.split():
        return CanonicalHookDecision(allow=True, metadata={"note": "不是 git commit：放行"})
    bad = [(f, hit) for f in _staged_files(ws) if (hit := runtime_violation(f))]
    if bad:
        detail = "；".join(f"{f} 命中 {why}" for f, why in bad[:5])
        return CanonicalHookDecision(
            allow=False,
            reason=f"提交里有运行态文件：{detail}。运行 lwk sync 修正忽略规则，并 git rm --cached 这些文件",
        )
    fails = memory_failures(ws)
    if fails:
        return CanonicalHookDecision(
            allow=False, reason=f"记忆卡有失败级问题：{'；'.join(fails[:3])}。运行 lwk doctor 查看"
        )
    return CanonicalHookDecision(allow=True)


def parse_delivery(text, meta):
    """简式回执只描述交件。命令与验收结果由 Lead 单独核验。"""
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("task") != meta["id"] or data.get("result") != "delivered":
        raise ValueError("简式回执任务或交付状态不符")
    if meta.get("light") and (data.get("attempt") != meta["attempt"] or type(data.get("attempt")) is not int):
        raise ValueError("简式回执缺少当前尝试编号")
    for key in ("artifacts", "exceptions", "decisions_needed", "lessons"):
        items = data.get(key)
        if not isinstance(items, list) or not all(isinstance(v, str) and v.strip() for v in items):
            raise ValueError(f"简式回执缺少有效列表 {key}")
    if sorted(data["artifacts"]) != sorted(meta.get("outputs", [])):
        raise ValueError("交付清单与必交文件不一致")
    if meta.get("role") == "challenger" and (data.get("verdict") not in ("pass", "revise", "blocked")
                                             or not isinstance(data.get("findings"), str) or not data["findings"].strip()):
        raise ValueError("复核回执须给出 verdict 和 findings；收件不代表放行")
    proof = data.get("memory", {})
    if not isinstance(proof, dict) or any(not isinstance(proof.get(k), str) or not proof[k].strip()
                                         for k in meta.get("requiredMemoryIds", [])):
        raise ValueError("简式回执缺少常驻协议落实依据")
    return data


def _pre_stop(ws: Path, ev: CanonicalHookEvent) -> CanonicalHookDecision:
    """收工前核查回执。只有以环境变量声明了执行者身份的会话才拦：Lead 靠事件触发停止，不受文件级激活影响。"""
    pkg = os.environ.get("LWK_ACTIVE_PKG", "").strip()
    if not pkg:
        return CanonicalHookDecision(allow=True, metadata={"note": "本会话没有以 LWK_ACTIVE_PKG 认领派发包：放行"})
    meta = read_pkg_meta(ws, pkg)
    if meta is None:
        return CanonicalHookDecision(allow=False, reason="任务身份未核")
    # 旧包保留停止续跑保护；显式交付契约不能在第二次停止时跳过。
    if ev.raw_meta.get("stop_hook_active") and not meta.get("outputs") and not meta.get("light"):
        return CanonicalHookDecision(allow=True, metadata={"note": STOP_HINT})
    receipt = ws / ".lwk" / "records" / pkg / ("delivery.json" if meta.get("light") else RECEIPT_NAME)
    try:
        text = receipt.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return CanonicalHookDecision(allow=False, reason=f"活跃派发包 {pkg} 的回执还没落盘或不可读（{receipt.name}）：写完再收工")
    try:
        from .scope import manifest
        manifest(ws, meta.get("outputs", []), meta.get("allowedWriteGlobs", []))
        if meta.get("light") or text.lstrip().startswith("{"):
            parse_delivery(text, meta)
            return CanonicalHookDecision(allow=True)
    except (OSError, ValueError, RuntimeError) as exc:
        return CanonicalHookDecision(allow=False, reason=str(exc))
    marks = [m for m in PLACEHOLDER_MARKS if m in text]
    if marks:
        return CanonicalHookDecision(allow=False, reason=f"活跃派发包 {pkg} 的回执还是占位模板（{'、'.join(marks)}）：如实填完再收工")
    return CanonicalHookDecision(allow=True)


def evaluate_hook(ws: Optional[Path], ev: CanonicalHookEvent) -> CanonicalHookDecision:
    """标准事件的业务判断。不是 v2 工作区时静默放行；认不出的事件也放行。"""
    if ws is None:
        return CanonicalHookDecision(allow=True, metadata={"note": "事件发生的目录不在任何 LWK 工作区里：静默放行"})
    try:
        load_config(ws)
    except (OSError, ValueError):
        return CanonicalHookDecision(allow=True, metadata={"note": "不是 v2 工作区（配置缺失或版本不对）：静默放行"})
    handlers = {
        "session-start": _session_start,
        "pre-write": _pre_write,
        "pre-commit": _pre_commit,
        "pre-stop": _pre_stop,
    }
    handler = handlers.get(ev.event)
    return handler(ws, ev) if handler else CanonicalHookDecision(allow=True, metadata={"note": f"未支持的事件 {ev.event}：放行"})


def run_hook(
    harness: str,
    event: str,
    raw_stdin: str,
    *,
    workspace: Optional[str] = None,
    dry_run: bool = False,
) -> Tuple[str, int]:
    """一条 hook 命令的完整流程：翻译进来 → 业务判断 → 翻译出去。--dry-run 输出诊断 JSON、退出码 0。"""
    adapter = get_adapter(harness)
    ev = adapter.translate_hook_in(event, raw_stdin)
    ws = resolve_hook_workspace(workspace, ev.workspace_hint)
    decision = evaluate_hook(ws, ev)
    if dry_run:
        diag = {
            "harness": harness,
            "event": ev.event,
            "workspace": norm_posix(ws) if ws else "",
            "tool": ev.tool_name,
            "paths": list(ev.target_paths),
            "command": ev.command_line,
            "allow": decision.allow,
            "reason": decision.reason,
            "injectText": decision.inject_text,
            "meta": decision.metadata,
        }
        return json_text(diag), 0
    return adapter.translate_hook_out(ev.event, decision)
