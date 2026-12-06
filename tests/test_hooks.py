"""Hook 内核的行为测试：非 LWK 工作区静默放行、写白名单守界、提交前核查、回执核查、会话注入，
以及 Antigravity 与 Claude Code 两条链路的端到端翻译。

全部在临时目录里进行；需要 git 的用例在临时目录里 `git init`，不触碰真实仓库。环境变量
LWK_ACTIVE_PKG 在每个用例里显式设置或清除，不依赖运行环境。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT))

import lwk.hooks as hooks  # noqa: E402
from lwk import cli  # noqa: E402
from lwk.adapters import CanonicalHookEvent  # noqa: E402

GIT_IDENTITY = ("-c", "user.name=lwk-test", "-c", "user.email=lwk-test@example.invalid")
PKG = "pkg-t1"
GLOBS = ["doc/**", "*.md", "src/a.py"]


def git_in(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *GIT_IDENTITY, *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return res.stdout


class HookTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lwk_hooks_")
        self.ws = Path(self._tmp.name) / "工作区"
        self.ws.mkdir()
        self.write(".lwk/config.json", json.dumps({"schemaVersion": 2, "workspace": "演示", "profile": "generic"}))
        (self.ws / "doc").mkdir()
        self._env = patch.dict(os.environ)
        self._env.start()
        os.environ.pop("LWK_ACTIVE_PKG", None)  # 用例里显式设置，不继承运行环境

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def write(self, rel: str, text: str) -> Path:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def make_pkg(self, *, globs=GLOBS, meta: dict = None) -> None:
        data = meta if meta is not None else {
            "id": PKG,
            "status": "dispatched",
            "tier": "M",
            "goal": "写文档",
            "allowedWriteGlobs": globs,
        }
        self.write(f".lwk/records/{PKG}/meta.json", json.dumps(data, ensure_ascii=False))

    def ev(self, event: str, **kwargs) -> CanonicalHookEvent:
        return CanonicalHookEvent(event=event, **kwargs)


class NoLwkWorkspaceTests(HookTestBase):
    def test_plain_directory_is_silent_allow(self):
        plain = Path(self._tmp.name) / "普通项目"
        (plain / "src").mkdir(parents=True)
        for event in ("session-start", "pre-write", "pre-commit", "pre-stop"):
            with self.subTest(event=event):
                self.assertTrue(hooks.evaluate_hook(plain, self.ev(event, workspace_hint=str(plain))).allow)
        out, code = hooks.run_hook("antigravity", "PreToolUse", json.dumps({"cwd": str(plain)}))
        self.assertEqual((out, code), ("", 0))

    def test_hint_outside_any_workspace_does_not_fall_back_to_the_kits_own(self):
        """套件检出在真实工作区里：提示目录不属于任何 LWK 工作区时必须静默放行，不能回落到套件自己的工作区。"""
        plain = Path(self._tmp.name) / "外部"
        plain.mkdir()
        out, code = hooks.run_hook("claude-code", "PreToolUse", json.dumps({"cwd": str(plain), "tool_name": "Write", "tool_input": {"file_path": str(plain / "x.md")}}))
        self.assertEqual((out, code), ("", 0))

    def test_no_hint_only_looks_at_cwd(self):
        """宿主没给目录提示时只按当前目录找，不回落到套件所在的工作区。

        直接运行套件脚本时，命令的默认定位是“套件所在的工作区优先”；hook 不适用这一条：
        那边有活跃写包时，无关目录里的写入会被误拦。
        """
        import lwk

        self.make_pkg()  # 把套件“检出”在 self.ws 里，这边再放一个活跃写包
        outside = Path(self._tmp.name) / "无关目录"
        outside.mkdir()
        script = [str(self.ws / "lwk_v2" / "bin" / "lwk.py"), "hook", "claude-code", "PreToolUse"]

        def write(path: str) -> str:
            return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": path}})

        cwd = os.getcwd()
        try:
            with (
                patch.object(lwk, "KIT_ROOT", self.ws / "lwk_v2"),
                patch.object(sys, "argv", script),
                patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}),
            ):
                os.chdir(outside)
                self.assertIsNone(hooks.resolve_hook_workspace(None))
                self.assertEqual(hooks.run_hook("claude-code", "PreToolUse", write("x.md")), ("", 0), "无关目录里的写入静默放行")
                os.chdir(self.ws)
                self.assertEqual(hooks.resolve_hook_workspace(None), self.ws.resolve(), "当前目录在工作区里就按它定位")
                out, _ = hooks.run_hook("claude-code", "PreToolUse", write("src/b.txt"))
                self.assertIn("deny", out, "工作区里的越界写入照拦")
        finally:
            os.chdir(cwd)

    def test_hint_walks_up_to_the_workspace(self):
        deep = self.ws / "doc" / "deep"
        deep.mkdir()
        out, code = hooks.run_hook("generic", "pre-write", json.dumps({"cwd": str(deep)}), dry_run=True)
        self.assertEqual((json.loads(out)["workspace"], code), (str(self.ws).replace("\\", "/"), 0))

    def test_broken_or_foreign_config_is_silent_allow(self):
        self.write(".lwk/config.json", "{not json")
        self.assertTrue(hooks.evaluate_hook(self.ws, self.ev("pre-write")).allow)
        self.write(".lwk/config.json", '{"schemaVersion": 1}')
        self.assertTrue(hooks.evaluate_hook(self.ws, self.ev("pre-write")).allow)

    def test_unknown_event_is_allowed(self):
        self.assertTrue(hooks.evaluate_hook(self.ws, self.ev("post-tool-use")).allow)


class GlobTests(unittest.TestCase):
    CASES = {
        ("doc/a.md", "doc/**"): True,
        ("doc/x/y.md", "doc/**"): True,
        ("docx/a.md", "doc/**"): False,
        ("a.md", "*.md"): True,
        ("x/a.md", "*.md"): False,
        ("src/a.py", "src/a.py"): True,
        ("src/b.py", "src/a.py"): False,
        ("x/y/z.py", "**/*.py"): True,
        ("z.py", "**/*.py"): True,
        ("src/a1.py", "src/a?.py"): True,
        ("src/ab.py", "src/a?.py"): True,
        ("src/a12.py", "src/a?.py"): False,
        ("harness/x", "harness/"): True,
        ("harness/x/y", "harness/"): True,
        ("harnessx", "harness/"): False,
    }

    def test_cases(self):
        for (rel, pat), expected in self.CASES.items():
            with self.subTest(rel=rel, pat=pat):
                self.assertEqual(hooks.glob_match(rel, pat), expected)


class PreWriteTests(HookTestBase):
    def test_no_active_pkg_is_daily_work(self):
        d = hooks.evaluate_hook(self.ws, self.ev("pre-write", target_paths=(str(self.ws / "随便.txt"),)))
        self.assertTrue(d.allow)

    def test_out_of_globs_is_denied_and_globs_are_listed(self):
        self.make_pkg()
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            d = hooks.evaluate_hook(self.ws, self.ev("pre-write", target_paths=("src/b.py",)))
        self.assertFalse(d.allow)
        self.assertIn("越界写入", d.reason)
        self.assertIn(PKG, d.reason)
        for g in GLOBS:
            self.assertIn(g, d.reason, "理由里写明授权白名单")

    def test_in_globs_is_allowed_with_separators_and_chinese(self):
        self.make_pkg(globs=["doc/**", "任务/*.md", "src/a.py"])
        self.write("任务/说明.md", "x")
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            d = hooks.evaluate_hook(
                self.ws,
                self.ev("pre-write", target_paths=("doc/方案.md", "doc/子/表.md", str(self.ws / "任务" / "说明.md"), ".\\src\\a.py")),
            )
        self.assertTrue(d.allow, d.reason)

    def test_outside_workspace_is_denied(self):
        self.make_pkg()
        outside = Path(self._tmp.name) / "别处.md"
        outside.write_text("x", encoding="utf-8")
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            d = hooks.evaluate_hook(self.ws, self.ev("pre-write", target_paths=(str(outside),)))
        self.assertFalse(d.allow)
        self.assertIn("不在工作区内", d.reason)

    def test_unreadable_meta_fails_closed(self):
        self.write(f".lwk/records/{PKG}/meta.json", "{broken")
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            d = hooks.evaluate_hook(self.ws, self.ev("pre-write", target_paths=("doc/a.md",)))
        self.assertFalse(d.allow)
        self.assertIn("meta.json 读不出", d.reason)

    def test_empty_globs_allow_nothing_but_the_package_itself(self):
        self.make_pkg(globs=[])
        self.write(f".lwk/records/{PKG}/receipt.md", "回执")
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            own = hooks.evaluate_hook(self.ws, self.ev("pre-write", target_paths=(f".lwk/records/{PKG}/receipt.md",)))
            other = hooks.evaluate_hook(self.ws, self.ev("pre-write", target_paths=("doc/a.md",)))
        self.assertTrue(own.allow, "回执写在自己的包目录里，不必列入白名单")
        self.assertFalse(other.allow)

    def test_cache_file_activation_also_gates(self):
        self.make_pkg()
        self.write(".lwk/cache/active_pkg", PKG)
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": ""}):
            d = hooks.evaluate_hook(self.ws, self.ev("pre-write", target_paths=("src/b.py",)))
        self.assertFalse(d.allow)


class PreCommitTests(HookTestBase):
    def setUp(self):
        super().setUp()
        git_in(self.ws, "init", "-b", "main")
        self.write("keep.txt", "x")
        git_in(self.ws, "add", "-A")
        git_in(self.ws, "commit", "-q", "-m", "init")

    def test_only_real_commits_trigger(self):
        for cmd in ("git status", "ls", "git commit --dry-run -m x", "git add -A", "echo git commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(hooks.evaluate_hook(self.ws, self.ev("pre-commit", command_line=cmd)).allow)

    def test_staged_runtime_file_is_denied(self):
        self.write(".lwk/cache/junk.json", "{}")
        git_in(self.ws, "add", "-f", ".lwk/cache/junk.json")
        d = hooks.evaluate_hook(self.ws, self.ev("pre-commit", command_line="git commit -m x"))
        self.assertFalse(d.allow)
        self.assertIn("运行态文件", d.reason)
        self.assertIn(".lwk/cache/junk.json", d.reason)

    def test_broken_memory_card_blocks_commit(self):
        self.write(".lwk/memory/broken.md", "没有 front matter\n")
        d = hooks.evaluate_hook(self.ws, self.ev("pre-commit", command_line="git commit -m x"))
        self.assertFalse(d.allow)
        self.assertIn("记忆卡", d.reason)

    def test_clean_commit_is_allowed(self):
        self.write("doc/note.md", "说明")
        git_in(self.ws, "add", "-A")
        self.assertTrue(hooks.evaluate_hook(self.ws, self.ev("pre-commit", command_line="git commit -m \"docs: 说明\"")).allow)

    def test_chinese_path_in_staging_is_reported_verbatim(self):
        self.write(".lwk/sandboxes/草稿.md", "x")
        git_in(self.ws, "add", "-f", ".lwk/sandboxes/草稿.md")
        d = hooks.evaluate_hook(self.ws, self.ev("pre-commit", command_line="git commit -m x"))
        self.assertFalse(d.allow)
        self.assertIn(".lwk/sandboxes/草稿.md", d.reason)


class PreStopTests(HookTestBase):
    def test_lead_session_is_not_blocked(self):
        """只有文件级激活、环境变量没认领包时（Lead 的会话），停止不被拦。"""
        self.make_pkg()
        self.write(".lwk/cache/active_pkg", PKG)
        self.assertTrue(hooks.evaluate_hook(self.ws, self.ev("pre-stop")).allow)

    def test_missing_receipt_blocks_the_executor(self):
        self.make_pkg()
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            d = hooks.evaluate_hook(self.ws, self.ev("pre-stop"))
        self.assertFalse(d.allow)
        self.assertIn("回执还没落盘", d.reason)

    def test_placeholder_receipt_blocks(self):
        self.make_pkg()
        self.write(f".lwk/records/{PKG}/receipt.md", "## 交付物\n\n（待填写）\n")
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            d = hooks.evaluate_hook(self.ws, self.ev("pre-stop"))
        self.assertFalse(d.allow)
        self.assertIn("占位模板", d.reason)

    def test_filled_receipt_allows(self):
        self.make_pkg()
        self.write(f".lwk/records/{PKG}/receipt.md", "## 交付物\n\ndoc/a.md 已写。\n")
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            self.assertTrue(hooks.evaluate_hook(self.ws, self.ev("pre-stop")).allow)

    def test_continuation_does_not_loop(self):
        """宿主已经在因为本检查续跑：不再拦，防死循环。"""
        self.make_pkg()
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            d = hooks.evaluate_hook(self.ws, self.ev("pre-stop", raw_meta={"stop_hook_active": True}))
        self.assertTrue(d.allow)


class SessionStartTests(HookTestBase):
    def test_protocols_and_active_pkg_are_injected(self):
        self.write(
            ".lwk/memory/PRO-001.md",
            "---\nid: PRO-001\nkind: protocol\ntitle: 推送前先经用户确认\nstatus: active\n---\n\n## 要求\n\n把待推送的提交报给用户，同意后再推。\n",
        )
        self.write(".lwk/memory/PRO-002.md", "---\nid: PRO-002\nkind: protocol\ntitle: 还是骨架的协议\nstatus: active\n---\n\n## 要求\n\n（必须怎么做。）\n")
        self.make_pkg()
        self.write(".lwk/cache/active_pkg", PKG)
        d = hooks.evaluate_hook(self.ws, self.ev("session-start"))
        self.assertTrue(d.allow)
        self.assertIn("PRO-001 推送前先经用户确认：把待推送的提交报给用户，同意后再推。", d.inject_text)
        self.assertIn("PRO-002 还是骨架的协议", d.inject_text, "正文还是骨架的协议只念标题")
        self.assertNotIn("（必须怎么做。）", d.inject_text)
        self.assertIn(f"活跃派发包 {PKG}（M／dispatched）：写文档", d.inject_text)
        self.assertIn("doc/**", d.inject_text)

    def test_no_protocols_says_so(self):
        d = hooks.evaluate_hook(self.ws, self.ev("session-start"))
        self.assertIn("还没有常驻协议", d.inject_text)

    def test_prototype_mode_is_injected(self):
        cfg = json.loads((self.ws / ".lwk" / "config.json").read_text(encoding="utf-8"))
        cfg["workflowMode"] = "prototype"
        self.write(".lwk/config.json", json.dumps(cfg, ensure_ascii=False))
        d = hooks.evaluate_hook(self.ws, self.ev("session-start"))
        self.assertTrue(d.allow)
        self.assertIn("当前工作模式：prototype", d.inject_text)
        self.assertIn("常驻协议与外部只读红线仍生效", d.inject_text)

    def test_production_and_legacy_config_do_not_inject_mode_hint(self):
        """production 与没写 workflowMode 的旧配置保持原样：不追加模式提示行。"""
        cfg = json.loads((self.ws / ".lwk" / "config.json").read_text(encoding="utf-8"))
        cfg["workflowMode"] = "production"
        self.write(".lwk/config.json", json.dumps(cfg, ensure_ascii=False))
        self.assertNotIn("当前工作模式", hooks.evaluate_hook(self.ws, self.ev("session-start")).inject_text)

        cfg.pop("workflowMode")
        self.write(".lwk/config.json", json.dumps(cfg, ensure_ascii=False))
        self.assertNotIn("当前工作模式", hooks.evaluate_hook(self.ws, self.ev("session-start")).inject_text)


class EndToEndTests(HookTestBase):
    """从宿主的 stdin JSON 进、到宿主的 stdout JSON 出，整条链路走通。"""

    def test_antigravity_pre_write_denies_out_of_globs(self):
        self.make_pkg()
        self.write(".lwk/cache/active_pkg", PKG)
        raw = json.dumps(
            {"cwd": str(self.ws), "toolCall": {"name": "write_file", "args": {"Path": str(self.ws / "src" / "b.py"), "Content": "x"}}}
        )
        out, code = hooks.run_hook("antigravity", "PreToolUse", raw)
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["decision"], "deny")
        self.assertIn("越界写入", data["reason"])

    def test_claude_code_pre_write_denies_and_pre_stop_blocks(self):
        self.make_pkg()
        self.write(".lwk/cache/active_pkg", PKG)
        raw = json.dumps({"cwd": str(self.ws), "tool_name": "Write", "tool_input": {"file_path": str(self.ws / "src" / "b.py")}})
        out, code = hooks.run_hook("claude-code", "PreToolUse", raw)
        data = json.loads(out)
        self.assertEqual((code, data["hookSpecificOutput"]["permissionDecision"]), (0, "deny"))
        self.assertIn("越界写入", data["hookSpecificOutput"]["permissionDecisionReason"])

        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            out, code = hooks.run_hook("claude-code", "Stop", json.dumps({"cwd": str(self.ws), "stop_hook_active": False}))
        self.assertEqual(code, 0)
        blocked = json.loads(out)
        self.assertEqual(blocked["decision"], "block")
        self.assertIn("回执还没落盘", blocked["reason"])

    def test_generic_blocks_with_exit_two(self):
        self.make_pkg()
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            out, code = hooks.run_hook("generic", "pre-write", json.dumps({"cwd": str(self.ws), "target_paths": ["src/b.py"]}))
        data = json.loads(out)
        self.assertEqual((code, data["allow"]), (2, False))

    def test_dry_run_prints_diagnostics_and_exits_zero(self):
        self.make_pkg()
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            out, code = hooks.run_hook("antigravity", "PreToolUse", json.dumps({"cwd": str(self.ws), "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m x"}}}), dry_run=True)
        data = json.loads(out)
        self.assertEqual((code, data["event"], data["workspace"], data["command"]), (0, "pre-commit", str(self.ws).replace("\\", "/"), "git commit -m x"))
        self.assertTrue(data["allow"], "干跑只诊断，不真的拦")

    def test_explicit_workspace_wins_over_hint(self):
        self.make_pkg()
        raw = json.dumps({"cwd": str(self.ws / "doc"), "tool_name": "write", "target_paths": ["src/b.py"]})
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            out, _ = hooks.run_hook("generic", "pre-write", raw, workspace=str(self.ws), dry_run=True)
        data = json.loads(out)
        self.assertEqual(data["workspace"], str(self.ws).replace("\\", "/"))
        self.assertFalse(data["allow"], "相对路径按显式工作区解析")


class CliHookTests(HookTestBase):
    """`lwk hook` 命令行：文件与标准输入两种喂法、退出码、干跑。"""

    def cli(self, *args: str, stdin_text: str = ""):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO

        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", StringIO(stdin_text)):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_hook_command_reads_file_and_stdin(self):
        self.make_pkg()
        self.write(".lwk/cache/active_pkg", PKG)
        inp = self.write("input.json", json.dumps({"cwd": str(self.ws), "target_paths": ["src/b.py"]}))
        code, out, err = self.cli("hook", "generic", "pre-write", "--workspace", str(self.ws), "--input-file", str(inp))
        self.assertEqual((code, json.loads(out)["allow"]), (2, False))
        self.assertIn("拦截", err)

        raw = json.dumps({"cwd": str(self.ws), "tool_name": "Write", "tool_input": {"file_path": str(self.ws / "src" / "b.py")}})
        code, out, err = self.cli("hook", "claude-code", "PreToolUse", "--workspace", str(self.ws), stdin_text=raw)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_hook_dry_run_exits_zero(self):
        self.make_pkg()
        self.write(".lwk/cache/active_pkg", PKG)
        inp = self.write("input.json", json.dumps({"cwd": str(self.ws), "target_paths": ["src/b.py"]}))
        code, out, err = self.cli(
            "hook", "generic", "pre-write", "--workspace", str(self.ws), "--input-file", str(inp), "--dry-run"
        )
        data = json.loads(out)
        self.assertEqual((code, data["allow"], data["workspace"]), (0, False, str(self.ws).replace("\\", "/")), "干跑只诊断，退出码 0")

    def test_hook_non_lwk_directory_is_silent(self):
        plain = Path(self._tmp.name) / "普通"
        plain.mkdir()
        code, out, err = self.cli("hook", "antigravity", "PreToolUse", "--workspace", str(plain), stdin_text="{}")
        self.assertEqual((code, out), (0, ""))


if __name__ == "__main__":
    unittest.main()
