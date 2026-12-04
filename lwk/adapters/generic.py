"""通用宿主：没有原生 Hook，派单与隔离靠手工，门禁靠外部脚本调用标准 JSON。

stdin 约定成标准字段（snake_case）：cwd、tool_name、target_paths、command_line。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Tuple

from .base import AdapterCapabilities, CanonicalHookDecision, HarnessAdapter, dumps_line


class GenericAdapter(HarnessAdapter):
    capabilities = AdapterCapabilities(
        name="generic", display_name="通用（手工 git worktree 或独立沙箱）", rule_file="AGENTS.md"
    )
    command_field = "command_line"
    path_fields = ("paths",)
    workspace_keys = ("cwd", "workspace")

    def detect(self, ws: Path) -> bool:
        return True  # 兜底：任何环境都能按通用方式工作

    def read_tool_call(self, data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        return str(data.get("tool_name") or ""), {"paths": data.get("target_paths"), "command_line": data.get("command_line")}

    def dispatch_guide(self, ctx: Dict[str, str]) -> str:
        return (
            "### 在通用环境里派单\n\n"
            "- **派发**：没有原生的子代理原语时，每个 worker 开一个独立会话（另开一个终端、编辑器或无头命令），"
            "把派发卡的路径交给它，并带上环境变量 `LWK_ACTIVE_PKG=<包编号>`。\n"
            "- **隔离**：会改文件的 worker 在各自的 git worktree 里干活（`git worktree add <目录> -b <分支>`），"
            "不共用工作区。\n"
            "- **只读复核**：复核者的会话不给写权限，只让它读派发卡、diff 与回执，输出评审意见。\n"
            "- **盲审**：能换另一家的模型就跨引擎盲审；换不了就用独立干净上下文加只读的 challenger。\n"
            f"- **门禁**：没有原生 Hook。提交前运行 `{ctx['cli']} pkg check <包编号>`；外部脚本（如 git 的"
            f" pre-commit 钩子）可以调用 `{ctx['cli']} hook generic <事件>` 读标准 JSON，阻断时退出码为 2。"
        )

    def hook_config_files(self, ws: Path, cli_cmd: str) -> Dict[str, str]:
        return {}

    def translate_hook_out(self, event: str, decision: CanonicalHookDecision) -> Tuple[str, int]:
        """标准裁决原样输出成 JSON，供外部脚本读取；阻断时退出码为 2。"""
        if decision.allow and not decision.inject_text:
            return "", 0
        payload = {"event": event, "allow": decision.allow, "reason": decision.reason, "injectText": decision.inject_text}
        return dumps_line(payload), 0 if decision.allow else 2
