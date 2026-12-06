"""init / sync / doctor 的行为测试：全部在临时目录里建工作区，不触碰真实仓库。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Dict
from unittest.mock import patch

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT))

import lwk.install as install  # noqa: E402
import lwk.memory as mem  # noqa: E402
from lwk import cli  # noqa: E402
from lwk.install import doctor_workspace, init_workspace, sync_workspace  # noqa: E402
from lwk.render import workspace_context  # noqa: E402
from lwk.policy import (  # noqa: E402
    AGENTS_BEGIN,
    AGENTS_END,
    GITATTRIBUTES_FRESH,
    GITIGNORE_BEGIN,
    match_pattern,
)

GIT_IDENTITY = ("-c", "user.name=lwk-test", "-c", "user.email=lwk-test@example.invalid")
SKILL_REL = ".agents/skills/lwk-dispatch/SKILL.md"
MANAGED_FILES = (
    "AGENTS.md",
    "CLAUDE.md",
    "MAP.md",
    ".gitignore",
    ".gitattributes",
    ".lwk/config.json",
    SKILL_REL,
    "doc/.gitkeep",
    "harness/.gitkeep",
    "task/.gitkeep",
)


def make_kit_repo(path: Path) -> None:
    """造一个最小的“套件仓库”：一个提交，分支 v2。

    它是工作区里子模块的 origin，又带着工作树；允许推送当前检出的分支，才能模拟“在子模块里
    提交并推送”的流程（默认设置下 git 会拒绝：refusing to update checked out branch）。
    """
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "v2", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "receive.denyCurrentBranch", "updateInstead"], check=True)
    (path / "VERSION").write_text("0-test\n", encoding="utf-8")
    subprocess.run(["git", *GIT_IDENTITY, "add", "VERSION"], cwd=str(path), check=True, capture_output=True)
    subprocess.run(["git", *GIT_IDENTITY, "commit", "-m", "init"], cwd=str(path), check=True, capture_output=True)


def run_cli(*args: str):
    buf = StringIO()
    with redirect_stdout(buf):
        code = cli.main(list(args))
    return code, buf.getvalue()


def is_reparse_point(path: Path) -> bool:
    return os.path.islink(path) or bool(getattr(os.lstat(path), "st_file_attributes", 0) & 0x400)


def git_in(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *GIT_IDENTITY, *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8"
    ).stdout


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lwk_")
        self.base = Path(self._tmp.name)
        self.kit = self.base / "套件仓库"
        make_kit_repo(self.kit)
        self.ws = self.base / "工作区 测试"
        init_workspace(self.ws, name="演示", kit_url=str(self.kit))

    def tearDown(self):
        self._tmp.cleanup()

    def git(self, *args: str) -> str:
        res = subprocess.run(["git", *args], cwd=str(self.ws), capture_output=True, text=True, encoding="utf-8")
        return res.stdout

    def tracked(self):
        return [f for f in self.git("ls-files", "-z").split("\0") if f]

    def statuses(self):
        return {c["name"]: c["status"] for c in doctor_workspace(self.ws)["checks"]}

    def write_config(self, cfg: dict) -> None:
        (self.ws / ".lwk" / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def load_ws_config(self) -> dict:
        return json.loads((self.ws / ".lwk" / "config.json").read_text(encoding="utf-8"))

    def check(self, name: str) -> Dict[str, str]:
        return next(c for c in doctor_workspace(self.ws)["checks"] if c["name"] == name)

    def snapshot(self):
        return {f: (self.ws / f).read_bytes() for f in MANAGED_FILES}

    def test_init_creates_workspace(self):
        for rel in (*MANAGED_FILES, ".gitmodules", "lwk_v2/VERSION"):
            self.assertTrue((self.ws / rel).is_file(), f"缺少 {rel}")
        self.assertTrue((self.ws / "tmp").is_dir())

        cfg = json.loads((self.ws / ".lwk" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["workspace"], "演示")
        self.assertEqual(cfg["kit"], {"submodule": "lwk_v2", "ref": "v2"})
        self.assertIn("branch = v2", (self.ws / ".gitmodules").read_text(encoding="utf-8"))
        self.assertEqual((self.ws / ".gitattributes").read_text(encoding="utf-8"), GITATTRIBUTES_FRESH, "凭空新建的仓库全仓库不做换行转换")

        agents = (self.ws / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(agents.count(AGENTS_BEGIN), 1)
        self.assertEqual(agents.count(AGENTS_END), 1)
        self.assertIn("## 五、项目派单约定", agents)
        self.assertIn("python -X utf8 lwk_v2/bin/lwk.py doctor", agents)
        self.assertIn("发现套件问题就修，不要绕", agents, "托管段写明 Lead 要就地修复套件")
        self.assertIn("git -C lwk_v2 switch v2 && git -C lwk_v2 pull --ff-only", agents)
        self.assertIn("推送前先经用户确认", agents, "推送套件分支前要先经用户确认")
        self.assertNotIn("只读", agents[agents.index(AGENTS_BEGIN):], "托管段不再把套件写成只读")
        self.assertIn("规程见 `.agents/skills/lwk-dispatch`", agents, "托管段指向派单与执行规程")
        cli_prefix = "python -X utf8 lwk_v2/bin/lwk.py"
        self.assertIn(f"{cli_prefix} memory recall --stage", agents, "托管段写明对齐时先召回")
        self.assertIn(f"{cli_prefix} memory add", agents, "托管段写明做出决定或踩坑当场写卡")
        self.assertIn(f"{cli_prefix} memory review", agents, "托管段写明阶段停靠时整理")
        self.assertIn("工作模式与退修", agents, "托管段写明工作模式与退修分级")
        self.assertIn(f"{cli_prefix} mode", agents, "托管段指向 lwk mode")

        skill = (self.ws / SKILL_REL).read_text(encoding="utf-8")
        self.assertIn("## 2 Lead：派单", skill)
        self.assertIn("## 3 Worker：执行与交件", skill)
        self.assertIn("prototype", skill, "技能写明 prototype／production 两种模式")
        self.assertIn("仅 P0", skill, "技能写明仅 P0 允许退修")
        self.assertIn("escalated", skill, "技能写明退修超限挂起")
        self.assertIn(f"{mem.PITFALL_CAP}", skill, "技能写明坑卡建议上限")
        self.assertNotIn("安装与同步", skill, "技能只讲派单与执行；安装与同步在 README 与 AGENTS.md")

        rendered = "".join((self.ws / f).read_text(encoding="utf-8") for f in MANAGED_FILES if f.endswith((".md", ".json")))
        self.assertNotIn("${", rendered, "模板占位符没有全部替换")

        st = self.statuses()
        for name in ("git", "config", "kit", "agents", "claude_md", "gitignore", "skill", "skills_link", "skeleton", "map"):
            self.assertEqual(st[name], "ok", name)
        self.assertEqual(st["assets"], "warn", "尚未提交时只提醒")

    def test_skills_link_points_to_agents_skills(self):
        link = self.ws / ".claude" / "skills"
        self.assertTrue(is_reparse_point(link), ".claude/skills 应是链接")
        self.assertTrue((link / "lwk-dispatch" / "SKILL.md").is_file())
        self.assertEqual(
            os.path.normcase(os.path.realpath(link)),
            os.path.normcase(os.path.realpath(self.ws / ".agents" / "skills")),
        )
        self.assertFalse(any(f.startswith(".claude/skills") for f in self.tracked()), "链接不应被跟踪")

    def test_workflow_mode_default_view_and_switch(self):
        """lwk mode：缺省 production；切换写入配置、doctor 显示；非法值在配置层与命令行都被拒。"""
        from lwk.policy import workflow_mode

        self.assertEqual(workflow_mode(self.load_ws_config()), "production", "旧配置没写 workflowMode 时回退 production")
        self.assertIn("模式 production", self.check("config")["detail"], "doctor 的 config 检查带工作模式")

        code, out = run_cli("--workspace", str(self.ws), "mode")
        self.assertEqual(code, 0, out)
        self.assertIn("工作模式：production", out)

        code, out = run_cli("--workspace", str(self.ws), "mode", "prototype")
        self.assertEqual(code, 0, out)
        self.assertIn("已切换工作模式：prototype", out)
        self.assertIn("sync", out, "切换后提示刷新受管文件")
        self.assertEqual(self.load_ws_config()["workflowMode"], "prototype")
        self.assertIn("模式 prototype", self.check("config")["detail"])
        self.assertEqual(sync_workspace(self.ws).changed, [], "切换模式不改受管内容，再次 sync 仍幂等")

        code, out = run_cli("--workspace", str(self.ws), "mode", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["workflowMode"], "prototype")
        self.assertEqual(data["workspace"], str(self.ws).replace("\\", "/"))

        code, out = run_cli("--workspace", str(self.ws), "mode", "production", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["workflowMode"], "production")

        with self.assertRaises(ValueError):
            install.update_config(self.ws, workflow_mode_val="yolo")
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as ctx:
            run_cli("--workspace", str(self.ws), "mode", "yolo")
        self.assertEqual(ctx.exception.code, 2, "非法模式在参数解析阶段被拒")

    def test_init_with_workflow_mode(self):
        ws2 = self.base / "原型工作区"
        code, out = run_cli("init", "--target", str(ws2), "--kit-url", str(self.kit), "--workflow-mode", "prototype")
        self.assertEqual(code, 0, out)
        cfg = json.loads((ws2 / ".lwk" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["workflowMode"], "prototype")
        detail = next(c for c in doctor_workspace(ws2)["checks"] if c["name"] == "config")["detail"]
        self.assertIn("模式 prototype", detail)

        # 不传时不写字段：旧测试与旧工作区的默认配置保持原样
        ws3 = self.base / "默认工作区"
        code, out = run_cli("init", "--target", str(ws3), "--kit-url", str(self.kit))
        self.assertEqual(code, 0, out)
        cfg = json.loads((ws3 / ".lwk" / "config.json").read_text(encoding="utf-8"))
        self.assertNotIn("workflowMode", cfg)

    def test_sync_is_idempotent(self):
        before = self.snapshot()
        second = sync_workspace(self.ws)
        self.assertEqual(second.changed, [])
        self.assertEqual(second.link, "kept")
        self.assertEqual(before, self.snapshot())
        code, out = run_cli("--workspace", str(self.ws), "--json", "sync")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["changed"], [])

        # 人类可读输出也要走通：这条路径与 --json 不是同一段代码
        code, out = run_cli("--workspace", str(self.ws), "sync")
        self.assertEqual(code, 0)
        self.assertIn("无改动", out)
        self.assertIn("技能链接：kept", out)

    def test_cli_init_outputs(self):
        ws2 = self.base / "命令行工作区"
        code, out = run_cli("init", "--target", str(ws2), "--name", "命令行", "--kit-url", str(self.kit))
        self.assertEqual(code, 0, out)
        self.assertIn("工作区：", out)
        self.assertIn("技能链接：", out)
        self.assertIn("git commit", out)
        self.assertTrue((ws2 / "AGENTS.md").is_file())

        code, out = run_cli("init", "--target", str(ws2), "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertFalse(data["configCreated"])
        self.assertEqual(data["changed"], [])

        code, out = run_cli("init", "--target", str(self.base / "缺套件"), "--json")
        self.assertEqual(code, 1)
        self.assertNotIn("${", out)

        # 全局参数放在子命令后面也要能用
        code, out = run_cli("doctor", "-w", str(ws2), "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["ok"], True)
        code, out = run_cli("version", "--json")
        self.assertIn("version", json.loads(out))

    def test_sync_preserves_user_content(self):
        agents = self.ws / "AGENTS.md"
        text = agents.read_text(encoding="utf-8")
        agents.write_text(text.replace("## 五、项目派单约定\n", "## 五、项目派单约定\n\n本项目约定：演示。\n"), encoding="utf-8")

        gi = self.ws / ".gitignore"
        gi.write_text("# 我的规则\nsecret/\n\n" + gi.read_text(encoding="utf-8"), encoding="utf-8")

        mine = self.ws / ".agents" / "skills" / "my-skill" / "SKILL.md"
        mine.parent.mkdir(parents=True)
        mine.write_text("---\nname: my-skill\n---\n", encoding="utf-8")

        res = sync_workspace(self.ws)
        self.assertEqual(res.changed, [])
        self.assertIn("本项目约定：演示。", agents.read_text(encoding="utf-8"))
        g = gi.read_text(encoding="utf-8")
        self.assertTrue(g.startswith("# 我的规则\nsecret/\n"), "受管块之前的内容应原样保留")
        self.assertEqual(g.count(GITIGNORE_BEGIN), 1)
        self.assertTrue(mine.is_file())

    def test_sync_restores_missing_managed_files(self):
        shutil.rmtree(self.ws / ".claude")
        (self.ws / SKILL_REL).unlink()
        agents = self.ws / "AGENTS.md"
        agents.write_text(agents.read_text(encoding="utf-8").split(AGENTS_BEGIN, 1)[0].rstrip("\n") + "\n", encoding="utf-8")

        res = sync_workspace(self.ws)
        self.assertEqual(sorted(res.changed), sorted(["AGENTS.md", SKILL_REL]))
        self.assertIn(res.link, ("symlink", "junction"))
        self.assertIn(AGENTS_END, (self.ws / "AGENTS.md").read_text(encoding="utf-8"))
        st = self.statuses()
        for name in ("agents", "skill", "skills_link", "claude_md", "gitignore"):
            self.assertEqual(st[name], "ok", name)

    def test_v1_skill_copy_is_replaced_by_link(self):
        shutil.rmtree(self.ws / ".claude")
        old = self.ws / ".claude" / "skills" / "lwk-dispatch" / "SKILL.md"
        old.parent.mkdir(parents=True)
        old.write_text("v1 副本", encoding="utf-8")
        res = sync_workspace(self.ws)
        self.assertIn(res.link, ("symlink", "junction"))
        self.assertNotEqual((self.ws / ".claude" / "skills" / "lwk-dispatch" / "SKILL.md").read_text(encoding="utf-8"), "v1 副本")

        shutil.rmtree(self.ws / ".claude")
        other = self.ws / ".claude" / "skills" / "other" / "SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            sync_workspace(self.ws)
        self.assertTrue(other.is_file(), "用户自己的技能不能被删")

    def test_doctor_flags_tracked_runtime_and_temp_files(self):
        self.assertEqual(self.statuses()["policy:runtime"], "ok")
        draft = self.ws / ".lwk" / "sandboxes" / "T1" / "p1" / "draft.md"
        draft.parent.mkdir(parents=True)
        draft.write_text("x", encoding="utf-8")
        scratch = self.ws / "tmp" / "x.txt"
        scratch.write_text("x", encoding="utf-8")
        self.git("add", "-f", ".lwk/sandboxes/T1/p1/draft.md", "tmp/x.txt")

        rep = doctor_workspace(self.ws)
        by = {c["name"]: c for c in rep["checks"]}
        self.assertEqual(by["policy:runtime"]["status"], "fail")
        self.assertIn(".lwk/sandboxes/T1/p1/draft.md", by["policy:runtime"]["detail"])
        self.assertEqual(by["policy:temp"]["status"], "warn")
        self.assertFalse(rep["ok"])

        code, out = run_cli("--workspace", str(self.ws), "doctor")
        self.assertEqual(code, 1)
        self.assertIn("[FAIL] policy:runtime", out)

    def test_doctor_warns_on_stale_managed_and_unregistered_task(self):
        agents = self.ws / "AGENTS.md"
        agents.write_text(
            agents.read_text(encoding="utf-8").replace("## Lead-Worker 协同（LWK 托管段）", "## 被手改的托管段"),
            encoding="utf-8",
        )
        (self.ws / "task" / "20260101_演示_task.md").write_text("# 演示\n", encoding="utf-8")
        st = self.statuses()
        self.assertEqual(st["agents"], "warn")
        self.assertEqual(st["map"], "warn")

        res = sync_workspace(self.ws)
        self.assertEqual(res.changed, ["AGENTS.md"])
        map_md = self.ws / "MAP.md"
        map_md.write_text(map_md.read_text(encoding="utf-8") + "| task/20260101_演示_task.md | 演示任务 | 2026-01-01 |\n", encoding="utf-8")
        st = self.statuses()
        self.assertEqual(st["agents"], "ok")
        self.assertEqual(st["map"], "ok")

    def test_mismatched_markers_are_rejected(self):
        agents = self.ws / "AGENTS.md"
        agents.write_text(agents.read_text(encoding="utf-8").replace(AGENTS_END, ""), encoding="utf-8")
        with self.assertRaises(ValueError):
            sync_workspace(self.ws)
        self.assertEqual(self.statuses()["agents"], "fail")

    def test_init_is_repeatable_and_detects_kit_inside_workspace(self):
        res = init_workspace(self.ws)
        self.assertFalse(res["configCreated"])
        with patch.object(install, "KIT_ROOT", self.ws / "lwk_v2"):
            res = init_workspace(self.ws)
        self.assertFalse(res["configCreated"])

    def test_init_without_kit_needs_url(self):
        target = self.base / "空工作区"
        with self.assertRaises(ValueError):
            init_workspace(target)
        self.assertFalse(target.exists(), "失败时不应留下半成品目录")

    def test_doctor_distinguishes_modified_and_untracked_in_kit(self):
        """套件目录里改了已跟踪文件才算失败；多出的未跟踪文件只提醒。"""
        version = self.ws / "lwk_v2" / "VERSION"
        original = version.read_bytes()
        version.write_bytes(b"changed\n")
        self.assertEqual(self.check("kit")["status"], "fail")
        self.assertIn("未提交的修改", self.check("kit")["detail"])
        version.write_bytes(original)
        (self.ws / "lwk_v2" / "scratch.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.check("kit")["status"], "warn")

    def test_doctor_warns_on_unpushed_kit_commits(self):
        """就地修复套件后漏了推送：工作区指针会指向远端没有的提交，doctor 要提醒；推送后恢复。"""
        kit = self.ws / "lwk_v2"
        self.assertEqual(self.check("kit:remote")["status"], "ok")
        git_in(kit, "commit", "-q", "--allow-empty", "-m", "fix: 就地修复")
        remote = self.check("kit:remote")
        self.assertEqual(remote["status"], "warn")
        self.assertIn("1 个提交未推送", remote["detail"])

        git_in(kit, "checkout", "-q", "--detach")  # 子模块平时停在游离 HEAD 上，在这里提交同样要能发现
        git_in(kit, "commit", "-q", "--allow-empty", "-m", "fix: 游离 HEAD 上的提交")
        self.assertIn("2 个提交未推送", self.check("kit:remote")["detail"])

        git_in(kit, "push", "-q", "origin", "HEAD:refs/heads/v2")
        self.assertEqual(self.check("kit:remote")["status"], "ok")

    def test_doctor_warns_when_kit_branch_is_behind_or_diverged(self):
        """切到套件分支却没取最新：在过时的版本上改之前，doctor 要提醒。"""
        kit = self.ws / "lwk_v2"
        (self.kit / "VERSION").write_text("0-test-2\n", encoding="utf-8")
        git_in(self.kit, "commit", "-q", "-am", "远端新提交")
        git_in(kit, "fetch", "-q")
        remote = self.check("kit:remote")
        self.assertEqual(remote["status"], "warn")
        self.assertIn("落后上游 1 个提交", remote["detail"])

        git_in(kit, "commit", "-q", "--allow-empty", "-m", "fix: 在旧版本上改")
        remote = self.check("kit:remote")
        self.assertEqual(remote["status"], "warn")
        self.assertIn("分叉", remote["detail"])

    def test_fix_kit_in_place_workflow(self):
        """AGENTS.md 规定的就地修复流程：改、提交、推送套件，再提交工作区的子模块指针。"""
        kit = self.ws / "lwk_v2"
        git_in(self.ws, "add", "-A")
        git_in(self.ws, "commit", "-q", "-m", "init")  # 修复前工作区是已提交的状态
        (kit / "VERSION").write_text("0-test-fixed\n", encoding="utf-8")
        self.assertEqual(self.check("kit")["status"], "fail", "改了没提交：拦住工作区的提交")
        git_in(kit, "commit", "-q", "-am", "fix: 就地修复")
        self.assertEqual(self.check("kit:remote")["status"], "warn", "提交了没推送：提醒")
        git_in(kit, "push", "-q", "origin", "HEAD:refs/heads/v2")
        self.assertEqual(self.check("kit")["status"], "ok")
        self.assertEqual(self.check("kit:remote")["status"], "ok")
        self.assertIn(" M lwk_v2", self.git("status", "--porcelain"), "工作区看到子模块指针变了")
        git_in(self.ws, "add", "lwk_v2")
        git_in(self.ws, "commit", "-q", "-m", "chore: 套件子模块移到修复提交")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_missing_ignored_dir_is_not_a_skeleton_gap(self):
        """tmp 是被忽略的临时目录，清掉之后 doctor 不应报目录缺失。"""
        shutil.rmtree(self.ws / "tmp")
        shutil.rmtree(self.ws / "doc")
        by = {c["name"]: c for c in doctor_workspace(self.ws)["checks"]}
        self.assertEqual(by["skeleton"]["status"], "warn")
        self.assertIn("doc", by["skeleton"]["detail"])
        self.assertNotIn("tmp", by["skeleton"]["detail"])

    def test_v1_workspace_is_refused(self):
        """带其他版本配置的工作区，v2 的 sync 与 init 都拒绝改动，doctor 报失败。"""
        old = self.base / "旧工作区"
        (old / ".lwk").mkdir(parents=True)
        (old / ".lwk" / "config.json").write_text('{"schemaVersion": 1, "projectName": "old"}', encoding="utf-8")
        agents = old / "AGENTS.md"
        agents.write_text("# 旧规范\n", encoding="utf-8")

        with self.assertRaises(ValueError) as ctx:
            sync_workspace(old)
        self.assertIn("schemaVersion", str(ctx.exception))
        with self.assertRaises(ValueError):
            init_workspace(old, kit_url=str(self.kit))
        self.assertFalse((old / "lwk_v2").exists(), "拒绝时不添加子模块")
        self.assertEqual(agents.read_text(encoding="utf-8"), "# 旧规范\n")

        rep = doctor_workspace(old)
        by = {c["name"]: c for c in rep["checks"]}
        self.assertEqual(by["config"]["status"], "fail")
        self.assertFalse(rep["ok"])

    def test_assets_root_falls_back_for_global_install(self):
        """全局安装（pipx／uv）时套件代码在 site-packages，运行资产按 sys.prefix/share 回退解析。"""
        import lwk
        from lwk import render

        fake_prefix = self.base / "fake-prefix"
        assets = fake_prefix / "share" / "lead-worker-kit"
        (assets / "templates").mkdir(parents=True)
        (assets / "VERSION").write_text("9.9.9-test\n", encoding="utf-8")
        (assets / "templates" / "agents.md").write_text("# fake template ${name}\n", encoding="utf-8")
        site_packages = self.base / "site-packages" / "lwk"
        site_packages.mkdir(parents=True)
        with patch.object(lwk, "KIT_ROOT", site_packages), patch.object(lwk.sys, "prefix", str(fake_prefix)):
            self.assertEqual(lwk.assets_root(), assets)
            self.assertEqual(lwk.kit_version(), "9.9.9-test")
            self.assertIn("# fake template 演示", render.load_template("agents.md").replace("${name}", "演示"))
        self.assertEqual(
            lwk.kit_version(),
            (lwk.KIT_ROOT / "VERSION").read_text(encoding="utf-8").strip(),
            "仓库检出时仍读套件仓库的 VERSION",
        )

    def test_resolve_walks_up_from_cwd_when_kit_is_outside_any_workspace(self):
        """全局安装下 KIT_ROOT 不在任何工作区：定位回落到当前目录向上查找。"""
        import lwk

        cwd = os.getcwd()
        try:
            os.chdir(self.ws)
            with patch.object(lwk, "KIT_ROOT", self.base / "site-packages" / "lwk"):
                self.assertEqual(lwk.resolve_workspace_root(), self.ws.resolve())
        finally:
            os.chdir(cwd)

    def test_kit_via_link_resolves_to_the_holding_workspace(self):
        """套件目录经由链接（符号链接或目录联接）挂进工作区时，定位到持有链接的那个工作区，而不是套件真正所在的那个。"""
        import lwk

        real_ws = self.base / "套件真正所在的工作区"
        init_workspace(real_ws, kit_url=str(self.kit))
        kit_real = real_ws / "lwk_v2"
        holder = self.base / "持有链接的工作区"
        (holder / ".lwk").mkdir(parents=True)
        (holder / ".lwk" / "config.json").write_text(
            json.dumps({"schemaVersion": 2, "workspace": "链接", "profile": "generic"}), encoding="utf-8"
        )
        link = holder / "lwk_v2"
        try:
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(kit_real)], check=True, capture_output=True)
            else:
                os.symlink(kit_real, link, target_is_directory=True)
        except (OSError, subprocess.CalledProcessError) as e:
            self.skipTest(f"本机建不了链接：{e}")
        try:
            # 按链接路径调用套件脚本：KIT_ROOT 是解析链接后的真实位置，目标却是持有链接的工作区
            with (
                patch.object(lwk, "KIT_ROOT", kit_real),
                patch.object(sys, "argv", [str(link / "bin" / "lwk.py"), "doctor"]),
            ):
                self.assertEqual(lwk.resolve_workspace_root(), holder.resolve())
        finally:
            if os.name == "nt":
                os.rmdir(link)  # 目录联接：只摘掉链接本身，不动目标
            else:
                os.unlink(link)

    def test_global_minimal_into_existing_project(self):
        """global + minimal 接入已有项目：零目录侵入、不建 MAP、不挂子模块，doctor 全绿。"""
        old = self._existing_project_with_crlf_file("全局接入")
        old_sub = '[submodule "vendor"]\n\tpath = vendor\n\turl = https://example.invalid/v.git\n\tbranch = main\n'
        (old / ".gitmodules").write_text(old_sub, encoding="utf-8")
        git_in(old, "add", ".gitmodules")
        git_in(old, "commit", "-q", "-m", "已有别的子模块")

        res = init_workspace(old, name="全局接入", profile="minimal", mode="global")
        cfg = json.loads((old / ".lwk" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["installMode"], "global")
        self.assertNotIn("kit", cfg)
        self.assertEqual(cfg["profile"], "minimal")
        for d in ("doc", "harness", "task", "tmp", "lwk_v2", "vendor"):
            self.assertFalse((old / d).exists(), f"minimal + global 不建 {d}")
        self.assertFalse((old / "MAP.md").exists())
        agents = (old / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("由项目自行补充", agents, "minimal 的通用段是中性模板")
        self.assertIn(AGENTS_BEGIN, agents)
        self.assertIn("以 `lwk` 调用", agents)
        self.assertEqual(self._touched_status(old, "src/a.txt"), [], "已有 CRLF 文件不受影响")

        rep = doctor_workspace(old)
        by = {c["name"]: c for c in rep["checks"]}
        self.assertEqual(by["kit"]["status"], "ok")
        self.assertIn("全局模式", by["kit"]["detail"])
        self.assertNotIn("kit:remote", by)
        self.assertNotIn("kit:url", by, "别的子模块的地址不算到套件头上")
        self.assertNotIn("kit:ref", by)
        self.assertEqual(by["claude_md"]["status"], "ok", "缺省 harnesses 含 claude-code：CLAUDE.md 照常生成")
        self.assertEqual(by["map"]["status"], "ok", "minimal 不强制 MAP.md")
        self.assertEqual(by["skeleton"]["status"], "ok")
        git_in(old, "add", "-A")
        git_in(old, "commit", "-q", "-m", "接入 LWK（global + minimal）")
        rep = doctor_workspace(old)
        self.assertTrue(rep["ok"], [c for c in rep["checks"] if c["status"] != "ok"])
        self.assertEqual(sync_workspace(old).changed, [])

    def test_workspace_alias_matches_generic(self):
        """profile 写 workspace 与 generic 完全等价（别名保留给旧配置）。"""
        cfg = self.load_ws_config()
        cfg["profile"] = "workspace"
        self.write_config(cfg)
        self.assertEqual(sync_workspace(self.ws).changed, [])
        st = self.statuses()
        self.assertEqual(st["skeleton"], "ok")
        self.assertEqual(st["map"], "ok")

    def test_kit_workspace_takes_priority_over_cwd(self):
        """直接运行套件检出里的 bin/lwk.py 时，套件所在的工作区优先于当前目录所在的工作区。

        套件自己可能就检出在某个工作区的子模块里（就地修复套件时就是这样跑测试的），
        所以两段都显式指定套件位置，结论不取决于测试从哪里运行。
        """
        import lwk
        import lwk.render as render_mod
        from lwk import cli  # noqa: F401

        other = self.base / "另一个工作区"
        init_workspace(other, kit_url=str(self.kit))
        kit_in_ws = self.ws / "lwk_v2"
        real_assets = lwk.KIT_ROOT
        cwd = os.getcwd()
        try:
            os.chdir(other)
            with patch.object(lwk, "KIT_ROOT", self.base / "不在工作区里的套件"):
                self.assertEqual(lwk.resolve_workspace_root(), other.resolve(), "套件不在工作区里时，按当前目录定位")
            with (
                patch.object(lwk, "KIT_ROOT", kit_in_ws),
                patch.object(install, "KIT_ROOT", kit_in_ws),
                patch.object(render_mod, "assets_root", lambda: real_assets),
                patch.object(sys, "argv", [str(kit_in_ws / "bin" / "lwk.py"), "sync"]),  # 以绝对路径调用套件副本
            ):
                self.assertEqual(lwk.resolve_workspace_root(), self.ws.resolve())
                self.assertEqual(sync_workspace(lwk.resolve_workspace_root()).changed, [])
        finally:
            os.chdir(cwd)

    def test_installed_command_prefers_cwd_workspace(self):
        """安装出来的 lwk 命令（含 pip install -e 的可编辑安装）：当前目录所在的工作区优先，找不到再退回套件所在的工作区。

        可编辑安装下套件代码仍在某个工作区的检出里；沿用“套件所在的工作区优先”，在别的 LWK 工作区里
        不带 --workspace 的命令会改到套件所在的工作区去。
        """
        import lwk

        other = self.base / "另一个工作区"
        init_workspace(other, kit_url=str(self.kit))
        kit_in_ws = self.ws / "lwk_v2"
        installed = self.base / "venv" / "Scripts" / "lwk.exe"  # 安装出来的命令入口，不在套件检出里
        cwd = os.getcwd()
        try:
            os.chdir(other)
            with patch.object(lwk, "KIT_ROOT", kit_in_ws), patch.object(sys, "argv", [str(installed), "doctor"]):
                self.assertEqual(lwk.resolve_workspace_root(), other.resolve(), "在别的工作区里敲 lwk，指向当前目录所在的工作区")
            os.chdir(self.base)  # 不在任何工作区里：base 下只有 self.ws 与 other 是工作区
            with patch.object(lwk, "KIT_ROOT", kit_in_ws), patch.object(sys, "argv", [str(installed), "doctor"]):
                self.assertEqual(lwk.resolve_workspace_root(), self.ws.resolve(), "当前目录不在工作区里：退回套件所在的工作区")
            with (
                patch.object(lwk, "KIT_ROOT", self.base / "site-packages" / "lwk"),
                patch.object(sys, "argv", [str(installed), "doctor"]),
            ):
                self.assertEqual(lwk.resolve_workspace_root(), self.base.resolve(), "非可编辑安装：两处都不是工作区，用当前目录")
        finally:
            os.chdir(cwd)

    def test_init_with_custom_kit_name(self):
        ws2 = self.base / "另一个工作区"
        init_workspace(ws2, kit_url=str(self.kit), kit_name="kit")
        self.assertTrue((ws2 / "kit" / "VERSION").is_file())
        cfg = json.loads((ws2 / ".lwk" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["kit"]["submodule"], "kit")
        self.assertIn("python -X utf8 kit/bin/lwk.py", (ws2 / "AGENTS.md").read_text(encoding="utf-8"))

    OTHER_SUBMODULE = '[submodule "other"]\n\tpath = vendor/other\n\turl = https://example.invalid/other.git\n\tbranch = main\n'

    def test_doctor_reads_the_kit_entry_among_several_submodules(self):
        """工作区里有多个子模块时，按套件目录取 .gitmodules 里对应的条目，别的子模块的地址、分支、路径都不算到套件头上。"""
        gm = self.ws / ".gitmodules"
        original = gm.read_text(encoding="utf-8")
        self.assertIn("branch = v2", original)

        gm.write_text(original + self.OTHER_SUBMODULE, encoding="utf-8")  # 别的子模块排在套件之后
        st = self.statuses()
        self.assertNotIn("kit:ref", st, "别的子模块跟踪 main，不是套件在跟踪")
        self.assertEqual(st["kit:url"], "warn", "套件地址是本机路径，提醒的是套件")
        self.assertNotIn("kit:ignored", st)
        entries = install.read_gitmodules(self.ws)
        self.assertEqual(
            {k: {f: v[f] for f in ("name", "branch", "path")} for k, v in entries.items()},
            {
                "lwk_v2": {"name": "lwk_v2", "branch": "v2", "path": "lwk_v2"},
                "vendor/other": {"name": "other", "branch": "main", "path": "vendor/other"},
            },
        )
        self.assertEqual(entries["vendor/other"]["url"], "https://example.invalid/other.git")
        self.assertTrue(install._is_local_url(entries["lwk_v2"]["url"]), "套件条目记的是本机的套件仓库")

        gm.write_text(self.OTHER_SUBMODULE + original, encoding="utf-8")  # 别的子模块排在套件之前，结论相同
        st = self.statuses()
        self.assertNotIn("kit:ref", st)
        self.assertEqual(st["kit:url"], "warn")

        # 换了别的子模块的分支不算；换了套件自己的分支才算
        gm.write_text(original + self.OTHER_SUBMODULE.replace("branch = main", "branch = v9"), encoding="utf-8")
        self.assertNotIn("kit:ref", self.statuses())
        gm.write_text(original.replace("branch = v2", "branch = v3") + self.OTHER_SUBMODULE, encoding="utf-8")
        self.assertEqual(self.check("kit:ref")["status"], "warn")
        self.assertIn(".gitmodules 跟踪 v3，配置为 v2", self.check("kit:ref")["detail"])

        # 被忽略的是别的子模块时，不能报成套件被忽略
        gi = self.ws / ".gitignore"
        text = gi.read_text(encoding="utf-8")
        gi.write_text("vendor/\n" + text, encoding="utf-8")
        self.assertNotIn("kit:ignored", self.statuses())
        gi.write_text("lwk_v2/\n" + text, encoding="utf-8")
        self.assertEqual(self.check("kit:ignored")["status"], "fail")
        self.assertIn("套件子模块 lwk_v2/ 被 .gitignore 忽略", self.check("kit:ignored")["detail"])

    def test_read_gitmodules_tolerates_missing_and_broken_files(self):
        ws = self.base / "没有子模块的目录"
        ws.mkdir()
        self.assertEqual(install.read_gitmodules(ws), {}, "没有 .gitmodules 时返回空字典")
        (ws / ".gitmodules").write_bytes(b"\xff\xfe\x00broken\n")
        self.assertEqual(install.read_gitmodules(ws), {}, "读不出的 .gitmodules 不抛错，返回空字典")
        (ws / ".gitmodules").write_text('[submodule "x"\npath = a\n', encoding="utf-8")
        self.assertEqual(install.read_gitmodules(ws), {}, "格式损坏时返回空字典")

    def _existing_project_with_crlf_file(self, name: str) -> Path:
        """一个已提交过 CRLF 文件、开着 autocrlf 的项目（Windows 上的常见形态）。"""
        old = self.base / name
        (old / "src").mkdir(parents=True)
        (old / "src" / "a.txt").write_bytes(b"1\r\n2\r\n")
        git_in(old, "init", "-b", "main")
        git_in(old, "config", "core.autocrlf", "true")
        git_in(old, "add", "-A")
        git_in(old, "commit", "-q", "-m", "init")
        return old

    def _touched_status(self, root: Path, rel: str) -> list:
        """时间戳变化后 git 会重新比对内容；返回提到该文件的状态行。"""
        st = os.stat(root / rel)
        os.utime(root / rel, (st.st_atime + 5, st.st_mtime + 5))
        return [line for line in git_in(root, "status", "--porcelain").splitlines() if rel in line]

    def test_existing_project_gets_scoped_gitattributes(self):
        """接入已有项目时不套用全仓库的换行规则，项目原有的 CRLF 文件不会显示为“已修改”。"""
        old = self._existing_project_with_crlf_file("已有项目")
        init_workspace(old, kit_url=str(self.kit))

        ga = (old / ".gitattributes").read_text(encoding="utf-8")
        self.assertNotIn("* -text", ga.splitlines(), "全仓库规则不能套到已有项目上")
        self.assertIn("/.lwk/config.json -text", ga)
        self.assertIn("/.agents/skills/lwk-dispatch/** -text", ga)
        self.assertEqual(self._touched_status(old, "src/a.txt"), [], "原有的 CRLF 文件不应显示为已修改")

    def test_user_gitattributes_is_untouched(self):
        old = self._existing_project_with_crlf_file("自带规则的项目")
        (old / ".gitattributes").write_bytes(b"*.bin binary\n")
        init_workspace(old, kit_url=str(self.kit))

        self.assertEqual((old / ".gitattributes").read_bytes(), b"*.bin binary\n", "项目自己的换行规则原样保留")

    def test_scoped_rules_keep_generated_files_byte_stable(self):
        """接入已有项目后，LWK 生成的文件检出时仍不做换行转换，项目自己的文件照旧跟随仓库设置。"""
        old = self._existing_project_with_crlf_file("接入后克隆")
        init_workspace(old, kit_url=str(self.kit))
        (old / "notes.txt").write_bytes(b"a\nb\n")  # 项目自己的文件
        git_in(old, "add", "-A")
        git_in(old, "commit", "-q", "-m", "接入")

        clone = self.base / "克隆"
        git_in(self.base, "-c", "core.autocrlf=true", "clone", "-q", str(old), str(clone))

        for rel in (SKILL_REL, ".lwk/config.json"):
            self.assertEqual((clone / rel).read_bytes(), (old / rel).read_bytes(), f"{rel} 检出后字节应一致")
        self.assertEqual((clone / "notes.txt").read_bytes(), b"a\r\nb\r\n", "对照：项目自己的文件仍按 autocrlf 转换")
        self.assertEqual(sync_workspace(clone).changed, [], "检出后 sync 不应重写受管文件")

    def test_sync_keeps_line_endings_of_existing_files(self):
        """用 CRLF 保存的受管文件，sync 刷新受管内容时不把整篇的行尾改成 LF；新建的仍用 LF。"""
        crlf_files = ("AGENTS.md", "CLAUDE.md", ".gitignore")
        for rel in crlf_files:
            path = self.ws / rel
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        agents = self.ws / "AGENTS.md"
        agents.write_bytes(b"# My project\r\n\r\nKeep my rules.\r\n\r\n" + agents.read_bytes())
        real_blocks = install.managed_blocks

        def bumped(ctx):  # 受管内容变一次，sync 才会重写这三个文件
            return {name: text + "\n（套件新版本多出的一行）" for name, text in real_blocks(ctx).items()}

        with patch.object(install, "managed_blocks", bumped):
            res = sync_workspace(self.ws)
            self.assertEqual(sorted(res.changed), sorted([*crlf_files, SKILL_REL]))
            for rel in crlf_files:
                data = (self.ws / rel).read_bytes()
                self.assertIn("（套件新版本多出的一行）".encode("utf-8"), data, f"{rel} 应被刷新")
                self.assertNotIn(b"\n", data.replace(b"\r\n", b""), f"{rel} 的行尾应保持 CRLF")
            self.assertTrue(agents.read_bytes().startswith(b"# My project\r\n\r\nKeep my rules.\r\n\r\n"), "受管段之外的内容原样保留")
            self.assertNotIn(b"\r\n", (self.ws / SKILL_REL).read_bytes(), "技能文件由套件整体生成，仍用 LF")
            self.assertEqual(sync_workspace(self.ws).changed, [], "再同步一次无改动")
            st = self.statuses()
            for name in ("agents", "claude_md", "gitignore", "skill"):
                self.assertEqual(st[name], "ok", name)

            (self.ws / "CLAUDE.md").unlink()
            sync_workspace(self.ws)
            self.assertNotIn(b"\r\n", (self.ws / "CLAUDE.md").read_bytes(), "删掉后重建的文件用 LF")

    def test_hooks_follow_config(self):
        """宿主 hook 配置跟着 hooksEnabled 走：启用才生成，停用清掉 LWK 条目；与用户共用的设置文件只动 LWK 的条目。"""
        self.assertEqual(self.check("hooks")["status"], "ok", "旧配置没写 hooksEnabled：视为未启用")
        self.assertIn("未启用宿主 hook", self.check("hooks")["detail"])
        self.assertEqual((self.ws / ".agents" / "hooks.json").exists(), False)

        cfg = self.load_ws_config()
        cfg["harnesses"] = ["claude-code", "antigravity"]
        cfg["hooksEnabled"] = True
        self.write_config(cfg)
        res = sync_workspace(self.ws)
        for rel in (".agents/hooks.json", ".claude/settings.json"):
            self.assertIn(rel, res.changed, rel)
        self.assertFalse((self.ws / ".claude" / "hooks.lwk.json").exists(), "不再生成宿主不读的留底文件，.claude/ 保持干净")
        self.assertEqual(self.check("hooks")["status"], "ok")
        self.assertEqual(sync_workspace(self.ws).changed, [], "再同步一次无改动")

        data = json.loads((self.ws / ".claude" / "settings.json").read_text(encoding="utf-8"))
        data["permissions"] = {"allow": ["Bash(git status)"]}
        data["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "./mine.sh"}]})
        (self.ws / ".claude" / "settings.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.assertEqual(self.statuses()["hooks"], "ok", "用户加了条目后设置文件仍与套件一致（合并时保留用户条目）")
        self.assertEqual(sync_workspace(self.ws).changed, [])

        cfg["hooksEnabled"] = False
        self.write_config(cfg)
        res = sync_workspace(self.ws)
        self.assertFalse((self.ws / ".agents" / "hooks.json").exists(), "停用后 hooks.json 里只剩 LWK 的组：整个文件删除")
        data = json.loads((self.ws / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(
            data["hooks"]["Stop"],
            [{"hooks": [{"type": "command", "command": "./mine.sh"}]}],
            "设置文件里只删 LWK 的条目，用户自己的保留",
        )
        self.assertEqual(data["permissions"], {"allow": ["Bash(git status)"]})
        self.assertEqual(self.check("hooks")["status"], "ok")

    def test_stale_hook_entries_are_warned_when_disabled(self):
        """hooksEnabled 关了但 LWK 条目还在（比如手改过配置）：doctor 提醒运行 sync 清理。"""
        cfg = self.load_ws_config()
        cfg["hooksEnabled"] = False
        self.write_config(cfg)
        (self.ws / ".agents" / "hooks.json").write_text(json.dumps({"lwk": {"Stop": []}}), encoding="utf-8")
        st = self.statuses()
        self.assertEqual(st["hooks"], "warn")
        self.assertIn(".agents/hooks.json", self.check("hooks")["detail"])

    def test_claude_code_disabled_skips_its_checks(self):
        """没启用 claude-code 时不生成也不核对 CLAUDE.md 与技能链接，必备文件也不含它们。"""
        cfg = self.load_ws_config()
        cfg["harnesses"] = ["generic"]
        self.write_config(cfg)
        sync_workspace(self.ws)
        st = self.statuses()
        self.assertNotIn("claude_md", st)
        self.assertNotIn("skills_link", st)
        self.assertEqual(st["assets"], "warn", "夹具未提交，assets 的提醒与 CLAUDE.md 无关")
        self.assertNotIn("CLAUDE.md", self.check("assets")["detail"], "必备文件清单不含 CLAUDE.md")
        self.assertTrue((self.ws / "CLAUDE.md").exists(), "已生成的文件保留不动，由用户决定去留")

    def test_cli_follows_install_mode(self):
        """受管文件里的命令跟着安装方式走：全局安装是 lwk；子模块方式保留 python -X utf8 …，并提示 macOS／Linux 上写作 python3。"""
        agents = self.ws / "AGENTS.md"
        self.assertIn("以 `python -X utf8 lwk_v2/bin/lwk.py` 调用（macOS／Linux 上命令里的 python 写作 python3）。", agents.read_text(encoding="utf-8"))

        cfg_path = self.ws / ".lwk" / "config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["installMode"] = "global"
        cfg_path.write_bytes(json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8"))
        self.assertEqual(sync_workspace(self.ws).changed, ["AGENTS.md"])
        text = agents.read_text(encoding="utf-8")
        managed = text.split(AGENTS_BEGIN, 1)[1].split(AGENTS_END, 1)[0]
        self.assertIn("套件**：全局安装的 `lwk` 命令，在工作区根目录以 `lwk` 调用。", managed)
        self.assertNotIn("python -X utf8", managed, "全局安装时托管段里的命令是 lwk")
        self.assertEqual(self.statuses()["agents"], "ok")
        self.assertEqual(sync_workspace(self.ws).changed, [])

        # 没写 installMode 的旧配置：记了套件子模块的按子模块方式算，否则按全局安装；不认识的值按没写处理
        for cfg, expected in (
            ({"kit": {"submodule": "kit"}}, "python -X utf8 kit/bin/lwk.py"),
            ({}, "lwk"),
            ({"installMode": "子模块", "kit": {"submodule": "lwk_v2"}}, "python -X utf8 lwk_v2/bin/lwk.py"),
            ({"installMode": "global", "kit": {"submodule": "lwk_v2"}}, "lwk"),
        ):
            with self.subTest(cfg=cfg):
                self.assertEqual(workspace_context(cfg)["cli"], expected)


class PacksAndWorkflowsTests(unittest.TestCase):
    """W4.4 的资产瘦身断言：活跃资产零 v1 引用，领域包归档且注明非活跃契约。"""

    V1_MARKS = (
        "lwk pack",
        "lwk accept",
        "HANDOFF.md",
        "DECISIONS.md",
        "LPIT",
        "t3_role",
        "pendingDecisions",
        "receipt.json",
        "forbidEngine",
        "model_tier",
        "default_isolation",
        "memoryChecks",
        "candidatePitfalls",
        "T3 ",
        "delegate_task",
        "F:/lead-worker-kit",
        "F:\\lead-worker-kit",
    )

    def test_active_assets_have_no_v1_references(self):
        bases = (KIT_ROOT / "packs" / "core", KIT_ROOT / "workflows")
        files = [p for base in bases for p in base.rglob("*") if p.is_file() and p.suffix in (".md", ".py", ".js", ".json")]
        self.assertGreater(len(files), 8, "活跃资产应存在")
        for path in files:
            text = path.read_text(encoding="utf-8")
            for mark in self.V1_MARKS:
                self.assertNotIn(mark, text, f"{path.relative_to(KIT_ROOT)} 仍含 v1 引用 {mark!r}")
        self.assertIn("lwk pkg create", (KIT_ROOT / "packs/core/roles/lead.md").read_text(encoding="utf-8"), "角色对齐 v2 命令")
        self.assertIn("args?.model", (KIT_ROOT / "workflows/parallel-extract.js").read_text(encoding="utf-8"), "工作流支持调档位")

    def test_domain_packs_are_archived(self):
        self.assertEqual(sorted(p.name for p in (KIT_ROOT / "packs").iterdir()), ["core"], "packs 只剩 core")
        legacy = KIT_ROOT / "docs" / "legacy-packs"
        self.assertEqual(
            sorted(p.name for p in legacy.iterdir() if p.is_dir()),
            ["data-ai", "planning", "research", "swe"],
        )
        readme = (legacy / "README.md").read_text(encoding="utf-8")
        self.assertIn("灵感参考", readme)
        self.assertIn("非活跃契约", readme)


class PatternTests(unittest.TestCase):
    def test_match_pattern(self):
        hits = {
            (".lwk/sandboxes/a/b.json", ".lwk/sandboxes/"),
            (".lwk/sandboxes", ".lwk/sandboxes/"),
            ("p/harness/tmp/x.py", "**/harness/tmp/"),
            ("harness/tmp/x.py", "**/harness/tmp/"),
            ("a/b.pyc", "*.pyc"),
            (".claude/skills", ".claude/skills"),
            (".claude/skills/x/SKILL.md", ".claude/skills"),
            (".lwk/writer.lock", ".lwk/writer.lock"),
            ("tmp/a", "tmp/"),
        }
        misses = {
            (".lwk/memory/a.md", ".lwk/sandboxes/"),
            ("harness/tool.py", "**/harness/tmp/"),
            (".lwk/config.json", ".lwk/config.local.json"),
            ("atmp/x", "tmp/"),
            ("a/b.py", "*.pyc"),
            (".lwk/records/T1/p1/order.json", ".lwk/views/"),
        }
        for rel, pat in hits:
            self.assertTrue(match_pattern(rel, pat), f"{rel} 应命中 {pat}")
        for rel, pat in misses:
            self.assertFalse(match_pattern(rel, pat), f"{rel} 不应命中 {pat}")


if __name__ == "__main__":
    unittest.main()
