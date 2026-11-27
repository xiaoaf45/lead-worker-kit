"""单源工作包组装器（Packer）与强回执验收器（Acceptor）。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import KIT_ROOT, norm_posix, now_iso, sha256_file
from .memory import (
    enqueue_candidates,
    get_automation_alerts,
    load_state,
    local_pitfalls_path,
    lwk_dir,
    read_json,
    read_jsonl,
    recall_memories,
    save_state,
    sync_all_views,
    write_json,
    write_jsonl,
    write_text_atomic,
)
from .schema import (
    ENGINES,
    ISOLATION_MODES,
    META_ROLES,
    MODEL_TIERS,
    PERMISSION_MODES,
    T3_ROLES,
    TIERS,
    WORK_RECEIPT_JSON_SCHEMA,
    validate_work_receipt,
)

DEFAULT_T3_ROLE_BY_META: Dict[str, str] = {
    "lead": "general",
    "builder": "implementation",
    "challenger": "review",
    "integrator": "test",
}


def parse_frontmatter_list(raw: str) -> List[str]:
    """解析 Frontmatter 内的逗号分隔或方括号列表字段。"""
    cleaned = raw.strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    return [item.strip().strip("'\"") for item in cleaned.split(",") if item.strip().strip("'\"")]


def parse_markdown_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    """解析角色 Markdown 的 YAML 风格 frontmatter（支持行内键值与简单缩进列表）与正文。"""
    lines = text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return {}, text.strip()
    end_idx = -1
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx < 0:
        return {}, text.strip()
    meta: Dict[str, str] = {}
    current_list_key: Optional[str] = None
    list_buf: List[str] = []

    def _flush_list() -> None:
        nonlocal current_list_key, list_buf
        if current_list_key is not None:
            meta[current_list_key] = ", ".join(list_buf)
            current_list_key = None
            list_buf = []

    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- ") and current_list_key is not None:
            list_buf.append(stripped[2:].strip().strip("'\""))
            continue
        if ":" in line:
            _flush_list()
            k, v = line.split(":", 1)
            key = k.strip()
            val = v.strip().strip("'\"")
            if not val:
                current_list_key = key
                list_buf = []
            else:
                meta[key] = val
    _flush_list()
    body = "\n".join(lines[end_idx + 1 :]).strip()
    return meta, body


def _extract_role_metadata(role: str, pack_name: str, role_file: Path, overlay_text: str = "") -> Dict[str, Any]:
    meta, body = parse_markdown_frontmatter(role_file.read_text(encoding="utf-8"))
    if not body:
        raise ValueError(f"角色文件正文为空: {role_file}")
    meta_role = meta.get("meta_role", "builder").strip().lower()
    if meta_role not in META_ROLES:
        raise ValueError(f"角色 {role} 的 meta_role 非法: {meta_role!r}（允许值: {META_ROLES}）")
    default_iso = meta.get("default_isolation", "sandbox").strip().lower()
    if default_iso not in ISOLATION_MODES:
        raise ValueError(f"角色 {role} 的 default_isolation 非法: {default_iso!r}（允许值: {ISOLATION_MODES}）")
    model_tier = meta.get("model_tier", "balanced").strip().lower()
    if model_tier not in MODEL_TIERS:
        raise ValueError(f"角色 {role} 的 model_tier 非法: {model_tier!r}（允许值: {MODEL_TIERS}）")
    t3_role = meta.get("t3_role", DEFAULT_T3_ROLE_BY_META[meta_role]).strip().lower()
    if t3_role not in T3_ROLES:
        raise ValueError(f"角色 {role} 的 t3_role 非法: {t3_role!r}（允许值: {T3_ROLES}）")
    perm_mode = meta.get("permission_mode", "").strip()
    if perm_mode and perm_mode not in PERMISSION_MODES:
        raise ValueError(f"角色 {role} 的 permission_mode 非法: {perm_mode!r}（允许值: {PERMISSION_MODES}）")

    tools = parse_frontmatter_list(meta.get("tools", ""))
    disallowed = parse_frontmatter_list(meta.get("disallowed_tools", "") or meta.get("disallowedTools", ""))

    return {
        "role": meta.get("name", role).strip() or role,
        "pack": pack_name,
        "metaRole": meta_role,
        "t3Role": t3_role,
        "modelTier": model_tier,
        "permissionMode": perm_mode,
        "tools": tools,
        "disallowedTools": disallowed,
        "defaultIsolation": default_iso,
        "description": meta.get("description", role),
        "body": body,
        "overlay": overlay_text,
        "sourceFile": norm_posix(role_file),
    }


def list_kit_roles(
    kit_root: Path = KIT_ROOT,
    pack_filter: Optional[str] = None,
    role_filter: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """枚举母仓全部（或按领域包/角色名过滤的）专家角色元数据摘要。"""
    packs_dir = kit_root / "packs"
    if not packs_dir.is_dir():
        return []
    ordered_packs = ["core"] + sorted(
        p.name for p in packs_dir.iterdir() if p.name != "core" and (p / "pack.json").is_file()
    )
    results: List[Dict[str, Any]] = []
    for p_name in ordered_packs:
        if pack_filter and p_name != pack_filter.strip():
            continue
        r_dir = packs_dir / p_name / "roles"
        if not r_dir.is_dir():
            continue
        for rf in sorted(r_dir.glob("*.md")):
            info = _extract_role_metadata(rf.stem, p_name, rf)
            if role_filter and info["role"] != role_filter.strip():
                continue
            results.append(
                {
                    "role": info["role"],
                    "pack": info["pack"],
                    "metaRole": info["metaRole"],
                    "t3Role": info["t3Role"],
                    "modelTier": info["modelTier"],
                    "defaultIsolation": info["defaultIsolation"],
                    "tools": info["tools"],
                    "disallowedTools": info["disallowedTools"],
                    "permissionMode": info["permissionMode"],
                    "description": info["description"],
                    "lines": len(rf.read_text(encoding="utf-8").splitlines()),
                    "sourceFile": info["sourceFile"],
                }
            )
    return results


def load_enabled_packs(workspace_root: Path) -> List[str]:
    cfg = read_json(lwk_dir(workspace_root) / "config.json", default={}) or {}
    packs = cfg.get("packs") or ["core"]
    if "core" not in packs:
        packs = ["core", *packs]
    return packs


def resolve_role_definition(
    workspace_root: Path,
    role: str,
    inline_duty: Optional[str] = None,
    inline_boundary: Optional[str] = None,
    kit_root: Path = KIT_ROOT,
) -> Dict[str, Any]:
    """从已启用的领域包中定位角色定义，并合并项目专属 Role Overlay（若有）。"""
    if role and (inline_duty or inline_boundary):
        raise ValueError("固定角色名 role 与临时角色 inline_duty/inline_boundary 只能二选一")

    overlay_text = ""
    if role:
        overlay_file = lwk_dir(workspace_root) / "memory" / "roles" / f"{role}.md"
        if overlay_file.is_file():
            overlay_text = overlay_file.read_text(encoding="utf-8").strip()

        enabled_packs = load_enabled_packs(workspace_root)
        # 后挂载的领域包可覆盖基础包同名角色，故逆序查找非 core 包，最后查 core
        search_order = [p for p in reversed(enabled_packs) if p != "core"] + ["core"]
        for pack_name in search_order:
            role_file = kit_root / "packs" / pack_name / "roles" / f"{role}.md"
            if role_file.is_file():
                return _extract_role_metadata(role, pack_name, role_file, overlay_text=overlay_text)
        raise ValueError(
            f"在已启用领域包 {enabled_packs} 中未找到角色 {role!r}（可检查 .lwk/config.json 或使用临时角色）"
        )

    if not inline_duty or not inline_boundary:
        raise ValueError("未指定 role 时，必须同时提供非空的 inline_duty 与 inline_boundary")
    return {
        "role": "inline-specialist",
        "pack": "inline",
        "metaRole": "builder",
        "t3Role": "implementation",
        "modelTier": "balanced",
        "permissionMode": "",
        "tools": [],
        "disallowedTools": [],
        "defaultIsolation": "sandbox",
        "description": inline_duty.strip(),
        "body": f"职责：{inline_duty.strip()}\n边界：{inline_boundary.strip()}",
        "overlay": "",
        "sourceFile": "inline",
    }


def open_task(
    workspace_root: Path,
    task_id: str,
    title: str,
    goal: str,
    tier: str = "M",
    authority_notes: str = "",
) -> Dict[str, Any]:
    tier_u = tier.strip().upper()
    if tier_u not in TIERS:
        raise ValueError(f"非法任务档位 {tier!r}，允许值: {TIERS}")

    st = load_state(workspace_root)
    active = {
        "taskId": task_id.strip(),
        "title": title.strip(),
        "goal": goal.strip(),
        "tier": tier_u,
        "authorityNotes": authority_notes.strip(),
        "startedAt": now_iso(),
        "status": "in_progress",
    }
    st["activeTask"] = active
    save_state(workspace_root, st)

    ledger = lwk_dir(workspace_root) / "tasks" / f"{task_id.strip()}.md"
    if not ledger.is_file():
        write_text_atomic(
            ledger,
            "\n".join(
                [
                    f"# 任务 {task_id.strip()} · {title.strip()}",
                    "",
                    f"- **开始时间**：{active['startedAt']}",
                    f"- **复杂度档位**：Tier {tier_u}",
                    f"- **目标**：{goal.strip()}",
                    f"- **授权边界**：{authority_notes.strip() or '仅限声明范围'}",
                    "- **状态**：进行中",
                    "",
                    "## 派包与验收记录",
                    "",
                ]
            ),
        )
    sync_all_views(workspace_root)
    return active


def close_task(workspace_root: Path, summary: str = "") -> Dict[str, Any]:
    st = load_state(workspace_root)
    active = st.get("activeTask")
    if not active:
        raise ValueError("当前没有进行中的在途任务")
    active["completedAt"] = now_iso()
    active["status"] = "completed"
    active["summary"] = summary.strip()
    st["history"].append(active)
    st["activeTask"] = None
    save_state(workspace_root, st)

    ledger = lwk_dir(workspace_root) / "tasks" / f"{active['taskId']}.md"
    if ledger.is_file():
        prev = ledger.read_text(encoding="utf-8").replace("- **状态**：进行中", "- **状态**：已完成", 1)
        prev += f"\n## 结项小结（{active['completedAt']}）\n\n{summary.strip() or '全部验收条件已闭环。'}\n"
        write_text_atomic(ledger, prev)

    sync_all_views(workspace_root)
    return active


def _bump_injected_stats(workspace_root: Path, injected_pitfalls: List[Dict[str, Any]]) -> None:
    if not injected_pitfalls:
        return
    local_ids = {p["id"] for p in injected_pitfalls if p.get("_scope") == "local"}
    global_ids = {p["id"] for p in injected_pitfalls if p.get("_scope") == "global"}

    if local_ids:
        l_path = local_pitfalls_path(workspace_root)
        l_recs = read_jsonl(l_path)
        for r in l_recs:
            if r.get("id") in local_ids:
                stats = r.setdefault("stats", {"injected": 0, "applied": 0, "prevented": 0})
                stats["injected"] = int(stats.get("injected", 0)) + 1
        write_jsonl(l_path, l_recs)

    if global_ids:
        st = load_state(workspace_root)
        g_stats = st.setdefault("globalStats", {})
        for gid in global_ids:
            slot = g_stats.setdefault(gid, {"injected": 0, "applied": 0, "prevented": 0})
            slot["injected"] = int(slot.get("injected", 0)) + 1
        save_state(workspace_root, st)


def pack_work_order(
    workspace_root: Path,
    package_id: str,
    goal: str,
    role: str = "",
    inline_duty: Optional[str] = None,
    inline_boundary: Optional[str] = None,
    meta_role: Optional[str] = None,
    target_engine: str = "claude",
    input_files: Optional[List[str]] = None,
    allowed_write_globs: Optional[List[str]] = None,
    acceptance_criteria: Optional[List[str]] = None,
    isolation: Optional[str] = None,
    task_id: Optional[str] = None,
    forbid_engine: Optional[str] = None,
    pinned_memory_ids: Optional[List[str]] = None,
    kit_root: Path = KIT_ROOT,
) -> Dict[str, Any]:
    """校验输入、召回双层记忆、按目标引擎单源组装派单载荷并登记在途状态。"""
    eng = target_engine.strip().lower()
    if eng not in ENGINES:
        raise ValueError(f"未知目标引擎 {target_engine!r}，支持: {ENGINES}")

    st = load_state(workspace_root)
    active = st.get("activeTask")
    eff_task_id = (task_id or (active["taskId"] if active else "adhoc")).strip()
    pkg_id = package_id.strip()
    pkg_key = f"{eff_task_id}:{pkg_id}"

    role_info = resolve_role_definition(
        workspace_root,
        role=role,
        inline_duty=inline_duty,
        inline_boundary=inline_boundary,
        kit_root=kit_root,
    )
    eff_meta_role = (meta_role or role_info["metaRole"]).strip().lower()
    if eff_meta_role not in META_ROLES:
        raise ValueError(f"非法 meta_role {eff_meta_role!r}，允许值: {META_ROLES}")

    eff_isolation = (isolation or role_info["defaultIsolation"]).strip().lower()
    if eff_isolation not in ISOLATION_MODES:
        raise ValueError(f"非法隔离模式 {eff_isolation!r}，允许值: {ISOLATION_MODES}")

    # 1. 冻结输入文件及 SHA256
    frozen_inputs: List[Dict[str, str]] = []
    for rel in input_files or []:
        p_norm = norm_posix(rel)
        full = (workspace_root / p_norm).resolve()
        if not full.is_file():
            raise FileNotFoundError(f"派单输入文件不存在，拒绝打包: {p_norm}")
        frozen_inputs.append({"path": p_norm, "sha256": sha256_file(full)})

    # 2. 计算隔离沙箱与允许写入白名单
    sandbox_rel = f".lwk/sandboxes/{eff_task_id}/{pkg_id}"
    sandbox_dir = workspace_root / sandbox_rel
    sandbox_dir.mkdir(parents=True, exist_ok=True)

    write_globs = [norm_posix(g) for g in (allowed_write_globs or []) if str(g).strip()]
    if eff_isolation == "sandbox":
        sb_glob = f"{sandbox_rel}/**"
        if sb_glob not in write_globs:
            write_globs.insert(0, sb_glob)
    elif not write_globs and eff_meta_role != "challenger":
        write_globs = [f"{sandbox_rel}/**"]

    if eff_meta_role == "challenger" and not write_globs:
        # 独立红审默认只允许在自身沙箱写结构化评审件，严禁改业务原稿
        write_globs = [f"{sandbox_rel}/**"]

    # 3. 召回双层决策与踩坑记忆
    recall_targets = [*write_globs, *(x["path"] for x in frozen_inputs)]
    recalled = recall_memories(
        workspace_root,
        role=role_info["role"],
        meta_role=eff_meta_role,
        query_text=goal,
        target_paths=recall_targets,
        pinned_ids=pinned_memory_ids,
        kit_root=kit_root,
    )
    _bump_injected_stats(workspace_root, recalled["pitfalls"])

    # 4. 单源角色注入去重（Claude 原生挂载同名 subagent 时不重复粘贴角色全文）
    native_claude_agent = (
        eng == "claude"
        and role_info["pack"] != "inline"
        and (workspace_root / ".claude" / "agents" / f"{role_info['role']}.md").is_file()
    )

    prompt_sections: List[str] = []
    if native_claude_agent:
        prompt_sections.append(
            f"## 角色身份\n\n你以原生专业角色 `{role_info['role']}`（元角色：`{eff_meta_role}` · 推荐模型档位：`{role_info['modelTier']}`）执行本工作包，系统提示已装载完整职责边界与工具权限约束。"
        )
    else:
        tool_policy_lines: List[str] = []
        if role_info["tools"]:
            tool_policy_lines.append(f"- **授权使用工具类**：`{', '.join(role_info['tools'])}`")
        if role_info["disallowedTools"]:
            tool_policy_lines.append(
                f"- **物理禁用工具类**：`{', '.join(role_info['disallowedTools'])}`（严禁对现有原件做原地编辑）"
            )
        policy_block = ("\n\n" + "\n".join(tool_policy_lines)) if tool_policy_lines else ""
        prompt_sections.append(
            f"## 角色定义（`{role_info['role']}` · 元角色 `{eff_meta_role}` · 推荐档位 `{role_info['modelTier']}`）{policy_block}\n\n{role_info['body']}"
        )

    if role_info["overlay"]:
        prompt_sections.append(f"### 本项目角色补充约定（Role Overlay）\n\n{role_info['overlay']}")

    # 5. 工作包正文
    input_lines = (
        "\n".join(f"- `{item['path']}` (SHA256: `{item['sha256']}`)" for item in frozen_inputs)
        if frozen_inputs
        else "- （无指定前置冻结文件，按工作区当前基线只读核查）"
    )
    criteria_lines = (
        "\n".join(f"- {c}" for c in (acceptance_criteria or []))
        if acceptance_criteria
        else "- 交付物完整落盘于授权路径，所有注入约束与避坑均已完成核销，未执行检查如实列于 `notRunChecks`。"
    )
    authority_str = (
        active.get("authorityNotes") if active and active.get("authorityNotes") else "仅限本工作包列明动作；已选与备选必须分列，未获授权项列于 pendingDecisions。"
    )

    prompt_sections.append(
        "\n".join(
            [
                f"## 本次工作包（`{eff_task_id}` / `{pkg_id}`）",
                "",
                f"- **任务目标**：{goal.strip()}",
                f"- **工作区根目录**：`{norm_posix(workspace_root)}`",
                f"- **隔离策略**：`{eff_isolation}`",
                f"- **唯一允许写入范围**：{', '.join(f'`{g}`' for g in write_globs)}",
                f"- **已有授权边界**：{authority_str}",
                *(
                    [f"- **异构盲审硬约束**：严禁使用主笔同一引擎（`{forbid_engine}`）执行本次独立复核。"]
                    if forbid_engine and eff_meta_role == "challenger"
                    else []
                ),
                "",
                "### 冻结输入与版本指纹",
                input_lines,
                "",
                "### 验收条件",
                criteria_lines,
            ]
        )
    )

    if recalled["promptBlock"]:
        prompt_sections.append(recalled["promptBlock"])

    receipt_file_rel = f"{sandbox_rel}/receipt.json"
    prompt_sections.append(
        "\n".join(
            [
                "## 交件与结构化回执要求（强制门禁）",
                "",
                f"完成后请将结构化回执写入 `{receipt_file_rel}`（若运行环境开启了 `outputSchema`，同时直接作为结构化输出返回）：",
                f"- 必填 `packageId`: `\"{pkg_id}\"`，`taskId`: `\"{eff_task_id}\"`；",
                "- `writtenFiles`: 逐一列出你实际写入的相对路径及真实 SHA256；",
                f"- `memoryChecks`: 必须逐条覆盖本次注入的全部 ID `{recalled['injectedIds']}`，写明 `applied`（附落点或核验依据）或 `not_applicable`（附不适用原因），严禁只填“收到”；",
                "- 执行中若发现新的工具坑、领域坑或需固化的架构/业务决策，直接填入 `candidatePitfalls` / `candidateDecisions`，系统将自动收入候选池。",
            ]
        )
    )

    prompt_text = "\n\n".join(prompt_sections).strip() + "\n"

    order_data: Dict[str, Any] = {
        "schemaVersion": 1,
        "taskId": eff_task_id,
        "packageId": pkg_id,
        "role": role_info["role"],
        "rolePack": role_info["pack"],
        "metaRole": eff_meta_role,
        "t3Role": role_info["t3Role"],
        "modelTier": role_info["modelTier"],
        "permissionMode": role_info["permissionMode"],
        "allowedTools": role_info["tools"],
        "disallowedTools": role_info["disallowedTools"],
        "roleDelivery": "native_agent" if native_claude_agent else "inline_full",
        "targetEngine": eng,
        "forbidEngine": forbid_engine,
        "isolation": eff_isolation,
        "goal": goal.strip(),
        "frozenInputs": frozen_inputs,
        "allowedWriteGlobs": write_globs,
        "sandboxDir": sandbox_rel,
        "injectedMemoryIds": recalled["injectedIds"],
        "excludedMemoryIds": recalled["excludedCandidateIds"],
        "promptPath": f"{sandbox_rel}/prompt.md",
        "receiptTemplatePath": f"{sandbox_rel}/receipt_template.json",
        "expectedReceiptPath": receipt_file_rel,
        "status": "in_flight",
        "createdAt": now_iso(),
    }

    receipt_template = {
        "packageId": pkg_id,
        "taskId": eff_task_id,
        "role": role_info["role"],
        "engine": eng,
        "executedModel": "<fill-actual-model-id>",
        "summary": "<一句话概括实际交付结果与验证证据>",
        "writtenFiles": [],
        "memoryChecks": [
            {
                "id": mid,
                "status": "applied",
                "preventedIssue": False,
                "evidenceOrReason": "<填写具体落点行号/命令输出，或不适用原因>",
            }
            for mid in recalled["injectedIds"]
        ],
        "selectedVsAlternativesSeparated": True,
        "pendingDecisions": [],
        "notRunChecks": [],
        "candidatePitfalls": [],
        "candidateDecisions": [],
    }

    write_json(sandbox_dir / "work_order.json", order_data)
    write_text_atomic(sandbox_dir / "prompt.md", prompt_text)
    write_json(sandbox_dir / "receipt_template.json", receipt_template)

    # 更新在途状态机（重新读取最新 state 以保留刚刚累加的 globalStats）
    st = load_state(workspace_root)
    st.setdefault("packages", {})[pkg_key] = order_data
    save_state(workspace_root, st)
    sync_all_views(workspace_root, kit_root=kit_root)
    return order_data


def accept_work_receipt(
    workspace_root: Path,
    package_id: str,
    receipt_path: Optional[str | Path] = None,
    task_id: Optional[str] = None,
    land_to: Optional[str] = None,
    kit_root: Path = KIT_ROOT,
) -> Dict[str, Any]:
    """校验 Worker 回执、更新记忆统计、收集新候选坑至 Inbox，并可选原子落位沙箱产物。"""
    st = load_state(workspace_root)
    active = st.get("activeTask")
    eff_task_id = (task_id or (active["taskId"] if active else "adhoc")).strip()
    pkg_id = package_id.strip()
    pkg_key = f"{eff_task_id}:{pkg_id}"

    sandbox_dir = workspace_root / ".lwk" / "sandboxes" / eff_task_id / pkg_id
    order_file = sandbox_dir / "work_order.json"
    if not order_file.is_file():
        raise FileNotFoundError(f"未找到对应的派单记录: {norm_posix(order_file)}")
    order = read_json(order_file)

    r_file = (
        Path(receipt_path).resolve()
        if receipt_path
        else (workspace_root / order["expectedReceiptPath"]).resolve()
    )
    if not r_file.is_file():
        raise FileNotFoundError(f"未找到交件回执文件: {norm_posix(r_file)}")
    receipt = read_json(r_file)

    errors = validate_work_receipt(receipt, order, workspace_root)
    if errors:
        raise ValueError("交件回执验收未通过:\n- " + "\n- ".join(errors))

    # 1. 更新本地与全局避坑命中/拦截计数（全局统计保存在项目 state.json，不污染子模块）
    l_path = local_pitfalls_path(workspace_root)
    l_recs = read_jsonl(l_path)
    l_map = {r["id"]: r for r in l_recs}
    g_stats = st.setdefault("globalStats", {})
    local_dirty = False

    for chk in receipt.get("memoryChecks", []):
        mid = chk["id"]
        if chk["status"] != "applied":
            continue
        prevented = 1 if chk.get("preventedIssue") else 0
        if mid.startswith("LPIT-") and mid in l_map:
            slot = l_map[mid].setdefault("stats", {"injected": 0, "applied": 0, "prevented": 0})
            slot["applied"] = int(slot.get("applied", 0)) + 1
            slot["prevented"] = int(slot.get("prevented", 0)) + prevented
            local_dirty = True
        elif mid.startswith("GPIT-"):
            slot = g_stats.setdefault(mid, {"injected": 0, "applied": 0, "prevented": 0})
            slot["applied"] = int(slot.get("applied", 0)) + 1
            slot["prevented"] = int(slot.get("prevented", 0)) + prevented

    if local_dirty:
        write_jsonl(l_path, l_recs)

    # 2. 将新发现的候选避坑与候选决策写入 Inbox
    inbox_ids = enqueue_candidates(
        workspace_root,
        task_id=eff_task_id,
        package_id=pkg_id,
        role=receipt["role"],
        candidate_pitfalls=receipt.get("candidatePitfalls") or [],
        candidate_decisions=receipt.get("candidateDecisions") or [],
    )

    # 3. 若指定了 land_to 目录，将沙箱内的业务交付物原子复制到正式目录
    landed_files: List[Dict[str, str]] = []
    if land_to:
        dest_root = (workspace_root / norm_posix(land_to)).resolve()
        ws_res = workspace_root.resolve()
        dest_root.relative_to(ws_res)  # 确保不越界工作区
        sb_prefix = norm_posix(order["sandboxDir"]) + "/"
        for wf in receipt["writtenFiles"]:
            w_rel = norm_posix(wf["path"])
            if w_rel.endswith("/receipt.json") or w_rel.endswith("/work_order.json"):
                continue
            src_file = (ws_res / w_rel).resolve()
            sub_rel = w_rel[len(sb_prefix) :] if w_rel.startswith(sb_prefix) else Path(w_rel).name
            dst_file = (dest_root / sub_rel).resolve()
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            landed_files.append(
                {
                    "path": dst_file.relative_to(ws_res).as_posix(),
                    "sha256": sha256_file(dst_file),
                }
            )

    # 4. 更新工作包状态与任务台账
    order["status"] = "accepted"
    order["acceptedAt"] = now_iso()
    order["executedEngine"] = receipt["engine"]
    order["executedModel"] = receipt["executedModel"]
    order["pendingDecisions"] = receipt.get("pendingDecisions") or []
    order["notRunChecks"] = receipt.get("notRunChecks") or []
    order["inboxCreated"] = inbox_ids
    order["landedFiles"] = landed_files
    write_json(order_file, order)

    st.setdefault("packages", {})[pkg_key] = order
    save_state(workspace_root, st)

    ledger = lwk_dir(workspace_root) / "tasks" / f"{eff_task_id}.md"
    if ledger.is_file():
        line = (
            f"- `{order['acceptedAt']}` · **`{pkg_id}`**（{receipt['role']} / `{receipt['engine']}:{receipt['executedModel']}`）"
            f" 验收通过：{receipt['summary']}"
            + (f"｜新入候选池：{', '.join(inbox_ids)}" if inbox_ids else "")
            + "\n"
        )
        write_text_atomic(ledger, ledger.read_text(encoding="utf-8") + line)

    sync_all_views(workspace_root, kit_root=kit_root)
    alerts = get_automation_alerts(workspace_root, kit_root=kit_root)
    return {
        "accepted": True,
        "taskId": eff_task_id,
        "packageId": pkg_id,
        "writtenFiles": receipt["writtenFiles"],
        "landedFiles": landed_files,
        "inboxCreated": inbox_ids,
        "automationAlerts": alerts,
    }
