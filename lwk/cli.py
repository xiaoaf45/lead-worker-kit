"""统一命令行入口（纯标准库 argparse；全部命令支持 --json）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, List, Optional

from . import __version__, norm_posix, resolve_workspace_root
from . import memory as mem
from . import pkg as pkg_mod
from .adapters import detect_harnesses, get_adapter, list_adapters
from .install import doctor_workspace, init_workspace, load_config, sync_workspace, update_config
from .hooks import run_hook
from .memory import HARDEN_DAYS, KINDS, STALE_DAYS, STATUSES
from .pkg import DEFECT_SEVERITIES, PKG_STATUSES, REVIEW_MODES, TIERS
from .policy import (
    DEFAULT_KIT_NAME,
    DEFAULT_KIT_REF,
    DEFAULT_PROFILE,
    KNOWN_PROFILES,
    WORKFLOW_MODES,
    harnesses as effective_harnesses,
    hooks_enabled,
    workflow_mode,
)
from .render import workspace_context


def _emit(data: Any, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif isinstance(data, str):
        print(data)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    # --json 与 --workspace 既可放在子命令前，也可放在子命令后。default 用 SUPPRESS，
    # 这样子命令里没写时不会覆盖外层的值。
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--workspace", "-w", default=argparse.SUPPRESS, help="工作区根目录（默认自动探测：当前目录向上，或套件所在工作区）")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="以 JSON 输出")

    p = argparse.ArgumentParser(
        prog="lwk",
        description=f"Lead-Worker Kit v{__version__} — 工作区初始化、受管文件同步、入库口径自检与项目记忆",
        parents=[common],
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("init", help="初始化工作区：git init、挂套件子模块、写配置，然后同步受管文件", parents=[common])
    i.add_argument("--target", help="目标目录（默认当前目录）")
    i.add_argument("--name", help="工作区名称（默认目录名）")
    i.add_argument("--profile", default=DEFAULT_PROFILE, help=f"目录骨架，可选：{', '.join(KNOWN_PROFILES)}（generic 等价于 workspace）")
    i.add_argument("--mode", default="submodule", choices=("submodule", "global"), help="安装方式：挂子模块（缺省）或用全局安装的 lwk 命令")
    i.add_argument("--harness", action="append", default=None, help="启用的宿主，可多次或逗号分隔（缺省 claude-code,generic）")
    i.add_argument("--enable-hooks", action="store_true", help="生成宿主 hook 配置（配置的 hooksEnabled=true）")
    i.add_argument("--kit-url", help="工作区里还没有套件子模块时，用它添加子模块")
    i.add_argument("--kit-ref", default=DEFAULT_KIT_REF, help="套件分支或标签")
    i.add_argument("--kit-name", default=None, help=f"套件子模块目录名（默认 {DEFAULT_KIT_NAME}）")
    i.add_argument(
        "--workflow-mode",
        dest="workflow_mode",
        default=None,
        choices=WORKFLOW_MODES,
        help="工作模式：prototype 原型探索、production 严审交付（缺省 production）",
    )

    sub.add_parser("sync", help="按当前套件版本刷新受管文件与技能链接（幂等）", parents=[common])
    sub.add_parser("doctor", help="自检：套件子模块、技能链接、受管文件、入库口径与记忆卡", parents=[common])
    sub.add_parser("version", help="输出版本", parents=[common])
    mode = sub.add_parser("mode", help="查看或切换工作模式：prototype 原型探索、production 严审交付", parents=[common])
    mode.add_argument("mode", nargs="?", choices=WORKFLOW_MODES, default=None, help="要切换到的模式；不给则显示当前模式")

    ad = sub.add_parser("adapter", help="宿主适配器：列出、查看、启用、停用", parents=[common])
    adsub = ad.add_subparsers(dest="adapter_cmd", required=True)
    adsub.add_parser("list", help="列出适配器与启用状态", parents=[common])
    ads = adsub.add_parser("show", help="看一个适配器的能力与派单指引", parents=[common])
    ads.add_argument("name", help="适配器名，如 antigravity")
    ade = adsub.add_parser("enable", help="启用一个宿主（写 .lwk/config.json 的 harnesses，之后运行 lwk sync）", parents=[common])
    ade.add_argument("name")
    addis = adsub.add_parser("disable", help="停用一个宿主（写 .lwk/config.json 的 harnesses，之后运行 lwk sync）", parents=[common])
    addis.add_argument("name")

    hk = sub.add_parser("hook", help="宿主 hook 入口：翻译宿主事件并执行 LWK 的门禁判断", parents=[common])
    hk.add_argument("harness", help="宿主名，如 antigravity、claude-code、generic")
    hk.add_argument("event", help="宿主的事件名（SessionStart、PreToolUse、Stop）或标准名（session-start 等）")
    hk.add_argument("--dry-run", action="store_true", help="只输出诊断 JSON，不真的拦截（退出码 0）")
    hk.add_argument("--input-file", help="从文件读宿主给的 stdin JSON（缺省读标准输入）")

    pg = sub.add_parser("pkg", help="派单与验收：任务包的创建、激活、核查与裁定", parents=[common])
    pgsub = pg.add_subparsers(dest="pkg_cmd", required=True)
    pc = pgsub.add_parser("create", help="创建并派发一个任务包（冻结输入与基准，自动注入记忆）", parents=[common])
    pc.add_argument("--id", required=True, help="包编号（字母开头，2–32 位字母、数字、- 或 _）")
    pc.add_argument("--tier", required=True, choices=sorted(TIERS), help="体量：S 单点快修、M 模块级、L 跨模块")
    pc.add_argument("--role", required=True, help="执行角色，如 builder、challenger")
    pc.add_argument("--goal", required=True, help="目标与验收判据")
    pc.add_argument("--allow", default="", help="写入范围白名单，逗号分隔的 glob；子模块里的改动按子模块内部的文件路径判定（包创建之后才加进来的子模块要直接写它的路径）")
    pc.add_argument("--inputs", default="", help="只读输入，逗号分隔；冻结为路径加 SHA256")
    pc.add_argument("--light", action="store_true", help="直派，仅准备元数据和简报，由 Lead 登记宿主回报")
    pc.add_argument("--host", default="", help="实际派单宿主")
    pc.add_argument("--requested-model", default="", help="指定的模型身份，交件时核对")
    pc.add_argument("--batch", default="", help="同批轻量包共用批次号，限独占忽略目录")
    pc.add_argument("--baseline", action="store_true", help="冻结开工前工作树和暂存变化")
    pc.add_argument("--output", action="append", default=[], help="必交普通文件，可重复，含忽略目录，自动启用基线")
    pc.add_argument("--require-test", action="store_true", help="必须由 Lead 在 check 时显式执行检查")
    pc.add_argument("--stage", default="", help="按阶段召回记忆")
    pc.add_argument("--query", nargs="*", default=[], help="按关键词召回记忆")
    pc.add_argument("--executor", default="", help="声明的实际执行者（复核包创建时必填）")
    pc.add_argument("--review-mode", dest="review_mode", default=None, choices=REVIEW_MODES, help="复核包的盲审声明（复核包创建时必填）")
    pc.add_argument(
        "--max-rejects",
        dest="max_rejects",
        type=int,
        default=None,
        help="最大允许退修轮数（0 表示不限；缺省按工作模式取默认上限）",
    )
    pev = pgsub.add_parser("event", help="根据宿主回报登记直派进度，不直接调用模型", parents=[common])
    pev.add_argument("pkg_id")
    pev.add_argument("event", choices=pkg_mod.EVENTS)
    pev.add_argument("--attempt", required=True, type=int)
    pev.add_argument("--task-id", default="")
    pev.add_argument("--actual-model", default="")
    pev.add_argument("--independent", action="store_true", help="Lead 已核实独立上下文及作者分离")
    pgsub.add_parser("list", help="列出任务包", parents=[common]).add_argument("--status", choices=sorted(PKG_STATUSES))
    pshow = pgsub.add_parser("show", help="看一个包的元数据与派发卡", parents=[common])
    pshow.add_argument("pkg_id")
    pact = pgsub.add_parser("activate", help="激活包（写 .lwk/cache/active_pkg）；不带编号时显示当前激活包，--clear 清除", parents=[common])
    pact.add_argument("pkg_id", nargs="?")
    pact.add_argument("--clear", action="store_true", help="清除激活状态")
    pchk = pgsub.add_parser("check", help="收件硬核查：越界、回执、记忆核销、盲审声明、候选入池", parents=[common])
    pchk.add_argument("pkg_id")
    pchk.add_argument("--receipt", default="", help="用另一份回执文件核查（缺省用包目录里的 receipt.md）")
    pchk.add_argument("--reuse", action="append", default=[], help="Lead 明确复用本轮未变的产物，逐件指定")
    pchk.add_argument("--run", nargs=argparse.REMAINDER, help="末尾提供受信任的检查程序和参数，禁止传入秘密")
    pacc = pgsub.add_parser("accept", help="收件（只允许自检通过后的包）", parents=[common])
    pacc.add_argument("pkg_id")
    prj = pgsub.add_parser("reject", help="退修：仅 P0 缺陷允许，写明退修点，状态回 dispatched", parents=[common])
    prj.add_argument("pkg_id")
    prj.add_argument("--reason", required=True)
    prj.add_argument("--severity", choices=DEFECT_SEVERITIES, default="P0", help="缺陷等级：仅 P0 允许退修（P1/P2 需 --force）")
    prj.add_argument("--force", action="store_true", help="强制退修：放行 P1/P2，或在挂起待裁定（escalated）后强行重派")
    pab = pgsub.add_parser("abandon", help="放弃一个包", parents=[common])
    pab.add_argument("pkg_id")
    pab.add_argument("--reason", required=True)
    psu = pgsub.add_parser("supersede", help="用一个新包取代旧包", parents=[common])
    psu.add_argument("old_id")
    psu.add_argument("--by", required=True, dest="new_id", help="新包编号（要先创建）")

    sub.add_parser("status", help="看板：任务包、活跃包、候选池与记忆的健康摘要", parents=[common])

    ib = sub.add_parser("inbox", help="候选池：列出、转正入库、不采纳", parents=[common])
    ibsub = ib.add_subparsers(dest="inbox_cmd", required=True)
    ibl = ibsub.add_parser("list", help="列出候选（默认只列待裁定）", parents=[common])
    ibl.add_argument("--status", choices=("pending", "adopted", "dismissed"))
    iba = ibsub.add_parser("adopt", help="转正入库：写一张记忆卡（lwk memory add）", parents=[common])
    iba.add_argument("candidate_id", help="候选编号，如 cand-001")
    iba.add_argument("--kind", choices=("pitfall", "decision"), default="pitfall", help="入库的卡片类型")
    iba.add_argument("--force", action="store_true", help="疑似与已有卡片重复也写入")
    ibd = ibsub.add_parser("dismiss", help="不采纳：写明理由", parents=[common])
    ibd.add_argument("candidate_id")
    ibd.add_argument("--reason", required=True)

    m = sub.add_parser("memory", help="项目记忆：常驻协议、坑卡、决策，一卡一文件", parents=[common])
    msub = m.add_subparsers(dest="memory_cmd", required=True)

    a = msub.add_parser("add", help="新增一张卡", parents=[common])
    a.add_argument("--kind", required=True, choices=sorted(KINDS), help="卡片类型")
    a.add_argument("--title", required=True, help="一句话标题")
    a.add_argument("--stage", default="", help="适用阶段，逗号分隔；留空表示全部阶段")
    a.add_argument("--keywords", default="", help="触发词，逗号分隔；召回时按它匹配")
    a.add_argument("--source", default="", help="来源：任务档案、回执或对话")
    a.add_argument("--supersedes", default="", help="被这张卡取代的卡片编号")
    a.add_argument("--force", action="store_true", help="疑似与已有的卡重复也写入")
    add_body = a.add_mutually_exclusive_group()
    add_body.add_argument("--body", help="正文（Markdown）；不给则写入按类型的小节骨架")
    add_body.add_argument("--body-file", help="从文件读正文（Markdown）")

    li = msub.add_parser("list", help="列出卡片", parents=[common])
    li.add_argument("--kind", choices=sorted(KINDS))
    li.add_argument("--stage", help="只列适用这个阶段的")
    li.add_argument("--status", choices=sorted(STATUSES))
    li.add_argument("--origin", choices=("project", "global"), help="project：工作区的卡；global：套件自带的通用卡")
    li.add_argument("--all", action="store_true", dest="all_cards", help="连已取代、已退役的一起列")

    s = msub.add_parser("show", help="看一张卡的全文", parents=[common])
    s.add_argument("card_id", help="卡片编号，如 PIT-001")

    e = msub.add_parser("edit", help="改一张卡", parents=[common])
    e.add_argument("card_id", help="卡片编号")
    e.add_argument("--title", help="新标题")
    e.add_argument("--stage", help="替换适用阶段；传空字符串表示全部阶段")
    e.add_argument("--keywords", help="替换触发词；传空字符串表示清空")
    e.add_argument("--status", choices=("active", "retired"))
    e.add_argument("--source", help="来源")
    edit_body = e.add_mutually_exclusive_group()
    edit_body.add_argument("--body", help="新正文（Markdown）")
    edit_body.add_argument("--body-file", help="从文件读新正文（Markdown）")

    r = msub.add_parser("retire", help="退役一张卡", parents=[common])
    r.add_argument("card_id", help="卡片编号")
    r.add_argument("--note", default="", help="退役说明，记进正文")
    r.add_argument("--taken-over-by", default="", help="接管这个坑的检查或工具，比如某条 doctor 检查；写进卡片的接管说明")

    c = msub.add_parser("recall", help="召回：先按阶段筛，再按触发词、标题、正文匹配", parents=[common])
    c.add_argument("--stage", help="当前阶段")
    c.add_argument("--query", nargs="*", default=[], help="关键词，空格分隔；不给则列出阶段内全部生效的卡")
    c.add_argument("--origin", choices=("project", "global"))
    c.add_argument("--limit", type=int, default=20)
    c.add_argument("--no-record", action="store_true", help="不把本次命中记进 .lwk/memory/_usage.jsonl")
    c.add_argument("--no-protocols", action="store_true", help="带关键词时不附带常驻协议（缺省必带生效中的常驻协议，排在最前）")
    c.add_argument("--role", help="当前角色，如 builder、challenger；只召回写给这个角色的卡（没写 roles 或含 * 的卡对所有角色适用）")

    msub.add_parser("review", help="整理清单：列出该处理的卡（疑似重复、长期没命中、可转硬检查、没填阶段）", parents=[common])
    return p


def _warn_broken(broken: list, as_json: bool) -> None:
    """读不出的卡片不挡其余结果，但要让人看见；它们由 doctor 判失败。"""
    if broken and not as_json:
        for item in broken:
            print(f"[LWK 提醒] 读不出的卡片，已跳过：{item}", file=sys.stderr)


def _print_review(rep: dict) -> None:
    c = rep["counts"]
    print(
        f"记忆整理（{rep['today']}）：生效 {c['active']} 张（常驻协议 {c['protocol']}、坑卡 {c['pitfall']}、决策 {c['decision']}）；"
        f"已取代 {c['superseded']}、已退役 {c['retired']}，不参与召回；通用卡 {c['global']} 张"
    )
    todo = False

    def section(title: str, items: list, render) -> None:
        nonlocal todo
        if items:
            todo = True
            print(f"\n{title}（{len(items)}）")
            for item in items:
                print("  " + render(item))

    section(
        "疑似重复——合并，或用 add --supersedes 取代",
        rep["duplicates"],
        lambda d: f"{d['a']}「{d['a_title']}」 ↔ {d['b']}「{d['b_title']}」  标题相似 {d['title_score']:.2f}，共用触发词 {d['shared_keywords']} 个",
    )
    section(
        f"长期没命中——生效 {STALE_DAYS} 天以上，最近 {STALE_DAYS} 天没有被召回；仍适用就补触发词，不适用就 retire",
        rep["stale"],
        lambda s: f"{s['id']}「{s['title']}」  生效 {s['age_days']} 天，" + (f"最后命中 {s['last_hit']}" if s["last_hit"] else "从未命中"),
    )
    section(
        f"可转硬检查——在 {HARDEN_DAYS} 个以上的日子被命中；做成 doctor 或收件检查，上线后 retire --taken-over-by",
        rep["harden"],
        lambda h: f"{h['id']}「{h['title']}」  命中 {h['hit_days']} 天，最近 {h['last_hit']}",
    )
    section("没填阶段——每个阶段都会被召回；确实跨阶段就不用动", rep["unscoped"], lambda u: f"{u['id']}「{u['title']}」")
    section("doctor 的问题——先处理", rep["problems"], lambda p: p)
    if rep["global_unused"]:
        print(f"\n通用卡 {len(rep['global_unused'])} 张在本工作区从未被召回：{'、'.join(rep['global_unused'])}")
    if not todo:
        print("\n没有该处理的。")


def _run_memory(args: argparse.Namespace, ws: Path, as_json: bool) -> int:
    cmd = args.memory_cmd
    body = getattr(args, "body", None)
    if body is None and getattr(args, "body_file", None):
        body = Path(args.body_file).read_text(encoding="utf-8-sig")
    origin = getattr(args, "origin", None)

    if cmd == "review":
        rep = mem.review(ws)
        if as_json:
            _emit(rep, True)
        else:
            _print_review(rep)
        return 0

    if cmd == "add":
        card = mem.add_card(
            ws,
            kind=args.kind,
            title=args.title,
            stages=mem.split_list(args.stage),
            keywords=mem.split_list(args.keywords),
            source=args.source,
            supersedes=args.supersedes,
            body=body,
            force=args.force,
        )
        if as_json:
            _emit(dict(card.to_dict(), skeleton=body is None), True)
        else:
            print(f"已写入 {card.id}：{card.title}")
            print(f"路径：{norm_posix(card.path.relative_to(ws))}")
            if args.supersedes:
                print(f"已取代 {args.supersedes}")
            if body is None:
                print(f"正文是按类型的小节骨架：用 lwk memory edit {card.id} --body-file <文件> 填写")
        return 0

    if cmd == "recall":
        rows = mem.recall(
            ws,
            stage=args.stage,
            query=args.query,
            origin=origin,
            limit=args.limit,
            record=not args.no_record,
            include_protocols=not args.no_protocols,
            role=args.role,
        )
        _, broken = mem.load_cards(ws, strict=False, origin=origin)
        if as_json:
            out = {"workspace": norm_posix(ws), "stage": args.stage, "role": args.role or "", "query": list(args.query), "cards": rows}
            if broken:
                out["problems"] = broken
            _emit(out, True)
        else:
            _warn_broken(broken, as_json)
            scope = "、".join(
                x
                for x in (f"阶段 {args.stage}" if args.stage else "", f"角色 {args.role}" if args.role else "", f"关键词 {' '.join(args.query)}" if args.query else "")
                if x
            )
            print(f"召回 {len(rows)} 张" + (f"（{scope}）" if scope else ""))
            for row in rows:
                print(f"{row['id']}  {row['label']}{'（通用）' if row['origin'] == 'global' else ''}  {row['title']}")
                if row["reasons"]:
                    print(f"{'':>10}← {'；'.join(row['reasons'])}")
        return 0

    cards, broken = mem.load_cards(ws, strict=False, origin=origin)
    card_id = getattr(args, "card_id", None)
    card = mem.find(cards, card_id) if card_id else None

    if cmd == "list":
        shown = [
            c
            for c in cards
            if (not args.kind or c.kind == args.kind)
            and c.matches_stage(args.stage)
            and (args.all_cards or c.status == (args.status or "active"))
        ]
        if as_json:
            _emit({"cards": [c.to_dict() for c in shown], "problems": broken}, True)
        else:
            _warn_broken(broken, as_json)
            counts = {k: sum(1 for c in shown if c.kind == k) for k in KINDS}
            print(f"共 {len(shown)} 张：" + "、".join(f"{label} {counts[k]}" for k, label in KINDS.items() if counts[k]))
            for c in shown:
                stage = ", ".join(c.stages) or "全部阶段"
                where = c.label + ("（通用）" if c.origin == "global" else "")
                print(f"{c.id}  {where}  {STATUSES[c.status]}  {stage}  {c.title}")
        return 0

    if card is None:
        hint = f"；有读不出的卡片：{'；'.join(broken)}" if broken else ""
        raise mem.CardError(f"找不到卡片 {card_id}{hint}")

    if cmd == "show":
        if as_json:
            _emit(card.to_dict(), True)
        else:
            print(card.path.read_text(encoding="utf-8-sig"))
        return 0

    if cmd == "edit":
        changed = mem.update_card(
            card,
            title=args.title,
            stages=args.stage,
            keywords=args.keywords,
            status=args.status,
            source=args.source,
            body=body,
        )
        _emit({"id": card.id, "changed": changed} if as_json else f"{'已更新' if changed else '没有改动'} {card.id}" + (f"：{'、'.join(changed)}" if changed else ""), as_json)
        return 0

    if cmd == "retire":
        changed = mem.update_card(card, status="retired", note=args.note, taken_over_by=args.taken_over_by)
        _emit({"id": card.id, "changed": changed} if as_json else f"已退役 {card.id}" + (f"：{args.note}" if args.note else ""), as_json)
        return 0

    return 0


def _print_adapter(adapter, enabled: list) -> None:
    caps = adapter.capabilities
    flags = {
        "hooks": caps.supports_hooks,
        "隔离": caps.supports_subagent_isolation,
        "只读": caps.supports_readonly_subagent,
        "扇出": caps.supports_workflow_fanout,
        "跨模型": caps.supports_cross_model_review,
    }
    marks = "  ".join(f"{key}{'√' if ok else '×'}" for key, ok in flags.items())
    state = "启用" if caps.name in enabled else "未启用"
    print(f"{caps.name}  {caps.display_name}  [{state}]")
    print(f"  规则文件 {caps.rule_file}；技能目录 {caps.skill_dir}；{marks}")


def _run_adapter(args: argparse.Namespace, ws: Path, as_json: bool) -> int:
    cfg = load_config(ws)
    enabled = effective_harnesses(cfg)  # 旧配置没写 harnesses 时含兼容默认
    cmd = args.adapter_cmd
    if cmd == "list":
        detected = detect_harnesses(ws)
        if as_json:
            _emit(
                {
                    "workspace": norm_posix(ws),
                    "detected": detected,
                    "enabled": enabled,
                    "adapters": [a.capabilities.__dict__ for a in list_adapters()],
                },
                True,
            )
        else:
            print(f"工作区：{norm_posix(ws)}（探测到：{'、'.join(detected) or '无'}）")
            for a in list_adapters():
                _print_adapter(a, enabled)
        return 0

    if cmd == "show":
        adapter = get_adapter(args.name)
        if as_json:
            _emit(dict(adapter.capabilities.__dict__, guide=adapter.dispatch_guide(workspace_context(cfg))), True)
        else:
            _print_adapter(adapter, enabled)
            print()
            print(adapter.dispatch_guide(workspace_context(cfg)))
        return 0

    if cmd == "enable":
        get_adapter(args.name)
        if args.name not in enabled:
            enabled.append(args.name)
        update_config(ws, harness_list=enabled)
        _emit(f"已启用 {args.name}（当前：{'、'.join(enabled)}）。运行 lwk sync 刷新受管文件" + ("；要生成 hook 配置，把配置的 hooksEnabled 设为 true" if not hooks_enabled(cfg) else ""), as_json)
        return 0
    if cmd == "disable":
        get_adapter(args.name)
        enabled = [n for n in enabled if n != args.name]
        if not enabled:
            raise ValueError("至少要保留一个宿主；要全部停用请直接改 .lwk/config.json")
        update_config(ws, harness_list=enabled)
        _emit(f"已停用 {args.name}（当前：{'、'.join(enabled)}）。运行 lwk sync 清理对应的受管内容", as_json)
        return 0
    return 0


def _run_pkg(args: argparse.Namespace, ws: Path, as_json: bool) -> int:
    cmd = args.pkg_cmd
    if cmd == "create":
        meta = pkg_mod.create_pkg(
            ws,
            pkg_id=args.id,
            tier=args.tier,
            role=args.role,
            goal=args.goal,
            allow=args.allow.split(","),
            inputs=tuple(mem.split_list(args.inputs)),
            stage=args.stage or None,
            query=tuple(args.query),
            executor=args.executor,
            review_mode=args.review_mode or "",
            max_rejects=args.max_rejects,
            light=args.light, host=args.host, requested_model=args.requested_model, batch=args.batch,
            baseline=args.baseline, outputs=tuple(args.output), require_test=args.require_test,
        )
        if as_json:
            _emit(meta, True)
        else:
            if args.light:
                print(f"直派包 {meta['id']} 已准备，尚未派出。第 1 次，回执 delivery.json")
                print(meta["goal"], "写入范围：" + "、".join(meta["allowedWriteGlobs"]),
                      "输入：" + "、".join(meta["inputs"]), "必交：" + "、".join(meta["outputs"]),
                      "须核销：" + "、".join(meta["requiredMemoryIds"]), *meta["brief"], sep="\n")
                return 0
            injected = "、".join(meta["injectedMemoryIds"]) or "（无）"
            print(f"已创建包 {meta['id']}（{PKG_STATUSES[meta['status']]}）")
            print(f"派发卡：{norm_posix(pkg_mod.pkg_dir(ws, meta['id']) / 'dispatch.md')}")
            print(f"回执：{norm_posix(pkg_mod.receipt_path(ws, meta['id']))}")
            print(f"注入记忆：{injected}")
            print(f"下一步：把派发卡交给 worker；worker 会话设置环境变量 LWK_ACTIVE_PKG={meta['id']}")
        return 0

    if cmd == "event":
        meta = pkg_mod.host_event(ws, args.pkg_id, args.event, args.attempt, task_id=args.task_id,
                                  model=args.actual_model, independent=args.independent)
        _emit({k: meta[k] for k in ("id", "attempt", "executionStatus", "hostTaskId", "actualModel")}, as_json)
        return 0

    if cmd == "list":
        pkgs = pkg_mod.list_pkgs(ws)
        if args.status:
            pkgs = [m for m in pkgs if pkg_mod.visible_status(m) == args.status]
        if as_json:
            _emit({"pkgs": pkgs}, True)
        else:
            print(f"共 {len(pkgs)} 个包")
            for m in pkgs:
                print(f"{m['id']}  {PKG_STATUSES.get(pkg_mod.visible_status(m), m.get('status'))}  {m.get('tier')}  {m.get('role')}  {m.get('goal')}")
        return 0

    if cmd == "show":
        meta = pkg_mod.load_meta(ws, args.pkg_id)
        if as_json:
            _emit(meta, True)
        else:
            print(json.dumps(meta, ensure_ascii=False, indent=2))
            print()
            dispatch = pkg_mod.pkg_dir(ws, args.pkg_id) / "dispatch.md"
            if not meta.get("light"):
                print(dispatch.read_text(encoding="utf-8"))
        return 0

    if cmd == "activate":
        message = pkg_mod.activate(ws, args.pkg_id, clear=args.clear)
        _emit(message, as_json)
        return 0

    if cmd == "check":
        rep = pkg_mod.check_pkg(ws, args.pkg_id, receipt_override=args.receipt, run=args.run, reuse=args.reuse)
        if as_json:
            _emit(rep, True)
        else:
            for c in rep["checks"]:
                line = f"[{c['status'].upper():4}] {c['name']}"
                if c["detail"]:
                    line += f"：{c['detail']}"
                print(line)
            print(f"\n结论：{'通过' if rep['ok'] else '未通过'}")
        return 0 if rep["ok"] else 1

    if cmd == "accept":
        out = pkg_mod.accept_pkg(ws, args.pkg_id)
        suffix = "，激活状态已清除" if out["activeCleared"] else ""
        _emit(f"已收件 {out['id']}（accepted）{suffix}", as_json)
        return 0

    if cmd == "reject":
        out = pkg_mod.reject_pkg(ws, args.pkg_id, args.reason, severity=args.severity, force=args.force)
        if as_json:
            _emit(out, True)
        elif out.get("escalated"):
            print(
                f"包 {out['id']} 退修达第 {out['rejectCount']} 轮（超过上限 {out['maxRejectRounds']} 轮），"
                "已触发熔断挂起（escalated），请交有权人拍板"
                f"（可用 abandon / supersede 收尾，或 reject --force 强行重派）：{out['reason']}"
            )
        else:
            print(
                f"已退修 {out['id']}（回 dispatched，{out['severity']} 第 "
                f"{out['rejectCount']}/{out['maxRejectRounds'] or '∞'} 轮）：{out['reason']}"
            )
        return 0

    if cmd == "abandon":
        out = pkg_mod.abandon_pkg(ws, args.pkg_id, args.reason)
        _emit(f"已放弃 {out['id']}（abandoned）", as_json)
        return 0

    if cmd == "supersede":
        out = pkg_mod.supersede_pkg(ws, args.old_id, args.new_id)
        _emit(f"{out['old']} 已标记为被 {out['new']} 取代", as_json)
        return 0

    return 0


INBOX_EMPTY_HINTS = {
    "pending": "候选池没有待裁定的条目",
    "adopted": "候选池没有已入库的条目",
    "dismissed": "候选池没有已不采纳的条目",
}


def _run_inbox(args: argparse.Namespace, ws: Path, as_json: bool) -> int:
    cmd = args.inbox_cmd
    if cmd == "list":
        entries = pkg_mod.inbox_entries(ws)
        if args.status:
            entries = [e for e in entries if e.get("status") == args.status]
        else:
            entries = [e for e in entries if e.get("status") == "pending"]
        if as_json:
            _emit({"candidates": entries}, True)
        else:
            if not entries:
                # 提示跟着筛选条件走，用词与 `lwk status` 的「待裁定／已入库／已不采纳」一致。
                print(INBOX_EMPTY_HINTS.get(args.status or "pending", INBOX_EMPTY_HINTS["pending"]))
            for e in entries:
                note = f"（{e['note']}）" if e.get("note") else ""
                print(f"{e['cid']}  [{e.get('status')}]  来自 {e.get('pkg')}：{e.get('text')}{note}")
        return 0
    if cmd == "adopt":
        out = pkg_mod.adopt_candidate(ws, args.candidate_id, kind=args.kind, force=args.force)
        if as_json:
            _emit(out, True)
        else:
            print(f"已入库 {out['card']}（{args.kind}）：{out['title']}")
            if out.get("pitfallWarning"):
                print(f"[LWK 提醒] {out['pitfallWarning']}")
        return 0
    if cmd == "dismiss":
        out = pkg_mod.dismiss_candidate(ws, args.candidate_id, args.reason)
        _emit(f"已不采纳 {out['cid']}：{args.reason}", as_json)
        return 0
    return 0


def _print_doctor(report: dict) -> None:
    for c in report["checks"]:
        line = f"[{c['status'].upper():4}] {c['name']}"
        if c["detail"]:
            line += f"：{c['detail']}"
        print(line)
    fails = sum(1 for c in report["checks"] if c["status"] == "fail")
    warns = sum(1 for c in report["checks"] if c["status"] == "warn")
    print(f"\n结论：{'通过' if report['ok'] else '未通过'}（失败 {fails}，提醒 {warns}）")


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    as_json = bool(getattr(args, "json", False))
    workspace = getattr(args, "workspace", None)
    try:
        if args.cmd == "version":
            _emit({"version": __version__}, as_json)
            return 0

        if args.cmd == "init":
            target = Path(args.target).resolve() if args.target else Path.cwd().resolve()
            harness_list = [h for chunk in (args.harness or []) for h in chunk.split(",") if h.strip()] or None
            res = init_workspace(
                target,
                name=args.name,
                profile=args.profile,
                mode=args.mode,
                kit_url=args.kit_url,
                kit_ref=args.kit_ref,
                kit_name=args.kit_name,
                harnesses_list=harness_list,
                enable_hooks=args.enable_hooks,
                workflow_mode_val=args.workflow_mode,
            )
            if as_json:
                _emit(res, True)
            else:
                print(f"工作区：{res['workspace']}")
                print("改动：" + ("、".join(res["changed"]) if res["changed"] else "无"))
                print(f"技能链接：{res['link']}")
                print("\n下一步：git add -A && git commit（提交前可运行 lwk doctor）")
            return 0

        ws = resolve_workspace_root(workspace)
        if args.cmd == "hook":
            # hook 命令自己就是门禁：不要求工作区配置，--workspace 只是可选的显式指定。
            raw = Path(args.input_file).read_text(encoding="utf-8-sig") if args.input_file else sys.stdin.read()
            out, code = run_hook(args.harness, args.event, raw, workspace=workspace, dry_run=args.dry_run)
            sys.stdout.write(out)  # 退出码 0 时宿主要求 stdout 只有一行 JSON 或为空，不能多打换行
            if code:
                print(f"[LWK] 本次事件被拦截（退出码 {code}）。", file=sys.stderr)
            return code

        if args.cmd == "adapter":
            return _run_adapter(args, ws, as_json)

        if args.cmd == "mode":
            cfg = load_config(ws)
            if args.mode is None:
                out = {"workspace": norm_posix(ws), "workflowMode": workflow_mode(cfg)}
                if as_json:
                    _emit(out, True)
                else:
                    print(f"工作模式：{out['workflowMode']}")
                return 0
            cfg = update_config(ws, workflow_mode_val=args.mode)
            out = {"workspace": norm_posix(ws), "workflowMode": workflow_mode(cfg)}
            if as_json:
                _emit(out, True)
            else:
                print(f"已切换工作模式：{out['workflowMode']}")
                print(f"下一步：运行 {workspace_context(cfg)['cli']} sync 刷新受管文件")
            return 0

        if args.cmd == "pkg":
            return _run_pkg(args, ws, as_json)

        if args.cmd == "inbox":
            return _run_inbox(args, ws, as_json)

        if args.cmd == "status":
            rep = pkg_mod.status_summary(ws)
            if as_json:
                _emit(rep, True)
            else:
                counts = rep["pkgs"]["counts"]
                parts = "、".join(f"{label} {n}" for s, n in counts.items() if (label := PKG_STATUSES[s]) and n)
                print(f"工作区：{rep['workspace']}")
                print(f"工作模式：{rep['workflowMode']}")
                print(f"派单包：共 {rep['pkgs']['total']}" + (f"（{parts}）" if parts else ""))
                print(f"活跃包：{rep['activePkg'] or '（无）'}")
                for item in rep["pendingPackages"]:
                    phase = item["executionStatus"] or "常规包"
                    note = "（先核实，禁止重复派发）" if phase == "requested" else ""
                    print(f"未收件 {item['id']} · {PKG_STATUSES[item['status']]} · {phase}{note}")
                print(f"候选池：待裁定 {rep['inbox']['pending']}，已入库 {rep['inbox']['adopted']}，已不采纳 {rep['inbox']['dismissed']}（共 {rep['inbox']['total']}）")
                c = rep["memory"]["counts"]
                print(f"记忆：生效 {c['active']}（常驻协议 {c['protocol']}、坑卡 {c['pitfall']}、决策 {c['decision']}）" + ("；有该整理的项，运行 lwk memory review" if rep["memory"]["todo"] else ""))
            return 0

        if args.cmd == "sync":
            res = sync_workspace(ws)
            out = {"workspace": norm_posix(ws), "changed": res.changed, "link": res.link}
            if as_json:
                _emit(out, True)
            else:
                print(f"工作区：{out['workspace']}")
                print("已同步：" + ("、".join(res.changed) if res.changed else "无改动"))
                print(f"技能链接：{res.link}")
            return 0

        if args.cmd == "doctor":
            report = doctor_workspace(ws)
            if as_json:
                _emit(report, True)
            else:
                print(f"工作区：{report['workspace']}\n")
                _print_doctor(report)
            return 0 if report["ok"] else 1

        if args.cmd == "memory":
            load_config(ws)  # 只在 v2 工作区里读写记忆；其他版本的配置在动盘之前拒绝
            return _run_memory(args, ws, as_json)

    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        if as_json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        else:
            print(f"[LWK ERROR] {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":  # python -m lwk.cli
    sys.exit(main())
