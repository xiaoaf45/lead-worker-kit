"""派单与验收引擎：一个任务包一个目录（.lwk/records/<包编号>/），拒绝单文件状态。

常规包包含 meta.json、dispatch.md、receipt.md。直派包只建 meta.json，交件用 delivery.json。
候选池 .lwk/inbox.jsonl 只追加与改裁定状态，每条带指纹防重复入池；当前激活包记在
.lwk/cache/active_pkg（被忽略，不入库）。状态机：dispatched → checked → accepted，
退修回 dispatched，另有 superseded／abandoned。越界路径与 glob 的判定原语在 lwk/hooks.py，这里只调用。
"""

from __future__ import annotations

import hashlib
import os
import json
import re
import subprocess
import sys
from functools import wraps
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import norm_posix, now_iso, sha256_file
from . import scope
from .adapters import detect_harnesses, get_adapter, list_adapters
from .files import write_text
from .hooks import (
    RECEIPT_NAME,
    parse_delivery,
    PLACEHOLDER_MARKS,
    active_pkg_id,
    glob_match,
    normalize_target,
    read_pkg_meta,
)
from .memory import PITFALL_CAP, add_card, dispatch_memory, load_cards, recall
from .render import workspace_context
from .policy import runtime_violation, workflow_mode
from .install import load_config

PKG_STATUSES = {
    "dispatched": "已派发",
    "prepared": "已准备",
    "requested": "请求待确认",
    "failed": "宿主失败",
    "cancelled": "宿主取消",
    "delivered": "已交件",
    "checked": "自检通过",
    "accepted": "已收件",
    "rejected": "已退修",
    "escalated": "已挂起待裁定",
    "superseded": "已取代",
    "abandoned": "已放弃",
}
TIERS = ("S", "M", "L")
REVIEW_MODES = ("cross_engine", "same_host_isolated")
# 盲审缺陷分级：只有 P0（主流程阻断／数据损坏／红线违规）允许触发退修。
DEFECT_SEVERITIES = ("P0", "P1", "P2")
# 退修次数熔断的默认上限：prototype 单轮，production 两轮；0 表示不限。
DEFAULT_MAX_REJECT_ROUNDS = {"prototype": 1, "production": 2}
PKG_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,31}")
RECORDS_DIR = ".lwk/records"
INBOX_FILE = ".lwk/inbox.jsonl"
ACTIVE_FILE = ".lwk/cache/active_pkg"
# 协议文件里只豁免候选池与运行态；记忆卡与包目录之外的改动都要在白名单内
# （中期评审裁定：需要改记忆卡的包显式给 --allow ".lwk/memory/**"）。
INBOX_EXEMPT = ".lwk/inbox.jsonl"
RECEIPT_SECTIONS = (
    "## 一、交付物落点与验收判据",
    "## 二、实际验证（命令与结果；没跑的写 NOT_RUN 与原因）",
    "## 三、注入记忆的逐条落实",
    "## 四、待有权人决定",
    "## 五、新发现的坑与候选决策",
    "## 六、实际执行者（执行器、模型、推理档位）",
)


class PkgError(ValueError):
    """包不存在、状态不允许或内容不合规。"""


def _single_writer(fn):
    """同一工作区包状态和候选池由单个 Lead 顺序更新。进程退出自动释放锁。"""
    @wraps(fn)
    def guarded(ws, *args, **kwargs):
        lock = scope.checked_path(ws, ".lwk/cache/package.lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("a+b") as handle:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise PkgError("工作区包记录正在更新，稍后重试") from exc
            return fn(ws, *args, **kwargs)
    return guarded


def _lead_only():
    # 角色守界依据会话认领，不声称能鉴别操作系统用户或阻挡绕开宿主的写入。
    if os.environ.get("LWK_ACTIVE_PKG", "").strip():
        raise PkgError("已认领任务的 Worker 不能代替 Lead 登记派发、确认复用或收件")


def _workspace_cfg(ws: Path) -> Dict[str, Any]:
    """读工作区配置；读不出时按空配置处理（工作模式回退 production、退修上限取默认）。"""
    try:
        return load_config(ws)
    except (OSError, ValueError):
        return {}


def _default_max_rejects(cfg: Dict[str, Any]) -> int:
    return int(DEFAULT_MAX_REJECT_ROUNDS[workflow_mode(cfg)])


def _max_rounds_from_meta(meta: Dict[str, Any], cfg: Dict[str, Any]) -> int:
    """包上记的退修上限；旧包没记（或记坏了）时按当前工作模式的默认值回退。"""
    value = meta.get("maxRejectRounds")
    try:
        return int(value)
    except (TypeError, ValueError):
        return _default_max_rejects(cfg)


# ───────────────────────── 存储与状态机 ─────────────────────────


def pkg_dir(ws: Path, pkg_id: str) -> Path:
    return Path(ws) / RECORDS_DIR / pkg_id


def meta_path(ws: Path, pkg_id: str) -> Path:
    return pkg_dir(ws, pkg_id) / "meta.json"


def receipt_path(ws: Path, pkg_id: str) -> Path:
    return pkg_dir(ws, pkg_id) / RECEIPT_NAME


def load_meta(ws: Path, pkg_id: str) -> Dict[str, Any]:
    if not PKG_ID_RE.fullmatch(pkg_id):
        raise PkgError("包编号不合规")
    scope.checked_path(ws, f"{RECORDS_DIR}/{pkg_id}/meta.json")
    meta = read_pkg_meta(ws, pkg_id)
    if meta is None or meta.get("id") != pkg_id:
        raise PkgError(f"派发包 {pkg_id} 不存在或 meta.json 读不出（{norm_posix(meta_path(ws, pkg_id))}）")
    return meta


def save_meta(ws: Path, pkg_id: str, meta: Dict[str, Any], what: str) -> None:
    meta["updated"] = now_iso()
    meta.setdefault("history", []).append({"at": now_iso(), "what": what})
    path = meta_path(ws, pkg_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n")


def list_pkgs(ws: Path) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    root = Path(ws) / RECORDS_DIR
    if not root.is_dir():
        return out
    for path in sorted(root.iterdir()):
        if path.is_dir() and (path / "meta.json").is_file():
            try:
                meta = json.loads((path / "meta.json").read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if isinstance(meta, dict):
                out.append(meta)
    return out


def require_status(meta: Dict[str, Any], allowed: Tuple[str, ...], action: str) -> None:
    if meta.get("status") not in allowed:
        raise PkgError(
            f"包 {meta.get('id')} 的状态是 {PKG_STATUSES.get(meta.get('status'), meta.get('status'))}，"
            f"{action}要求{'、'.join(PKG_STATUSES.get(s, s) for s in allowed)}"
        )


def head_commit(ws: Path) -> str:
    res = subprocess.run(
        ["git", "-C", str(ws), "rev-parse", "HEAD"], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return res.stdout.strip() if res.returncode == 0 else ""


# ───────────────────────── 创建与派发 ─────────────────────────


def freeze_inputs(ws: Path, inputs: Tuple[str, ...]) -> Dict[str, str]:
    """输入冻结为 {POSIX 相对路径: SHA256}。输入必须存在且在工作区内：防跨仓库越界输入。"""
    frozen: Dict[str, str] = {}
    for raw in inputs:
        rel = normalize_target(ws, raw)
        if rel is None:
            raise PkgError(f"输入 {raw} 不在工作区内：派单输入只限本工作区")
        original = ws.absolute() / raw.replace("\\", "/")
        path = scope.checked_path(ws, original.relative_to(ws.absolute()).as_posix())
        if not path.is_file():
            raise PkgError(f"输入 {rel} 不存在")
        frozen[rel] = sha256_file(path)
    return frozen


def _host_guide(ws: Path, ctx: Dict[str, str], recorded: Optional[List[str]] = None) -> str:
    """当前工作区宿主的派单提示：配置里记了专用宿主就按它，配置没记再探测文件系统，最后退回通用做法。

    只探测会漏：minimal + antigravity 没开 hook 时文件系统里没有宿主痕迹（无 .agents/hooks.json），
    派发卡会退回通用提示，而配置的 harnesses 明确记着 antigravity。
    """
    known = {a.capabilities.name for a in list_adapters()}
    named = [h for h in recorded or [] if h != "generic" and h in known]
    if not named:
        named = [h for h in detect_harnesses(ws) if h != "generic"]
    if named:
        return get_adapter(named[0]).dispatch_guide(ctx)
    return get_adapter("generic").dispatch_guide(ctx)


def render_dispatch(ws: Path, meta: Dict[str, Any], cards: List[Any], ctx: Dict[str, str], recorded: Optional[List[str]] = None) -> str:
    inputs = "；".join(f"`{p}`（SHA256 {h[:12]}…）" for p, h in (meta.get("inputs") or {}).items()) or "（无冻结输入）"
    globs = "、".join(f"`{g}`" for g in meta.get("allowedWriteGlobs") or [])
    lines = [
        f"# 派发卡 {meta['id']}",
        "",
        f"- **目标与验收判据**：{meta.get('goal', '')}",
        f"- **输入（冻结）**：{inputs}",
        f"- **写入范围**：{globs}；范围外一律不动，回执与包目录内的文件除外",
        f"- **必交文件**：{'、'.join(meta.get('outputs', [])) or '见验收判据'}",
        f"- **执行入口**：{meta.get('role')} 角色；规程见 `.agents/skills/lwk-dispatch`",
        "- **边界与禁止项**：不越界；不可逆动作先请示；不替有权人拍板；发现要改范围外文件才能完成时停下，在回执写明并申请",
    ]
    if meta.get("role") == "challenger":
        lines.append(
            "- **复核分级与熔断**：缺陷按 P0（主流程阻断／红线违规）／P1（重要建议）／P2（边缘改进）分级，"
            "仅 P0 触发退修；超过最大退修轮数自动挂起（escalated）待有权人拍板"
        )
    lines += [
        f"- **须核销**：{'、'.join(meta['requiredMemoryIds']) or '无'}。逐条给出落点或不适用原因。其余经验按需查阅。",
        f"- **回执**：填 {RECEIPT_NAME} 或简式 JSON，按派单要求交 Lead 核验。",
        "",
        "## 注入的记忆全文（仅常驻协议）与经验索引",
        "",
        *dispatch_memory(cards),
        "",
    ]
    lines += ["## 当前宿主的派单提示", "", _host_guide(ws, ctx, recorded)]
    return "\n".join(lines) + "\n"


def render_receipt(pkg_id: str) -> str:
    body = "\n\n（待填写）\n\n".join(RECEIPT_SECTIONS)
    return (
        f"# 交件回执 {pkg_id}\n\n"
        "逐节如实填写：留着占位模板会被 `lwk pkg check` 拒收；没跑的检查如实写没跑与原因，不写成已通过。\n\n"
        f"{body}\n\n"
        "（收件时，「新发现的坑与候选决策」小节里以 - 开头的每一行会自动入候选池 .lwk/inbox.jsonl。）\n"
    )


@_single_writer
def create_pkg(
    ws: Path,
    *,
    pkg_id: str,
    tier: str,
    role: str,
    goal: str,
    allow: List[str],
    inputs: Tuple[str, ...] = (),
    stage: Optional[str] = None,
    query: Tuple[str, ...] = (),
    executor: str = "",
    review_mode: str = "",
    max_rejects: Optional[int] = None,
    baseline: bool = False,
    outputs: Tuple[str, ...] = (),
    require_test: bool = False,
    light: bool = False, host: str = "", requested_model: str = "", batch: str = "",
) -> Dict[str, Any]:
    from .render import workspace_context

    if max_rejects is not None and max_rejects < 0:
        raise PkgError("最大退修轮数不能为负数：0 表示不限轮数，缺省按工作模式取默认上限")
    if not PKG_ID_RE.fullmatch(pkg_id):
        raise PkgError(f"包编号 {pkg_id!r} 不合规（字母开头，2–32 位字母、数字、- 或 _）")
    if tier not in TIERS:
        raise PkgError(f"体量 {tier!r} 不合规，可用：{'、'.join(TIERS)}")
    if not role.strip():
        raise PkgError("角色不能为空（如 builder、challenger、integrator）")
    if not goal.strip():
        raise PkgError("目标不能为空")
    globs = [g.strip() for g in allow if g.strip()]
    if light and not host.strip():
        raise PkgError("直派包须指定 --host")
    if light and role.strip() != "challenger" and not outputs:
        raise PkgError("直派包至少指定一个 --output")
    if not globs and not (light and role.strip() == "challenger"):
        raise PkgError("写入范围不能为空：至少给一个 allowedWriteGlobs")
    if review_mode and review_mode not in REVIEW_MODES:
        raise PkgError(f"评审方式 {review_mode!r} 不合规，可用：{'、'.join(REVIEW_MODES)}")
    if role.strip() == "challenger" and not (executor.strip() and review_mode):
        # 创建时就拦：等到 pkg check 才发现，事后没有命令能补，只能手改 meta.json
        raise PkgError(
            "复核包（challenger）创建时就要声明盲审：--executor 写实际执行者，"
            f"--review-mode 写 {' 或 '.join(REVIEW_MODES)}"
        )
    dir_ = scope.checked_path(ws, f"{RECORDS_DIR}/{pkg_id}")
    frozen = freeze_inputs(ws, inputs)  # 输入的越界与缺失先于“包已存在”报出，哪一个问题都值得先看见
    if dir_.exists():
        raise PkgError(f"包 {pkg_id} 已存在（{norm_posix(dir_)}）：换一个编号，或用 lwk pkg show 查看")

    cfg_path = ws / ".lwk" / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    cfg_limit = cfg.get("maxRejectRounds")
    if max_rejects is not None:
        max_rounds = int(max_rejects)
    elif isinstance(cfg_limit, int) and not isinstance(cfg_limit, bool) and cfg_limit >= 0:
        max_rounds = int(cfg_limit)
    else:
        max_rounds = _default_max_rejects(cfg)
    ctx = workspace_context(cfg)
    recalled = recall(ws, stage=stage, query=query, role=role or None, record=False)
    injected = [r["id"] for r in recalled]

    meta: Dict[str, Any] = {
        "id": pkg_id,
        "status": "dispatched",
        "tier": tier,
        "role": role.strip(),
        "goal": goal.strip(),
        "baseCommit": head_commit(ws),
        "inputs": frozen,
        "allowedWriteGlobs": globs,
        "injectedMemoryIds": injected,
        "requiredMemoryIds": [r["id"] for r in recalled if r["kind"] == "protocol"],
        "executor": executor.strip(),
        "reviewMode": review_mode,
        "rejectCount": 0,
        "maxRejectRounds": int(max_rounds),
        "created": now_iso(),
        "updated": "",
        "history": [],
    }
    initial = scope.manifest(ws, outputs, globs, initial=True)
    meta["outputs"] = list(initial)
    if outputs:
        meta["outputStart"] = initial
    if set(map(Path, meta["outputs"])) & set(map(Path, frozen)):
        raise PkgError("只读输入不能同时指定为产物")
    meta["requireTest"] = require_test
    if batch:
        if not light or not PKG_ID_RE.fullmatch(batch):
            raise PkgError("批次只用于轻量包，编号规则与包相同")
        if len(globs) != 1 or not globs[0].endswith("/**") or any(c in globs[0][:-3] for c in "*?"):
            raise PkgError("同批并行只允许一个独占目录，如 tmp/one/**")
        root = scope.checked_path(ws, globs[0][:-3])
        rel = root.relative_to(ws.resolve()).as_posix()
        if not scope.git(ws, "check-ignore", "--", rel + "/"):
            raise PkgError("并行目录必须被 Git 忽略")
        for other in list_pkgs(ws):
            if other.get("batch") == batch:
                peer = scope.checked_path(ws, other["batchDir"])
                if root == peer or root in peer.parents or peer in root.parents:
                    raise PkgError("同批目录所有权冲突")
        meta.update(batch=batch, batchDir=rel)
    if baseline or outputs or light:
        meta["dirtyBaseline"] = scope.snapshot(ws, meta["baseCommit"])
    if light:
        meta.update(light=True, host=host.strip(), requestedModel=requested_model.strip() or "unknown",
                    actualModel="unknown", hostTaskId="", executionStatus="prepared", attempt=1,
                    brief=list(dispatch_memory(recalled)))
        save_meta(ws, pkg_id, meta, "已准备，尚未向宿主派单")
        return meta
    save_meta(ws, pkg_id, meta, f"创建并派发（tier {tier}，role {role.strip()}）")
    write_text(dir_ / "dispatch.md", render_dispatch(ws, meta, recalled, ctx, cfg.get("harnesses") or []))
    write_text(dir_ / RECEIPT_NAME, render_receipt(pkg_id))
    return meta


EVENTS = ("requested", "dispatched", "delivered", "failed", "cancelled")


@_single_writer
def host_event(ws, pkg_id, event, attempt, *, task_id="", model="", independent=False):
    """由 Lead 根据实际宿主通知登记。旧尝试、乱序、身份漂移均拒绝。"""
    _lead_only()
    meta = load_meta(ws, pkg_id)
    if not meta.get("light") or meta["attempt"] != attempt:
        raise PkgError("非直派包或过期尝试")
    phase = meta["executionStatus"]
    task_id = task_id.strip()
    if event == "requested" and (model or task_id):
        raise PkgError("请求未确认，不可填写宿主回报")
    if event in ("dispatched", "delivered") and not task_id:
        raise PkgError("必须提供宿主任务 ID")
    if meta["hostTaskId"] and task_id != meta["hostTaskId"]:
        raise PkgError("宿主任务 ID 不符")
    if independent and (event != "delivered" or meta["role"] != "challenger"):
        raise PkgError("仅复核交件可登记独立性")
    actual = model.strip() or meta["actualModel"]
    if meta["actualModel"] not in ("unknown", actual):
        raise PkgError("实际模型身份变化，请保留冲突并核实")
    effective = (task_id, actual, independent)
    if phase == event and effective == (meta["hostTaskId"], meta["actualModel"], meta.get("independent", False)):
        return meta
    require_status(meta, ("dispatched",), "event")
    transitions = {"prepared": ("requested",), "requested": ("dispatched", "failed", "cancelled"),
                   "dispatched": ("delivered", "failed", "cancelled")}
    if event not in transitions.get(phase, ()):
        raise PkgError(f"拒绝乱序通知 {phase} → {event}")
    if event == "dispatched" and any(
        m.get("host") == meta["host"] and task_id in [m.get("hostTaskId"), *m.get("priorTaskIds", [])]
        for m in list_pkgs(ws) if m.get("light")
    ):
        raise PkgError("此宿主任务已绑定其他包")
    meta.update(executionStatus=event, hostTaskId=task_id, actualModel=actual, independent=independent)
    save_meta(ws, pkg_id, meta, f"宿主第 {attempt} 次 {event} {task_id} {actual}")
    return meta


# ───────────────────────── 激活 ─────────────────────────


def activate(ws: Path, pkg_id: Optional[str], clear: bool = False) -> str:
    """设置或清除当前激活包（.lwk/cache/active_pkg，被忽略）。返回动作说明。"""
    path = ws / ACTIVE_FILE
    if clear:
        if path.exists():
            path.unlink()
            return "已清除激活包"
        return "本来就没有激活包"
    if pkg_id is None:
        current = active_pkg_id(ws)
        return f"当前激活包：{current or '（无）'}"
    load_meta(ws, pkg_id)  # 不存在的包拒绝激活
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{pkg_id}\n", encoding="utf-8")
    return f"已激活 {pkg_id}（worker 会话以环境变量 LWK_ACTIVE_PKG={pkg_id} 认领）"


# ───────────────────────── 核查 ─────────────────────────


def _check_changes(ws: Path, meta: Dict[str, Any], evidence=None) -> Tuple[str, str]:
    try:
        changes = scope.delta(ws, meta)
        if meta.get("batch"):
            # 仅 Lead 登记的同批轻量包两种收件文件。绝不豁免其他业务目录。
            for peer in list_pkgs(ws):
                if peer.get("light") and peer.get("batch") == meta["batch"]:
                    for f in ("meta.json", "delivery.json"):
                        changes.pop(f"{RECORDS_DIR}/{peer['id']}/{f}", None)
    except (OSError, ValueError, RuntimeError) as exc:
        return "fail", f"无法核对改动：{exc}"
    if evidence is not None:
        evidence["changes"] = scope.digest(changes)
    bad = []
    for path, info in changes.items():
        if info and info[0] == "submodule" and any(k.startswith(path + "/") for k in changes):
            continue  # 子模块有实际变化时逐个核对内部路径
        if not any(glob_match(path, g) for g in meta.get("allowedWriteGlobs", [])):
            bad.append(path + ("（开工前已脏、本期再改）" if path in meta.get("dirtyBaseline", {}) else ""))
    if bad:
        return "fail", f"{len(bad)} 处改动越界（包 {meta['id']}）：{'、'.join(bad[:6])}"
    return "ok", "范围核对通过" + ("（无脏文件基线）" if "dirtyBaseline" not in meta else "")


def _default_receipt(ws, meta):
    return pkg_dir(ws, meta["id"]) / ("delivery.json" if meta.get("light") else RECEIPT_NAME)


def _check_receipt(ws: Path, meta: Dict[str, Any], receipt_override: str) -> Tuple[str, str, str]:
    path = Path(receipt_override) if receipt_override else _default_receipt(ws, meta)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return "fail", f"回执不存在：{norm_posix(path)}", ""
    if meta.get("light") or text.lstrip().startswith("{"):
        try:
            parse_delivery(text, meta)
        except ValueError as exc:
            return "fail", str(exc), ""
        return "ok", "简式交件结构完整", text
    missing = [s for s in RECEIPT_SECTIONS if s not in text]
    if missing:
        return "fail", "回执缺少必填小节：" + "、".join(s[3:].split("（")[0] for s in missing), text
    marks = [m for m in PLACEHOLDER_MARKS if m in text]
    if marks:
        return "fail", f"回执还是占位模板（{'、'.join(marks)}）：逐节如实填写后再查", text
    return "ok", "回执六个小节齐全，没有占位词", text


# 落点凭据里的文件名：带常见后缀的词（README.md、pyproject.toml 这类不带斜杠的根目录文件也算）。
# 前半段至少要有一个字母，纯数字的“3.5”（章节号）不算落点。
EVIDENCE_RE = re.compile(r"\b(?=[\w.-]*[A-Za-z])[\w.-]+\.[A-Za-z0-9]{1,8}\b")


def _check_memory_lines(meta: Dict[str, Any], receipt_text: str) -> Tuple[str, str]:
    ids = meta.get("requiredMemoryIds", meta.get("injectedMemoryIds")) or []
    if not ids:
        return "ok", "本包没有注入记忆"
    if receipt_text.lstrip().startswith("{"):
        proof = json.loads(receipt_text).get("memory", {})
        lines = [f"{k} {proof.get(k, '')}" for k in ids]
    else:
        lines = receipt_text.splitlines()
    absent: List[str] = []
    lazy: List[str] = []
    for card_id in ids:
        where = next((i for i, line in enumerate(lines) if card_id in line), None)
        if where is None:
            absent.append(card_id)
            continue
        # 命中行连同下一行要有落实的凭据：文件路径、带后缀的文件名，或写明“不适用”的理由；只写“已阅读”不算。
        context = "\n".join(lines[where : where + (1 if receipt_text.lstrip().startswith("{") else 2)]).replace(card_id, "")
        if "/" not in context and "\\" not in context and "不适用" not in context and not EVIDENCE_RE.search(context):
            lazy.append(card_id)
    if absent:
        return "fail", f"注入的记忆没有在回执里逐条落实：{'、'.join(absent)}"
    if lazy:
        return "fail", f"这些记忆没有给出落点（文件路径或文件名）或不适用的理由：{'、'.join(lazy)}"
    return "ok", f"注入的 {len(ids)} 条记忆逐条落实"


def _check_review(meta: Dict[str, Any]) -> Tuple[str, str]:
    if meta.get("role") != "challenger":
        return "ok", "非复核包，不查盲审声明"
    executor = str(meta.get("executor") or "").strip()
    mode = str(meta.get("reviewMode") or "").strip()
    if not executor:
        return "fail", "复核包（challenger）必须声明实际执行者：创建时用 --executor 写明，退修重派也要写"
    if mode not in REVIEW_MODES:
        return "fail", f"复核包必须声明评审方式 --review-mode {REVIEW_MODES[0]} 或 {REVIEW_MODES[1]}（独立上下文或异构执行器）"
    return "ok", f"盲审声明齐全：执行者 {executor}（{mode}）"


def inbox_path(ws: Path) -> Path:
    return ws / INBOX_FILE


def load_inbox(ws: Path) -> List[Dict[str, Any]]:
    path = inbox_path(ws)
    out: List[Dict[str, Any]] = []
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("cid"):
            out.append(rec)
    return out


def _fingerprint(text: str) -> str:
    normalized = re.sub(r"\s+", "", text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _extract_candidates(receipt_text: str) -> List[str]:
    """回执“新发现的坑与候选决策”小节里以 - 开头的条目。"""
    if receipt_text.lstrip().startswith("{"):
        return json.loads(receipt_text)["lessons"]
    lines = receipt_text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == RECEIPT_SECTIONS[4]), None)
    if start is None:
        return []
    out: List[str] = []
    for line in lines[start + 1 :]:
        if line.strip().startswith("## "):
            break
        item = line.strip()
        if item.startswith("- ") and len(item) > 4:
            out.append(item[2:].strip())
    return out


def _append_candidates(ws: Path, pkg_id: str, items: List[str]) -> int:
    existing = load_inbox(ws)
    seen_fps = {e.get("fingerprint") for e in existing}
    nums = [int(m.group(1)) for e in existing for m in [re.search(r"cand-(\d+)", str(e.get("cid") or ""))] if m]
    next_no = max(nums, default=0) + 1
    n = 0
    lines: List[str] = []
    for text in items:
        fp = _fingerprint(text)
        if fp in seen_fps:
            continue
        seen_fps.add(fp)
        lines.append(
            json.dumps(
                {"cid": f"cand-{next_no:03d}", "fingerprint": fp, "pkg": pkg_id, "status": "pending", "text": text},
                ensure_ascii=False,
            )
        )
        next_no += 1
        n += 1
    if lines:
        path = inbox_path(ws)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
    return n


def _audit(ws, meta, receipt_override, reuse=()):
    """只读核查。check 和 accept 使用同一份凭据，后者不再入池或重跑命令。"""
    checks, evidence = [], {}
    def add(name, status, detail):
        checks.append(dict(name=name, status=status, detail=detail))

    add("changes", *_check_changes(ws, meta, evidence))
    try:
        inputs = scope.manifest(ws, meta.get("inputs", {}))
        drift = [p for p, h in inputs.items() if h != meta["inputs"][p]]
        if drift:
            raise PkgError("冻结输入已变化：" + "、".join(drift))
        evidence["outputs"] = scope.manifest(ws, meta.get("outputs", []), meta["allowedWriteGlobs"])
        unchanged = {k for k, v in evidence["outputs"].items() if meta.get("outputStart", {}).get(k) == v}
        if unchanged != set(reuse):
            raise PkgError("本轮未变产物须逐件确认复用（--reuse），应确认：" + "、".join(sorted(unchanged)))
        evidence["reuse"] = sorted(unchanged)
        add("files", "ok", f"输入 {len(inputs)}，显式产物 {len(evidence['outputs'])}")
    except (OSError, ValueError, RuntimeError) as exc:
        add("files", "fail", str(exc))

    path = Path(receipt_override) if receipt_override else _default_receipt(ws, meta)
    try:
        evidence["receipt"] = path.absolute().relative_to(ws.absolute()).as_posix()
        path = scope.checked_path(ws, evidence["receipt"])
        if not path.is_file():
            raise PkgError("必须是普通文件")
        evidence["receiptSha256"] = sha256_file(path)
        status, detail, content = _check_receipt(ws, meta, receipt_override)
        if sha256_file(path) != evidence["receiptSha256"]:
            raise PkgError("回执读取期间发生变化")
    except (OSError, ValueError, RuntimeError) as exc:
        status, detail, content = "fail", f"回执不存在或不可核验：{exc}", ""
    add("receipt", status, detail)
    add("memory", *_check_memory_lines(meta, content))
    add("review", *_check_review(meta))
    if meta.get("light"):
        actual = meta["actualModel"]
        if meta["executionStatus"] != "delivered" or not meta.get("hostTaskId"):
            add("host", "fail", "宿主未确认交件")
        elif meta["requestedModel"] not in ("unknown", actual):
            add("host", "fail", "请求与实际模型不符或身份未核")
        elif meta["role"] == "challenger" and (not meta.get("independent") or actual == "unknown"):
            add("host", "fail", "复核独立性或模型未核")
        else:
            add("host", "ok", f"Lead 登记的宿主回报：{actual}")
    contract = {k:v for k,v in meta.items() if k not in ("updated", "history", "status", "verified", "lastChecks", "lastFailures")}
    evidence["contract"] = scope.digest(contract)
    evidence["rules"] = {n: sha256_file(Path(__file__).with_name(n)) for n in ("pkg.py", "scope.py", "hooks.py", "policy.py")}
    return checks, evidence, content


def _invalidate(ws, meta, why):
    meta.pop("verified", None)
    meta["lastChecks"] = {"valid": "fail"}
    meta["status"] = "dispatched"
    save_meta(ws, meta["id"], meta, why)


@_single_writer
def check_pkg(ws: Path, pkg_id: str, *, receipt_override: str = "", run=(), reuse=()) -> Dict[str, Any]:
    """只运行本次命令行明确传入的检查，绝不从回执读取命令。"""
    if reuse or run:
        _lead_only()
    meta = load_meta(ws, pkg_id)
    require_status(meta, ("dispatched", "rejected", "checked"), "pkg check")
    if meta["status"] == "checked":
        _invalidate(ws, meta, "开始复检，原通过结论失效")
    checks, evidence, content = _audit(ws, meta, receipt_override, reuse)
    if run or meta.get("requireTest"):
        code, detail = None, "NOT_RUN：请在 check 末尾使用 --run 程序 参数…"
        if run and all(c["status"] == "ok" for c in checks):
            try:
                result = subprocess.run(list(run), cwd=ws, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                code = result.returncode
                checks, after, content = _audit(ws, meta, receipt_override, reuse)
                if after != evidence:
                    checks.append(dict(name="stable", status="fail", detail="检查期间交付版本变化"))
                detail = f"退出码 {code}"
                if code:
                    detail += " " + result.stdout.decode("utf-8", "replace")[-500:]
                evidence["test"] = dict(argv=list(run), exitCode=code,
                                        outputSha256=hashlib.sha256(result.stdout).hexdigest())
            except OSError as exc:
                detail = str(exc)
        checks.append(dict(name="test", status="ok" if code == 0 else "fail", detail=detail))
    ok = all(c["status"] == "ok" for c in checks)
    candidates = 0
    if ok:
        candidates = _append_candidates(ws, pkg_id, _extract_candidates(content))
        checks.append(dict(name="candidates", status="ok", detail=f"候选入池 {candidates} 条（.lwk/inbox.jsonl）"))
        meta["status"] = "checked"
        meta["verified"] = evidence
    meta["lastChecks"] = {c["name"]: c["status"] for c in checks}
    meta["lastFailures"] = {c["name"]: c["detail"] for c in checks if c["status"] == "fail" and c["name"] != "test"}
    save_meta(ws, pkg_id, meta, "pkg check 通过" if ok else "pkg check 未通过，禁止收件")
    return {"pkg": pkg_id, "ok": ok, "checks": checks, "candidates": candidates}


# ───────────────────────── 裁定与生命周期 ─────────────────────────


def clear_active_if(ws: Path, pkg_id: str) -> bool:
    path = ws / ACTIVE_FILE
    try:
        if path.exists() and path.read_text(encoding="utf-8").strip() == pkg_id:
            path.unlink()
            return True
    except OSError:
        pass
    return False


@_single_writer
def accept_pkg(ws: Path, pkg_id: str) -> Dict[str, Any]:
    _lead_only()
    meta = load_meta(ws, pkg_id)
    require_status(meta, ("checked",), "accept")
    prior = meta.get("verified", {})
    if not prior or not prior.get("receipt") or (meta.get("requireTest") and prior.get("test", {}).get("exitCode") != 0):
        _invalidate(ws, meta, "历史通过记录没有版本凭据")
        raise PkgError("缺少版本凭据，请重新 check")
    checks, current, _ = _audit(ws, meta, str(ws / prior["receipt"]), prior.get("reuse", ()))
    failed = [c["detail"] for c in checks if c["status"] != "ok"]
    if failed or current != {k: v for k, v in prior.items() if k != "test"}:
        _invalidate(ws, meta, "收件复核失效")
        raise PkgError("收件凭据变化，请重新 check：" + "、".join(failed or ["产物、回执或授权版本不一致"]))
    meta["status"] = "accepted"
    save_meta(ws, pkg_id, meta, "accept：收件")
    cleared = clear_active_if(ws, pkg_id)
    return {"id": pkg_id, "status": "accepted", "activeCleared": cleared}


@_single_writer
def reject_pkg(ws: Path, pkg_id: str, reason: str, *, severity: str = "P0", force: bool = False) -> Dict[str, Any]:
    """退修：仅 P0 缺陷允许触发；超过最大退修轮数时熔断挂起（escalated）。"""
    meta = load_meta(ws, pkg_id)
    require_status(meta, ("checked", "dispatched", "rejected", "escalated"), "reject")
    if meta.get("status") == "escalated" and not force:
        raise PkgError(
            f"包 {pkg_id} 已挂起待裁定（escalated）：仅 --force 可强行重派，"
            "或改用 lwk pkg abandon / lwk pkg supersede 收尾"
        )
    # 盲审缺陷分级：先拦不合规的等级，再拦非 P0 的退修（P1/P2 记进回执与待办后放行收件）。
    if severity not in DEFECT_SEVERITIES:
        raise PkgError(f"缺陷等级 {severity!r} 不合规，可用：{'、'.join(DEFECT_SEVERITIES)}")
    if severity != "P0" and not force:
        raise PkgError(
            "仅 P0（主流程阻断／数据损坏／红线违规）允许触发退修；"
            "P1/P2 建议或边缘缺陷请记录到回执与待办后放行收件（如确需强制退修请加 --force）"
        )
    if not reason.strip():
        raise PkgError("退修要写明退修点：--reason")
    reject_count = int(meta.get("rejectCount") or 0) + 1
    meta.pop("verified", None)
    meta["rejectCount"] = reject_count
    cfg = _workspace_cfg(ws)
    max_rounds = _max_rounds_from_meta(meta, cfg)
    if max_rounds > 0 and reject_count > max_rounds and not force:
        meta["status"] = "escalated"
        clear_active_if(ws, pkg_id)
        save_meta(
            ws,
            pkg_id,
            meta,
            f"escalated（退修第 {reject_count} 次，超过上限 {max_rounds} 轮，挂起待有权人拍板）：{reason.strip()}",
        )
        return {
            "id": pkg_id,
            "status": "escalated",
            "escalated": True,
            "rejectCount": reject_count,
            "maxRejectRounds": max_rounds,
            "severity": severity,
            "reason": reason.strip(),
        }
    meta["status"] = "dispatched"
    if meta.get("outputs"):
        meta["outputStart"] = scope.manifest(ws, meta["outputs"], meta["allowedWriteGlobs"], initial=True)
    if meta.get("light"):
        if meta["hostTaskId"]:
            meta.setdefault("priorTaskIds", []).append(meta["hostTaskId"])
        meta.update(attempt=meta["attempt"] + 1, executionStatus="prepared", hostTaskId="",
                    actualModel="unknown", independent=False)
    tag = f"reject[{severity}]（第 {reject_count} 轮" + ("，force" if force else "") + "）"
    save_meta(ws, pkg_id, meta, f"{tag}：{reason.strip()}")
    return {
        "id": pkg_id,
        "status": "dispatched",
        "escalated": False,
        "rejectCount": reject_count,
        "maxRejectRounds": max_rounds,
        "severity": severity,
        "reason": reason.strip(),
    }


@_single_writer
def abandon_pkg(ws: Path, pkg_id: str, reason: str) -> Dict[str, Any]:
    meta = load_meta(ws, pkg_id)
    require_status(meta, ("dispatched", "rejected", "checked", "escalated", "superseded"), "abandon")
    if not reason.strip():
        raise PkgError("放弃要写明原因：--reason")
    meta["status"] = "abandoned"
    save_meta(ws, pkg_id, meta, f"abandon：{reason.strip()}")
    clear_active_if(ws, pkg_id)
    return {"id": pkg_id, "status": "abandoned"}


@_single_writer
def supersede_pkg(ws: Path, old_id: str, new_id: str) -> Dict[str, Any]:
    new_meta = load_meta(ws, new_id)
    meta = load_meta(ws, old_id)
    require_status(meta, ("dispatched", "rejected", "checked", "escalated", "abandoned"), "supersede")
    meta["status"] = "superseded"
    save_meta(ws, old_id, meta, f"supersede：被 {new_id} 取代")
    save_meta(ws, new_id, new_meta, f"取代 {old_id}")
    return {"old": old_id, "new": new_id}


# ───────────────────────── 候选池裁定 ─────────────────────────


@_single_writer
def adopt_candidate(ws: Path, cid: str, *, kind: str = "pitfall", force: bool = False) -> Dict[str, Any]:
    entry = next((e for e in inbox_entries(ws) if e.get("cid") == cid), None)
    if entry is None:
        raise PkgError(f"候选 {cid} 不存在（lwk inbox list 看编号）")
    if entry.get("status") != "pending":
        raise PkgError(f"候选 {cid} 已裁定（{entry.get('status')}），不再重复处理")
    if kind not in ("pitfall", "decision"):
        raise PkgError("kind 只能是 pitfall 或 decision")
    text = str(entry.get("text") or "").strip()
    card = add_card(
        ws,
        kind=kind,
        title=text[:60],
        source=f"回执 {entry.get('pkg')}",
        body=f"{text}\n\n来源：包 {entry.get('pkg')} 的回执候选。",
        force=force,
    )
    _set_candidate(ws, cid, "adopted", f"入库 {card.id}")
    warning = ""
    if kind == "pitfall":
        cards, _ = load_cards(ws, strict=False, origin="project")
        pit_n = sum(1 for c in cards if c.kind == "pitfall" and c.status == "active")
        if pit_n > PITFALL_CAP:
            warning = (
                f"生效坑卡 {pit_n} 条，超过建议上限 {PITFALL_CAP}："
                "运行 lwk memory review 合并、退役或转硬检查"
            )
    return {"cid": cid, "card": card.id, "title": card.title, "pitfallWarning": warning}


@_single_writer
def dismiss_candidate(ws: Path, cid: str, reason: str) -> Dict[str, Any]:
    if not reason.strip():
        raise PkgError("不采纳要写明理由：--reason")
    entry = next((e for e in inbox_entries(ws) if e.get("cid") == cid), None)
    if entry is None:
        raise PkgError(f"候选 {cid} 不存在")
    if entry.get("status") != "pending":
        raise PkgError(f"候选 {cid} 已裁定（{entry.get('status')}），不再重复处理")
    _set_candidate(ws, cid, "dismissed", reason.strip())
    return {"cid": cid, "status": "dismissed"}


def _set_candidate(ws: Path, cid: str, status: str, note: str) -> None:
    """候选池只追加：裁定不改原行，追加一条裁定记录。读的时候同 cid 取最后一条。"""
    entry = next(e for e in load_inbox(ws) if e.get("cid") == cid)
    with inbox_path(ws).open("a", encoding="utf-8", newline="\n") as f:
        f.write(
            json.dumps(
                dict(entry, status=status, note=note, decidedAt=now_iso()),
                ensure_ascii=False,
            )
            + "\n"
        )


def inbox_entries(ws: Path) -> List[Dict[str, Any]]:
    """候选池的最新状态：同 cid 只留最后一条裁定。"""
    latest: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for e in load_inbox(ws):
        cid = e["cid"]
        if cid not in latest:
            order.append(cid)
        latest[cid] = e
    return [latest[cid] for cid in order]


# ───────────────────────── 看板 ─────────────────────────


def visible_status(meta):
    if meta.get("light") and meta.get("status") == "dispatched":
        return meta.get("executionStatus")
    return meta.get("status")


def status_summary(ws: Path) -> Dict[str, Any]:
    from .memory import review as memory_review

    pkgs = list_pkgs(ws)
    counts = {s: sum(1 for p in pkgs if visible_status(p) == s) for s in PKG_STATUSES}
    entries = inbox_entries(ws)
    mem_rep = memory_review(ws)
    return {
        "workspace": norm_posix(ws),
        "workflowMode": workflow_mode(_workspace_cfg(ws)),
        "pkgs": {"total": len(pkgs), "counts": counts},
        "activePkg": active_pkg_id(ws),
        "pendingPackages": [
            dict({k: p.get(k) for k in ("id", "executionStatus", "attempt", "hostTaskId", "lastChecks")}, status=visible_status(p))
            for p in pkgs if p.get("status") in ("dispatched", "checked", "rejected", "escalated")
        ],
        "inbox": {
            "total": len(entries),
            "pending": sum(1 for e in entries if e.get("status") == "pending"),
            "adopted": sum(1 for e in entries if e.get("status") == "adopted"),
            "dismissed": sum(1 for e in entries if e.get("status") == "dismissed"),
        },
        "memory": {
            "counts": mem_rep["counts"],
            "duplicates": len(mem_rep["duplicates"]),
            "todo": bool(
                mem_rep["stale"] or mem_rep["harden"] or mem_rep["duplicates"] or mem_rep["unscoped"] or mem_rep["problems"]
            ),
        },
    }
