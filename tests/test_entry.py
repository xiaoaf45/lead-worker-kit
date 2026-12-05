"""入口测试：python -m lwk 与 python -m lwk.cli 都等价于 lwk 命令，不带子命令时不能静默成功。"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]


class ModuleEntryTests(unittest.TestCase):
    def run_module(self, mod: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-m", mod, *args],
            cwd=str(KIT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def test_python_m_lwk_runs_the_cli(self):
        for mod in ("lwk", "lwk.cli"):
            with self.subTest(mod=mod):
                res = self.run_module(mod, "version")
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn('"version"', res.stdout)
                res = self.run_module(mod)  # 不带子命令：报用法并以非零退出
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("usage", res.stderr)


if __name__ == "__main__":
    unittest.main()
