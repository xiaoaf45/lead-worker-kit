"""Antigravity Plugin 的结构与同步测试：plugin.json 只含规范允许的字段，技能与角色和套件模板一致
（正文逐字一致；challenger 的 frontmatter 额外带只读工具白名单），插件不带 hooks.json（Hook 只走
项目级配置，工作区决策 DEC-007）。
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT))

PLUGIN = KIT_ROOT / "integrations" / "antigravity-plugin"
ALLOWED_FIELDS = {"name", "displayName", "version", "description", "suggestedPrompts"}
ROLES = ("lead", "builder", "challenger", "integrator")
WRITE_TOOLS = ("write_file", "edit_file", "run_command")
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def body(text: str) -> str:
    """frontmatter 之后的正文。"""
    m = FRONT_MATTER.match(text)
    return text[m.end():] if m else text


class AntigravityPluginTests(unittest.TestCase):
    def test_plugin_json_has_only_allowed_fields(self):
        data = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(set(data), ALLOWED_FIELDS, "只放规范允许的顶层字段")
        self.assertEqual(data["name"], "lwk")
        self.assertEqual(data["displayName"], "Lead-Worker Kit (LWK)")
        self.assertEqual(len(data["suggestedPrompts"]), 3)
        for prompt in data["suggestedPrompts"]:
            self.assertTrue(prompt.strip())

    def test_plugin_carries_no_hooks_config(self):
        """Hook 严格走项目级配置（DEC-007）：插件目录里不许出现任何 hooks 配置。"""
        for path in PLUGIN.rglob("*"):
            self.assertNotIn("hooks", path.name.lower(), path)
        texts = " ".join(p.read_text(encoding="utf-8") for p in PLUGIN.rglob("*.json") if p.is_file())
        self.assertNotIn('"hooks"', texts)

    def test_skill_and_roles_are_in_sync_with_the_suite(self):
        """插件里的技能与角色是套件模板的同步副本：正文逐字一致，防漂移；challenger 只读。"""
        self.assertEqual(
            (PLUGIN / "skills" / "lwk-dispatch" / "SKILL.md").read_text(encoding="utf-8"),
            (KIT_ROOT / "templates" / "skills" / "lwk-dispatch" / "SKILL.md").read_text(encoding="utf-8"),
            "SKILL.md 与模板漂移：同步后再提交",
        )
        for role in ROLES:
            self.assertEqual(
                body((PLUGIN / "agents" / f"{role}.md").read_text(encoding="utf-8")),
                body((KIT_ROOT / "packs" / "core" / "roles" / f"{role}.md").read_text(encoding="utf-8")),
                f"agents/{role}.md 的正文与 packs/core/roles 漂移：同步后再提交",
            )

    def test_challenger_role_is_readonly(self):
        """challenger 是只读复核角色：frontmatter 的 tools 白名单只放读类工具，不放写／执行工具。"""
        text = (PLUGIN / "agents" / "challenger.md").read_text(encoding="utf-8")
        front = FRONT_MATTER.match(text).group(1)
        self.assertIn("tools", front, "frontmatter 要写明只读工具白名单")
        for tool in WRITE_TOOLS:
            self.assertNotIn(tool, text, f"challenger 不放 {tool}")
        # 其余三个角色不受只读约束，正文同上仍然逐字一致（由上一条用例覆盖）

    def test_readme_explains_install_and_project_level_hooks(self):
        readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        self.assertIn("pipx install lead-worker-kit", readme)
        self.assertIn("DEC-007", readme)
        self.assertIn(".agents/hooks.json", readme)
        self.assertIn("hooksEnabled", readme)


if __name__ == "__main__":
    unittest.main()
