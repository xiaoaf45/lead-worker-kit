"""宿主适配层：在 LWK 的标准事件、裁决与各个宿主（Antigravity、Claude Code 等）自己的协议之间翻译。

适配器只做两件事：生成宿主需要的配置与指引文本；翻译 stdin／stdout 的 JSON。业务判断只在 lwk/hooks.py
写一遍，这里不出现。新增宿主见 docs/ADAPTER_GUIDE.md。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from .antigravity import AntigravityAdapter
from .base import (
    EVENTS,
    AdapterCapabilities,
    CanonicalHookDecision,
    CanonicalHookEvent,
    HarnessAdapter,
    json_text,
    normalize_event,
    parse_stdin,
)
from .claude_code import ClaudeCodeAdapter
from .generic import GenericAdapter

ADAPTERS: Dict[str, HarnessAdapter] = {
    "antigravity": AntigravityAdapter(),
    "claude-code": ClaudeCodeAdapter(),
    "generic": GenericAdapter(),
}


def get_adapter(name: str) -> HarnessAdapter:
    try:
        return ADAPTERS[name]
    except KeyError:
        raise ValueError(f"未知的宿主 {name!r}，可用：{', '.join(ADAPTERS)}") from None


def list_adapters() -> List[HarnessAdapter]:
    return list(ADAPTERS.values())


def detect_harnesses(ws: Path) -> List[str]:
    """当前工作区或运行环境里探测到的宿主。"""
    return [a.capabilities.name for a in ADAPTERS.values() if a.detect(Path(ws))]
