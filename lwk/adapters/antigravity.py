"""Antigravity 的适配器。

协议依据官方文档（https://antigravity.google/docs/hooks，2026-12-04 读取）：

- 配置在 .agents/hooks.json：顶层是命名的 hook 组。PreToolUse、PostToolUse 用 matcher 加 hooks 数组；
  SessionStart、Stop 等是事件键下的扁平列表。
- stdin 是 camelCase：toolCall.{id, name, args}、cwd、workspacePaths；Stop 事件带 continuationActive。
- 结果写在标准输出的 JSON 里，不靠退出码：PreToolUse 用 {"decision": "deny", "reason"}，
  Stop 用 {"decision": "continue", "reason"}，SessionStart 用 injectSteps。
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

HOOK_FILE = ".agents/hooks.json"
GROUP = "lwk"  # LWK 在 hooks.json 里占的 hook 组；别的组是用户自己的
TOOL_MATCHER = "write_file|edit_file|run_command"


class AntigravityAdapter(HarnessAdapter):
    capabilities = AdapterCapabilities(
        name="antigravity",
        display_name="Antigravity",
        rule_file="AGENTS.md",
        supports_hooks=True,
        supports_subagent_isolation=True,
        supports_readonly_subagent=True,
        supports_workflow_fanout=True,
    )
    command_tools = ("run_command",)
    command_field = "CommandLine"
    path_fields = ("Path", "TargetFile")
    workspace_keys = ("cwd", "workspacePaths")
    continuing_flag = "continuationActive"

    def detect(self, ws: Path) -> bool:
        return (ws / HOOK_FILE).is_file() or (ws / ".gemini").is_dir()

    def read_tool_call(self, data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        call = data.get("toolCall")
        if not isinstance(call, dict):
            return "", {}
        args = call.get("args")
        return str(call.get("name") or ""), (args if isinstance(args, dict) else {})

    @staticmethod
    def _hook_cli(cli_cmd: str) -> str:
        """Antigravity 运行 hook 命令时，工作目录是 hooks.json 所在的 <工作区>/.agents/，不是工作区根：
        子模块方式的相对命令要带 ../ 才能指到套件；全局安装的 lwk 不受影响。"""
        m = re.fullmatch(r"python -X utf8 (\S+)/bin/lwk\.py", cli_cmd)
        return f"python -X utf8 ../{m.group(1)}/bin/lwk.py" if m else cli_cmd

    @classmethod
    def _group(cls, cli_cmd: str) -> Dict[str, Any]:
        """LWK 占用的 hook 组。SessionStart 与 Stop 是扁平列表，PreToolUse 用 matcher 加 hooks 数组。"""
        hook = f"{cls._hook_cli(cli_cmd)} hook antigravity"
        return {
            "SessionStart": [{"type": "command", "command": f"{hook} SessionStart"}],
            "PreToolUse": [
                {
                    "matcher": TOOL_MATCHER,
                    "hooks": [{"type": "command", "command": f"{hook} PreToolUse", "timeout": 10}],
                }
            ],
            "Stop": [{"type": "command", "command": f"{hook} Stop", "timeout": 10}],
        }

    def hook_config_files(self, ws: Path, cli_cmd: str) -> Dict[str, str]:
        def merge(data: Dict[str, Any]) -> Dict[str, Any]:
            data[GROUP] = self._group(cli_cmd)
            return data

        text, problem = merged_json(ws, HOOK_FILE, merge)
        if text is None:
            raise ValueError(problem)
        return {HOOK_FILE: text}

    def hook_entries_ok(self, ws: Path, cli_cmd: str) -> Optional[str]:
        """只比对 LWK 的组；文件里别的组（用户自己的）与整份文件的格式都不参与。"""
        data = read_json_object(ws / HOOK_FILE)
        if data is None:
            return None  # 读不出或缺失由 hook_config_files 的调用方报错
        if data.get(GROUP) != self._group(cli_cmd):
            return f"{HOOK_FILE} 的 {GROUP} 组与套件不一致：运行 lwk sync"
        return None

    def removed_hook_files(self, ws: Path) -> Dict[str, Optional[str]]:
        data = read_json_object(ws / HOOK_FILE)
        if data is None or GROUP not in data:
            return {}
        del data[GROUP]
        return {HOOK_FILE: json_text(data) if data else None}

    def translate_hook_out(self, event: str, decision: CanonicalHookDecision) -> Tuple[str, int]:
        if event == "session-start" and decision.inject_text:
            return dumps_line({"injectSteps": [{"systemMessage": {"systemMessage": decision.inject_text}}]}), 0
        if decision.allow:
            return "", 0
        if event == "pre-stop":
            # continue 让宿主接着做。宿主已经在因为 stop hook 续跑时内核不会再要求继续，避免死循环。
            return dumps_line({"decision": "continue", "reason": decision.reason}), 0
        return dumps_line({"decision": "deny", "reason": decision.reason}), 0

    def dispatch_guide(self, ctx: Dict[str, str]) -> str:
        return (
            "### 在 Antigravity 里派单\n\n"
            "- **派发**：用 `invoke_subagent` 起子代理。工作区取值：`inherit` 沿用父工作区；`branch` 是"
            "独立的克隆；`share` 是共享底层仓库存储的独立工作副本。会改文件的 worker 用 `branch` 或"
            "`share`；`share` 仍各是各的工作副本，写入范围互不重叠的包才能共用。\n"
            "- **只读复核**：静态角色文件（`.agents/agents/*.md`）在 frontmatter 的 `tools` 只列读类工具"
            "（如 `read_file`），不列 `write_file`、`edit_file`、`run_command`；动态创建用 `define_subagent`，"
            "传 `EnableWriteTools=False` 关掉写工具。\n"
            "- **高扇出**：同构的小任务用 `run_workflow` 工具（对应 `/run-workflow` 技能），由代理写脚本"
            "并行起子代理；多代理协同用 `/swarm`。\n"
            "- **盲审**：子代理的 `model` 只能选档位（inherit／flash／pro），指定不了另一家的模型。要跨"
            "引擎盲审，由 Lead 在另一个宿主里发起；单宿主环境用独立干净上下文加只读的 challenger。\n"
            f"- **Hook**：启用后由 `{ctx['cli']} sync` 维护 `{HOOK_FILE}` 里的 `{GROUP}` 组，别的组不动；"
            "命令按 hook 的工作目录（.agents/）写成相对路径。"
        )
