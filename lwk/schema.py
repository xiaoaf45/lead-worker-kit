"""核心协议契约、Tier S/M/L 分级路由判据与纯标准库 JSON Schema 校验器。"""

from __future__ import annotations

from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Dict, List, Optional
import re

from . import norm_posix, sha256_file

TIERS = ("S", "M", "L")
META_ROLES = ("lead", "builder", "challenger", "integrator")
T3_ROLES = ("implementation", "research", "review", "design", "test", "general")
MODEL_TIERS = ("deep", "balanced", "fast")
CLAUDE_MODEL_TIER_MAP = {
    "deep": "opus",
    "balanced": "sonnet",
    "fast": "haiku",
}
PERMISSION_MODES = ("default", "acceptEdits", "plan")
ISOLATION_MODES = ("sandbox", "worktree", "shared")
PITFALL_STATUSES = ("active", "automated", "deprecated")
DECISION_STATUSES = ("active", "superseded")
ENGINES = ("claude", "codex", "antigravity", "cli")

PIT_ID_RE = re.compile(r"^(GPIT|LPIT)-\d{3,}$")
DEC_ID_RE = re.compile(r"^DEC-\d{3,}$")
MEM_ID_RE = re.compile(r"^(GPIT|LPIT|DEC)-\d{3,}$")

# 供 T3 Code outputSchema、Workflow schema 或 CLI 验收直接引用的标准交件 JSON Schema
WORK_RECEIPT_JSON_SCHEMA: Dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "LWKWorkReceipt",
    "type": "object",
    "properties": {
        "packageId": {"type": "string", "minLength": 1},
        "taskId": {"type": "string", "minLength": 1},
        "role": {"type": "string", "minLength": 1},
        "engine": {"type": "string", "minLength": 1},
        "executedModel": {"type": "string", "minLength": 1},
        "summary": {"type": "string", "minLength": 4},
        "writtenFiles": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "minLength": 1},
                    "sha256": {"type": "string", "pattern": "^[A-Fa-f0-9]{64}$"},
                },
                "required": ["path", "sha256"],
                "additionalProperties": False,
            },
        },
        "memoryChecks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "pattern": "^(GPIT|LPIT|DEC)-[0-9]{3,}$"},
                    "status": {"type": "string", "enum": ["applied", "not_applicable"]},
                    "preventedIssue": {"type": "boolean"},
                    "evidenceOrReason": {"type": "string", "minLength": 4},
                },
                "required": ["id", "status", "evidenceOrReason"],
                "additionalProperties": False,
            },
        },
        "selectedVsAlternativesSeparated": {"type": "boolean"},
        "pendingDecisions": {"type": "array", "items": {"type": "string"}},
        "notRunChecks": {"type": "array", "items": {"type": "string"}},
        "candidatePitfalls": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "minLength": 4},
                    "roles": {"type": "array", "items": {"type": "string"}},
                    "triggers": {"type": "array", "items": {"type": "string"}},
                    "pathGlobs": {"type": "array", "items": {"type": "string"}},
                    "symptom": {"type": "string", "minLength": 4},
                    "action": {"type": "string", "minLength": 4},
                    "verify": {"type": "string", "minLength": 4},
                    "evidence": {"type": "string"},
                    "automatable": {"type": "boolean"},
                },
                "required": ["title", "symptom", "action", "verify"],
            },
        },
        "candidateDecisions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "minLength": 4},
                    "pathGlobs": {"type": "array", "items": {"type": "string"}},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "mustFollow": {"type": "string", "minLength": 4},
                    "forbiddenAlternatives": {"type": "string"},
                },
                "required": ["title", "mustFollow"],
            },
        },
    },
    "required": [
        "packageId",
        "taskId",
        "role",
        "engine",
        "executedModel",
        "summary",
        "writtenFiles",
        "memoryChecks",
        "selectedVsAlternativesSeparated",
        "pendingDecisions",
        "notRunChecks",
    ],
}


def classify_tier(
    files_count: int = 1,
    sources_count: int = 0,
    cross_module: bool = False,
    requires_authority: bool = False,
    new_architecture: bool = False,
) -> Dict[str, Any]:
    """根据任务客观特征给出 Tier S / M / L 分级路由建议。"""
    reasons: List[str] = []
    if sources_count >= 3:
        reasons.append(f"涉及 {sources_count} 个独立来源/分片（>=3）")
    if files_count >= 6:
        reasons.append(f"预计改动或产出 {files_count} 个文件（>=6）")
    if requires_authority:
        reasons.append("包含需有权人拍板的范围/预算/立项或不可逆变更")
    if new_architecture:
        reasons.append("涉及新系统架构、状态机基线或跨册/跨仓契约重建")

    if reasons:
        return {
            "tier": "L",
            "reasons": reasons,
            "requireHeterogeneousReview": True,
            "recommendInnerWorkflow": sources_count >= 3 or files_count >= 6,
            "recommendedFlow": (
                "Tier L（战役级双层闭环）：open-task -> lwk pack（冻结输入SHA256+召回DEC/PIT）"
                " -> 同构高扇出优先调内环 Workflow / 专业主笔调跨引擎 delegate_task"
                " -> 异构引擎 Challenger 独立盲审 -> lwk accept 强回执核销 -> 有权人决策停靠"
            ),
        }

    if files_count >= 2 or cross_module or sources_count == 2:
        if files_count >= 2:
            reasons.append(f"涉及 {files_count} 个文件协同修改（2~5）")
        if cross_module:
            reasons.append("涉及跨模块接口或前后端/文档联动")
        if sources_count == 2:
            reasons.append("涉及双源交叉比对")
        return {
            "tier": "M",
            "reasons": reasons,
            "requireHeterogeneousReview": True,
            "recommendInnerWorkflow": False,
            "recommendedFlow": (
                "Tier M（标准专项闭环）：open-task -> lwk pack -> 隔离写入（Worktree 或 Sandbox）"
                " -> 本地门禁自验 -> 1 次异构引擎 Challenger 定点盲审 -> 小问题 Lead 直修 / lwk accept"
            ),
        }

    return {
        "tier": "S",
        "reasons": ["单点局部修改或确定性脚本/格式转换，无跨模块契约与新业务决策"],
        "requireHeterogeneousReview": False,
        "recommendInnerWorkflow": False,
        "recommendedFlow": (
            "Tier S（轻量直通）：Lead 主会话直接完成（或单发 1 个同引擎轻量 Subagent）"
            " -> 本地编译/单测/QA 校验通过 -> 更新任务记录并按粒度提交（免多会话派单重装）"
        ),
    }


def match_any_glob(rel_posix: str, globs: List[str]) -> bool:
    """支持 `**` 与普通通配符的 POSIX 相对路径匹配。"""
    target = norm_posix(rel_posix)
    for g in globs:
        pat = norm_posix(g)
        if not pat:
            continue
        if pat in ("*", "**", "**/*"):
            return True
        if pat.endswith("/**"):
            prefix = pat[:-3]
            if target == prefix or target.startswith(prefix + "/"):
                return True
        if fnmatch(target, pat):
            return True
        # 兼容 dir/**/*.py 匹配 dir/foo.py（零层子目录）
        collapsed = pat.replace("/**/", "/")
        if collapsed != pat and fnmatch(target, collapsed):
            return True
    return False


def validate_pitfall_record(rec: Dict[str, Any]) -> List[str]:
    """校验单条避坑记录（GPIT/LPIT）。"""
    errors: List[str] = []
    cid = str(rec.get("id", ""))
    if not PIT_ID_RE.match(cid):
        errors.append(f"非法避坑 ID: {cid!r}（须匹配 GPIT-NNN 或 LPIT-NNN）")
    status = rec.get("status")
    if status not in PITFALL_STATUSES:
        errors.append(f"{cid}: 非法状态 {status!r}，允许值 {PITFALL_STATUSES}")
    for key in ("title", "symptom", "action", "verify"):
        val = rec.get(key)
        if not isinstance(val, str) or len(val.strip()) < 2:
            errors.append(f"{cid}: 字段 {key!r} 必须为非空文本")
    for list_key in ("roles", "triggers", "path_globs"):
        val = rec.get(list_key, [])
        if not isinstance(val, list):
            errors.append(f"{cid}: 字段 {list_key!r} 必须为数组")
    return errors


def validate_decision_record(rec: Dict[str, Any]) -> List[str]:
    """校验单条决策锚记录（DEC）。"""
    errors: List[str] = []
    did = str(rec.get("id", ""))
    if not DEC_ID_RE.match(did):
        errors.append(f"非法决策 ID: {did!r}（须匹配 DEC-NNN）")
    status = rec.get("status")
    if status not in DECISION_STATUSES:
        errors.append(f"{did}: 非法状态 {status!r}，允许值 {DECISION_STATUSES}")
    for key in ("title", "must_follow"):
        val = rec.get(key)
        if not isinstance(val, str) or len(val.strip()) < 2:
            errors.append(f"{did}: 字段 {key!r} 必须为非空文本")
    return errors


def validate_work_receipt(
    receipt: Dict[str, Any],
    order: Dict[str, Any],
    workspace_root: Path,
) -> List[str]:
    """对照已发出的 WorkOrder 严格校验 Worker 提交的 WorkReceipt。"""
    errors: List[str] = []
    if not isinstance(receipt, dict):
        return ["交件回执必须是 JSON 对象"]

    required = WORK_RECEIPT_JSON_SCHEMA["required"]
    for field in required:
        if field not in receipt:
            errors.append(f"缺少必填字段: {field}")
    if errors:
        return errors

    if receipt["packageId"] != order.get("packageId"):
        errors.append(
            f"packageId 不匹配: 回执为 {receipt['packageId']!r}，派单为 {order.get('packageId')!r}"
        )
    if receipt["taskId"] != order.get("taskId"):
        errors.append(
            f"taskId 不匹配: 回执为 {receipt['taskId']!r}，派单为 {order.get('taskId')!r}"
        )

    for str_field in ("role", "engine", "executedModel", "summary"):
        if not isinstance(receipt[str_field], str) or not receipt[str_field].strip():
            errors.append(f"字段 {str_field} 不能为空字符串")

    if not isinstance(receipt["selectedVsAlternativesSeparated"], bool):
        errors.append("selectedVsAlternativesSeparated 必须是布尔值")

    # 1. 异构盲审硬约束核验
    forbid_engine: Optional[str] = order.get("forbidEngine")
    if (
        order.get("metaRole") == "challenger"
        and forbid_engine
        and not order.get("allowSameEngineReview", False)
        and receipt["engine"].strip().lower() == forbid_engine.strip().lower()
    ):
        errors.append(
            f"违反异构盲审原则：主笔引擎为 {forbid_engine!r}，独立复核回执引擎不得同为 {receipt['engine']!r}"
        )

    # 2. 注入记忆与避坑强制核销校验
    injected_ids: List[str] = list(order.get("injectedMemoryIds", []))
    checks = receipt.get("memoryChecks")
    if not isinstance(checks, list):
        errors.append("memoryChecks 必须是数组")
    else:
        seen_ids: Dict[str, Dict[str, Any]] = {}
        for idx, item in enumerate(checks):
            if not isinstance(item, dict):
                errors.append(f"memoryChecks[{idx}] 必须是对象")
                continue
            mid = str(item.get("id", ""))
            st = item.get("status")
            ev = item.get("evidenceOrReason", "")
            if not MEM_ID_RE.match(mid):
                errors.append(f"memoryChecks[{idx}].id 非法: {mid!r}")
                continue
            if mid in seen_ids:
                errors.append(f"memoryChecks 重复填报 ID: {mid}")
                continue
            if st not in ("applied", "not_applicable"):
                errors.append(
                    f"memoryChecks[{mid}].status 非法: {st!r}（须为 applied 或 not_applicable）"
                )
            if not isinstance(ev, str) or len(ev.strip()) < 4:
                errors.append(
                    f"memoryChecks[{mid}].evidenceOrReason 过短或为空（禁止只填'收到'，须写明证据或原因）"
                )
            seen_ids[mid] = item

        missing_ids = [mid for mid in injected_ids if mid not in seen_ids]
        if missing_ids:
            errors.append(f"漏填已注入记忆/避坑核销回执: {', '.join(missing_ids)}")

    # 3. 落盘文件存在性、写入白名单边界与 SHA256 真值核对
    allowed_globs: List[str] = list(order.get("allowedWriteGlobs", []))
    written = receipt.get("writtenFiles")
    if not isinstance(written, list):
        errors.append("writtenFiles 必须是数组")
    else:
        ws_resolved = workspace_root.resolve()
        for idx, wf in enumerate(written):
            if not isinstance(wf, dict):
                errors.append(f"writtenFiles[{idx}] 必须是对象")
                continue
            rel = norm_posix(wf.get("path", ""))
            claimed_sha = str(wf.get("sha256", "")).strip().upper()
            if not rel:
                errors.append(f"writtenFiles[{idx}].path 为空")
                continue
            full_path = (ws_resolved / rel).resolve()
            try:
                rel_checked = full_path.relative_to(ws_resolved).as_posix()
            except ValueError:
                errors.append(f"越界写入工作区外部路径: {rel}")
                continue
            if allowed_globs and not match_any_glob(rel_checked, allowed_globs):
                errors.append(
                    f"未获授权的写入路径: {rel_checked}（允许范围: {allowed_globs}）"
                )
            if not full_path.is_file():
                errors.append(f"声称写入的文件不存在: {rel_checked}")
                continue
            actual_sha = sha256_file(full_path)
            if actual_sha != claimed_sha:
                errors.append(
                    f"文件 SHA256 失配 ({rel_checked}): 声称 {claimed_sha}，实测 {actual_sha}"
                )

    # 4. 校验候选上报格式（若有）
    for idx, cp in enumerate(receipt.get("candidatePitfalls", []) or []):
        if not isinstance(cp, dict):
            errors.append(f"candidatePitfalls[{idx}] 必须是对象")
            continue
        for req in ("title", "symptom", "action", "verify"):
            if not isinstance(cp.get(req), str) or len(cp[req].strip()) < 4:
                errors.append(f"candidatePitfalls[{idx}].{req} 长度须不少于 4 个字符")

    for idx, cd in enumerate(receipt.get("candidateDecisions", []) or []):
        if not isinstance(cd, dict):
            errors.append(f"candidateDecisions[{idx}] 必须是对象")
            continue
        for req in ("title", "mustFollow"):
            if not isinstance(cd.get(req), str) or len(cd[req].strip()) < 4:
                errors.append(f"candidateDecisions[{idx}].{req} 长度须不少于 4 个字符")

    return errors
