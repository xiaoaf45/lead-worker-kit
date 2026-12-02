"""双层四维记忆与踩坑引擎（纯 JSONL 真源 + 自动渲染 Markdown 视图 + 无索引内存加权扫描）。

核心约束：
- 绝不生成任何 .db / .sqlite 二进制缓存文件，100% 纯 UTF-8 文本，天然适配 Git Submodule / Subtree。
- 业务仓日常运行（pack / accept / recall / inbox）只写业务仓自身的 `.lwk/`，绝不触碰 `.lwk-kit/`，
  仅当显式执行 `promote` 晋升跨项目通用坑时才追加写入 `.lwk-kit/memory/global_pitfalls.jsonl`。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import KIT_ROOT, norm_posix, now_iso
from .schema import match_any_glob, validate_decision_record, validate_pitfall_record

AUTOMATION_HIT_THRESHOLD = 3
ASCII_WORD_RE = re.compile(r"[a-z0-9_./-]{2,}")
CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")


# ───────────────────────── 基础原子文件 I/O ─────────────────────────


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, path)


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    items: List[Dict[str, Any]] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno} JSONL 解析失败: {exc}") from exc
    return items


def write_jsonl(path: Path, records: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in records]
    content = ("\n".join(lines) + "\n") if lines else ""
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    os.replace(tmp, path)


def append_jsonl(path: Path, record: Dict[str, Any]) -> None:
    existing = read_jsonl(path)
    existing.append(record)
    write_jsonl(path, existing)


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def next_id(records: Iterable[Dict[str, Any]], prefix: str) -> str:
    pat = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    max_num = 0
    for r in records:
        m = pat.match(str(r.get("id", "")))
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"{prefix}-{max_num + 1:03d}"


# ───────────────────────── 路径定位助手 ─────────────────────────


def lwk_dir(workspace_root: Path) -> Path:
    return workspace_root / ".lwk"


def state_path(workspace_root: Path) -> Path:
    return lwk_dir(workspace_root) / "state.json"


def config_path(workspace_root: Path) -> Path:
    return lwk_dir(workspace_root) / "config.json"


def handoff_path(workspace_root: Path) -> Path:
    return lwk_dir(workspace_root) / "HANDOFF.md"


def inbox_path(workspace_root: Path) -> Path:
    return lwk_dir(workspace_root) / "inbox.jsonl"


def local_pitfalls_path(workspace_root: Path) -> Path:
    return lwk_dir(workspace_root) / "memory" / "pitfalls.jsonl"


def local_decisions_path(workspace_root: Path) -> Path:
    return lwk_dir(workspace_root) / "memory" / "decisions.jsonl"


def global_pitfalls_path(kit_root: Path = KIT_ROOT) -> Path:
    return kit_root / "memory" / "global_pitfalls.jsonl"


def default_state(project_name: str = "") -> Dict[str, Any]:
    return {
        "schemaVersion": 1,
        "projectName": project_name,
        "updatedAt": now_iso(),
        "activeTask": None,
        "packages": {},
        "globalStats": {},
        "history": [],
    }


def load_state(workspace_root: Path) -> Dict[str, Any]:
    st = read_json(state_path(workspace_root))
    if not isinstance(st, dict):
        return default_state(workspace_root.name)
    st.setdefault("packages", {})
    st.setdefault("globalStats", {})
    st.setdefault("history", [])
    return st


def save_state(workspace_root: Path, st: Dict[str, Any]) -> None:
    st["updatedAt"] = now_iso()
    write_json(state_path(workspace_root), st)


def load_config(workspace_root: Path) -> Dict[str, Any]:
    """读取 `.lwk/config.json` 配置（缺失或非字典时返回空字典）。"""
    cfg = read_json(config_path(workspace_root))
    return cfg if isinstance(cfg, dict) else {}


# ───────────────────────── 无索引分词与多维加权扫描 ─────────────────────────


def extract_tokens(text: str) -> Set[str]:
    """提取英文词项与中文 2~3 字重叠词元（零外部依赖支持跨表述模糊召回）。"""
    low = text.lower()
    tokens: Set[str] = set(ASCII_WORD_RE.findall(low))
    for run in CJK_RUN_RE.findall(low):
        tokens.add(run)
        for n in (2, 3):
            if len(run) >= n:
                for i in range(len(run) - n + 1):
                    tokens.add(run[i : i + n])
    return tokens


def _merge_global_stats(
    rec: Dict[str, Any], global_stats_overlay: Dict[str, Dict[str, int]]
) -> Dict[str, int]:
    base = dict(rec.get("stats") or {})
    over = global_stats_overlay.get(rec["id"], {})
    return {
        "injected": int(base.get("injected", 0)) + int(over.get("injected", 0)),
        "applied": int(base.get("applied", 0)) + int(over.get("applied", 0)),
        "prevented": int(base.get("prevented", 0)) + int(over.get("prevented", 0)),
    }


def recall_memories(
    workspace_root: Path,
    role: str = "",
    meta_role: str = "builder",
    query_text: str = "",
    target_paths: Optional[List[str]] = None,
    pinned_ids: Optional[List[str]] = None,
    kit_root: Path = KIT_ROOT,
    max_decisions: int = 3,
    max_pitfalls: int = 5,
    max_chars: int = 900,
) -> Dict[str, Any]:
    """流式扫描 Global + Local JSONL，按路径/角色/中英触发词多维打分并返回精简注入块。"""
    norm_paths = [norm_posix(p) for p in (target_paths or []) if str(p).strip()]
    pins = {p.strip().upper() for p in (pinned_ids or []) if str(p).strip()}
    q_low = f"{role} {meta_role} {query_text} {' '.join(norm_paths)}".lower()
    q_tokens = extract_tokens(q_low)

    st = load_state(workspace_root)
    g_overlay: Dict[str, Dict[str, int]] = st.get("globalStats", {})

    decisions = read_jsonl(local_decisions_path(workspace_root))
    g_pitfalls = read_jsonl(global_pitfalls_path(kit_root))
    l_pitfalls = read_jsonl(local_pitfalls_path(workspace_root))

    # 已被晋升到全局的本地卡若标了 promoted_to，避免同义重复召回
    promoted_global_ids = {
        str(r.get("promoted_to")) for r in l_pitfalls if r.get("promoted_to")
    }

    scored_decisions: List[Tuple[bool, float, Dict[str, Any]]] = []
    for dec in decisions:
        did = str(dec.get("id", "")).upper()
        is_pinned = did in pins
        if dec.get("status") != "active" and not is_pinned:
            continue
        score = 0.0
        mandatory = is_pinned
        globs = dec.get("path_globs") or []
        if norm_paths and globs and any(match_any_glob(p, globs) for p in norm_paths):
            score += 6.0
            mandatory = True
        for tag in dec.get("tags") or []:
            t_low = str(tag).lower().strip()
            if t_low and (t_low in q_low or t_low in q_tokens):
                score += 2.2
        title_tokens = extract_tokens(f"{dec.get('title', '')} {dec.get('must_follow', '')}")
        overlap = len(q_tokens & title_tokens)
        if overlap >= 2:
            score += min(2.5, 0.5 * overlap)
        if mandatory or score >= 2.2:
            scored_decisions.append((mandatory, round(score, 2), dec))

    scored_decisions.sort(key=lambda x: (x[0], x[1], x[2].get("id", "")), reverse=True)
    selected_decisions = [item[2] for item in scored_decisions[:max_decisions]]

    scored_pitfalls: List[Tuple[bool, float, Dict[str, Any]]] = []
    role_set = {r.lower() for r in (role, meta_role) if r}

    for source_kind, pool in (("global", g_pitfalls), ("local", l_pitfalls)):
        for pit in pool:
            pid = str(pit.get("id", "")).upper()
            is_pinned = pid in pins
            if pit.get("status") != "active" and not is_pinned:
                continue
            if source_kind == "local" and pit.get("promoted_to") in promoted_global_ids and not is_pinned:
                continue

            score = 0.0
            content_matched = False

            # 1) 路径作用域匹配
            globs = pit.get("path_globs") or []
            if norm_paths and globs and any(match_any_glob(p, globs) for p in norm_paths):
                score += 5.0
                content_matched = True

            # 2) 中英触发词与标签扫描
            for trig in pit.get("triggers") or []:
                t_low = str(trig).lower().strip()
                if t_low and (t_low in q_low or t_low in q_tokens):
                    score += 2.2
                    content_matched = True

            # 3) 标题与现象的词元重合度补充
            body_tokens = extract_tokens(f"{pit.get('title', '')} {pit.get('symptom', '')}")
            overlap = len(q_tokens & body_tokens)
            if overlap >= 2:
                score += min(2.0, 0.45 * overlap)
                content_matched = True

            # 4) 角色匹配（通配角色 '*' 仅在内容/路径已命中时给加分，防止无关任务全量灌入）
            pit_roles = {str(r).lower().strip() for r in (pit.get("roles") or [])}
            if pit_roles & role_set:
                score += 3.0
            elif ("*" in pit_roles or "all" in pit_roles) and content_matched:
                score += 1.2

            # 5) 历史有效率微调加权
            eff_stats = (
                _merge_global_stats(pit, g_overlay)
                if source_kind == "global"
                else (pit.get("stats") or {})
            )
            score += min(1.5, 0.3 * int(eff_stats.get("prevented", 0)))

            if is_pinned or (content_matched and score >= 2.5) or score >= 5.0:
                enriched = dict(pit)
                enriched["_score"] = round(score, 2)
                enriched["_scope"] = source_kind
                scored_pitfalls.append((is_pinned, round(score, 2), enriched))

    scored_pitfalls.sort(key=lambda x: (x[0], x[1], x[2].get("id", "")), reverse=True)

    # 按字符预算裁剪组装简洁提示词块
    chosen_pitfalls: List[Dict[str, Any]] = []
    lines: List[str] = []
    used_chars = 0

    if selected_decisions:
        lines.append("### 已锁定项目决策锚（硬约束，禁止违背或重翻旧账）")
        for d in selected_decisions:
            forb = f"｜禁项：{d['forbidden_alternatives']}" if d.get("forbidden_alternatives") else ""
            entry = f"- **[{d['id']}] {d['title']}**：{d['must_follow']}{forb}"
            lines.append(entry)
            used_chars += len(entry)

    for is_pin, _, p in scored_pitfalls:
        if len(chosen_pitfalls) >= max_pitfalls and not is_pin:
            break
        entry = (
            f"- **[{p['id']}] {p['title']}**｜触发：{p['symptom']}"
            f" → **处置**：{p['action']}（核对：{p['verify']}）"
        )
        if used_chars + len(entry) > max_chars and chosen_pitfalls and not is_pin:
            break
        if not chosen_pitfalls:
            if lines:
                lines.append("")
            lines.append("### 命中的历史踩坑提醒（交件回执须逐条核销 applied / not_applicable）")
        chosen_pitfalls.append(p)
        lines.append(entry)
        used_chars += len(entry)

    injected_ids = [d["id"] for d in selected_decisions] + [p["id"] for p in chosen_pitfalls]
    excluded_ids = [
        x[2]["id"]
        for x in scored_pitfalls
        if x[2]["id"] not in set(injected_ids)
    ][:6]

    return {
        "decisions": selected_decisions,
        "pitfalls": chosen_pitfalls,
        "injectedIds": injected_ids,
        "excludedCandidateIds": excluded_ids,
        "promptBlock": "\n".join(lines).strip(),
    }


# ───────────────────────── 自动化告警与新陈代谢 ─────────────────────────


def get_automation_alerts(
    workspace_root: Path, kit_root: Path = KIT_ROOT
) -> List[Dict[str, Any]]:
    """检测累计命中/拦截 >= 3 次的活跃避坑卡，提示升级为确定性脚本硬闸门。"""
    st = load_state(workspace_root)
    g_overlay: Dict[str, Dict[str, int]] = st.get("globalStats", {})
    alerts: List[Dict[str, Any]] = []

    for scope, recs in (
        ("global", read_jsonl(global_pitfalls_path(kit_root))),
        ("local", read_jsonl(local_pitfalls_path(workspace_root))),
    ):
        for r in recs:
            if r.get("status") != "active" or not r.get("automatable", True):
                continue
            stats = _merge_global_stats(r, g_overlay) if scope == "global" else (r.get("stats") or {})
            hits = max(int(stats.get("applied", 0)), int(stats.get("prevented", 0)))
            if hits >= AUTOMATION_HIT_THRESHOLD:
                alerts.append(
                    {
                        "id": r["id"],
                        "scope": scope,
                        "title": r["title"],
                        "hits": hits,
                        "suggestion": (
                            f"{r['id']} 已累计生效 {hits} 次（>= {AUTOMATION_HIT_THRESHOLD}），"
                            "建议将其核对规则固化为自动化门禁脚本，随后执行 "
                            f"`lwk pitfall-mark {r['id']} --status automated` 释放提示词窗口。"
                        ),
                    }
                )
    return alerts


# ───────────────────────── Markdown 双态视图渲染 ─────────────────────────


def render_pitfalls_md(
    records: List[Dict[str, Any]],
    heading: str,
    stats_overlay: Optional[Dict[str, Dict[str, int]]] = None,
) -> str:
    overlay = stats_overlay or {}
    out: List[str] = [
        f"# {heading}",
        "",
        "> 本文件由 `lwk` 从同目录 `.jsonl` 真源自动渲染生成，请通过 `lwk` CLI 更新条目，勿手改表结构。",
        "",
        "| ID | 状态 | 适用角色 | 标题 | 注入/生效/拦截 |",
        "|---|---|---|---|---|",
    ]
    if not records:
        out.append("| - | - | - | 暂无记录 | 0/0/0 |")
        return "\n".join(out) + "\n"

    for r in records:
        st = _merge_global_stats(r, overlay) if overlay else (r.get("stats") or {})
        stat_str = f"{st.get('injected', 0)}/{st.get('applied', 0)}/{st.get('prevented', 0)}"
        roles_str = ", ".join(r.get("roles") or ["*"])
        out.append(f"| `{r['id']}` | {r.get('status', 'active')} | {roles_str} | {r['title']} | {stat_str} |")

    out.append("")
    for r in records:
        out.extend(
            [
                f"## {r['id']} · {r['title']}",
                "",
                f"- **状态**：{r.get('status', 'active')}"
                + (f"（已晋升为 `{r['promoted_to']}`）" if r.get("promoted_to") else ""),
                f"- **适用角色**：{', '.join(r.get('roles') or ['*'])}",
                f"- **触发词**：{', '.join(r.get('triggers') or []) or '-'}",
                f"- **路径范围**：{', '.join(r.get('path_globs') or []) or '*'}",
                f"- **现象**：{r['symptom']}",
                f"- **处置**：{r['action']}",
                f"- **核对判据**：{r['verify']}",
                f"- **证据来源**：{r.get('evidence') or '经验沉淀'}",
                "",
            ]
        )
    return "\n".join(out).rstrip() + "\n"


def render_decisions_md(records: List[Dict[str, Any]]) -> str:
    out: List[str] = [
        "# 项目决策与不变量台账（DECISIONS）",
        "",
        "> 本文件由 `lwk` 从 `decisions.jsonl` 自动渲染。派单命中对应路径或标签时自动作为硬约束注入。",
        "",
        "| ID | 状态 | 标题 | 路径范围 | 批准依据 |",
        "|---|---|---|---|---|",
    ]
    if not records:
        out.append("| - | - | 暂无已登记决策 | - | - |")
        return "\n".join(out) + "\n"

    for d in records:
        globs = ", ".join(d.get("path_globs") or ["*"])
        out.append(
            f"| `{d['id']}` | {d.get('status', 'active')} | {d['title']} | `{globs}` | {d.get('authority_source') or 'user'} |"
        )
    out.append("")
    for d in records:
        out.extend(
            [
                f"## {d['id']} · {d['title']}",
                "",
                f"- **状态**：{d.get('status', 'active')}",
                f"- **必须遵守**：{d['must_follow']}",
                f"- **禁止回退/备选边界**：{d.get('forbidden_alternatives') or '无'}",
                f"- **路径范围**：{', '.join(d.get('path_globs') or ['*'])}",
                f"- **标签**：{', '.join(d.get('tags') or []) or '-'}",
                f"- **时间与来源**：{d.get('created_at', '-')} · {d.get('authority_source') or 'user'}",
                "",
            ]
        )
    return "\n".join(out).rstrip() + "\n"


def render_handoff_md(
    st: Dict[str, Any],
    decisions: List[Dict[str, Any]],
    pending_inbox_count: int,
    alerts: List[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None,
) -> str:
    """生成控制在 100 行以内的在途断点交接单（供压缩上下文或换模型当 Lead 时秒级接班）。"""
    active = st.get("activeTask")
    cfg = config or {}
    out: List[str] = [
        "# LWK 在途断点交接单（HANDOFF）",
        "",
        f"- **项目**：{st.get('projectName') or '-'}"
        f" ｜ **最近更新**：{st.get('updatedAt', '-')}",
    ]
    if not active and cfg.get("stateMode") == "external":
        anchor = cfg.get("externalStateAnchor") or "见 AGENTS.md 约定"
        out.extend(
            [
                "- **运行模式**：仅派单与记忆容器（stateMode=external）",
                "- **状态说明**：本工作区由外部真源维护业务进度，此文件仅统计 LWK 派单容器指标，**不代表业务项目空闲**",
                f"- **业务状态真源**：{anchor}",
                f"- **待审候选池（Inbox）**：{pending_inbox_count} 条",
                "",
                "## 接班指引",
                "",
                "- 请先阅读上述业务状态真源与 AGENTS.md；不要以本文件判定业务空闲，也不要执行 `lwk open-task`。",
            ]
        )
    elif not active:
        out.extend(
            [
                "- **当前状态**：空闲（无在途任务）",
                f"- **待审候选池（Inbox）**：{pending_inbox_count} 条",
                "",
                "## 接班下一步",
                "",
                "- 新任务开始请先执行 `lwk tier` 判定 S/M/L 档位，再用 `lwk open-task` 建立在途上下文。",
            ]
        )
    else:
        out.extend(
            [
                f"- **当前任务**：`{active['taskId']}` · {active['title']}（**Tier {active['tier']}**）",
                f"- **任务目标**：{active['goal']}",
                f"- **已获授权边界**：{active.get('authorityNotes') or '仅限当前任务声明范围，不自动外延'}",
                f"- **待审候选池（Inbox）**：{pending_inbox_count} 条",
                "",
                "## 在途与已收工作包",
                "",
                "| 包 ID | 角色（元角色） | 目标引擎 | 隔离模式 | 状态 | 唯一写范围 / 沙箱 |",
                "|---|---|---|---|---|---|",
            ]
        )
        pkgs = [
            p for p in (st.get("packages") or {}).values() if p.get("taskId") == active["taskId"]
        ]
        if not pkgs:
            out.append("| - | - | - | - | 尚未派包 | - |")
        else:
            for p in pkgs:
                globs = ", ".join((p.get("allowedWriteGlobs") or [])[:2])
                out.append(
                    f"| `{p['packageId']}` | {p['role']} ({p['metaRole']}) | {p['targetEngine']} | {p['isolation']} | **{p['status']}** | `{globs}` |"
                )

        pending_decs = [
            f"`{p['packageId']}`: {item}"
            for p in pkgs
            for item in (p.get("pendingDecisions") or [])
        ]
        if pending_decs:
            out.extend(["", "## 待有权人拍板事项（阻塞或条件放行）", ""])
            for item in pending_decs[:8]:
                out.append(f"- {item}")

    active_decs = [d for d in decisions if d.get("status") == "active"]
    if active_decs:
        out.extend(["", "## 当前生效项目决策锚（Top 5）", ""])
        for d in active_decs[-5:]:
            out.append(f"- **[{d['id']}] {d['title']}**：{d['must_follow']}")

    if alerts:
        out.extend(["", "## 三次命中转脚本硬闸提醒", ""])
        for a in alerts[:4]:
            out.append(f"- ⚠️ {a['suggestion']}")

    return "\n".join(out).rstrip() + "\n"


def sync_all_views(
    workspace_root: Path, kit_root: Path = KIT_ROOT, update_kit_view: bool = False
) -> None:
    """刷新业务仓 `.lwk/` 下的全部可读 Markdown 视图；仅在显式要求时刷新母仓视图。"""
    st = load_state(workspace_root)
    cfg = load_config(workspace_root)
    l_pits = read_jsonl(local_pitfalls_path(workspace_root))
    l_decs = read_jsonl(local_decisions_path(workspace_root))
    inbox = read_jsonl(inbox_path(workspace_root))
    pending_inbox = sum(1 for item in inbox if item.get("status") == "pending")
    alerts = get_automation_alerts(workspace_root, kit_root=kit_root)

    write_text_atomic(
        lwk_dir(workspace_root) / "memory" / "PITFALLS.md",
        render_pitfalls_md(l_pits, f"{st.get('projectName') or workspace_root.name} · 项目踩坑台账"),
    )
    write_text_atomic(
        lwk_dir(workspace_root) / "memory" / "DECISIONS.md",
        render_decisions_md(l_decs),
    )
    write_text_atomic(
        handoff_path(workspace_root),
        render_handoff_md(st, l_decs, pending_inbox, alerts, config=cfg),
    )

    if update_kit_view:
        g_pits = read_jsonl(global_pitfalls_path(kit_root))
        write_text_atomic(
            kit_root / "memory" / "GLOBAL_PITFALLS.md",
            render_pitfalls_md(g_pits, "跨工作区通用避坑总表（GLOBAL PITFALLS）"),
        )


# ───────────────────────── 决策/避坑写入、Inbox 审批与跨仓晋升 ─────────────────────────


def add_decision(
    workspace_root: Path,
    title: str,
    must_follow: str,
    forbidden_alternatives: str = "",
    path_globs: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
    authority_source: str = "user",
) -> Dict[str, Any]:
    path = local_decisions_path(workspace_root)
    records = read_jsonl(path)
    rec = {
        "id": next_id(records, "DEC"),
        "status": "active",
        "title": title.strip(),
        "must_follow": must_follow.strip(),
        "forbidden_alternatives": forbidden_alternatives.strip(),
        "path_globs": [norm_posix(g) for g in (path_globs or ["*"])],
        "tags": [t.strip() for t in (tags or []) if t.strip()],
        "authority_source": authority_source.strip(),
        "created_at": now_iso(),
    }
    errs = validate_decision_record(rec)
    if errs:
        raise ValueError("; ".join(errs))
    records.append(rec)
    write_jsonl(path, records)
    sync_all_views(workspace_root)
    return rec


def add_local_pitfall(
    workspace_root: Path,
    title: str,
    symptom: str,
    action: str,
    verify: str,
    roles: Optional[List[str]] = None,
    triggers: Optional[List[str]] = None,
    path_globs: Optional[List[str]] = None,
    evidence: str = "",
    automatable: bool = True,
) -> Dict[str, Any]:
    path = local_pitfalls_path(workspace_root)
    records = read_jsonl(path)
    rec = {
        "id": next_id(records, "LPIT"),
        "status": "active",
        "title": title.strip(),
        "roles": [r.strip() for r in (roles or ["*"]) if r.strip()],
        "triggers": [t.strip() for t in (triggers or []) if t.strip()],
        "path_globs": [norm_posix(g) for g in (path_globs or []) if str(g).strip()],
        "symptom": symptom.strip(),
        "action": action.strip(),
        "verify": verify.strip(),
        "evidence": evidence.strip(),
        "automatable": bool(automatable),
        "stats": {"injected": 0, "applied": 0, "prevented": 0},
        "created_at": now_iso(),
    }
    errs = validate_pitfall_record(rec)
    if errs:
        raise ValueError("; ".join(errs))
    records.append(rec)
    write_jsonl(path, records)
    sync_all_views(workspace_root)
    return rec


def mark_pitfall_status(
    workspace_root: Path, pit_id: str, new_status: str, kit_root: Path = KIT_ROOT
) -> Dict[str, Any]:
    target = pit_id.strip().upper()
    if new_status not in ("active", "automated", "deprecated"):
        raise ValueError(f"非法目标状态: {new_status}")
    is_global = target.startswith("GPIT-")
    p_file = global_pitfalls_path(kit_root) if is_global else local_pitfalls_path(workspace_root)
    records = read_jsonl(p_file)
    found: Optional[Dict[str, Any]] = None
    for r in records:
        if r.get("id") == target:
            r["status"] = new_status
            r["updated_at"] = now_iso()
            found = r
            break
    if not found:
        raise ValueError(f"未找到避坑记录: {target}")
    write_jsonl(p_file, records)
    sync_all_views(workspace_root, kit_root=kit_root, update_kit_view=is_global)
    return found


def enqueue_candidates(
    workspace_root: Path,
    task_id: str,
    package_id: str,
    role: str,
    candidate_pitfalls: List[Dict[str, Any]],
    candidate_decisions: List[Dict[str, Any]],
) -> List[str]:
    path = inbox_path(workspace_root)
    records = read_jsonl(path)
    created_ids: List[str] = []
    for cp in candidate_pitfalls:
        iid = next_id(records, "INB")
        entry = {
            "id": iid,
            "kind": "pitfall",
            "status": "pending",
            "fromTask": task_id,
            "fromPackage": package_id,
            "fromRole": role,
            "payload": cp,
            "createdAt": now_iso(),
        }
        records.append(entry)
        created_ids.append(iid)
    for cd in candidate_decisions:
        iid = next_id(records, "INB")
        entry = {
            "id": iid,
            "kind": "decision",
            "status": "pending",
            "fromTask": task_id,
            "fromPackage": package_id,
            "fromRole": role,
            "payload": cd,
            "createdAt": now_iso(),
        }
        records.append(entry)
        created_ids.append(iid)
    if created_ids:
        write_jsonl(path, records)
    return created_ids


def approve_inbox_item(
    workspace_root: Path, inbox_id: str, authority_source: str = "lead-approved"
) -> Dict[str, Any]:
    path = inbox_path(workspace_root)
    records = read_jsonl(path)
    target = inbox_id.strip().upper()
    entry: Optional[Dict[str, Any]] = None
    for r in records:
        if r.get("id") == target:
            entry = r
            break
    if not entry:
        raise ValueError(f"未找到候选条目: {target}")
    if entry.get("status") != "pending":
        raise ValueError(f"候选条目 {target} 当前状态为 {entry.get('status')}，不可重复审批")

    payload = entry["payload"]
    if entry["kind"] == "pitfall":
        created = add_local_pitfall(
            workspace_root,
            title=payload["title"],
            symptom=payload["symptom"],
            action=payload["action"],
            verify=payload["verify"],
            roles=payload.get("roles") or [entry.get("fromRole") or "*"],
            triggers=payload.get("triggers") or [],
            path_globs=payload.get("pathGlobs") or [],
            evidence=payload.get("evidence") or f"task:{entry['fromTask']}/{entry['fromPackage']}",
            automatable=payload.get("automatable", True),
        )
    elif entry["kind"] == "decision":
        created = add_decision(
            workspace_root,
            title=payload["title"],
            must_follow=payload["mustFollow"],
            forbidden_alternatives=payload.get("forbiddenAlternatives", ""),
            path_globs=payload.get("pathGlobs") or ["*"],
            tags=payload.get("tags") or [],
            authority_source=authority_source,
        )
    else:
        raise ValueError(f"未知候选类型: {entry['kind']}")

    entry["status"] = "approved"
    entry["assignedId"] = created["id"]
    entry["approvedAt"] = now_iso()
    write_jsonl(path, records)
    sync_all_views(workspace_root)
    return created


def reject_inbox_item(workspace_root: Path, inbox_id: str, reason: str = "") -> Dict[str, Any]:
    path = inbox_path(workspace_root)
    records = read_jsonl(path)
    target = inbox_id.strip().upper()
    for r in records:
        if r.get("id") == target:
            r["status"] = "rejected"
            r["rejectReason"] = reason.strip()
            r["rejectedAt"] = now_iso()
            write_jsonl(path, records)
            sync_all_views(workspace_root)
            return r
    raise ValueError(f"未找到候选条目: {target}")


def promote_pitfall_to_global(
    workspace_root: Path,
    local_id: str,
    kit_root: Path = KIT_ROOT,
    strip_paths: bool = True,
) -> Dict[str, Any]:
    """将验证有效的项目私有坑（LPIT-xxx）脱敏晋升至套件母仓全局库（GPIT-xxx）。"""
    target = local_id.strip().upper()
    l_path = local_pitfalls_path(workspace_root)
    l_records = read_jsonl(l_path)
    src: Optional[Dict[str, Any]] = None
    for r in l_records:
        if r.get("id") == target:
            src = r
            break
    if not src:
        raise ValueError(f"未找到项目本地避坑记录: {target}")
    if src.get("promoted_to"):
        raise ValueError(f"{target} 已晋升为 {src['promoted_to']}，请勿重复晋升")

    g_path = global_pitfalls_path(kit_root)
    g_records = read_jsonl(g_path)
    new_gid = next_id(g_records, "GPIT")

    st = load_state(workspace_root)
    proj_label = st.get("projectName") or workspace_root.name

    g_rec = {
        "id": new_gid,
        "status": "active",
        "title": src["title"],
        "roles": src.get("roles") or ["*"],
        "triggers": src.get("triggers") or [],
        "path_globs": [] if strip_paths else (src.get("path_globs") or []),
        "symptom": src["symptom"],
        "action": src["action"],
        "verify": src["verify"],
        "evidence": f"promoted from {proj_label}:{target}",
        "automatable": src.get("automatable", True),
        "stats": dict(src.get("stats") or {"injected": 0, "applied": 0, "prevented": 0}),
        "created_at": now_iso(),
    }
    errs = validate_pitfall_record(g_rec)
    if errs:
        raise ValueError("; ".join(errs))

    g_records.append(g_rec)
    write_jsonl(g_path, g_records)

    src["promoted_to"] = new_gid
    src["status"] = "deprecated"
    src["updated_at"] = now_iso()
    write_jsonl(l_path, l_records)

    sync_all_views(workspace_root, kit_root=kit_root, update_kit_view=True)
    return g_rec
