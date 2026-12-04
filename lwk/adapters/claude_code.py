"""Claude Code 的适配器。

协议依据官方文档（https://code.claude.com/docs/en/hooks，2026-12-04 读取）：

- Hook 配置在设置文件（如 .claude/settings.json）的 hooks 键下，每个事件是“matcher 加 hooks 数组”的
  列表；项目里单独的 hooks.json 不会被自动读取。
- stdin 是 snake_case：tool_name、tool_input、cwd；Stop 事件带 stop_hook_active。
- 结果写在标准输出的 JSON 里，退出码 0：PreToolUse 用 hookSpecificOutput.permissionDecision，
  Stop 用顶层 decision，SessionStart 用 hookSpecificOutput.additionalContext。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .base import (
    AdapterCapabilities,
    CanonicalHookDecision,
    HarnessAdapter,
    dumps_line,
    json_text,
    merged_json,
    read_json_object,
)

SETTINGS_FILE = ".claude/settings.json"
REFERENCE_FILE = ".claude/hooks.lwk.json"  # LWK 条目的留底，方便查看；宿主不读它
MARKER = "hook claude-code"  # LWK 自己的条目都带着这一段命令
HOST_EVENT = {"session-start": "SessionStart", "pre-write": "PreToolUse", "pre-commit": "PreToolUse", "pre-stop": "Stop"}


def _is_lwk(entry: Any) -> bool:
    """这条 hook 条目是不是 LWK 装的：看它的命令里有没有 LWK 的 hook 命令。"""
    if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
        return False
    return any(isinstance(h, dict) and MARKER in str(h.get("command", "")) for h in entry["hooks"])


def _merge_hooks(existing: Any, wanted: Dict[str, Any]) -> Dict[str, Any]:
    """把 LWK 的条目换成 wanted 里的新条目，用户自己的条目原样保留、位置不动（原地替换，不产生顺序漂移）。"""
    hooks = dict(existing) if isinstance(existing, dict) else {}
    for event, entries in wanted.items():
        current = hooks.get(event)
        if current is not None and not isinstance(current, list):
            raise ValueError(f"{SETTINGS_FILE} 的 hooks.{event} 不是列表：LWK 不改动它，请手动处理")
        out: list = []
        inserted = False
        for entry in current or []:
            if _is_lwk(entry):
                if not inserted:
                    out.extend(entries)  # 第一条 LWK 条目的位置上放全套新条目，多余的旧条目丢弃
                    inserted = True
            else:
                out.append(entry)
        if not inserted:
            out.extend(entries)
        hooks[event] = out
    return hooks


def _strip_hooks(hooks: Dict[str, Any]) -> Dict[str, Any]:
    """去掉 LWK 的条目。只剩 LWK 条目的事件键一并去掉；用户自己的条目与结构原样保留。"""
    kept: Dict[str, Any] = {}
    for event, entries in hooks.items():
        if isinstance(entries, list) and any(_is_lwk(e) for e in entries):
            rest = [e for e in entries if not _is_lwk(e)]
            if rest:
                kept[event] = rest
        else:
            kept[event] = entries
    return kept


class ClaudeCodeAdapter(HarnessAdapter):
    capabilities = AdapterCapabilities(
        name="claude-code",
        display_name="Claude Code",
        rule_file="CLAUDE.md",
        needs_claude_skill_link=True,
        supports_hooks=True,
        supports_subagent_isolation=True,
        supports_readonly_subagent=True,
    )
    command_tools = ("Bash", "PowerShell")
    command_field = "command"
    path_fields = ("file_path", "notebook_path")
    workspace_keys = ("cwd",)
    continuing_flag = "stop_hook_active"

    def detect(self, ws: Path) -> bool:
        return any((ws / p).exists() for p in (SETTINGS_FILE, ".claude/settings.local.json", ".claude/agents", ".claude/commands"))

    def read_tool_call(self, data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        args = data.get("tool_input")
        return str(data.get("tool_name") or ""), (args if isinstance(args, dict) else {})

    @staticmethod
    def _hook_cli(cli_cmd: str) -> str:
        """相对工作区根的命令换成带占位符的写法：Claude Code 的 hook 不保证在哪个目录运行，
        ${CLAUDE_PROJECT_DIR} 由宿主展开成工作区根。"""
        m = re.fullmatch(r"python -X utf8 (\S+)/bin/lwk\.py", cli_cmd)
        return f'python -X utf8 "${{CLAUDE_PROJECT_DIR}}/{m.group(1)}/bin/lwk.py"' if m else cli_cmd

    def _entries(self, cli_cmd: str) -> Dict[str, Any]:
        cmd = f"{self._hook_cli(cli_cmd)} {MARKER}"

        def handler(event: str, matcher: str = "") -> Dict[str, Any]:
            hook = {"type": "command", "command": f"{cmd} {event}", "timeout": 10}
            return {"matcher": matcher, "hooks": [hook]} if matcher else {"hooks": [hook]}

        return {
            "SessionStart": [handler("SessionStart")],
            "PreToolUse": [handler("PreToolUse", "Write|Edit|NotebookEdit"), handler("PreToolUse", "Bash|PowerShell")],
            "Stop": [handler("Stop")],
        }

    def hook_config_files(self, ws: Path, cli_cmd: str) -> Dict[str, str]:
        entries = self._entries(cli_cmd)

        def merge(data: Dict[str, Any]) -> Dict[str, Any]:
            hooks = data.get("hooks")
            if hooks is not None and not isinstance(hooks, dict):
                raise ValueError(f"{SETTINGS_FILE} 的 hooks 不是对象：LWK 不改动它，请手动处理")
            data["hooks"] = _merge_hooks(hooks, entries)
            return data

        text, problem = merged_json(ws, SETTINGS_FILE, merge)
        if text is None:
            raise ValueError(problem)
        return {SETTINGS_FILE: text, REFERENCE_FILE: json_text({"hooks": entries})}

    def hook_entries_ok(self, ws: Path, cli_cmd: str) -> Optional[str]:
        """只比对 LWK 装的条目（命令里带 lwk hook claude-code 的）；用户自己的条目与其顺序不参与。"""
        data = read_json_object(ws / SETTINGS_FILE)
        if data is None:
            return None  # 读不出或缺失由 hook_config_files 的调用方报错
        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            return f"{SETTINGS_FILE} 缺少 LWK 的 hook 条目：运行 lwk sync"
        for event, want_list in self._entries(cli_cmd).items():
            current = hooks.get(event)
            lwk_actual = [e for e in current if _is_lwk(e)] if isinstance(current, list) else []
            if lwk_actual != want_list:
                return f"{SETTINGS_FILE} 的 hooks.{event} 与套件不一致：运行 lwk sync"
        return None

    def removed_hook_files(self, ws: Path) -> Dict[str, Optional[str]]:
        out: Dict[str, Optional[str]] = {}
        if (ws / REFERENCE_FILE).is_file():
            out[REFERENCE_FILE] = None
        data = read_json_object(ws / SETTINGS_FILE)
        if data and isinstance(data.get("hooks"), dict):
            hooks = _strip_hooks(data["hooks"])
            if hooks != data["hooks"]:
                if hooks:
                    data["hooks"] = hooks
                else:
                    del data["hooks"]
                out[SETTINGS_FILE] = json_text(data) if data else None
        return out

    def translate_hook_out(self, event: str, decision: CanonicalHookDecision) -> Tuple[str, int]:
        if event == "session-start" and decision.inject_text:
            return dumps_line({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": decision.inject_text}}), 0
        if decision.allow or event not in HOST_EVENT:
            return "", 0
        if HOST_EVENT[event] == "PreToolUse":
            return (
                dumps_line(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "deny",
                            "permissionDecisionReason": decision.reason,
                        }
                    }
                ),
                0,
            )
        return dumps_line({"decision": "block", "reason": decision.reason}), 0

    def dispatch_guide(self, ctx: Dict[str, str]) -> str:
        return (
            "### 在 Claude Code 里派单\n\n"
            '- **派发**：用 `Agent` 工具起子代理。会改文件的 worker 加 `isolation: "worktree"`（写在子代理'
            "定义的 frontmatter 或调用参数里），在独立的 git worktree 里改。工作树默认从主分支分出，不是从"
            "当前 HEAD。\n"
            "- **只读复核**：子代理定义（`.claude/agents/*.md`）的 `tools` 只列读类工具（如 `Read`、`Grep`、"
            "`Glob`）。留了 `Bash` 就还能改文件；要留 `Bash` 就用 `disallowedTools` 去掉 `Write`、`Edit`，"
            "再加 `permissionMode: plan`。\n"
            "- **盲审**：子代理的 `model` 跟着本宿主的模型配置走。要跨引擎盲审，由 Lead 在另一个宿主里发起；"
            "单宿主环境用独立干净上下文加只读的 challenger。\n"
            f"- **Hook**：启用后由 `{ctx['cli']} sync` 维护 `.claude/settings.json` 里带 `lwk hook claude-code` "
            f"的条目（只增删这些条目，别的设置不动）；`{REFERENCE_FILE}` 是这些条目的留底。设置文件里的 hook "
            "在子代理里同样生效。"
        )
