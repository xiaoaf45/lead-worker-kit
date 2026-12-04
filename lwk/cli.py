"""统一命令行入口（纯标准库 argparse；全部命令支持 --json）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, List, Optional

from . import __version__, norm_posix, resolve_workspace_root
from . import memory as mem
from .install import doctor_workspace, init_workspace, load_config, sync_workspace
from .memory import HARDEN_DAYS, KINDS, STALE_DAYS, STATUSES
from .policy import DEFAULT_KIT_NAME, DEFAULT_KIT_REF, DEFAULT_PROFILE, PROFILES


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
    i.add_argument("--profile", default=DEFAULT_PROFILE, help=f"目录骨架，可选：{', '.join(PROFILES)}")
    i.add_argument("--kit-url", help="工作区里还没有套件子模块时，用它添加子模块")
    i.add_argument("--kit-ref", default=DEFAULT_KIT_REF, help="套件分支或标签")
    i.add_argument("--kit-name", default=None, help=f"套件子模块目录名（默认 {DEFAULT_KIT_NAME}）")

    sub.add_parser("sync", help="按当前套件版本刷新受管文件与技能链接（幂等）", parents=[common])
    sub.add_parser("doctor", help="自检：套件子模块、技能链接、受管文件、入库口径与记忆卡", parents=[common])
    sub.add_parser("version", help="输出版本", parents=[common])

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
            res = init_workspace(
                target,
                name=args.name,
                profile=args.profile,
                kit_url=args.kit_url,
                kit_ref=args.kit_ref,
                kit_name=args.kit_name,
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
