"""派单与验收引擎的行为测试：包的创建与输入冻结、激活、pkg check 的五项核查、状态机与候选池裁定、看板。

全部在临时目录里建 git 工作区，不触碰真实仓库。
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT))

from lwk import cli, hooks, pkg  # noqa: E402
from lwk.memory import CardError, PITFALL_CAP, add_card, read_card  # noqa: E402
from lwk.pkg import PkgError, RECEIPT_SECTIONS  # noqa: E402

GIT_IDENTITY = ("-c", "user.name=lwk-test", "-c", "user.email=lwk-test@example.invalid")
PKG = "pkg-t1"
GLOBS = "doc/**,任务/*.md"
import re


def set_section(text: str, heading: str, content: str) -> str:
    """整节重写：从标题后的空行起，到下一个标题或文末。可重复调用。"""
    pattern = re.compile(rf"({re.escape(heading)}\n\n).*?(?=\n\n## |\Z)", re.S)
    return pattern.sub(lambda m: m.group(1) + content, text)


def git_in(cwd: Path, *args: str, extra: tuple = ()) -> str:
    res = subprocess.run(
        ["git", *GIT_IDENTITY, *extra, *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return res.stdout


class PkgTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lwk_pkg_")
        self.ws = Path(self._tmp.name) / "工作区"
        (self.ws / ".lwk").mkdir(parents=True)
        (self.ws / ".lwk" / "config.json").write_text(
            json.dumps({"schemaVersion": 2, "workspace": "演示", "profile": "generic"}), encoding="utf-8"
        )
        git_in(self.ws, "init", "-b", "main")
        self.write("doc/a.md", "# 文档\n")
        self.write("src/a.py", "print(1)\n")
        add_card(self.ws, kind="protocol", title="推送前先经用户确认", body="## 要求\n\n报给用户，同意后再推。\n")
        git_in(self.ws, "add", "-A")
        git_in(self.ws, "commit", "-q", "-m", "init")  # 记忆卡先入库：之后包的改动判定不再受它干扰

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel: str, text: str) -> Path:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def create(self, pkg_id: str = PKG, **kw) -> dict:
        kwargs = dict(tier="M", role="builder", goal="写文档", allow=GLOBS.split(","))
        kwargs.update(kw)
        return pkg.create_pkg(self.ws, pkg_id=pkg_id, **kwargs)

    def fill_receipt(self, pkg_id: str = PKG, *, memory_line: str = "", candidates: tuple = ()) -> Path:
        """把回执填成能过核查的样子；注入记忆的落实行与候选条目按需给。可重复调用（整节重写）。"""
        path = self.ws / ".lwk" / "records" / pkg_id / "receipt.md"
        text = path.read_text(encoding="utf-8")
        meta = pkg.load_meta(self.ws, pkg_id)
        if not memory_line:
            memory_line = "、".join(
                f"{cid} 落实到 doc/a.md 的说明段" for cid in (meta.get("injectedMemoryIds") or [])
            ) or "（本包没有注入记忆）"
        items = "\n".join(f"- {c}" for c in candidates) or "（无）"
        for section in RECEIPT_SECTIONS:
            if section.startswith("## 三"):
                content = memory_line
            elif section.startswith("## 五"):
                content = items
            else:
                content = "已如实填写"
            text = set_section(text, section, content)
        path.write_text(text, encoding="utf-8")
        return path

    def ok(self, *args: str) -> str:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--workspace", str(self.ws), *args])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        return out.getvalue()

    # ───────────────────────── 创建与派发 ─────────────────────────

    def test_create_freezes_inputs_and_renders_dispatch(self):
        meta = self.create(inputs=("doc/a.md",))
        self.assertEqual(meta["status"], "dispatched")
        self.assertEqual(meta["baseCommit"], git_in(self.ws, "rev-parse", "HEAD").strip())
        self.assertEqual(list(meta["inputs"]), ["doc/a.md"])
        self.assertTrue(meta["inputs"]["doc/a.md"])
        self.assertIn("PRO-001", meta["injectedMemoryIds"], "生效中的常驻协议必被注入")
        dispatch = (self.ws / ".lwk" / "records" / PKG / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("写文档", dispatch)
        self.assertIn("doc/**", dispatch)
        self.assertIn("PRO-001 推送前先经用户确认", dispatch, "注入记忆的全文随派发卡带出去")
        self.assertIn("盲审", dispatch, "带当前宿主的派单提示")
        receipt = (self.ws / ".lwk" / "records" / PKG / "receipt.md").read_text(encoding="utf-8")
        for section in RECEIPT_SECTIONS:
            self.assertIn(section, receipt)
        git_in(self.ws, "add", "-A")
        git_in(self.ws, "commit", "-q", "-m", "pkg: 创建任务包")
        st = self.ok("status")
        self.assertIn("派单包：共 1（已派发 1）", st)

    def test_create_recalls_by_stage_query_and_role(self):
        add_card(self.ws, kind="pitfall", title="阶段二的坑", stages=("S2",), keywords=("链接",), body="## 现象\n\nx\n")
        card = add_card(self.ws, kind="pitfall", title="给 builder 的坑", body="## 现象\n\ny\n")
        card.extra["roles"] = "builder"
        card.updated = ""
        from lwk.memory import write_card

        write_card(card)
        meta = self.create(stage="S2")
        self.assertIn("PIT-001", meta["injectedMemoryIds"])
        self.assertIn("PIT-002", meta["injectedMemoryIds"], "没写 roles 的卡对所有角色适用")
        self.assertNotIn("GPIT-006", meta["injectedMemoryIds"], "只给 lead 的通用卡不注入 builder 的包")
        meta2 = self.create(
            "pkg-t2", tier="S", role="challenger", goal="复核", allow=["doc/**"], stage="S2",
            executor="另一家引擎", review_mode="cross_engine",
        )
        self.assertIn("PIT-001", meta2["injectedMemoryIds"])
        self.assertNotIn("PIT-002", meta2["injectedMemoryIds"], "写了 roles 的卡只召回给对应角色")

    def test_create_validations(self):
        for kwargs, message in (
            (dict(pkg_id="1bad"), "包编号"),
            (dict(tier="XL"), "体量"),
            (dict(role="  "), "角色"),
            (dict(goal=""), "目标"),
            (dict(allow=[" "]), "写入范围"),
        ):
            with self.subTest(**kwargs):
                with self.assertRaises(PkgError) as ctx:
                    self.create(**kwargs)
                self.assertIn(message, str(ctx.exception))
        self.create()
        with self.assertRaises(PkgError):
            self.create()  # 编号已存在
        with self.assertRaises(PkgError) as ctx:
            self.create(inputs=("../outside.md",))
        self.assertIn("不在工作区内", str(ctx.exception))
        with self.assertRaises(PkgError):
            self.create(inputs=("missing.md",))

    # ───────────────────────── 激活 ─────────────────────────

    def test_activate_and_clear(self):
        self.create()
        self.assertEqual(pkg.activate(self.ws, PKG), f"已激活 {PKG}（worker 会话以环境变量 LWK_ACTIVE_PKG={PKG} 认领）")
        self.assertEqual(hooks.active_pkg_id(self.ws), PKG)
        with self.assertRaises(PkgError):
            pkg.activate(self.ws, "no-such")
        self.assertIn("已清除", pkg.activate(self.ws, None, clear=True))
        self.assertIn("本来就没有", pkg.activate(self.ws, None, clear=True))
        self.assertEqual(hooks.active_pkg_id(self.ws), "")
        self.create("pkg-t2", tier="S", role="builder", goal="x", allow=["doc/**"])
        pkg.activate(self.ws, "pkg-t2")
        self.assertIn("pkg-t2", pkg.activate(self.ws, None))
    # ───────────────────────── pkg check ① 越界 ─────────────────────────

    def test_check_blocks_out_of_globs(self):
        self.create()
        self.write("src/b.py", "print(2)\n")  # 白名单外的新增
        rep = pkg.check_pkg(self.ws, PKG)
        self.assertFalse(rep["ok"])
        changes = next(c for c in rep["checks"] if c["name"] == "changes")
        self.assertEqual(changes["status"], "fail")
        self.assertIn("src/b.py", changes["detail"])

        self.write("文档/说明.md", "x\n")  # 中文路径、反斜杠风格写入同样拦（git 报告的是 POSIX 相对路径）
        rep = pkg.check_pkg(self.ws, PKG)
        self.assertIn("文档/说明.md", next(c for c in rep["checks"] if c["name"] == "changes")["detail"])
        meta = pkg.load_meta(self.ws, PKG)
        self.assertEqual(meta["status"], "dispatched", "核查不过不转 checked")

    def test_check_allows_in_globs_and_package_files(self):
        self.create()
        self.write("doc/a.md", "# 改过的文档\n")  # 白名单内的修改
        self.write("任务/安排.md", "x\n")  # 中文目录的白名单
        self.fill_receipt()  # 回执写在包目录里，不必列入白名单
        rep = pkg.check_pkg(self.ws, PKG)
        self.assertTrue(rep["ok"], [c["detail"] for c in rep["checks"] if c["status"] != "ok"])
        meta = pkg.load_meta(self.ws, PKG)
        self.assertEqual(meta["status"], "checked")

    def test_check_ignores_runtime_and_detects_rename(self):
        self.create()
        self.write("src/b.py", "print(2)\n")  # 白名单外的新增
        self.write(".lwk/cache/junk.json", "{}")  # 运行态不参与越界判定
        rep = pkg.check_pkg(self.ws, PKG)
        changes = next(c for c in rep["checks"] if c["name"] == "changes")
        self.assertEqual(changes["status"], "fail", "白名单外的新增仍要拦")
        self.assertIn("src/b.py", changes["detail"])
        self.assertNotIn("junk.json", changes["detail"])

        git_in(self.ws, "add", "-A")
        git_in(self.ws, "commit", "-q", "-m", "worker 中途提交")
        git_in(self.ws, "mv", "src/a.py", "src/z.py")  # 白名单外的改名：新旧路径都要拦，防“改名挪进白名单”逃逸
        rep = pkg.check_pkg(self.ws, PKG)
        detail = next(c for c in rep["checks"] if c["name"] == "changes")["detail"]
        self.assertIn("src/z.py", detail)
        self.assertIn("src/a.py", detail, "改名的原路径也要算改动")
        self.create("pkg-t2", tier="S", role="builder", goal="x", allow=["doc/**"])
        git_in(self.ws, "mv", "src/z.py", "src/w.py")  # z 从未提交，改动只剩 w（新路径）与 a（原路径）
        rep = pkg.check_pkg(self.ws, "pkg-t2")
        changes = next(c for c in rep["checks"] if c["name"] == "changes")
        self.assertEqual(changes["status"], "fail")
        self.assertIn("src/w.py", changes["detail"], "基准之后的提交也算改动")
        self.assertIn("src/a.py", changes["detail"])

    def test_check_counts_deletions(self):
        """删除也是改动：删白名单外的文件照拦（提交之后仍然算），删白名单内的放行。"""

        def changes() -> dict:
            return next(c for c in pkg.check_pkg(self.ws, PKG)["checks"] if c["name"] == "changes")

        self.create()
        (self.ws / "doc/a.md").unlink()  # 白名单内的删除
        self.assertEqual(changes()["status"], "ok")
        (self.ws / "src/a.py").unlink()  # 白名单外的删除
        self.assertEqual(changes()["status"], "fail")
        self.assertIn("src/a.py", changes()["detail"])
        git_in(self.ws, "commit", "-q", "-am", "删除后提交")
        self.assertIn("src/a.py", changes()["detail"], "提交之后仍是基准以来的改动")

    def test_check_fails_closed_when_git_fails(self):
        """读不到 git 状态不能当成“没有越界”：这里不是仓库，或基准提交解析不了，都判失败。"""
        self.create()
        meta = pkg.load_meta(self.ws, PKG)
        meta["baseCommit"] = "0" * 40
        pkg.save_meta(self.ws, PKG, meta, "模拟基准提交丢失")
        changes = next(c for c in pkg.check_pkg(self.ws, PKG)["checks"] if c["name"] == "changes")
        self.assertEqual(changes["status"], "fail")
        self.assertIn("无法核对改动", changes["detail"])

        plain = Path(self._tmp.name) / "不是仓库"
        (plain / ".lwk").mkdir(parents=True)
        status, detail = pkg._check_changes(plain, {"id": PKG, "allowedWriteGlobs": ["doc/**"], "baseCommit": ""})
        self.assertEqual(status, "fail")
        self.assertIn("不是 git 仓库", detail)

    def test_check_catches_committed_rename(self):
        """基准之后提交的改名：原路径也要算改动。git diff 默认开着改名检测、只列新路径，
        不关掉它，“白名单外改名挪进白名单再提交”就查不出来。"""
        self.create()
        git_in(self.ws, "mv", "src/a.py", "doc/a.py")
        git_in(self.ws, "commit", "-q", "-m", "改名后提交")
        rep = pkg.check_pkg(self.ws, PKG)
        changes = next(c for c in rep["checks"] if c["name"] == "changes")
        self.assertEqual(changes["status"], "fail")
        self.assertIn("src/a.py", changes["detail"])

    def test_check_looks_inside_submodules(self):
        """子模块条目按子模块内部的文件判定：白名单 lwk_v2/lwk/** 管的是里面的文件，不是那一行指针。"""
        inner = Path(self._tmp.name) / "inner"
        (inner / "lwk").mkdir(parents=True)
        (inner / "lwk" / "a.py").write_text("print(1)\n", encoding="utf-8")
        (inner / "README.md").write_text("# inner\n", encoding="utf-8")
        (inner / "notes.md").write_text("# notes\n", encoding="utf-8")
        git_in(inner, "init", "-b", "main")
        git_in(inner, "add", "-A")
        git_in(inner, "commit", "-q", "-m", "init")
        git_in(self.ws, "submodule", "add", str(inner), "lwk_v2", extra=("-c", "protocol.file.allow=always"))
        git_in(self.ws, "commit", "-q", "-m", "挂子模块")
        self.create(allow=["lwk_v2/lwk/**"])

        def changes(pkg_id: str = PKG) -> dict:
            return next(c for c in pkg.check_pkg(self.ws, pkg_id)["checks"] if c["name"] == "changes")

        (self.ws / "lwk_v2" / "lwk" / "a.py").write_text("print(2)\n", encoding="utf-8")  # 子模块里未提交，白名单内
        self.assertEqual(changes()["status"], "ok", changes()["detail"])
        (self.ws / "lwk_v2" / "README.md").write_text("# changed\n", encoding="utf-8")  # 子模块里白名单外的文件
        self.assertEqual(changes()["status"], "fail")
        self.assertIn("lwk_v2/README.md", changes()["detail"])
        # 一处未提交的已跟踪文件只算一处：status 与 diff 两路合并时去重，计数与清单不把同一项报两遍
        detail = changes()["detail"]
        self.assertTrue(detail.startswith("1 处改动越界"), detail)
        self.assertEqual(detail.count("lwk_v2/README.md"), 1, detail)
        git_in(self.ws / "lwk_v2", "commit", "-q", "-am", "子模块里提交")  # 指针移动：已提交的改动同样按内部文件判定
        self.create("pkg-t2", tier="S", role="builder", goal="x", allow=["lwk_v2/lwk/**"])
        self.assertIn("lwk_v2/README.md", changes("pkg-t2")["detail"])
        self.assertNotIn("lwk_v2/lwk/a.py", changes("pkg-t2")["detail"])

        # git 配置把子模块藏起来（submodule.<名>.ignore、diff.ignoreSubmodules）也不行
        git_in(self.ws, "config", "submodule.lwk_v2.ignore", "all")
        git_in(self.ws, "config", "diff.ignoreSubmodules", "all")
        self.assertIn("lwk_v2/README.md", changes("pkg-t2")["detail"], "配置隐藏子模块时仍按内部文件判定")

        # 子模块里已提交的改名：基准时就有的文件被挪进白名单，原路径照样拦
        git_in(self.ws / "lwk_v2", "mv", "notes.md", "lwk/notes.md")
        git_in(self.ws / "lwk_v2", "commit", "-q", "-m", "子模块里改名")
        detail = changes("pkg-t2")["detail"]
        self.assertIn("lwk_v2/notes.md", detail)
        self.assertNotIn("lwk_v2/lwk/notes.md", detail)

    def test_check_exemptions_are_tight(self):
        """中期评审裁定：只豁免当前包目录、候选池与运行态；记忆卡与别的包都要在白名单内。"""
        self.create()
        self.fill_receipt()
        self.write(".lwk/memory/PIT-099.md", "---\nid: PIT-099\nkind: pitfall\ntitle: x\n---\n\n干活时写了张卡\n")
        self.write(".lwk/records/other-pkg/meta.json", "{}")
        rep = pkg.check_pkg(self.ws, PKG)
        detail = next(c for c in rep["checks"] if c["name"] == "changes")["detail"]
        self.assertIn(".lwk/memory/PIT-099.md", detail, "记忆卡不再默认豁免")
        self.assertIn(".lwk/records/other-pkg/meta.json", detail, "别的包目录不再默认豁免")
        self.assertNotIn(".lwk/records/pkg-t1", detail, "当前包自己的目录仍豁免")

        git_in(self.ws, "add", "-A")
        git_in(self.ws, "commit", "-q", "-m", "存档后再验白名单放行")
        self.create("pkg-m", tier="S", role="builder", goal="x", allow=["doc/**", ".lwk/memory/**"])
        self.fill_receipt("pkg-m")
        self.write(".lwk/memory/PIT-098.md", "---\nid: PIT-098\nkind: pitfall\ntitle: y\n---\n\n按白名单写卡\n")
        rep = pkg.check_pkg(self.ws, "pkg-m")
        self.assertTrue(rep["ok"], [c["detail"] for c in rep["checks"] if c["status"] != "ok"])

    # ───────────────────────── pkg check ②③④ 回执、记忆、盲审 ─────────────────────────

    def test_check_rejects_template_and_missing_receipt(self):
        self.create()
        rep = pkg.check_pkg(self.ws, PKG)
        receipt = next(c for c in rep["checks"] if c["name"] == "receipt")
        self.assertEqual(receipt["status"], "fail")
        self.assertIn("占位模板", receipt["detail"])
        (self.ws / ".lwk" / "records" / PKG / "receipt.md").unlink()
        rep = pkg.check_pkg(self.ws, PKG)
        self.assertIn("回执不存在", next(c for c in rep["checks"] if c["name"] == "receipt")["detail"])
        path = self.write(".lwk/records/pkg-t1/receipt.md", "只有一句话\n")
        rep = pkg.check_pkg(self.ws, PKG)
        self.assertIn("缺少必填小节", next(c for c in rep["checks"] if c["name"] == "receipt")["detail"])
        path.unlink()

    def test_dispatch_guide_follows_configured_harness(self):
        """派发卡的宿主提示先看配置的 harnesses，配置没记再探测文件系统。

        minimal + antigravity 没开 hook 时文件系统里没有宿主痕迹（无 .agents/hooks.json），
        只探测会把派发卡退回通用提示。
        """
        self.create()
        dispatch = (self.ws / ".lwk" / "records" / PKG / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("在通用环境里派单", dispatch, "裸配置（未记 harnesses，文件系统里也没宿主）退回通用提示")

        cfg = json.loads((self.ws / ".lwk" / "config.json").read_text(encoding="utf-8"))
        cfg["harnesses"] = ["antigravity"]
        (self.ws / ".lwk" / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.create("pkg-a", tier="S", role="builder", goal="x", allow=["doc/**"])
        dispatch = (self.ws / ".lwk" / "records" / "pkg-a" / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("在 Antigravity 里派单", dispatch, "配置记了 antigravity 就按它，哪怕 hook 未启用")
        self.assertIn("invoke_subagent", dispatch)

    def test_dispatch_lists_memory_in_injected_order(self):
        """注入的记忆全文按 injectedMemoryIds 的顺序输出（常驻协议在最前），不按编号字母序。"""
        add_card(self.ws, kind="pitfall", title="乙坑", keywords=("链接",), body="## 现象\n\n乙\n")
        add_card(self.ws, kind="pitfall", title="丙坑", keywords=("提交",), body="## 现象\n\n丙\n")
        meta = self.create(query=["链接", "提交"])
        ids = meta["injectedMemoryIds"]
        self.assertEqual(ids[0], "PRO-001", "常驻协议必被注入且置顶")
        self.assertGreaterEqual(len(ids), 3, "两条关键词命中的坑卡都被注入")
        dispatch = (self.ws / ".lwk" / "records" / PKG / "dispatch.md").read_text(encoding="utf-8")
        section = dispatch.split("## 注入的记忆全文", 1)[1].split("## 当前宿主的派单提示", 1)[0]
        positions = [section.index(f"### {cid} ") for cid in ids]
        self.assertEqual(positions, sorted(positions), "全文小节与注入顺序一致")

    def test_check_memory_verification(self):
        self.create()
        meta = pkg.load_meta(self.ws, PKG)
        ids = meta["injectedMemoryIds"]
        others = "\n".join(f"{cid} 落实到 doc/a.md 的说明段" for cid in ids if cid != "PRO-001")

        self.fill_receipt(memory_line="（本包没有注入记忆）")
        rep = pkg.check_pkg(self.ws, PKG)
        memory = next(c for c in rep["checks"] if c["name"] == "memory")
        self.assertEqual(memory["status"], "fail")
        self.assertIn("没有在回执里逐条落实", memory["detail"])
        self.assertIn("PRO-001", memory["detail"])

        self.fill_receipt(memory_line=(others + "\n" if others else "") + "PRO-001 已阅读，已遵守")
        rep = pkg.check_pkg(self.ws, PKG)
        memory = next(c for c in rep["checks"] if c["name"] == "memory")
        self.assertEqual(memory["status"], "fail", memory["detail"])
        self.assertIn("没有给出落点", memory["detail"], "只写“已阅读”不算落实")
        self.assertIn("PRO-001", memory["detail"])

        self.fill_receipt(memory_line=(others + "\n" if others else "") + "PRO-001 已阅读，详见 3.5 节")
        rep = pkg.check_pkg(self.ws, PKG)
        memory = next(c for c in rep["checks"] if c["name"] == "memory")
        self.assertEqual(memory["status"], "fail", memory["detail"])
        self.assertIn("没有给出落点", memory["detail"], "纯数字的章节号（3.5）不算落点，仍拦敷衍")

        self.fill_receipt(memory_line=(others + "\n" if others else "") + "PRO-001 落实到 README.md 的提交规范一节")
        rep = pkg.check_pkg(self.ws, PKG)
        memory = next(c for c in rep["checks"] if c["name"] == "memory")
        self.assertEqual(memory["status"], "ok", f"根目录文件不带斜杠（README.md）也算落点：{memory['detail']}")

        self.fill_receipt(memory_line=(others + "\n" if others else "") + "PRO-001 不适用：本包不含推送动作")
        rep = pkg.check_pkg(self.ws, PKG)
        self.assertTrue(rep["ok"], [c["detail"] for c in rep["checks"] if c["status"] != "ok"])

    def test_check_review_declaration_for_challenger(self):
        """复核包的盲审声明在创建时就要给全：等到 pkg check 才拦，事后没有命令能补。"""
        for kwargs in (dict(), dict(executor="另一家引擎"), dict(review_mode="cross_engine")):
            with self.subTest(**kwargs):
                with self.assertRaises(PkgError) as ctx:
                    self.create("pkg-r", role="challenger", goal="独立复核", allow=["doc/**"], **kwargs)
                self.assertIn("--review-mode", str(ctx.exception))
        self.create(
            "pkg-r", role="challenger", goal="独立复核", allow=["doc/**"], executor="另一家引擎", review_mode="cross_engine"
        )
        self.fill_receipt("pkg-r")
        self.assertEqual(self.review_check()["status"], "ok", "声明齐全的复核包通过")

        meta = pkg.load_meta(self.ws, "pkg-r")
        meta["executor"] = ""  # 声明被手改掉：check 仍要把关
        pkg.save_meta(self.ws, "pkg-r", meta, "模拟声明丢失")
        review = self.review_check()
        self.assertEqual(review["status"], "fail")
        self.assertIn("实际执行者", review["detail"])

    def review_check(self, pkg_id: str = "pkg-r") -> dict:
        return next(c for c in pkg.check_pkg(self.ws, pkg_id)["checks"] if c["name"] == "review")

    # ───────────────────────── pkg check ⑤ 候选入池 ─────────────────────────

    def test_check_extracts_candidates_with_dedupe(self):
        self.create()
        self.fill_receipt(candidates=("Windows 上杀毒服务占用新写的文件", "回执要写 NOT_RUN"))
        rep = pkg.check_pkg(self.ws, PKG)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["candidates"], 2)
        self.fill_receipt(candidates=("Windows 上杀毒服务占用新写的文件", "命令行写死 python 在 macOS 报错"))
        rep = pkg.check_pkg(self.ws, PKG)
        self.assertEqual(rep["candidates"], 1, "同一条候选按指纹去重，不重复入池")
        entries = pkg.inbox_entries(self.ws)
        self.assertEqual(
            [e["cid"] for e in entries],
            ["cand-001", "cand-002", "cand-003"],
            "编号不跳号，去重的那条不占新编号",
        )
        self.assertEqual([e["status"] for e in entries], ["pending", "pending", "pending"])

    # ───────────────────────── 盲审分级与退修熔断 ─────────────────────────

    def set_mode(self, mode: str) -> None:
        path = self.ws / ".lwk" / "config.json"
        cfg = json.loads(path.read_text(encoding="utf-8"))
        cfg["workflowMode"] = mode
        path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    def test_create_max_rejects_validation_and_priority(self):
        with self.assertRaises(PkgError) as ctx:
            self.create(max_rejects=-1)
        self.assertIn("不能为负数", str(ctx.exception))

        self.assertEqual(self.create()["maxRejectRounds"], 2, "production 缺省 2 轮")
        self.assertEqual(self.create("pkg-zero", max_rejects=0)["maxRejectRounds"], 0, "0 表示不限")
        self.assertEqual(self.create("pkg-n", max_rejects=7)["maxRejectRounds"], 7, "命令行参数优先")

        cfg = json.loads((self.ws / ".lwk" / "config.json").read_text(encoding="utf-8"))
        cfg["maxRejectRounds"] = 5
        (self.ws / ".lwk" / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.create("pkg-cfg")["maxRejectRounds"], 5, "配置次之")
        self.assertEqual(self.create("pkg-cfg-override", max_rejects=3)["maxRejectRounds"], 3, "显式参数最高优先")

        self.ok("pkg", "create", "--id", "pkg-cli-flag", "--tier", "S", "--role", "builder",
                "--goal", "x", "--allow", "doc/**", "--max-rejects", "0")
        self.assertEqual(pkg.load_meta(self.ws, "pkg-cli-flag")["maxRejectRounds"], 0, "命令行 --max-rejects 0 写入不限")

    def test_reject_only_p0_unless_forced(self):
        self.create()
        for severity in ("P1", "P2"):
            with self.subTest(severity=severity):
                with self.assertRaises(PkgError) as ctx:
                    pkg.reject_pkg(self.ws, PKG, "建议性缺陷", severity=severity)
                self.assertIn("仅 P0", str(ctx.exception))
        with self.assertRaises(PkgError) as ctx:
            pkg.reject_pkg(self.ws, PKG, "x", severity="P9")
        self.assertIn("不合规", str(ctx.exception))

        out = pkg.reject_pkg(self.ws, PKG, "主流程阻断", severity="P0")
        self.assertEqual((out["status"], out["severity"], out["rejectCount"], out["escalated"]), ("dispatched", "P0", 1, False))
        out = pkg.reject_pkg(self.ws, PKG, "确需强制", severity="P1", force=True)
        self.assertEqual((out["status"], out["severity"], out["rejectCount"]), ("dispatched", "P1", 2))

        # 命令行走同样的分级拦截与 --force 放行
        self.create("pkg-cli", tier="S", role="builder", goal="x", allow=["doc/**"])
        out_buf, err_buf = StringIO(), StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            code = cli.main(["--workspace", str(self.ws), "pkg", "reject", "pkg-cli", "--reason", "建议项", "--severity", "P1"])
        self.assertEqual(code, 1)
        self.assertIn("仅 P0", err_buf.getvalue())
        out_buf, err_buf = StringIO(), StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            code = cli.main(
                ["--workspace", str(self.ws), "pkg", "reject", "pkg-cli", "--reason", "确需强制", "--severity", "P1", "--force"]
            )
        self.assertEqual(code, 0, err_buf.getvalue())
        self.assertIn("已退修 pkg-cli（回 dispatched，P1", out_buf.getvalue())

        out_buf, err_buf = StringIO(), StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            code = cli.main(["--workspace", str(self.ws), "pkg", "reject", "pkg-cli", "--reason", "阻断项", "--severity", "P0"])
        self.assertEqual(code, 0, err_buf.getvalue())
        self.assertIn("已退修 pkg-cli（回 dispatched，P0 第 2/2 轮）", out_buf.getvalue())

    def scale_rejects(self, pkg_id: str, times: int) -> list:
        return [pkg.reject_pkg(self.ws, pkg_id, f"第 {i + 1} 次 P0 缺陷", severity="P0") for i in range(times)]

    def test_reject_breaker_prototype_defaults_to_one_round(self):
        self.set_mode("prototype")
        self.create()
        pkg.activate(self.ws, PKG)
        out = self.scale_rejects(PKG, 1)[0]
        self.assertEqual((out["status"], out["rejectCount"], out["maxRejectRounds"], out["escalated"]), ("dispatched", 1, 1, False))
        self.assertEqual(hooks.active_pkg_id(self.ws), PKG, "未熔断时不动激活状态")

        out = self.scale_rejects(PKG, 1)[0]
        self.assertTrue(out["escalated"])
        self.assertEqual((out["status"], out["rejectCount"], out["maxRejectRounds"]), ("escalated", 2, 1))
        meta = pkg.load_meta(self.ws, PKG)
        self.assertEqual(meta["status"], "escalated")
        self.assertIn("超过上限 1 轮", json.dumps(meta["history"], ensure_ascii=False))
        self.assertEqual(hooks.active_pkg_id(self.ws), "", "熔断挂起时解除激活锁")

    def test_reject_breaker_production_defaults_to_two_rounds(self):
        self.create()
        outs = self.scale_rejects(PKG, 3)
        self.assertEqual([(o["status"], o["rejectCount"], o["escalated"]) for o in outs],
                         [("dispatched", 1, False), ("dispatched", 2, False), ("escalated", 3, True)])

        self.create("pkg-unlimited", tier="S", role="builder", goal="x", allow=["doc/**"], max_rejects=0)
        outs = self.scale_rejects("pkg-unlimited", 4)
        self.assertTrue(all(o["status"] == "dispatched" and o["maxRejectRounds"] == 0 for o in outs), "0 表示不限轮数")

        cfg = json.loads((self.ws / ".lwk" / "config.json").read_text(encoding="utf-8"))
        cfg["maxRejectRounds"] = 1
        (self.ws / ".lwk" / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.create("pkg-cfg", tier="S", role="builder", goal="x", allow=["doc/**"])
        outs = self.scale_rejects("pkg-cfg", 2)
        self.assertEqual([(o["status"], o["rejectCount"]) for o in outs], [("dispatched", 1), ("escalated", 2)], "配置覆盖模式默认")

    def test_escalated_blocks_accept_and_check_but_allows_closing_actions(self):
        self.create()
        self.scale_rejects(PKG, 3)  # production 默认 2 轮，第 3 次熔断
        self.assertEqual(pkg.load_meta(self.ws, PKG)["status"], "escalated")
        with self.assertRaises(PkgError):
            pkg.check_pkg(self.ws, PKG)
        with self.assertRaises(PkgError):
            pkg.accept_pkg(self.ws, PKG)
        with self.assertRaises(PkgError) as ctx:
            pkg.reject_pkg(self.ws, PKG, "再次退修")
        self.assertIn("已挂起待裁定", str(ctx.exception))

        out = pkg.reject_pkg(self.ws, PKG, "有权人授权强行重派", force=True)
        self.assertEqual((out["status"], out["escalated"], out["rejectCount"]), ("dispatched", False, 4), "force 从挂起恢复")

        self.create("pkg-ab", tier="S", role="builder", goal="x", allow=["doc/**"])
        self.scale_rejects("pkg-ab", 3)
        self.assertEqual(pkg.abandon_pkg(self.ws, "pkg-ab", "需求取消")["status"], "abandoned")

        self.create("pkg-old", tier="S", role="builder", goal="x", allow=["doc/**"])
        self.scale_rejects("pkg-old", 3)
        self.create("pkg-new", tier="S", role="builder", goal="x", allow=["doc/**"])
        self.assertEqual(pkg.supersede_pkg(self.ws, "pkg-old", "pkg-new")["old"], "pkg-old")
        self.assertEqual(pkg.load_meta(self.ws, "pkg-old")["status"], "superseded")

    # ───────────────────────── 状态机 ─────────────────────────

    def test_lifecycle_accept_reject_abandon_supersede(self):
        self.create()
        with self.assertRaises(PkgError):
            pkg.accept_pkg(self.ws, PKG)  # 只有自检通过才能收件
        self.fill_receipt()
        self.assertTrue(pkg.check_pkg(self.ws, PKG)["ok"])
        git_in(self.ws, "add", "-A")
        git_in(self.ws, "commit", "-q", "-m", "pkg-t1 收件存档")
        pkg.activate(self.ws, PKG)
        out = pkg.accept_pkg(self.ws, PKG)
        self.assertTrue(out["activeCleared"], "收件时清除激活状态")
        with self.assertRaises(PkgError):
            pkg.accept_pkg(self.ws, PKG)  # 防重复收件

        self.create("pkg-r", tier="S", role="builder", goal="x", allow=["doc/**"])
        self.fill_receipt("pkg-r")
        pkg.check_pkg(self.ws, "pkg-r")
        out = pkg.reject_pkg(self.ws, "pkg-r", "第二节的验证输出是编的")
        self.assertEqual(out["status"], "dispatched")
        self.assertIn("第二节的验证输出是编的", json.dumps(pkg.load_meta(self.ws, "pkg-r")["history"], ensure_ascii=False))

        self.create("pkg-a", tier="S", role="builder", goal="x", allow=["doc/**"])
        pkg.activate(self.ws, "pkg-a")
        pkg.abandon_pkg(self.ws, "pkg-a", "需求变了")
        self.assertEqual(pkg.load_meta(self.ws, "pkg-a")["status"], "abandoned")
        self.assertEqual(hooks.active_pkg_id(self.ws), "", "放弃时也清激活")

        self.create("pkg-old", tier="S", role="builder", goal="旧目标", allow=["doc/**"])
        out = pkg.supersede_pkg(self.ws, "pkg-old", PKG)
        self.assertEqual(pkg.load_meta(self.ws, "pkg-old")["status"], "superseded")

    # ───────────────────────── 候选池裁定与看板 ─────────────────────────

    def seed_inbox(self) -> None:
        self.create()
        self.fill_receipt(candidates=("候选一：Windows 上杀毒占用新文件", "候选二：回执的验证段要写 NOT_RUN"))
        self.assertTrue(pkg.check_pkg(self.ws, PKG)["ok"])
        git_in(self.ws, "add", "-A")
        git_in(self.ws, "commit", "-q", "-m", "pkg-t1 收件存档")  # 包文件入库后不再算后续包的改动

    def test_inbox_list_empty_hint_follows_status_filter(self):
        """空候选池的空结果提示按 --status 给：默认与 pending 说待裁定，adopted／dismissed 各说各的。"""
        for args, expected in (
            ((), "候选池没有待裁定的条目"),
            (("--status", "pending"), "候选池没有待裁定的条目"),
            (("--status", "adopted"), "候选池没有已入库的条目"),
            (("--status", "dismissed"), "候选池没有已不采纳的条目"),
        ):
            self.assertIn(expected, self.ok("inbox", "list", *args))
        for status in ("adopted", "dismissed"):
            text = self.ok("inbox", "list", "--status", status)
            self.assertNotIn("待裁定", text, f"{status} 的空结果提示不再套用待裁定的说法")
        self.assertEqual(json.loads(self.ok("inbox", "list", "--json")), {"candidates": []}, "--json 输出不变")

    def test_inbox_adopt_and_dismiss(self):
        self.seed_inbox()
        out = pkg.adopt_candidate(self.ws, "cand-001", kind="pitfall")
        card = read_card(self.ws / ".lwk" / "memory" / f"{out['card']}.md")
        self.assertIn("来源：包 pkg-t1", card.body)
        self.assertEqual(card.source, "回执 pkg-t1")
        entries = {e["cid"]: e for e in pkg.inbox_entries(self.ws)}
        self.assertEqual(entries["cand-001"]["status"], "adopted")
        with self.assertRaises(PkgError):
            pkg.adopt_candidate(self.ws, "cand-001")  # 已裁定的不再处理

        out = pkg.dismiss_candidate(self.ws, "cand-002", "是编的")
        self.assertEqual(out["status"], "dismissed")
        with self.assertRaises(PkgError):
            pkg.dismiss_candidate(self.ws, "cand-002", "再来一次")
        with self.assertRaises(PkgError):
            pkg.adopt_candidate(self.ws, "cand-999")
        self.assertEqual([e["cid"] for e in pkg.inbox_entries(self.ws, ) if e["status"] == "pending"], [])

    def test_inbox_adopt_warns_when_pitfalls_exceed_cap(self):
        """坑卡防膨胀：入库后活跃坑卡超过软上限，返回值与命令行都提醒。"""
        self.seed_inbox()
        for i in range(PITFALL_CAP):
            add_card(self.ws, kind="pitfall", title=f"坑卡{i}", body="## 现象\n\nx\n")
        out = pkg.adopt_candidate(self.ws, "cand-001", kind="pitfall")
        self.assertIn(f"超过建议上限 {PITFALL_CAP}", out["pitfallWarning"])
        self.assertIn(f"生效坑卡 {PITFALL_CAP + 1} 条", out["pitfallWarning"])

        text = self.ok("inbox", "adopt", "cand-002", "--kind", "pitfall")
        self.assertIn("[LWK 提醒]", text)
        self.assertIn(f"超过建议上限 {PITFALL_CAP}", text)

        # decision 卡不参与坑卡计数，也不带提醒
        with (self.ws / ".lwk" / "inbox.jsonl").open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {"cid": "cand-003", "fingerprint": "manual", "pkg": PKG, "status": "pending", "text": "一个决定"},
                    ensure_ascii=False,
                )
                + "\n"
            )
        out = pkg.adopt_candidate(self.ws, "cand-003", kind="decision")
        self.assertEqual(out["pitfallWarning"], "")

    def test_inbox_adopt_respects_duplicate_check(self):
        self.seed_inbox()
        add_card(self.ws, kind="pitfall", title="候选一：Windows 上杀毒占用新文件", body="## 现象\n\n已有一张一样的卡\n")
        with self.assertRaises(CardError):
            pkg.adopt_candidate(self.ws, "cand-001")
        out = pkg.adopt_candidate(self.ws, "cand-001", force=True)
        self.assertTrue(out["card"])

    def test_status_summary_and_cli(self):
        self.seed_inbox()
        rep = pkg.status_summary(self.ws)
        self.assertEqual(rep["pkgs"]["total"], 1)
        self.assertEqual(rep["pkgs"]["counts"]["checked"], 1)
        self.assertEqual(rep["inbox"]["pending"], 2)
        self.assertEqual(rep["memory"]["counts"]["protocol"], 1)
        self.assertEqual(rep["workflowMode"], "production", "看板带工作模式；旧配置回退 production")
        self.assertIn("工作模式：production", self.ok("status"))
        self.ok("status")
        out = self.ok("status", "--json")
        data = json.loads(out)
        self.assertEqual(data["activePkg"], "")

        # 命令行走通：create → check（回执没填，退出码 1）→ 填回执 → check 过 → accept → status
        self.ok("pkg", "create", "--id", "pkg-cli", "--tier", "S", "--role", "builder", "--goal", "改文档", "--allow", "doc/**")
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--workspace", str(self.ws), "pkg", "check", "pkg-cli"])
        self.assertEqual(code, 1)
        self.assertIn("[FAIL] receipt", out.getvalue())
        self.fill_receipt("pkg-cli")
        self.assertIn("通过", self.ok("pkg", "check", "pkg-cli"))
        self.assertIn("已收件 pkg-cli", self.ok("pkg", "accept", "pkg-cli"))
        st = self.ok("status")
        self.assertIn("派单包：共 2（自检通过 1、已收件 1）", st)
        self.assertIn("候选池：待裁定 2", st)


if __name__ == "__main__":
    unittest.main()
