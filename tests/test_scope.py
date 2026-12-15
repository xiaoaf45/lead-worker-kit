"""新旧包收件场景。所有写入都在独立临时仓库。"""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_pkg
from test_pkg import PKG, git_in, pkg


class ReceiptTests(unittest.TestCase):
    setUp = test_pkg.PkgTests.setUp
    tearDown = test_pkg.PkgTests.tearDown
    create = test_pkg.PkgTests.create
    write = test_pkg.PkgTests.write
    fill_receipt = test_pkg.PkgTests.fill_receipt
    ok = test_pkg.PkgTests.ok

    def check(self, expected=True, **kwargs):
        report = pkg.check_pkg(self.ws, PKG, **kwargs)
        self.assertEqual(report["ok"], expected, report)
        return {x["name"]: x["detail"] for x in report["checks"]}

    def assert_not_accepted(self):
        with self.assertRaises(pkg.PkgError):
            pkg.accept_pkg(self.ws, PKG)
        self.assertNotEqual(pkg.load_meta(self.ws, PKG)["status"], "checked")

    def test_dirty_untracked_staged_and_restored(self):
        p = self.write("src/a.py", "A")
        self.write("other/new", "preexisting")
        git_in(self.ws, "add", "src/a.py")
        p.write_bytes(b"B")
        self.create(baseline=True)
        self.fill_receipt()
        self.check()
        git_in(self.ws, "add", "src/a.py")  # 工作树字节未变，暂存区已变
        self.assertIn("本期再改", self.check(False)["changes"])
        git_in(self.ws, "restore", "--staged", "--worktree", "src/a.py")
        self.assertIn("src/a.py", self.check(False)["changes"])
        self.write("other/new", "another")
        self.assertIn("other/new", self.check(False)["changes"])

    def test_ignored_output_replacement_and_receipt(self):
        self.write(".gitignore", "tmp/\n")
        self.create(outputs=("tmp/交付.md",), allow=["tmp/**"])
        r = self.fill_receipt()
        self.assertIn("缺失", self.check(False)["files"])
        self.write("tmp/交付.md", "A")
        self.check()
        self.write("tmp/交付.md", "B")
        self.assert_not_accepted()
        self.check()
        r.write_bytes(r.read_bytes() + b" ")
        self.assert_not_accepted()
        self.check()
        pkg.accept_pkg(self.ws, PKG)

    def test_input_drift_inside_allowed_and_changed_again(self):
        self.create(inputs=("doc/a.md",))
        self.fill_receipt()
        self.check()
        self.write("doc/a.md", "replacement")
        self.assert_not_accepted()
        self.assertIn("冻结输入", self.check(False)["files"])

    def test_failed_recheck_clears_old_pass_and_scope_is_rechecked(self):
        self.create()
        self.fill_receipt()
        self.check()
        unexpected = self.write("other.txt", "x")
        self.check(False)
        unexpected.unlink()
        self.assert_not_accepted()
        self.check()
        self.write("other.txt", "y")
        self.assert_not_accepted()

    def test_required_command_missing_failed_then_success(self):
        self.create(require_test=True)
        self.fill_receipt()
        self.assertIn("NOT_RUN", self.check(False)["test"])
        self.check(False, run=[sys.executable, "-c", "raise SystemExit(3)"])
        self.assert_not_accepted()
        self.check(False, run=[sys.executable, "-c", "open('doc/a.md','w').write('y')"])
        self.ok("pkg", "check", PKG, "--run", sys.executable, "-c", "print('ok')")
        self.assertEqual(pkg.load_meta(self.ws, PKG)["verified"]["test"]["exitCode"], 0)
        pkg.accept_pkg(self.ws, PKG)

    def test_bad_output_and_link_after_creation(self):
        for n in ("../outside", "src/x", "doc/../src/x"):
            with self.assertRaises(ValueError):
                self.create(outputs=(n,))
        self.create(outputs=("doc/link/a.py",))
        self.fill_receipt()
        link = self.ws / "doc/link"
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.ws / "src")],
                           check=True, capture_output=True)
        else:
            link.symlink_to(self.ws / "src", target_is_directory=True)
        self.assertIn("链接", self.check(False)["files"])

    def test_legacy_missing_baseline_and_version(self):
        m = self.create()
        m.pop("outputs")
        m.pop("requireTest")
        m["status"] = "checked"
        pkg.save_meta(self.ws, PKG, m, "模拟旧版已检查")
        self.assert_not_accepted()
        self.fill_receipt()
        self.assertIn("无脏文件基线", self.check()["changes"])
        pkg.accept_pkg(self.ws, PKG)

    def test_concurrent_accept_cannot_overwrite_check(self):
        self.create()
        self.fill_receipt()
        original = pkg._audit

        def reenter(*args):
            with self.assertRaisesRegex(pkg.PkgError, "正在更新"):
                pkg.accept_pkg(self.ws, PKG)
            return original(*args)

        with patch.object(pkg, "_audit", side_effect=reenter):
            self.check()

    def test_staged_submodule_pointer_differs_from_worktree(self):
        source = Path(self._tmp.name) / "source"
        source.mkdir()
        git_in(source, "init", "-b", "main")
        (source / "private.txt").write_bytes(b"base")
        git_in(source, "add", "private.txt")
        git_in(source, "commit", "-qm", "first")
        git_in(self.ws, "submodule", "add", str(source), "lib", extra=("-c", "protocol.file.allow=always"))
        git_in(self.ws, "commit", "-qam", "add lib")
        self.create(allow=["lib/public/**"], baseline=True)
        self.fill_receipt()
        lib = self.ws / "lib"
        self.write("lib/private.txt", "outside")
        git_in(lib, "commit", "-qam", "second")
        git_in(self.ws, "add", "lib")
        git_in(lib, "checkout", "-q", "HEAD~1")
        self.write("lib/public/ok", "allowed")
        self.assertIn("lib", self.check(False)["changes"])
        self.assert_not_accepted()
        git_in(self.ws, "restore", "--staged", "lib")
        self.check()
