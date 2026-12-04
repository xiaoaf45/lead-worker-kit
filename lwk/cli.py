"""统一命令行入口（纯标准库 argparse；全部命令支持 --json）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, List, Optional

from . import __version__, norm_posix, resolve_workspace_root
from .install import doctor_workspace, init_workspace, sync_workspace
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
        description=f"Lead-Worker Kit v{__version__} — 工作区初始化、受管文件同步与入库口径自检",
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
    sub.add_parser("doctor", help="自检：套件子模块、技能链接、受管文件与入库口径", parents=[common])
    sub.add_parser("version", help="输出版本", parents=[common])
    return p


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

    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        if as_json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        else:
            print(f"[LWK ERROR] {exc}", file=sys.stderr)
        return 1

    return 0
