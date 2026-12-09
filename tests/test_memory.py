"""项目记忆的行为测试：卡片的增、列、看、改、退役与召回，doctor 对卡片的核对，通用坑库迁移后的可读性。

全部在临时目录里建工作区，不触碰真实仓库；只有通用卡片那项读套件仓库自带的 memory/cards/。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import lwk.files as files  # noqa: E402
import lwk.memory as mem  # noqa: E402
from lwk import cli  # noqa: E402
from lwk.install import doctor_workspace, init_workspace  # noqa: E402
from test_install import GIT_IDENTITY, make_kit_repo  # noqa: E402

BODY = "## 现象\n\n改了套件却没提交，下一个人克隆不到。\n\n## 原因\n\n忘了。\n\n## 做法\n\n改完当场提交并推送。\n"
ID_AT_LINE_START = re.compile(r"^(?:PRO|PIT|DEC|GPIT)-\d+", re.M)


def git_in(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *GIT_IDENTITY, *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lwk_mem_")
        self.base = Path(self._tmp.name)
        self.kit = self.base / "套件仓库"
        make_kit_repo(self.kit)
        self.ws = self.base / "工作区"
        init_workspace(self.ws, kit_url=str(self.kit))
        git_in(self.ws, "add", "-A")
        git_in(self.ws, "commit", "-q", "-m", "init")

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args: str):
        """跑一条 memory 命令，返回 (退出码, 标准输出, 标准错误)。"""
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--workspace", str(self.ws), "memory", *args])
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args: str) -> str:
        code, out, err = self.run_cli(*args)
        self.assertEqual(code, 0, out + err)
        return out

    def add(self, kind: str, title: str, *extra: str) -> str:
        return self.ok("add", "--kind", kind, "--title", title, *extra).splitlines()[0].split("：")[0].replace("已写入 ", "")

    def listed_ids(self, text: str) -> list:
        return ID_AT_LINE_START.findall(text)

    def card_dir(self) -> Path:
        return self.ws / ".lwk" / "memory"

    def memory_check(self) -> dict:
        return next(c for c in doctor_workspace(self.ws)["checks"] if c["name"] == "memory")

    # ───────────────────────── 增 ─────────────────────────

    def test_add_assigns_ids_per_kind_and_writes_skeleton(self):
        self.assertEqual(self.add("pitfall", "子模块改了没推送"), "PIT-001")
        self.assertEqual(self.add("pitfall", "第二条坑"), "PIT-002")
        self.assertEqual(self.add("decision", "推送前先确认"), "DEC-001")
        self.assertEqual(self.add("protocol", "改了技能当场提交"), "PRO-001")
        for card_id in ("PIT-001", "PIT-002", "DEC-001", "PRO-001"):
            self.assertTrue((self.card_dir() / f"{card_id}.md").is_file(), f"缺少 {card_id}.md")

        card = mem.read_card(self.card_dir() / "DEC-001.md")
        self.assertEqual((card.id, card.kind, card.title, card.status), ("DEC-001", "decision", "推送前先确认", "active"))
        self.assertEqual(card.body, mem.SKELETONS["decision"].strip("\n"), "不给正文时写入按类型的小节骨架")
        self.assertTrue(card.created and card.updated)

    def test_add_with_stage_keywords_source_and_body(self):
        self.add(
            "pitfall", "克隆后技能链接是断的", "--stage", "S3,S4", "--keywords", "子模块, 链接",
            "--source", "task/x_task.md", "--body", BODY,
        )
        card = mem.read_card(self.card_dir() / "PIT-001.md")
        self.assertEqual((card.stages, card.keywords, card.source), (["S3", "S4"], ["子模块", "链接"], "task/x_task.md"))
        self.assertEqual(card.body, BODY.strip("\n"))
        self.assertIn("stage: S3, S4", (self.card_dir() / "PIT-001.md").read_text(encoding="utf-8"))

    def test_add_rejects_bad_input_without_writing(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as ctx:
            cli.main(["--workspace", str(self.ws), "memory", "add", "--kind", "note", "--title", "x"])
        self.assertEqual(ctx.exception.code, 2, "未知的类型在参数解析阶段就拒绝")

        code, _, err = self.run_cli("add", "--kind", "pitfall", "--title", "  ")
        self.assertEqual(code, 1)
        self.assertIn("标题不能为空", err)
        self.assertEqual(list(self.card_dir().glob("*.md")), [], "失败时不留半成品")

    def test_add_never_overwrites_an_unreadable_card(self):
        self.card_dir().mkdir(parents=True)
        (self.card_dir() / "PIT-001.md").write_text("这不是一张卡\n", encoding="utf-8")
        self.assertEqual(self.add("pitfall", "新卡"), "PIT-002", "读不出的 PIT-001.md 还占着编号，新卡顺延")
        self.assertEqual((self.card_dir() / "PIT-001.md").read_text(encoding="utf-8"), "这不是一张卡\n")

    def test_supersedes_links_both_cards(self):
        self.add("decision", "旧决定")
        out = self.ok("add", "--kind", "decision", "--title", "新决定", "--supersedes", "DEC-001", "--body", BODY)
        self.assertIn("已取代 DEC-001", out)
        old = mem.read_card(self.card_dir() / "DEC-001.md")
        new = mem.read_card(self.card_dir() / "DEC-002.md")
        self.assertEqual((old.status, old.superseded_by, new.supersedes), ("superseded", "DEC-002", "DEC-001"))
        self.assertNotIn("DEC-001", self.listed_ids(self.ok("list", "--origin", "project")), "默认只列生效中的")
        self.assertIn("DEC-001", self.listed_ids(self.ok("list", "--origin", "project", "--all")))

    def test_supersedes_rejects_impossible_targets(self):
        self.add("decision", "旧决定")
        code, _, err = self.run_cli("add", "--kind", "decision", "--title", "x", "--supersedes", "DEC-009")
        self.assertEqual((code, "DEC-009 不存在" in err), (1, True))
        code, _, err = self.run_cli("add", "--kind", "pitfall", "--title", "x", "--supersedes", "GPIT-001")
        self.assertEqual((code, "只读" in err), (1, True), "通用卡片不能在工作区里取代")
        self.assertFalse((self.card_dir() / "PIT-001.md").exists())

    # ───────────────────────── 改、退役 ─────────────────────────

    def test_edit_updates_fields_and_marks_updated(self):
        self.add("pitfall", "旧标题", "--stage", "S3", "--body", BODY)
        path = self.card_dir() / "PIT-001.md"
        created = mem.read_card(path).created
        out = self.ok("edit", "PIT-001", "--title", "新标题", "--stage", "S4, S5", "--keywords", "a,b")
        self.assertIn("已更新 PIT-001：标题、阶段、触发词", out)
        after = mem.read_card(path)
        self.assertEqual((after.title, after.stages, after.keywords), ("新标题", ["S4", "S5"], ["a", "b"]))
        self.assertEqual(after.created, created, "创建日期不变")
        self.assertIn("没有改动", self.ok("edit", "PIT-001", "--title", "新标题"))

    def test_edit_can_clear_stage_and_keywords(self):
        self.add("pitfall", "x", "--stage", "S3", "--keywords", "a")
        self.ok("edit", "PIT-001", "--stage", "", "--keywords", "")
        card = mem.read_card(self.card_dir() / "PIT-001.md")
        self.assertEqual((card.stages, card.keywords), ([], []))
        front_matter = (self.card_dir() / "PIT-001.md").read_text(encoding="utf-8").split("---")[1]
        self.assertNotIn("stage:", front_matter, "空的阶段不留在 front matter 里")
        self.assertNotIn("keywords:", front_matter)

    def test_edit_preserves_crlf_style(self):
        self.add("pitfall", "x")
        path = self.card_dir() / "PIT-001.md"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.ok("edit", "PIT-001", "--title", "改了标题")
        data = path.read_bytes()
        self.assertIn(b"\r\n", data, "人用 CRLF 编辑过的卡，改一项不该把整篇行尾换掉")
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""), "不该混入 LF")

    def test_retire_hides_card_and_records_note(self):
        self.add("pitfall", "x", "--keywords", "超时", "--body", BODY)
        self.assertIn("已退役 PIT-001：套件已修，坑不存在了", self.ok("retire", "PIT-001", "--note", "套件已修，坑不存在了"))
        card = mem.read_card(self.card_dir() / "PIT-001.md")
        self.assertEqual(card.status, "retired")
        self.assertIn("套件已修，坑不存在了", card.body)
        self.assertNotIn("PIT-001", self.listed_ids(self.ok("list", "--origin", "project")))
        self.assertNotIn("PIT-001", self.listed_ids(self.ok("recall", "--query", "超时")), "退役的卡不再被召回")

        self.ok("edit", "PIT-001", "--status", "active", "--body", BODY)
        self.assertEqual(mem.read_card(self.card_dir() / "PIT-001.md").status, "active", "退役的卡可以恢复生效")

    def test_global_cards_are_read_only(self):
        for args in (("edit", "GPIT-001", "--title", "改通用卡"), ("retire", "GPIT-001")):
            code, _, err = self.run_cli(*args)
            self.assertEqual((code, "只读" in err), (1, True), args)

    def test_superseded_card_status_is_managed_only_by_supersedes(self):
        self.add("decision", "旧决定")
        self.add("decision", "新决定", "--supersedes", "DEC-001")
        code, _, err = self.run_cli("edit", "DEC-001", "--status", "active")
        self.assertEqual((code, "已被 DEC-002 取代" in err), (1, True), "被取代的卡不能直接改回生效")

    # ───────────────────────── 召回 ─────────────────────────

    def test_recall_filters_by_stage_then_ranks(self):
        self.add("protocol", "改了技能当场提交", "--body", BODY)
        self.add("pitfall", "克隆后技能链接是断的", "--stage", "S3,S4", "--keywords", "子模块, 链接", "--body", BODY)
        self.add("pitfall", "审阅时过期数据混入", "--stage", "S5", "--keywords", "超时, 数据", "--body", BODY)
        self.add("decision", "子模块指针只指向已推送的提交", "--body", BODY)

        rows = mem.recall(self.ws, stage="S3", origin="project")
        self.assertEqual([r["id"] for r in rows], ["PRO-001", "PIT-001", "DEC-001"], "没给关键词：阶段内全部生效的卡，常驻协议在前")
        self.assertIn("适用阶段 S3", rows[1]["reasons"])

        rows = mem.recall(self.ws, stage="S3", query=["链接"], origin="project")
        self.assertEqual([r["id"] for r in rows], ["PRO-001", "PIT-001"], "给了关键词：生效的常驻协议必带，其余只留命中的")
        self.assertEqual(rows[1]["reasons"], ["适用阶段 S3", "触发词：链接"])

        rows = mem.recall(self.ws, stage="S3", query=["链接"], origin="project", include_protocols=False)
        self.assertEqual([r["id"] for r in rows], ["PIT-001"], "不带常驻协议：只留命中的")
        self.assertEqual(rows[0]["reasons"], ["适用阶段 S3", "触发词：链接"])

        rows = mem.recall(self.ws, query=["子模块"], origin="project")
        self.assertEqual([r["id"] for r in rows], ["PRO-001", "PIT-001", "DEC-001"], "触发词命中排在标题命中前面")
        self.assertEqual(rows[2]["reasons"], ["标题：子模块"])
        rows = mem.recall(self.ws, query=["子模块"], origin="project", include_protocols=False)
        self.assertEqual(([r["id"] for r in rows], rows[1]["reasons"]), (["PIT-001", "DEC-001"], ["标题：子模块"]))

    def test_recall_without_terms_explains_every_card(self):
        """不带关键词时，列出的每一张卡都要说明为什么在：常驻协议、适用阶段，其余按阶段与角色筛选后生效。"""
        self.add("protocol", "改了技能当场提交", "--body", BODY)
        self.add("pitfall", "克隆后技能链接是断的", "--stage", "S3,S4", "--keywords", "子模块, 链接", "--body", BODY)
        self.add("pitfall", "审阅时过期数据混入", "--stage", "S5", "--keywords", "超时, 数据", "--body", BODY)
        self.add("decision", "子模块指针只指向已推送的提交", "--body", BODY)

        rows = mem.recall(self.ws, origin="project")
        self.assertEqual([r["id"] for r in rows], ["PRO-001", "PIT-001", "PIT-002", "DEC-001"], "不带关键词：全部生效的卡")
        for row in rows:
            self.assertTrue(row["reasons"], f"{row['id']} 没有说明为什么被召回")
        by_id = {r["id"]: r["reasons"] for r in rows}
        self.assertEqual(by_id["PRO-001"], ["常驻协议"], "常驻协议的理由保持原样")
        for card_id in ("PIT-001", "PIT-002", "DEC-001"):
            self.assertEqual(by_id[card_id], ["未给关键词：按阶段与角色筛选后生效"], card_id)

        rows = mem.recall(self.ws, stage="S3", origin="project")
        self.assertEqual([r["id"] for r in rows], ["PRO-001", "PIT-001", "DEC-001"], "S5 的坑卡不适用当前阶段")
        by_id = {r["id"]: r["reasons"] for r in rows}
        self.assertEqual(by_id["PIT-001"], ["适用阶段 S3"], "带阶段的卡仍带「适用阶段 …」，不改成通用文案")
        self.assertEqual(by_id["DEC-001"], ["未给关键词：按阶段与角色筛选后生效"], "没填阶段的卡靠筛进来，理由要写明")

        for row in mem.recall(self.ws, origin="global"):
            self.assertTrue(row["reasons"], f"通用卡 {row['id']} 也要说明为什么被召回")

        rows = mem.recall(self.ws, stage="S3", query=["链接"], origin="project")
        self.assertEqual([r["id"] for r in rows], ["PRO-001", "PIT-001"])
        self.assertEqual(rows[0]["reasons"], ["常驻协议（必读）"], "带关键词时只因必读带上的协议，理由与原先一致")
        self.assertEqual(rows[1]["reasons"], ["适用阶段 S3", "触发词：链接"], "带关键词时的理由与原先一致")

    def test_recall_includes_global_cards_and_says_why(self):
        out = self.ok("recall", "--query", "轮询")
        self.assertIn("GPIT-001  坑卡（通用）", out)
        self.assertIn("触发词：轮询", out, "要说明为什么召回这张卡")

    def test_recall_with_terms_always_carries_protocols(self):
        """带关键词召回时，生效的常驻协议必被带上：不因没命中被过滤，不因条数上限被挤掉；只因必读带上的不记成关键词命中。"""
        self.add("protocol", "改了技能当场提交", "--body", BODY)
        self.add("pitfall", "克隆后技能链接是断的", "--keywords", "链接", "--body", BODY)

        rows = mem.recall(self.ws, query=["链接"], origin="project", record=False)
        self.assertEqual([r["id"] for r in rows], ["PRO-001", "PIT-001"], "常驻协议排最前，没命中关键词也带上")
        self.assertEqual(rows[0]["reasons"], ["常驻协议（必读）"])

        mem.recall(self.ws, query=["链接"], origin="project")
        self.assertEqual(list(mem.load_usage(self.ws)), ["PIT-001"], "只因必读带上的协议不算关键词命中，不污染可转硬检查的天数")

        out = self.ok("recall", "--query", "链接", "--origin", "project")
        self.assertIn("PRO-001  常驻协议  改了技能当场提交", out)
        self.assertIn("常驻协议（必读）", out)
        out = self.ok("recall", "--query", "链接", "--origin", "project", "--no-protocols")
        self.assertEqual(self.listed_ids(out), ["PIT-001"], "--no-protocols 不附带必读的常驻协议")

        self.ok("edit", "PRO-001", "--keywords", "链接")  # 协议自己命中了关键词
        rows = mem.recall(self.ws, query=["链接"], origin="project")
        self.assertEqual(rows[0]["reasons"], ["触发词：链接", "常驻协议（必读）"])
        self.assertEqual(sorted(mem.load_usage(self.ws)), ["PIT-001", "PRO-001"], "命中了关键词的协议照常记命中")

        self.ok("edit", "PRO-001", "--stage", "S1")
        rows = mem.recall(self.ws, stage="S3", query=["链接"], origin="project")
        self.assertEqual([r["id"] for r in rows], ["PIT-001"], "协议不适用当前阶段时不带")

        path = self.card_dir() / "PRO-001.md"
        path.write_text(path.read_text(encoding="utf-8").replace("kind: protocol\n", "kind: protocol\nroles: builder\n"), encoding="utf-8")
        self.assertEqual([r["id"] for r in mem.recall(self.ws, role="challenger", query=["链接"], origin="project")], ["PIT-001"], "协议不写给当前角色时不带")
        self.assertEqual([r["id"] for r in mem.recall(self.ws, role="builder", query=["链接"], origin="project")], ["PRO-001", "PIT-001"])

        for title in ("坑甲", "坑乙", "坑丙"):
            self.add("pitfall", title, "--keywords", "链接", "--body", BODY)
        rows = mem.recall(self.ws, query=["链接"], origin="project", limit=2, role="builder")
        self.assertEqual([r["id"] for r in rows], ["PRO-001", "PIT-001", "PIT-002"], "条数上限只管命中的卡，挤不掉常驻协议")

        # 协议自己命中了关键词：不带必读标记也照常作为命中返回
        rows = mem.recall(self.ws, query=["链接"], origin="project", include_protocols=False)
        self.assertEqual([r["id"] for r in rows[:2]], ["PRO-001", "PIT-001"])
        self.assertNotIn("常驻协议（必读）", rows[0]["reasons"])
        code, out, _ = self.run_cli("--json", "recall", "--query", "链接", "--origin", "project", "--no-protocols")
        self.assertEqual(json.loads(out)["cards"][0]["id"], "PRO-001")

    def test_short_ascii_terms_only_match_whole_words(self):
        """查询词与触发词互相包含算命中，但纯 ASCII 的词要按整词对上：id 不命中 width，go 不命中 good，两个方向都不行。"""
        self.add("pitfall", "布局宽度算错", "--keywords", "width, valid", "--body", BODY)
        self.add("pitfall", "标识符重名", "--keywords", "id", "--body", BODY)
        self.add("pitfall", "质量门禁", "--keywords", "good", "--body", BODY)
        self.add("pitfall", "成本口径", "--keywords", "cost", "--body", BODY)
        self.add("pitfall", "子模块指针", "--keywords", "子模块", "--body", BODY)
        self.assertEqual([r["id"] for r in mem.recall(self.ws, origin="project")], ["PIT-001", "PIT-002", "PIT-003", "PIT-004", "PIT-005"])

        def hits(*terms: str) -> list:
            return [r["id"] for r in mem.recall(self.ws, query=list(terms), origin="project")]

        self.assertEqual(hits("id"), ["PIT-002"], "id 不再命中 width、valid，只对上写着 id 的卡")
        self.assertEqual(hits("width"), ["PIT-001"], "写着 id 的卡不因 width 包含 id 被带出")
        self.assertEqual(hits("go"), [], "go 不命中 good")
        self.assertEqual(hits("wid"), [], "不足 3 个字符的 ASCII 词不含在别的词里")
        self.assertEqual(hits("costs"), [], "够长的 ASCII 词也要按整词对上，cost 不对 costs")
        self.assertEqual(hits("unit cost"), ["PIT-004"], "整词出现在查询词里就算：cost 对上 unit cost")
        self.assertEqual(hits("子模"), ["PIT-005"], "中文没有词边界，互相包含就算：子模对上子模块")

        cases = {
            ("链接", "链接"): True,
            ("git", "GIT"): True,
            ("子模", "子模块"): True,
            ("子模块", "子模块指针"): True,
            ("unit cost", "cost"): True,
            ("test", "unit-test"): True,
            ("git", "中文git提交"): True,
            ("git", "github"): False,
            ("github", "git"): False,
            ("id", "width"): False,
            ("width", "id"): False,
            ("go", "good"): False,
            ("ab", "abc"): False,
            ("坑", "踩坑"): False,
            ("踩坑", "坑"): False,
            ("", "x"): False,
            ("x", ""): False,
        }
        for (term, keyword), expected in cases.items():
            self.assertEqual(mem.keyword_matches(term, keyword), expected, f"{term!r} 对 {keyword!r}")

    def test_recall_filters_by_role(self):
        """卡片写了 roles 就只召回给这些角色；没写 roles 或含 * 的卡对全部角色适用。通用坑卡同样按 roles 过滤。"""
        self.add("pitfall", "给所有人的坑", "--keywords", "链接", "--body", BODY)  # 没写 roles
        self.add("protocol", "只给 builder 的协议", "--body", BODY)
        path = self.card_dir() / "PRO-001.md"
        path.write_text(path.read_text(encoding="utf-8").replace("kind: protocol\n", "kind: protocol\nroles: builder\n"), encoding="utf-8")

        def ids(role=None, **kw) -> list:
            return [r["id"] for r in mem.recall(self.ws, origin="project", role=role, **kw)]

        self.assertEqual(ids(), ["PRO-001", "PIT-001"], "不给角色：都召回")
        self.assertEqual(ids("builder"), ["PRO-001", "PIT-001"])
        self.assertEqual(ids("challenger"), ["PIT-001"], "协议只写给 builder")
        self.assertEqual(ids("challenger", query=["链接"]), ["PIT-001"], "带关键词时协议同样按角色过滤")
        self.assertEqual(ids("Builder", query=["链接"]), ["PRO-001", "PIT-001"], "角色不分大小写")

        def glob(role=None) -> list:
            return [r["id"] for r in mem.recall(self.ws, origin="global", role=role)]

        self.assertEqual(len(glob()), 8, "不给角色：通用卡全部召回")
        self.assertEqual(glob("lead"), ["GPIT-001", "GPIT-002", "GPIT-005", "GPIT-006", "GPIT-007", "GPIT-008"], "含 * 的对 lead 也适用")
        self.assertEqual(glob("builder"), ["GPIT-001", "GPIT-002", "GPIT-003", "GPIT-005"], "写给 builder 的，加上含 * 的")
        self.assertEqual(glob("challenger"), ["GPIT-001", "GPIT-002", "GPIT-004", "GPIT-005", "GPIT-007", "GPIT-008"])

        out = self.ok("recall", "--origin", "global", "--role", "builder")
        self.assertIn("召回 4 张（角色 builder）", out)
        self.assertEqual(self.listed_ids(out), ["GPIT-001", "GPIT-002", "GPIT-003", "GPIT-005"])
        code, out, _ = self.run_cli("--json", "recall", "--origin", "global", "--role", "nobody")
        self.assertEqual(
            ([c["id"] for c in json.loads(out)["cards"]], json.loads(out)["role"]),
            (["GPIT-001", "GPIT-002", "GPIT-005"], "nobody"),
            "谁都没写的角色：只剩含 * 的卡",
        )

    def test_list_and_recall_output_is_readable(self):
        self.add("pitfall", "克隆后技能链接是断的", "--stage", "S3", "--keywords", "链接", "--body", BODY)
        out = self.ok("recall", "--stage", "S3", "--origin", "project")
        self.assertIn("召回 1 张（阶段 S3）", out)
        self.assertIn("PIT-001  坑卡  克隆后技能链接是断的", out)
        listed = self.ok("list", "--origin", "project")
        self.assertIn("共 1 张：坑卡 1", listed)
        self.assertIn("PIT-001  坑卡  生效  S3  克隆后技能链接是断的", listed)

    def test_read_commands_skip_unreadable_cards_and_report_them(self):
        self.add("pitfall", "好卡", "--keywords", "链接", "--body", BODY)
        (self.card_dir() / "broken.md").write_text("---\nid: PIT-002\n这不是键值对\n---\n", encoding="utf-8")
        code, out, err = self.run_cli("recall", "--query", "链接")
        self.assertEqual((code, "PIT-001" in out, "读不出的卡片，已跳过" in err), (0, True, True), "一张坏卡不挡其余结果")
        code, out, _ = self.run_cli("--json", "list")
        self.assertEqual(json.loads(out)["problems"][0].split("：")[0], "broken.md")

    # ───────────────────────── JSON ─────────────────────────

    def test_json_outputs(self):
        code, out, _ = self.run_cli("--json", "add", "--kind", "pitfall", "--title", "x", "--stage", "S3", "--body", BODY)
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual((data["id"], data["stage"], data["skeleton"]), ("PIT-001", ["S3"], False))

        code, out, _ = self.run_cli("recall", "--query", "x", "--origin", "project", "--json")
        self.assertEqual([c["id"] for c in json.loads(out)["cards"]], ["PIT-001"], "--json 放在子命令后面也可以")

        code, out, _ = self.run_cli("--json", "list", "--origin", "project")
        self.assertEqual(json.loads(out)["cards"][0]["id"], "PIT-001")
        code, out, _ = self.run_cli("--json", "show", "PIT-001")
        self.assertEqual(json.loads(out)["body"], BODY.strip("\n"))
        code, out, _ = self.run_cli("--json", "edit", "PIT-001", "--title", "y")
        self.assertEqual(json.loads(out)["changed"], ["标题"])

    # ───────────────────────── doctor ─────────────────────────

    def test_doctor_on_memory(self):
        self.assertEqual(self.memory_check()["status"], "ok", "没有卡片时通过")
        self.assertIn("还没有卡片", self.memory_check()["detail"])

        self.add("pitfall", "骨架没填")  # 正文还是模板
        self.assertEqual(self.memory_check()["status"], "warn")
        self.assertIn("正文还是模板", self.memory_check()["detail"])

        self.ok("edit", "PIT-001", "--body", BODY)
        check = self.memory_check()
        self.assertEqual((check["status"], check["detail"]), ("ok", "1 张卡片，生效 1（坑卡 1）"))

        self.add("pitfall", "另一张坑", "--body", BODY)
        self.ok("retire", "PIT-002")
        self.assertEqual(self.memory_check()["detail"], "2 张卡片，生效 1（坑卡 1）", "总数与生效数分开写，加得上")

        (self.card_dir() / "PIT-002.md").write_text("没有 front matter\n", encoding="utf-8")
        check = self.memory_check()
        self.assertEqual(check["status"], "fail", "读不出的卡判失败")
        self.assertIn("PIT-002.md", check["detail"])

    def test_doctor_flags_duplicate_ids_and_broken_supersede_links(self):
        self.add("decision", "旧决定", "--body", BODY)
        (self.card_dir() / "copy.md").write_bytes((self.card_dir() / "DEC-001.md").read_bytes())
        check = self.memory_check()
        self.assertEqual(check["status"], "fail")
        self.assertIn("编号重复", check["detail"])
        self.assertIn("文件名 copy.md 与编号 DEC-001 不一致", check["detail"])

        (self.card_dir() / "copy.md").unlink()
        path = self.card_dir() / "DEC-001.md"
        path.write_text(path.read_text(encoding="utf-8").replace("status: active", "status: superseded"), encoding="utf-8")
        self.assertIn("没有记下被谁取代", self.memory_check()["detail"])

    def test_doctor_warns_when_protocols_exceed_cap(self):
        for i in range(mem.PROTOCOL_CAP + 1):
            self.add("protocol", f"协议 {i}", "--body", BODY)
        check = self.memory_check()
        self.assertEqual(check["status"], "warn")
        self.assertIn(f"常驻协议 {mem.PROTOCOL_CAP + 1} 条，超过上限 {mem.PROTOCOL_CAP}", check["detail"])

    def test_pitfall_cap_warns_but_does_not_block(self):
        for i in range(mem.PITFALL_CAP):
            self.add("pitfall", f"坑卡 {i}", "--body", BODY)
        cards, _ = mem.load_cards(self.ws, strict=False, origin="project")
        self.assertFalse(
            [p for p in mem.validate(cards) if "坑卡" in p.message], f"{mem.PITFALL_CAP} 条是建议上限之内，不提醒"
        )
        self.assertEqual(self.memory_check()["status"], "ok")
        self.assertTrue(doctor_workspace(self.ws)["ok"])

        self.add("pitfall", f"坑卡 {mem.PITFALL_CAP}", "--body", BODY)
        cards, _ = mem.load_cards(self.ws, strict=False, origin="project")
        warns = [p for p in mem.validate(cards) if "坑卡" in p.message]
        self.assertEqual(len(warns), 1)
        self.assertEqual(warns[0].level, "warn", "软上限只提醒，不阻断提交")
        self.assertIn(f"生效坑卡 {mem.PITFALL_CAP + 1} 条，超过建议上限 {mem.PITFALL_CAP}", warns[0].message)

        check = self.memory_check()
        self.assertEqual(check["status"], "warn")
        self.assertIn("超过建议上限", check["detail"])
        self.assertTrue(doctor_workspace(self.ws)["ok"], "warn 不影响 doctor 的总体结论")

        rep = mem.review(self.ws)
        self.assertTrue(any("超过建议上限" in p for p in rep["problems"]), "memory review 的 problems 同样列出")
        self.assertIn("超过建议上限", self.ok("review"), "命令行整理清单也要看得到")

    # ───────────────────────── 整理：写之前查重 ─────────────────────────

    def test_add_refuses_likely_duplicates_unless_forced(self):
        self.add("pitfall", "克隆后技能链接是断的", "--keywords", "克隆, 链接", "--body", BODY)
        code, _, err = self.run_cli("add", "--kind", "pitfall", "--title", "克隆后技能链接是断的（复现）", "--body", BODY)
        self.assertEqual((code, "疑似与已有的卡重复" in err, "PIT-001" in err, "--force" in err), (1, True, True, True))
        self.assertFalse((self.card_dir() / "PIT-002.md").exists(), "疑似重复时不写入")
        self.assertEqual(self.add("pitfall", "克隆后技能链接是断的（复现）", "--body", BODY, "--force"), "PIT-002")

    def test_add_flags_shared_keywords_and_global_cards(self):
        self.add("pitfall", "审阅时过期数据混入", "--keywords", "年份, 报价, 成本", "--body", BODY)
        code, _, err = self.run_cli(
            "add", "--kind", "pitfall", "--title", "完全不同的标题", "--keywords", "年份, 报价, 财报", "--body", BODY
        )
        self.assertEqual((code, "共用触发词 2 个" in err), (1, True), "共用两个以上触发词且重合度过半，视为疑似重复")

        code, _, err = self.run_cli("add", "--kind", "pitfall", "--title", "异步子任务超时或状态滞后不等于未送达", "--body", BODY)
        self.assertEqual((code, "GPIT-001" in err), (1, True), "通用卡片也参与查重")

    def test_duplicate_check_ignores_retired_cards_and_short_title_neighbours(self):
        self.add("pitfall", "克隆后技能链接是断的", "--body", BODY)
        self.ok("retire", "PIT-001")
        self.assertEqual(self.add("pitfall", "克隆后技能链接是断的", "--body", BODY), "PIT-002", "已退役的卡是历史，不挡新卡")
        for i in range(3):
            self.add("pitfall", f"检查 {i}", "--body", BODY)
        self.assertEqual(self.add("pitfall", "检查 3", "--body", BODY), "PIT-006", "短标题只认完全相同，差一个字不算重复")
        self.assertEqual(self.add("pitfall", "x", "--body", BODY), "PIT-007", "单个字母落在别的标题里（如 POSIX）不算重复")

    def test_supersedes_is_not_treated_as_duplicate(self):
        self.add("decision", "推送套件分支前先经用户确认", "--body", BODY)
        self.assertEqual(self.add("decision", "推送套件分支前先经用户确认", "--supersedes", "DEC-001", "--body", BODY), "DEC-002")

    # ───────────────────────── 整理：命中记录 ─────────────────────────

    def test_recall_records_one_hit_per_card_per_day(self):
        self.add("pitfall", "克隆后技能链接是断的", "--keywords", "链接", "--body", BODY)
        usage = self.card_dir() / mem.USAGE_FILE
        mem.recall(self.ws, query=["链接"], origin="project")
        mem.recall(self.ws, query=["链接"], origin="project")
        mem.recall(self.ws, stage="S3", origin="project")  # 不带关键词的罗列不算命中
        today = date.today().isoformat()
        self.assertEqual(mem.load_usage(self.ws), {"PIT-001": {"days": 1, "first": today, "last": today}})
        self.assertEqual(len(usage.read_text(encoding="utf-8").splitlines()), 1, "同一天同一张卡只记一次，文件不因反复召回而疯长")

        mem.recall(self.ws, query=["链接"], origin="project", record=False)
        self.assertEqual(len(usage.read_text(encoding="utf-8").splitlines()), 1, "record 为假时不记")

    def test_recall_no_record_flag_and_usage_file_is_tracked(self):
        self.add("pitfall", "克隆后技能链接是断的", "--keywords", "链接", "--body", BODY)
        self.ok("recall", "--query", "链接", "--origin", "project", "--no-record")
        self.assertFalse((self.card_dir() / mem.USAGE_FILE).exists())
        self.ok("recall", "--query", "链接", "--origin", "project")
        res = subprocess.run(["git", "-C", str(self.ws), "check-ignore", "-q", f".lwk/memory/{mem.USAGE_FILE}"])
        self.assertNotEqual(res.returncode, 0, "命中记录是用的证据，要入库")

    def test_load_usage_skips_broken_lines(self):
        self.add("pitfall", "克隆后技能链接是断的", "--keywords", "链接", "--body", BODY)
        self.add_usage("PIT-001", date.today().isoformat())
        with (self.card_dir() / mem.USAGE_FILE).open("a", encoding="utf-8") as f:
            f.write("不是 JSON 的一行\n" + json.dumps({"id": "PIT-001"}) + "\n")
        self.assertEqual(mem.load_usage(self.ws)["PIT-001"]["days"], 1, "坏行与缺日期的行跳过，不挡住整理")

    def test_load_usage_counts_days_not_lines(self):
        today = date.today().isoformat()
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        self.add_usage("PIT-001", yesterday, yesterday, yesterday, today, today)  # 并发追加或 git 合并出的重复行
        self.add_usage("PIT-002", today, yesterday)
        self.assertEqual(
            mem.load_usage(self.ws),
            {
                "PIT-001": {"days": 2, "first": yesterday, "last": today},
                "PIT-002": {"days": 2, "first": yesterday, "last": today},
            },
        )

    def test_same_day_duplicates_do_not_make_a_card_harden(self):
        today = date.today().isoformat()
        self.add("pitfall", "只用过一天的坑", "--keywords", "高频", "--body", BODY)
        self.add_usage("PIT-001", today, today, today, today)
        self.assertEqual(mem.review(self.ws)["harden"], [], "天数按不同的日子算，重复行凑不够 HARDEN_DAYS")

    def test_record_hits_tolerates_lines_that_are_not_objects(self):
        self.add("pitfall", "克隆后技能链接是断的", "--keywords", "链接", "--body", BODY)
        usage = self.card_dir() / mem.USAGE_FILE
        usage.parent.mkdir(parents=True, exist_ok=True)
        usage.write_text('123\n[1]\n"文本"\n{"id": ["PIT-001"], "date": "2026-01-01"}\n', encoding="utf-8")
        mem.recall(self.ws, query=["链接"], origin="project")
        self.assertEqual(mem.load_usage(self.ws)["PIT-001"]["days"], 1, "合法 JSON 但不是对象的行不当命中记录，也不挡住记录")

    # ───────────────────────── 整理：review ─────────────────────────

    def set_dates(self, card_id: str, day: str) -> None:
        card = mem.read_card(self.card_dir() / f"{card_id}.md")
        card.created = card.updated = day
        mem.write_card(card)

    def add_usage(self, card_id: str, *days: str) -> None:
        path = self.card_dir() / mem.USAGE_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as f:
            for day in days:
                f.write(json.dumps({"date": day, "id": card_id, "stage": "", "query": ["x"]}, ensure_ascii=False) + "\n")

    def test_review_lists_what_needs_attention(self):
        today = date.today()
        ago = [(today - timedelta(days=n)).isoformat() for n in (90, 30, 20, 10)]
        self.add("pitfall", "从没人用上的旧坑", "--stage", "S1", "--body", BODY)  # 长期没命中
        self.add("pitfall", "最近还在用的旧坑", "--stage", "S2", "--keywords", "常用", "--body", BODY)  # 旧但最近用过
        self.add("pitfall", "在三个日子被命中的坑", "--keywords", "高频", "--body", BODY)  # 可转硬检查，且没填阶段
        self.add("decision", "一个决定", "--body", BODY)
        self.add("decision", "一个决定", "--body", BODY, "--force")  # 疑似重复的一对
        self.add("protocol", "常驻协议也会变旧", "--body", BODY)
        for card_id in ("PIT-001", "PIT-002", "PRO-001"):
            self.set_dates(card_id, ago[0])
        self.add_usage("PIT-002", today.isoformat())
        self.add_usage("PIT-003", *ago[1:])

        rep = mem.review(self.ws)
        self.assertEqual([c["id"] for c in rep["stale"]], ["PIT-001"], "最近用过的坑卡不算；常驻协议与决策不拿命中衡量")
        self.assertEqual(rep["stale"][0]["age_days"], 90)
        self.assertEqual([(c["id"], c["hit_days"]) for c in rep["harden"]], [("PIT-003", 3)])
        self.assertEqual([(d["a"], d["b"]) for d in rep["duplicates"]], [("DEC-001", "DEC-002")])
        self.assertEqual([c["id"] for c in rep["unscoped"]], ["PIT-003"])
        self.assertEqual(
            rep["counts"],
            {"active": 6, "protocol": 1, "pitfall": 3, "decision": 2, "superseded": 0, "retired": 0, "global": 8},
        )
        self.assertEqual(rep["global_unused"], [f"GPIT-00{i}" for i in range(1, 9)])

        out = self.ok("review")
        self.assertIn("生效 6 张（常驻协议 1、坑卡 3、决策 2）", out)
        self.assertIn("DEC-001「一个决定」 ↔ DEC-002「一个决定」", out)
        self.assertIn("PIT-001「从没人用上的旧坑」  生效 90 天，从未命中", out)
        self.assertIn("PIT-003「在三个日子被命中的坑」  命中 3 天", out)
        self.assertIn("没填阶段", out)
        self.assertIn("通用卡 8 张在本工作区从未被召回", out)

    def test_review_counts_retired_and_superseded_and_reports_doctor_problems(self):
        self.add("decision", "旧决定", "--body", BODY)
        self.add("decision", "新决定", "--supersedes", "DEC-001", "--body", BODY)
        self.add("pitfall", "一个坑", "--body", BODY)
        self.ok("retire", "PIT-001", "--taken-over-by", "doctor 的 kit:remote 检查")
        (self.card_dir() / "broken.md").write_text("没有 front matter\n", encoding="utf-8")
        rep = mem.review(self.ws)
        self.assertEqual((rep["counts"]["active"], rep["counts"]["superseded"], rep["counts"]["retired"]), (1, 1, 1))
        self.assertTrue(any("broken.md" in p for p in rep["problems"]), "doctor 判失败的问题也列进来，一个地方看全")
        self.assertEqual(rep["unscoped"], [], "已退役的卡不再算没填阶段")

    def test_review_when_nothing_needs_attention(self):
        self.add("pitfall", "一个填好了阶段的坑", "--stage", "S1", "--body", BODY)
        self.assertIn("没有该处理的", self.ok("review"))

    # ───────────────────────── 整理：退役时写明由谁接管 ─────────────────────────

    def test_retire_records_what_took_over(self):
        self.add("pitfall", "一个坑", "--body", BODY)
        out = self.ok("retire", "PIT-001", "--taken-over-by", "doctor 的 kit:remote 检查")
        self.assertIn("已退役 PIT-001", out)
        card = mem.read_card(self.card_dir() / "PIT-001.md")
        self.assertEqual(card.taken_over_by, "doctor 的 kit:remote 检查")
        self.assertIn(f"## 接管\n\n由 doctor 的 kit:remote 检查 接管（{date.today().isoformat()}）", card.body)
        self.assertIn("taken_over_by: doctor 的 kit:remote 检查", (self.card_dir() / "PIT-001.md").read_text(encoding="utf-8"))
        self.assertIn("PIT-001", self.ok("show", "PIT-001"), "退役的卡仍能查到：它解释了为什么有那条检查")

    def test_taken_over_by_is_only_for_retired_cards(self):
        self.add("pitfall", "一个坑", "--body", BODY)
        card = mem.read_card(self.card_dir() / "PIT-001.md")
        with self.assertRaises(mem.CardError):
            mem.update_card(card, taken_over_by="某条检查")
        self.assertEqual(card.taken_over_by, "")

    # ───────────────────────── 其他 ─────────────────────────

    def test_memory_refuses_other_versions_of_workspace(self):
        old = self.base / "旧工作区"
        (old / ".lwk").mkdir(parents=True)
        (old / ".lwk" / "config.json").write_text('{"schemaVersion": 1}', encoding="utf-8")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            code = cli.main(["--workspace", str(old), "memory", "add", "--kind", "pitfall", "--title", "x"])
        self.assertEqual(code, 1)
        self.assertFalse((old / ".lwk" / "memory").exists(), "拒绝时不建目录")

    def test_memory_cards_are_not_ignored(self):
        self.add("pitfall", "x", "--body", BODY)
        res = subprocess.run(["git", "-C", str(self.ws), "check-ignore", "-q", ".lwk/memory/PIT-001.md"])
        self.assertNotEqual(res.returncode, 0, "记忆卡要入库，不能被忽略")

    def test_global_cards_migrated_from_v1_are_valid(self):
        cards, problems = mem.load_cards(self.ws, origin="global")
        self.assertEqual(problems, [])
        self.assertEqual([c.id for c in cards], [f"GPIT-00{i}" for i in range(1, 9)], "8 条通用坑全部迁成卡片")
        for c in cards:
            self.assertEqual((c.kind, c.status, c.origin), ("pitfall", "active", "global"))
            self.assertTrue(c.keywords, f"{c.id} 的触发词没有迁过来")
            self.assertTrue(c.title and "## 现象" in c.body and "## 做法" in c.body, c.id)
            self.assertEqual(mem.render_card(c).encode("utf-8"), c.path.read_bytes(), f"{c.id} 读回再写出应逐字节一致")
        self.assertFalse((KIT_ROOT / "memory" / "global_pitfalls.jsonl").exists(), "v1 格式的真源已由卡片取代")
        self.assertNotIn("lwk status", cards[5].body, "点名 v1 命令的说法已换成 v2 的")

    # ───────────────────────── 写入：临时文件 ─────────────────────────

    def leftovers(self) -> list:
        return [p.name for p in self.card_dir().iterdir() if p.name != "PIT-001.md"]

    def test_temp_file_name_has_pid_and_random_suffix(self):
        target = self.card_dir() / "PIT-001.md"
        names = []
        real_replace = files.replace_with_retry

        def record(src: Path, dst: Path) -> None:
            names.append(src.name)
            real_replace(src, dst)

        ids = [uuid.UUID("abcdef0123456789abcdef0123456789"), uuid.UUID("fedcba9876543210fedcba9876543210")]
        with patch.object(files, "replace_with_retry", record), patch.object(files.uuid, "uuid4", side_effect=ids):
            self.assertTrue(files.write_text(target, "第一版"))
            self.assertTrue(files.write_text(target, "第二版"))
        self.assertEqual(names, [f"PIT-001.md.{os.getpid()}.abcdef.lwktmp", f"PIT-001.md.{os.getpid()}.fedcba.lwktmp"])
        self.assertEqual(target.read_text(encoding="utf-8"), "第二版")
        self.assertEqual(self.leftovers(), [])

    def test_failed_write_leaves_no_temp_file(self):
        target = self.card_dir() / "PIT-001.md"
        files.write_text(target, "原来的内容")
        for boom in (PermissionError("目标被占用"), KeyboardInterrupt()):
            with self.subTest(boom=type(boom).__name__), patch.object(files, "replace_with_retry", side_effect=boom):
                with self.assertRaises(type(boom)):
                    files.write_text(target, "新内容")
            self.assertEqual(self.leftovers(), [], "写失败时不留临时文件")
            self.assertEqual(target.read_text(encoding="utf-8"), "原来的内容", "写失败时原文件不动")

    def test_concurrent_writers_do_not_trample_each_other(self):
        target = self.card_dir() / "PIT-001.md"
        payloads = [f"第 {i} 版。".encode("utf-8") * 200 for i in range(6)]
        errors = []

        def worker(data: bytes) -> None:
            try:
                for _ in range(10):
                    files.write_bytes(target, data)
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))

        with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
            list(pool.map(worker, payloads))
        self.assertEqual(errors, [], "多个 worker 同时写同一个文件不该报错")
        self.assertIn(target.read_bytes(), payloads, "最终内容是某一版的完整内容，不是两版拼起来的半成品")
        self.assertEqual(self.leftovers(), [])


if __name__ == "__main__":
    unittest.main()
