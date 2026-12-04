"""项目记忆的行为测试：卡片的增、列、看、改、退役与召回，doctor 对卡片的核对，通用坑库迁移后的可读性。

全部在临时目录里建工作区，不触碰真实仓库；只有通用卡片那项读套件仓库自带的 memory/cards/。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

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
        self.assertEqual([r["id"] for r in rows], ["PIT-001"], "给了关键词：只留命中的")
        self.assertEqual(rows[0]["reasons"], ["适用阶段 S3", "触发词：链接"])

        rows = mem.recall(self.ws, query=["子模块"], origin="project")
        self.assertEqual([r["id"] for r in rows], ["PIT-001", "DEC-001"], "触发词命中排在标题命中前面")
        self.assertEqual(rows[1]["reasons"], ["标题：子模块"])

    def test_recall_includes_global_cards_and_says_why(self):
        out = self.ok("recall", "--query", "轮询")
        self.assertIn("GPIT-001  坑卡（通用）", out)
        self.assertIn("触发词：轮询", out, "要说明为什么召回这张卡")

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
        self.assertEqual((check["status"], check["detail"]), ("ok", "1 张卡片（坑卡 1）"))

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


if __name__ == "__main__":
    unittest.main()
