"""适配器的契约测试：遍历所有已注册的适配器核对能力声明、配置生成与双向翻译；两个宿主的协议细节按官方文档逐项断言。

全部在临时目录里进行，不触碰真实工作区。
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT))

from lwk import cli  # noqa: E402
import lwk.adapters as adapters  # noqa: E402
from lwk.adapters import (  # noqa: E402
    ADAPTERS,
    EVENTS,
    CanonicalHookDecision,
    CanonicalHookEvent,
    get_adapter,
    list_adapters,
    normalize_event,
)
from lwk.adapters.antigravity import GROUP, HOOK_FILE, TOOL_MATCHER, AntigravityAdapter  # noqa: E402
from lwk.adapters.claude_code import SETTINGS_FILE, ClaudeCodeAdapter  # noqa: E402
from lwk.adapters.generic import GenericAdapter  # noqa: E402

CLI = "python -X utf8 lwk_v2/bin/lwk.py"
CLI_FOR_HOOK = "python -X utf8 ../lwk_v2/bin/lwk.py"  # Antigravity 的 hook 工作目录是 .agents/，相对命令带 ../
CLI_IN_PROJECT = 'python -X utf8 "${CLAUDE_PROJECT_DIR}/lwk_v2/bin/lwk.py"'
BAD_STDIN = ("", "   ", "not json", "123", "[1]", '"x"', "{}", "null", '{"toolCall": "x", "tool_input": 5}')
CAPABILITY_FLAGS = (
    "needs_claude_skill_link",
    "supports_hooks",
    "supports_subagent_isolation",
    "supports_readonly_subagent",
    "supports_workflow_fanout",
    "supports_cross_model_review",
)


class AdapterTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lwk_adapters_")
        self.ws = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel: str, text: str) -> Path:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def install(self, adapter, cli: str = CLI) -> dict:
        """按 hook_config_files 的结果落盘，返回它。"""
        files = adapter.hook_config_files(self.ws, cli)
        for rel, text in files.items():
            self.write(rel, text)
        return files


class ContractTests(AdapterTestBase):
    def test_registry_and_capabilities(self):
        self.assertEqual(sorted(ADAPTERS), ["antigravity", "claude-code", "generic"])
        for adapter in list_adapters():
            caps = adapter.capabilities
            with self.subTest(adapter=caps.name):
                self.assertIs(get_adapter(caps.name), adapter)
                for name in ("display_name", "rule_file", "skill_dir"):
                    self.assertTrue(getattr(caps, name), name)
                for flag in CAPABILITY_FLAGS:
                    self.assertIsInstance(getattr(caps, flag), bool, flag)
                guide = adapter.dispatch_guide({"cli": CLI})
                self.assertIn("盲审", guide)
                self.assertIn("challenger", guide)
                self.assertIn(CLI, guide)
                self.assertEqual(bool(adapter.hook_config_files(self.ws, CLI)), caps.supports_hooks, "支持 Hook 的宿主才生成配置文件")
        with self.assertRaises(ValueError):
            get_adapter("no-such-host")

    def test_translate_in_never_crashes(self):
        """宿主没给数据或给了坏数据时得到空事件，不抛错：hook 崩溃会挡住用户正常的编辑与提交。"""
        for adapter in list_adapters():
            for event in ("SessionStart", "PreToolUse", "Stop", "PostToolUse", *EVENTS, "nonsense", ""):
                for raw in BAD_STDIN:
                    with self.subTest(adapter=adapter.capabilities.name, event=event, raw=raw):
                        ev = adapter.translate_hook_in(event, raw)
                        self.assertIsInstance(ev, CanonicalHookEvent)
                        self.assertEqual((ev.target_paths, ev.command_line, ev.workspace_hint), ((), "", None))

    def test_allow_is_silent_with_exit_zero(self):
        """放行时输出空文本、退出码 0：对宿主来说与没装 hook 一样。"""
        for adapter in list_adapters():
            for event in (*EVENTS, "whatever"):
                with self.subTest(adapter=adapter.capabilities.name, event=event):
                    self.assertEqual(adapter.translate_hook_out(event, CanonicalHookDecision(allow=True)), ("", 0))

    def test_event_names_are_normalized(self):
        self.assertEqual(normalize_event("SessionStart"), ("session-start", False))
        self.assertEqual(normalize_event("PreToolUse"), ("pre-write", True))
        self.assertEqual(normalize_event("Stop"), ("pre-stop", False))
        self.assertEqual(normalize_event(" pre-commit "), ("pre-commit", False))
        self.assertEqual(normalize_event("PostToolUse"), ("PostToolUse", False), "认不出的事件名原样带回，由内核放行")

    def test_hook_files_are_project_level(self):
        """Hook 只注册到项目级配置：适配器生成的文件都在工作区内，不写用户级配置（如 ~/.claude、~/.gemini）。"""
        for adapter in list_adapters():
            with self.subTest(adapter=adapter.capabilities.name):
                self.install(adapter)
                for rel in (*adapter.hook_config_files(self.ws, CLI), *adapter.removed_hook_files(self.ws)):
                    self.assertFalse(Path(rel).is_absolute() or rel.startswith(("../", "~")), rel)
                    self.assertFalse(re.match(r"^[A-Za-z]:", rel), rel)

    def test_detect_harnesses(self):
        self.assertEqual(adapters.detect_harnesses(self.ws), ["generic"], "没有任何宿主痕迹时只剩通用")
        self.write(".claude/settings.local.json", "{}")
        self.assertIn("claude-code", adapters.detect_harnesses(self.ws))
        self.write(HOOK_FILE, "{}")
        self.assertIn("antigravity", adapters.detect_harnesses(self.ws))


class AntigravityProtocolTests(AdapterTestBase):
    def setUp(self):
        super().setUp()
        self.a = AntigravityAdapter()

    def test_stdin_is_translated(self):
        raw = json.dumps(
            {
                "hookEventName": "PreToolUse",
                "cwd": "C:\\ws",
                "conversationId": "c1",
                "toolCall": {"id": "t1", "name": "write_file", "args": {"Path": "C:\\ws\\a.md", "Content": "x", "Overwrite": False}},
            }
        )
        ev = self.a.translate_hook_in("PreToolUse", raw)
        self.assertEqual((ev.event, ev.tool_name, ev.target_paths, ev.workspace_hint), ("pre-write", "write_file", ("C:\\ws\\a.md",), "C:\\ws"))

        raw = json.dumps({"toolCall": {"name": "edit_file", "args": {"Path": "C:\\ws\\b.md", "Target": "1", "Replacement": "2"}}})
        self.assertEqual(self.a.translate_hook_in("PreToolUse", raw).target_paths, ("C:\\ws\\b.md",))

        raw = json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m x"}}})
        ev = self.a.translate_hook_in("PreToolUse", raw)
        self.assertEqual((ev.event, ev.command_line, ev.target_paths), ("pre-commit", "git commit -m x", ()))

        raw = json.dumps(
            {"hookEventName": "Stop", "workspacePaths": ["C:\\ws", "C:\\other"], "continuationActive": True, "terminationReason": "NO_TOOL_CALL"}
        )
        ev = self.a.translate_hook_in("Stop", raw)
        self.assertEqual((ev.event, ev.workspace_hint, ev.raw_meta), ("pre-stop", "C:\\ws", {"stop_hook_active": True}))

    def test_decisions_go_through_stdout_json(self):
        deny = CanonicalHookDecision(allow=False, reason="越界：x.md")
        for event, expected in (
            ("pre-write", {"decision": "deny", "reason": "越界：x.md"}),
            ("pre-commit", {"decision": "deny", "reason": "越界：x.md"}),
            ("pre-stop", {"decision": "continue", "reason": "越界：x.md"}),
        ):
            with self.subTest(event=event):
                out, code = self.a.translate_hook_out(event, deny)
                self.assertEqual((json.loads(out), code), (expected, 0))
        out, code = self.a.translate_hook_out("session-start", CanonicalHookDecision(inject_text="协议要点"))
        self.assertEqual((json.loads(out), code), ({"injectSteps": [{"systemMessage": {"systemMessage": "协议要点"}}]}, 0))

    def test_hook_config_keeps_the_users_own_groups(self):
        mine = {"my-linter": {"PostToolUse": [{"matcher": "run_command", "hooks": [{"type": "command", "command": "./lint.sh"}]}]}}
        self.write(HOOK_FILE, json.dumps(mine))
        files = self.a.hook_config_files(self.ws, CLI)
        data = json.loads(files[HOOK_FILE])
        self.assertEqual(data["my-linter"], mine["my-linter"])
        group = data[GROUP]
        self.assertEqual(group["SessionStart"], [{"type": "command", "command": f"{CLI_FOR_HOOK} hook antigravity SessionStart"}])
        self.assertEqual(
            group["PreToolUse"],
            [{"matcher": TOOL_MATCHER, "hooks": [{"type": "command", "command": f"{CLI_FOR_HOOK} hook antigravity PreToolUse", "timeout": 10}]}],
            "hook 的工作目录是 .agents/：相对命令带 ../ 才指得到套件",
        )
        self.assertEqual(group["Stop"], [{"type": "command", "command": f"{CLI_FOR_HOOK} hook antigravity Stop", "timeout": 10}])
        self.write(HOOK_FILE, files[HOOK_FILE])
        self.assertEqual(self.a.hook_config_files(self.ws, CLI), files, "再生成一次内容不变")

    def test_global_cli_is_used_as_is(self):
        files = self.a.hook_config_files(self.ws, "lwk")
        group = json.loads(files[HOOK_FILE])[GROUP]
        self.assertEqual(group["Stop"][0]["command"], "lwk hook antigravity Stop", "全局安装的命令不带路径前缀")

    def test_hook_config_never_touches_an_unreadable_file(self):
        path = self.write(HOOK_FILE, "{not json")
        with self.assertRaises(ValueError):
            self.a.hook_config_files(self.ws, CLI)
        self.assertEqual(path.read_text(encoding="utf-8"), "{not json")
        self.assertEqual(self.a.removed_hook_files(self.ws), {})

    def test_removing_leaves_the_users_own_groups(self):
        self.install(self.a)
        self.assertEqual(self.a.removed_hook_files(self.ws), {HOOK_FILE: None}, "文件里只有 LWK 的组：整个文件删掉")
        self.write(HOOK_FILE, json.dumps({"mine": {"Stop": []}, GROUP: {}}))
        self.assertEqual(json.loads(self.a.removed_hook_files(self.ws)[HOOK_FILE]), {"mine": {"Stop": []}})
        self.write(HOOK_FILE, json.dumps({"mine": {"Stop": []}}))
        self.assertEqual(self.a.removed_hook_files(self.ws), {}, "没有 LWK 的组时不动文件")


class ClaudeCodeProtocolTests(AdapterTestBase):
    def setUp(self):
        super().setUp()
        self.c = ClaudeCodeAdapter()

    def test_stdin_is_translated(self):
        raw = json.dumps(
            {
                "hook_event_name": "PreToolUse",
                "session_id": "s1",
                "cwd": "F:\\ws",
                "tool_name": "Edit",
                "tool_use_id": "t1",
                "tool_input": {"file_path": "F:\\ws\\a.md", "old_string": "1", "new_string": "2"},
            }
        )
        ev = self.c.translate_hook_in("PreToolUse", raw)
        self.assertEqual((ev.event, ev.tool_name, ev.target_paths, ev.workspace_hint), ("pre-write", "Edit", ("F:\\ws\\a.md",), "F:\\ws"))

        for tool in ("Bash", "PowerShell"):
            raw = json.dumps({"tool_name": tool, "tool_input": {"command": "git commit -m x", "description": "提交"}})
            ev = self.c.translate_hook_in("PreToolUse", raw)
            self.assertEqual((ev.event, ev.command_line), ("pre-commit", "git commit -m x"), tool)

        raw = json.dumps({"hook_event_name": "Stop", "stop_hook_active": True, "last_assistant_message": "做完了"})
        ev = self.c.translate_hook_in("Stop", raw)
        self.assertEqual((ev.event, ev.raw_meta), ("pre-stop", {"stop_hook_active": True}))

    def test_decisions_go_through_stdout_json(self):
        deny = CanonicalHookDecision(allow=False, reason="越界：x.md")
        out, code = self.c.translate_hook_out("pre-write", deny)
        self.assertEqual(
            (json.loads(out), code),
            ({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "越界：x.md"}}, 0),
        )
        self.assertEqual(json.loads(self.c.translate_hook_out("pre-commit", deny)[0])["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(json.loads(self.c.translate_hook_out("pre-stop", deny)[0]), {"decision": "block", "reason": "越界：x.md"})
        out, code = self.c.translate_hook_out("session-start", CanonicalHookDecision(inject_text="协议要点"))
        self.assertEqual((json.loads(out), code), ({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "协议要点"}}, 0))

    def test_settings_merge_keeps_everything_else(self):
        """设置文件与用户共用：只增删 LWK 自己的条目，权限与其他 hook 原样保留，旧的 LWK 条目被换掉而不是叠加。"""
        mine = {
            "permissions": {"allow": ["Bash(git status)"]},
            "hooks": {
                "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "./mine.sh"}]}],
                "Stop": [{"hooks": [{"type": "command", "command": "lwk hook claude-code Stop", "timeout": 3}]}],
            },
        }
        self.write(SETTINGS_FILE, json.dumps(mine))
        files = self.c.hook_config_files(self.ws, CLI)
        data = json.loads(files[SETTINGS_FILE])
        self.assertEqual(data["permissions"], mine["permissions"])
        hooks = data["hooks"]
        self.assertEqual(hooks["PreToolUse"][0], mine["hooks"]["PreToolUse"][0], "用户自己的条目排在前面、原样保留")
        self.assertEqual([e["matcher"] for e in hooks["PreToolUse"][1:]], ["Write|Edit|NotebookEdit", "Bash|PowerShell"])
        self.assertEqual(len(hooks["Stop"]), 1, "旧的 LWK 条目被换成新的，不重复")
        lwk_commands = [h["command"] for entries in hooks.values() for e in entries for h in e["hooks"] if "hook claude-code" in h["command"]]
        self.assertEqual(
            sorted(lwk_commands),
            sorted(f"{CLI_IN_PROJECT} hook claude-code {e}" for e in ("SessionStart", "PreToolUse", "PreToolUse", "Stop")),
            "命令带 ${CLAUDE_PROJECT_DIR}：hook 不保证在哪个目录运行",
        )
        self.assertEqual(sorted(files), [SETTINGS_FILE], "只生成设置文件这一个文件，.claude/ 目录保持干净")
        self.write(SETTINGS_FILE, files[SETTINGS_FILE])
        self.assertEqual(self.c.hook_config_files(self.ws, CLI), files, "再生成一次内容不变")

    def test_settings_file_is_created_when_missing(self):
        self.assertEqual(list(json.loads(self.c.hook_config_files(self.ws, CLI)[SETTINGS_FILE])), ["hooks"])

    def test_global_cli_is_used_as_is(self):
        data = json.loads(self.c.hook_config_files(self.ws, "lwk")[SETTINGS_FILE])
        self.assertEqual(data["hooks"]["Stop"][0]["hooks"][0]["command"], "lwk hook claude-code Stop")

    def test_unreadable_settings_are_left_alone(self):
        for broken in ("{not json", "[1, 2]", '{"hooks": []}', '{"hooks": {"Stop": {"not": "a list"}}}'):
            with self.subTest(broken=broken):
                path = self.write(SETTINGS_FILE, broken)
                with self.assertRaises(ValueError):
                    self.c.hook_config_files(self.ws, CLI)
                self.assertEqual(path.read_text(encoding="utf-8"), broken)
                self.assertEqual(self.c.removed_hook_files(self.ws), {})

    def test_removing_strips_only_lwk_entries(self):
        self.install(self.c)
        mine = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "./mine.sh"}]}]}
        data = json.loads((self.ws / SETTINGS_FILE).read_text(encoding="utf-8"))
        data["hooks"].update(mine)
        data["permissions"] = {"allow": []}
        self.write(SETTINGS_FILE, json.dumps(data))

        removed = self.c.removed_hook_files(self.ws)
        after = json.loads(removed[SETTINGS_FILE])
        self.assertEqual((after["hooks"], after["permissions"]), (mine, {"allow": []}))

        (self.ws / SETTINGS_FILE).unlink()
        self.install(self.c)
        self.assertEqual(self.c.removed_hook_files(self.ws), {SETTINGS_FILE: None}, "设置文件里只剩 LWK 的条目：整个文件删掉")


class AdapterCliTests(AdapterTestBase):
    def setUp(self):
        super().setUp()
        (self.ws / ".lwk").mkdir()
        (self.ws / ".lwk" / "config.json").write_text(
            json.dumps({"schemaVersion": 2, "workspace": "x", "profile": "generic"}), encoding="utf-8"
        )

    def cli(self, *args: str):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--workspace", str(self.ws), *args])
        return code, out.getvalue(), err.getvalue()

    def read_cfg(self) -> dict:
        return json.loads((self.ws / ".lwk" / "config.json").read_text(encoding="utf-8"))

    def test_list_defaults_and_show_guide(self):
        code, out, _ = self.cli("adapter", "list", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["enabled"], ["claude-code", "generic"], "旧配置没写 harnesses：按兼容默认显示")
        self.assertEqual(data["detected"], ["generic"])
        code, out, _ = self.cli("adapter", "list")
        self.assertIn("claude-code  Claude Code  [启用]", out)
        self.assertIn("antigravity  Antigravity  [未启用]", out)
        code, out, _ = self.cli("adapter", "show", "antigravity")
        self.assertIn("invoke_subagent", out)
        self.assertIn("盲审", out)
        code, out, _ = self.cli("adapter", "show", "claude-code", "--json")
        data = json.loads(out)
        self.assertEqual(data["name"], "claude-code")
        self.assertIn("worktree", data["guide"])

    def test_enable_disable_update_config_and_keep_defaults(self):
        code, out, _ = self.cli("adapter", "enable", "antigravity")
        self.assertIn("已启用 antigravity", out)
        self.assertEqual(self.read_cfg()["harnesses"], ["claude-code", "generic", "antigravity"], "从生效列表出发，兼容默认不丢")
        self.cli("adapter", "enable", "antigravity")  # 重复启用幂等
        self.assertEqual(self.read_cfg()["harnesses"], ["claude-code", "generic", "antigravity"])
        code, out, _ = self.cli("adapter", "disable", "claude-code")
        self.assertIn("已停用 claude-code", out)
        self.assertEqual(self.read_cfg()["harnesses"], ["generic", "antigravity"])
        code, out, _ = self.cli("adapter", "disable", "claude-code")  # 重复停用幂等
        self.assertEqual(code, 0)
        code, _, _ = self.cli("adapter", "enable", "no-such-host")
        self.assertEqual(code, 1)

    def test_disable_all_is_refused(self):
        self.cli("adapter", "disable", "claude-code")
        code, _, _ = self.cli("adapter", "disable", "generic")
        self.assertEqual(code, 1, "至少保留一个宿主")


class GenericAdapterTests(AdapterTestBase):
    def test_no_hooks_and_canonical_passthrough(self):
        g = GenericAdapter()
        self.assertEqual(g.hook_config_files(self.ws, CLI), {})
        self.assertTrue(g.detect(self.ws))
        raw = json.dumps({"cwd": "F:\\ws", "tool_name": "write", "target_paths": ["F:\\ws\\a.md", 5], "command_line": "x"})
        ev = g.translate_hook_in("pre-write", raw)
        self.assertEqual((ev.event, ev.tool_name, ev.target_paths, ev.workspace_hint), ("pre-write", "write", ("F:\\ws\\a.md",), "F:\\ws"))
        ev = g.translate_hook_in("pre-commit", json.dumps({"command_line": "git commit", "cwd": "F:\\ws"}))
        self.assertEqual((ev.event, ev.command_line), ("pre-commit", "git commit"))

    def test_decision_is_canonical_json(self):
        g = GenericAdapter()
        out, code = g.translate_hook_out("pre-write", CanonicalHookDecision(allow=False, reason="越界"))
        self.assertEqual((json.loads(out), code), ({"event": "pre-write", "allow": False, "reason": "越界", "injectText": ""}, 2))


if __name__ == "__main__":
    unittest.main()
