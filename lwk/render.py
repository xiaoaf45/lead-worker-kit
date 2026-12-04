"""受管文件的渲染：读取套件仓库 templates/ 下的模板并填入工作区上下文。

模板占位符为 string.Template 语法（${name}）。渲染结果只用于工作区里的受管内容：
AGENTS.md 的 LWK 托管段、CLAUDE.md、.gitignore 受管块、MAP.md 初稿、lwk-dispatch 技能。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from string import Template
from typing import Any, Dict

from . import KIT_ROOT
from .policy import gitignore_managed_body

TEMPLATES_ROOT = KIT_ROOT / "templates"

AGENTS_SECTION = "agents_lwk_section.md"
CLAUDE_MD = "claude.md"
SKILL = "skills/lwk-dispatch/SKILL.md"


def load_template(template: str) -> str:
    return (TEMPLATES_ROOT / template).read_text(encoding="utf-8")


def render(template: str, **ctx: Any) -> str:
    return Template(load_template(template)).substitute(**ctx)


def workspace_context(cfg: Dict[str, Any]) -> Dict[str, str]:
    """由 .lwk/config.json 生成模板上下文。"""
    kit = cfg.get("kit") or {}
    kit_dir = kit.get("submodule") or "lwk_v2"
    kit_ref = kit.get("ref") or "v2"
    return {
        "name": cfg.get("workspace") or "",
        "profile": cfg.get("profile") or "generic",
        "kit_dir": kit_dir,
        "kit_ref": kit_ref,
        "cli": f"python -X utf8 {kit_dir}/bin/lwk.py",
        "date": date.today().isoformat(),
    }


def managed_blocks(ctx: Dict[str, str]) -> Dict[str, str]:
    """返回全部受管内容的当前渲染结果（sync 写入，doctor 比对）。"""
    return {
        "agents_section": render(AGENTS_SECTION, **ctx),
        "claude_md": render(CLAUDE_MD, **ctx),
        "gitignore_block": gitignore_managed_body(),
        "skill": render(SKILL, **ctx),
    }
