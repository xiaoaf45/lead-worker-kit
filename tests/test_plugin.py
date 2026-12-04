"""Antigravity Plugin 的结构与同步测试：plugin.json 只含规范允许的字段，技能与角色和套件模板逐字一致，
插件不带 hooks.json（Hook 只走项目级配置，工作区决策 DEC-007）。
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT))

PLUGIN = KIT_ROOT / "integrations" / "antigravity-plugin"
ALLOWED_FIELDS = {"name", "displayName", "version", "description", "suggestedPrompts"}
ROLES = ("lead", "builder", "challenger", "integrator")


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
        """插件里的技能与角色是套件模板的同步副本：逐字一致，防漂移。"""
        self.assertEqual(
            (PLUGIN / "skills" / "lwk-dispatch" / "SKILL.md").read_text(encoding="utf-8"),
            (KIT_ROOT / "templates" / "skills" / "lwk-dispatch" / "SKILL.md").read_text(encoding="utf-8"),
            "SKILL.md 与模板漂移：同步后再提交",
        )
        for role in ROLES:
            self.assertEqual(
                (PLUGIN / "agents" / f"{role}.md").read_text(encoding="utf-8"),
                (KIT_ROOT / "packs" / "core" / "roles" / f"{role}.md").read_text(encoding="utf-8"),
                f"agents/{role}.md 与 packs/core/roles 漂移：同步后再提交",
            )

    def test_readme_explains_install_and_project_level_hooks(self):
        readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        self.assertIn("pipx install lead-worker-kit", readme)
        self.assertIn("DEC-007", readme)
        self.assertIn(".agents/hooks.json", readme)
        self.assertIn("hooksEnabled", readme)


if __name__ == "__main__":
    unittest.main()
