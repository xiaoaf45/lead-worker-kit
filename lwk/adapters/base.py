"""宿主适配器的契约：能力声明、标准事件与裁决，以及每个适配器要实现的几个薄方法。

适配器只做两件事：生成宿主需要的配置与指引文本；在宿主的 stdin／stdout JSON 与标准事件、裁决之间
翻译。业务判断（路径是否越界、暂存区有没有运行态文件、召回哪些协议）只在 lwk/hooks.py 写一遍，
这里不出现。
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

EVENTS = ("session-start", "pre-write", "pre-commit", "pre-stop")

# 宿主的事件名 → (标准事件, 是否按工具细分)。宿主只区分“调用工具之前”，写文件与跑命令由工具名决定。
HOST_EVENTS: Dict[str, Tuple[str, bool]] = {
    "sessionstart": ("session-start", False),
    "pretooluse": ("pre-write", True),
    "stop": ("pre-stop", False),
}


@dataclass(frozen=True)
class AdapterCapabilities:
    name: str  # 唯一标识，如 "antigravity", "claude-code", "generic"
    display_name: str  # 展示名称
    rule_file: str  # 主规则文件，如 "AGENTS.md" 或 "CLAUDE.md"
    skill_dir: str = ".agents/skills"  # 技能维护目录
    needs_claude_skill_link: bool = False  # 是否需要创建 .claude/skills -> .agents/skills 链接
    supports_hooks: bool = False  # 宿主是否支持原生生命周期 Hook
    supports_subagent_isolation: bool = False  # 是否支持独立工作副本/worktree 隔离
    supports_readonly_subagent: bool = False  # 是否支持物理禁用写工具的只读复核代理
    supports_workflow_fanout: bool = False  # 是否支持编程式高扇出工作流
    supports_cross_model_review: bool = False  # 是否原生支持跨供应商异构模型盲审


@dataclass(frozen=True)
class CanonicalHookEvent:
    event: str  # EVENTS 之一；认不出的事件名原样带过来，由内核放行
    workspace_hint: Optional[str] = None  # 宿主传入的 cwd 或 workspacePaths[0]
    tool_name: str = ""  # 触发工具名
    target_paths: Tuple[str, ...] = ()  # 待写入/编辑的路径，原样带过来，由内核归一
    command_line: str = ""  # 待执行的 shell 命令（用于识别 git commit）
    raw_meta: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CanonicalHookDecision:
    allow: bool = True  # True=放行, False=阻断(pre-write/pre-commit)或阻止停止(pre-stop)
    reason: str = ""  # 阻断或提醒原因（人类可读）
    inject_text: str = ""  # 需要注入模型上下文的系统提示（session-start 等）
    metadata: Dict[str, Any] = field(default_factory=dict)


def normalize_event(name: str) -> Tuple[str, bool]:
    """命令行上写的事件名 → (标准事件, 是否按工具细分)。标准名直接用；宿主名按上表换算；认不出的原样带回。"""
    key = name.strip()
    if key.lower() in EVENTS:
        return key.lower(), False
    return HOST_EVENTS.get(key.lower(), (key, False))


def parse_stdin(raw_stdin: str) -> Dict[str, Any]:
    """宿主从标准输入给的 JSON。没给、不是 JSON、不是对象时都返回空字典：hook 不该因此崩溃。"""
    try:
        data = json.loads(raw_stdin) if raw_stdin.strip() else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def dumps_line(data: Any) -> str:
    """写进标准输出的单行 JSON（UTF-8，中文不转义）。"""
    return json.dumps(data, ensure_ascii=False)


def json_text(data: Any) -> str:
    """写进配置文件的 JSON（缩进 2，末尾换行）。"""
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def merged_json(ws: Path, rel: str, merge: Callable[[Dict[str, Any]], Dict[str, Any]]) -> Tuple[Optional[str], str]:
    """读工作区里已有的 JSON 文件，交给 merge 改出新对象，返回 (新文件内容, 说明)。

    文件不存在时 merge 收到空字典。文件读不出或不是 JSON 对象时不改，返回 (None, 原因)：
    与用户共用的配置文件，宁可不动也不能弄坏。
    """
    path = ws / rel
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    except (OSError, ValueError):
        return None, f"{rel} 读不出（不是合法的 JSON）：LWK 不改动它，请手动处理"
    if not isinstance(data, dict):
        return None, f"{rel} 不是 JSON 对象：LWK 不改动它，请手动处理"
    return json_text(merge(data)), ""


def read_json_object(path: Path) -> Optional[Dict[str, Any]]:
    """读一个 JSON 对象；文件不存在、读不出或不是对象时返回 None。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class HarnessAdapter(ABC):
    """每个宿主一个适配器。子类声明能力与字段名，实现下面的薄方法。"""

    capabilities: AdapterCapabilities
    command_tools: Tuple[str, ...] = ()  # 调用它们等于要跑命令
    command_field: str = ""  # 工具参数里放命令行的键
    path_fields: Tuple[str, ...] = ()  # 工具参数里放目标路径的键，可能有别名
    workspace_keys: Tuple[str, ...] = ()  # stdin 里指明工作区的键，先找到的先用；值可以是列表
    continuing_flag: str = ""  # 宿主用来表示“已经因为 stop hook 在续跑”的键

    @abstractmethod
    def detect(self, ws: Path) -> bool:
        """当前工作区或运行环境是否在用这个宿主。"""

    @abstractmethod
    def dispatch_guide(self, ctx: Dict[str, str]) -> str:
        """这个宿主怎么派单、怎么隔离、怎么做独立复核（Markdown 文本）。"""

    @abstractmethod
    def hook_config_files(self, ws: Path, cli_cmd: str) -> Dict[str, str]:
        """启用 Hook 时应存在的配置文件：{相对工作区根的路径: 整份内容}。

        只生成工作区内的项目级配置，不写用户级配置（如 ~/.claude/settings.json、~/.gemini/config/hooks.json）：
        用户级的 hook 会在该用户的每个工作区里触发，不受工作区仓库控制。与用户共用的文件（如设置文件）只增删
        LWK 自己的条目，读不出时抛 ValueError。不支持 Hook 的宿主返回空字典。
        """

    @abstractmethod
    def translate_hook_out(self, event: str, decision: CanonicalHookDecision) -> Tuple[str, int]:
        """裁决 → (写进标准输出的文本, 退出码)。放行且没有要注入的内容时输出空文本、退出码 0。"""

    def removed_hook_files(self, ws: Path) -> Dict[str, Optional[str]]:
        """停用后各文件应有的样子：{路径: 去掉 LWK 条目的内容}，值为 None 表示文件应删除。没有要撤的返回空字典。"""
        return {}

    def hook_entries_ok(self, ws: Path, cli_cmd: str) -> Optional[str]:
        """LWK 装的 hook 条目是否与套件一致。一致返回 None，否则返回问题说明（供 doctor 提醒）。

        默认按整份文件比对（适配器自己拥有整份文件时够用）；与用户共用文件的适配器应重写，
        只比对 LWK 自己的条目，用户的内容与它们的顺序不参与。
        """
        expected = self.hook_config_files(ws, cli_cmd)
        for rel, want in expected.items():
            path = ws / rel
            actual = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
            if actual != want:
                return f"{rel} 与套件不一致：运行 lwk sync"
        return None

    def read_tool_call(self, data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """stdin 里的工具调用：(工具名, 参数)。没有工具调用时返回空。"""
        return "", {}

    def translate_hook_in(self, event: str, raw_stdin: str) -> CanonicalHookEvent:
        """宿主的 stdin JSON → 标准事件。宿主没给数据或给了坏数据时得到空事件，不抛错。"""
        data = parse_stdin(raw_stdin)
        canonical, refinable = normalize_event(event)
        name, args = self.read_tool_call(data)
        if refinable and name in self.command_tools:
            canonical = "pre-commit"
        paths: List[str] = []
        command = ""
        if canonical == "pre-write":
            for key in self.path_fields:
                value = args.get(key)
                paths += [v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str) and v]
        elif canonical == "pre-commit":
            command = str(args.get(self.command_field) or "")
        meta: Dict[str, Any] = {"stop_hook_active": True} if self.continuing_flag and data.get(self.continuing_flag) else {}
        return CanonicalHookEvent(
            event=canonical,
            workspace_hint=self._workspace_hint(data),
            tool_name=name,
            target_paths=tuple(paths),
            command_line=command,
            raw_meta=meta,
        )

    def _workspace_hint(self, data: Dict[str, Any]) -> Optional[str]:
        for key in self.workspace_keys:
            value = data.get(key)
            first = next((v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str) and v.strip()), None)
            if first:
                return first
        return None
