"""统一命令行入口（纯标准库 argparse，全命令支持人类可读输出与 `--json` 机器输出）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, List, Optional

from . import KIT_ROOT, __version__, norm_posix, resolve_workspace_root
from .adapters import bootstrap_workspace, build_adapter_payload
from .memory import (
    add_decision,
    add_local_pitfall,
    approve_inbox_item,
    get_automation_alerts,
    handoff_path,
    inbox_path,
    load_config,
    load_state,
    mark_pitfall_status,
    promote_pitfall_to_global,
    read_jsonl,
    recall_memories,
    reject_inbox_item,
    sync_all_views,
)
from .packer import accept_work_receipt, close_task, list_kit_roles, open_task, pack_work_order
from .schema import WORK_RECEIPT_JSON_SCHEMA, classify_tier


def _emit(data: Any, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    if isinstance(data, str):
        print(data)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def _csv_list(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lwk",
        description=f"Lead-Worker Kit v{__version__} — 通用分级派单与双层记忆避坑套件",
    )
    p.add_argument("--workspace", "-w", help="指定业务工作区根目录（默认自动向上探测）")
    p.add_argument("--json", action="store_true", help="以标准 JSON 输出结果")

    sub = p.add_subparsers(dest="cmd", required=True)

    # 1. bootstrap
    b = sub.add_parser("bootstrap", help="在目标工作区初始化或更新 .lwk/、角色与调度技能投射")
    b.add_argument("--target", help="目标工作区路径（不传则使用 --workspace 或当前目录）")
    b.add_argument(
        "--packs",
        default="core",
        help="逗号分隔的领域包，如 core,swe,planning,research,data-ai",
    )
    b.add_argument("--adapters", default="t3,claude,codex", help="逗号分隔的适配器，如 t3,claude,codex,antigravity,cli")
    b.add_argument("--name", help="项目显示名称")
    b.add_argument(
        "--state-mode",
        default="lwk",
        choices=["lwk", "external"],
        help="状态管理模式：lwk（默认）或 external（业务状态由外部真源维护，HANDOFF 不报空闲）",
    )
    b.add_argument("--state-anchor", default="", help="external 模式下的业务状态真源说明或路径")

    # 1b. roles
    rl = sub.add_parser("roles", help="列出母仓内置领域包的专家角色、权限边界与推荐模型档位")
    rl.add_argument("--pack", help="按领域包过滤，如 swe / planning / research / data-ai")
    rl.add_argument("--role", help="按单个角色名精确查询")

    # 2. tier
    t = sub.add_parser("tier", help="评估任务复杂度档位（Tier S / M / L）与推荐流程")
    t.add_argument("--files", type=int, default=1, help="预计改动或产出的文件数")
    t.add_argument("--sources", type=int, default=0, help="涉及独立来源/分片的数量")
    t.add_argument("--cross-module", action="store_true", help="是否跨模块/跨册联动")
    t.add_argument("--requires-authority", action="store_true", help="是否需有权人审批预算/范围/不可逆变更")
    t.add_argument("--new-arch", action="store_true", help="是否涉及新架构或状态机基线重建")

    # 3. status & handoff
    sub.add_parser("status", help="查看当前在途任务、工作包、待审 Inbox 与转硬闸告警")
    sub.add_parser("handoff", help="输出精简在途断点交接单（HANDOFF.md）")

    # 4. open-task & close-task
    ot = sub.add_parser("open-task", help="开启一个新的在途任务上下文")
    ot.add_argument("--task", required=True, help="任务编号，如 T01 或 32")
    ot.add_argument("--title", required=True, help="任务简短标题")
    ot.add_argument("--goal", required=True, help="交付目标与完成判据")
    ot.add_argument("--tier", default="M", help="复杂度档位 S / M / L")
    ot.add_argument("--authority", default="", help="本次已获授权范围说明")

    ct = sub.add_parser("close-task", help="结项当前在途任务并归档至历史记录")
    ct.add_argument("--summary", default="", help="结项验证摘要")

    # 5. decide & pitfall-add & pitfall-mark
    dc = sub.add_parser("decide", help="登记一条项目决策与不变量锚（DEC-xxx）")
    dc.add_argument("--title", required=True, help="决策标题")
    dc.add_argument("--must", required=True, help="必须遵守的结论/口径")
    dc.add_argument("--forbid", default="", help="明确禁止或未启用的备选边界")
    dc.add_argument("--globs", default="*", help="逗号分隔的作用路径通配符")
    dc.add_argument("--tags", default="", help="逗号分隔的检索标签")
    dc.add_argument("--by", default="user", help="批准来源")

    pa = sub.add_parser("pitfall-add", help="直接新增一条项目本地踩坑记录（LPIT-xxx）")
    pa.add_argument("--title", required=True)
    pa.add_argument("--symptom", required=True)
    pa.add_argument("--action", required=True)
    pa.add_argument("--verify", required=True)
    pa.add_argument("--roles", default="*", help="逗号分隔的适用角色")
    pa.add_argument("--triggers", default="", help="逗号分隔的中英双语触发词")
    pa.add_argument("--globs", default="", help="逗号分隔的适用路径通配符")
    pa.add_argument("--evidence", default="")
    pa.add_argument("--no-auto", action="store_true", help="标记该坑不可被脚本自动化替代")

    pm = sub.add_parser("pitfall-mark", help="更新避坑卡状态（active / automated / deprecated）")
    pm.add_argument("id", help="LPIT-xxx 或 GPIT-xxx")
    pm.add_argument("--status", required=True, choices=["active", "automated", "deprecated"])

    # 6. recall
    rc = sub.add_parser("recall", help="手工测试双层记忆与踩坑召回结果")
    rc.add_argument("--role", default="")
    rc.add_argument("--meta-role", default="builder")
    rc.add_argument("--query", required=True, help="任务目标或关键词描述")
    rc.add_argument("--paths", default="", help="逗号分隔的涉及文件路径")
    rc.add_argument("--pin", default="", help="逗号分隔的强制附带 ID")

    # 7. pack & payload & accept
    pk = sub.add_parser("pack", help="组装单个工作包（冻结输入SHA256 + 召回记忆 + 单源角色去重）")
    pk.add_argument("--pkg", required=True, help="工作包唯一标识，如 api-impl 或 red-review")
    pk.add_argument("--task", help="所属任务 ID（默认取当前 activeTask）")
    pk.add_argument("--role", default="", help="领域包角色名，如 software-builder 或 challenger")
    pk.add_argument("--inline-duty", help="临时角色职责（不传 --role 时必填）")
    pk.add_argument("--inline-boundary", help="临时角色边界（不传 --role 时必填）")
    pk.add_argument("--meta-role", choices=["lead", "builder", "challenger", "integrator"])
    pk.add_argument("--engine", default="claude", choices=["claude", "codex", "antigravity", "cli"])
    pk.add_argument("--forbid-engine", help="当 meta-role=challenger 时禁止复用的主笔引擎")
    pk.add_argument("--isolation", choices=["sandbox", "worktree", "shared"])
    pk.add_argument("--goal", required=True, help="本工作包具体目标")
    pk.add_argument("--inputs", default="", help="逗号分隔的前置冻结输入相对路径")
    pk.add_argument("--write-globs", default="", help="逗号分隔的允许写入路径通配符")
    pk.add_argument("--criteria", action="append", default=[], help="验收条件（可重复传多次）")
    pk.add_argument("--pin", default="", help="逗号分隔的强制注入 DEC/PIT ID")

    pl = sub.add_parser("payload", help="导出已打包工作包在指定执行器下的调用参数（t3 / cli）")
    pl.add_argument("--pkg", required=True)
    pl.add_argument("--task", help="所属任务 ID")
    pl.add_argument("--adapter", default="t3", choices=["t3", "cli"])
    pl.add_argument("--provider", help="T3 providerInstanceId 覆盖")
    pl.add_argument("--model", help="模型 ID 覆盖")

    ac = sub.add_parser("accept", help="校验交件回执、核销记忆、收集候选新坑并可选落位正式目录")
    ac.add_argument("--pkg", required=True)
    ac.add_argument("--task", help="所属任务 ID")
    ac.add_argument("--receipt", help="回执 JSON 路径（默认读沙箱内 receipt.json）")
    ac.add_argument("--land", help="校验通过后将沙箱交付物复制落位到的目标相对目录")

    # 8. inbox & promote & sync-views & schema
    ib = sub.add_parser("inbox", help="管理 Worker/Reviewer 上报的候选避坑与候选决策")
    ib_sub = ib.add_subparsers(dest="inbox_action", required=True)
    ib_sub.add_parser("list", help="列出待审与历史候选条目")
    iba = ib_sub.add_parser("approve", help="审批转正一条候选记录")
    iba.add_argument("id", help="INB-xxx")
    iba.add_argument("--by", default="lead-approved")
    ibr = ib_sub.add_parser("reject", help="驳回一条候选记录")
    ibr.add_argument("id", help="INB-xxx")
    ibr.add_argument("--reason", default="")

    pr = sub.add_parser("promote", help="将项目本地有效避坑（LPIT-xxx）脱敏晋升至母仓全局库（GPIT-xxx）")
    pr.add_argument("id", help="LPIT-xxx")
    pr.add_argument("--keep-paths", action="store_true", help="保留原路径通配符（默认脱敏清空）")

    sv = sub.add_parser("sync-views", help="重新渲染全部可读 Markdown 记忆视图")
    sv.add_argument("--include-kit", action="store_true", help="同时重渲母仓 GLOBAL_PITFALLS.md")

    sc = sub.add_parser("schema", help="输出标准交件回执 JSON Schema")
    sc.add_argument("--kind", default="receipt", choices=["receipt"])

    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.cmd == "bootstrap":
            ws = resolve_workspace_root(args.target or args.workspace)
            res = bootstrap_workspace(
                ws,
                packs=_csv_list(args.packs),
                adapters=_csv_list(args.adapters),
                project_name=args.name,
                kit_root=KIT_ROOT,
                state_mode=args.state_mode,
                external_state_anchor=args.state_anchor,
            )
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "roles":
            roles = list_kit_roles(
                kit_root=KIT_ROOT,
                pack_filter=args.pack,
                role_filter=args.role,
            )
            if args.json:
                _emit({"count": len(roles), "roles": roles}, as_json=True)
            else:
                lines = [f"共找到 {len(roles)} 个专家角色："]
                for r in roles:
                    deny = f" | deny={','.join(r['disallowedTools'])}" if r["disallowedTools"] else ""
                    lines.append(
                        f"- [{r['pack']}] {r['role']} (meta={r['metaRole']}, t3={r['t3Role']}, "
                        f"tier={r['modelTier']}, iso={r['defaultIsolation']}{deny}): {r['description']}"
                    )
                print("\n".join(lines))
            return 0

        if args.cmd == "tier":
            res = classify_tier(
                files_count=args.files,
                sources_count=args.sources,
                cross_module=args.cross_module,
                requires_authority=args.requires_authority,
                new_architecture=args.new_arch,
            )
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "schema":
            _emit(WORK_RECEIPT_JSON_SCHEMA, as_json=True)
            return 0

        ws = resolve_workspace_root(args.workspace)

        if args.cmd == "status":
            st = load_state(ws)
            cfg = load_config(ws)
            inbox = read_jsonl(inbox_path(ws))
            pending = [i for i in inbox if i.get("status") == "pending"]
            alerts = get_automation_alerts(ws, kit_root=KIT_ROOT)
            summary = {
                "workspace": norm_posix(ws),
                "projectName": st.get("projectName") or ws.name,
                "activeTask": st.get("activeTask"),
                "inFlightPackages": [
                    k for k, v in (st.get("packages") or {}).items() if v.get("status") == "in_flight"
                ],
                "acceptedPackages": [
                    k for k, v in (st.get("packages") or {}).items() if v.get("status") == "accepted"
                ],
                "pendingInboxCount": len(pending),
                "automationAlerts": alerts,
            }
            if cfg.get("stateMode") == "external":
                summary["stateMode"] = "external"
                summary["externalStateAnchor"] = cfg.get("externalStateAnchor", "")
            _emit(summary, as_json=args.json)
            return 0

        if args.cmd == "handoff":
            sync_all_views(ws, kit_root=KIT_ROOT)
            text = handoff_path(ws).read_text(encoding="utf-8")
            _emit({"handoff": text} if args.json else text, as_json=args.json)
            return 0

        if args.cmd == "open-task":
            res = open_task(
                ws,
                task_id=args.task,
                title=args.title,
                goal=args.goal,
                tier=args.tier,
                authority_notes=args.authority,
            )
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "close-task":
            res = close_task(ws, summary=args.summary)
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "decide":
            res = add_decision(
                ws,
                title=args.title,
                must_follow=args.must,
                forbidden_alternatives=args.forbid,
                path_globs=_csv_list(args.globs) or ["*"],
                tags=_csv_list(args.tags),
                authority_source=args.by,
            )
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "pitfall-add":
            res = add_local_pitfall(
                ws,
                title=args.title,
                symptom=args.symptom,
                action=args.action,
                verify=args.verify,
                roles=_csv_list(args.roles) or ["*"],
                triggers=_csv_list(args.triggers),
                path_globs=_csv_list(args.globs),
                evidence=args.evidence,
                automatable=not args.no_auto,
            )
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "pitfall-mark":
            res = mark_pitfall_status(ws, args.id, args.status, kit_root=KIT_ROOT)
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "recall":
            res = recall_memories(
                ws,
                role=args.role,
                meta_role=args.meta_role,
                query_text=args.query,
                target_paths=_csv_list(args.paths),
                pinned_ids=_csv_list(args.pin),
                kit_root=KIT_ROOT,
            )
            if args.json:
                _emit(res, as_json=True)
            else:
                print(res["promptBlock"] or "（无达到阈值的命中记忆/避坑条目）")
            return 0

        if args.cmd == "pack":
            res = pack_work_order(
                ws,
                package_id=args.pkg,
                goal=args.goal,
                role=args.role,
                inline_duty=args.inline_duty,
                inline_boundary=args.inline_boundary,
                meta_role=args.meta_role,
                target_engine=args.engine,
                input_files=_csv_list(args.inputs),
                allowed_write_globs=_csv_list(args.write_globs),
                acceptance_criteria=args.criteria,
                isolation=args.isolation,
                task_id=args.task,
                forbid_engine=args.forbid_engine,
                pinned_memory_ids=_csv_list(args.pin),
                kit_root=KIT_ROOT,
            )
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "payload":
            res = build_adapter_payload(
                ws,
                package_id=args.pkg,
                adapter=args.adapter,
                task_id=args.task,
                provider_instance_id=args.provider,
                model=args.model,
            )
            _emit(res, as_json=True)
            return 0

        if args.cmd == "accept":
            res = accept_work_receipt(
                ws,
                package_id=args.pkg,
                receipt_path=args.receipt,
                task_id=args.task,
                land_to=args.land,
                kit_root=KIT_ROOT,
            )
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "inbox":
            if args.inbox_action == "list":
                items = read_jsonl(inbox_path(ws))
                _emit(items, as_json=args.json)
                return 0
            if args.inbox_action == "approve":
                res = approve_inbox_item(ws, args.id, authority_source=args.by)
                _emit(res, as_json=args.json)
                return 0
            if args.inbox_action == "reject":
                res = reject_inbox_item(ws, args.id, reason=args.reason)
                _emit(res, as_json=args.json)
                return 0

        if args.cmd == "promote":
            res = promote_pitfall_to_global(
                ws, args.id, kit_root=KIT_ROOT, strip_paths=not args.keep_paths
            )
            _emit(res, as_json=args.json)
            return 0

        if args.cmd == "sync-views":
            sync_all_views(ws, kit_root=KIT_ROOT, update_kit_view=args.include_kit)
            _emit({"synced": True, "workspace": norm_posix(ws)}, as_json=args.json)
            return 0

    except Exception as exc:  # noqa: BLE001
        if args.json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        else:
            print(f"[LWK ERROR] {exc}", file=sys.stderr)
        return 1

    return 0
