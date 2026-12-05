"""docs/setup.py 的行为测试：凭空新建、接入已有项目、重复运行、克隆已有伞仓库、经标准输入调用。

用当前检出的套件复制出一个可用的“套件仓库”（含命令行与模板），让脚本走完整流程。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
SETUP = KIT_ROOT / "docs" / "setup.py"
KIT_PARTS = ("bin", "lwk", "templates", "VERSION", ".gitignore")
RAW_SETUP_URL = "https://raw.githubusercontent.com/xiaoaf45/lead-worker-kit/v2/docs/setup.py"


def make_kit_repo(path: Path) -> None:
    """用当前检出的套件造一个可用的套件仓库：分支 v2，一个提交。"""
    path.mkdir(parents=True)
    for part in KIT_PARTS:
        src = KIT_ROOT / part
        if src.is_dir():
            shutil.copytree(src, path / part, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, path / part)
    subprocess.run(["git", "init", "-b", "v2", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", "kit"], check=True, capture_output=True)


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


class SetupTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lwk_setup_")
        self.base = Path(self._tmp.name)
        self.kit = self.base / "套件仓库"
        self.ident = self.base / "gitconfig"
        self.ident.write_text("[user]\n\tname = lwk-test\n\temail = lwk-test@example.invalid\n", encoding="utf-8")
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": str(self.ident), "GIT_CONFIG_NOSYSTEM": "1"}
        make_kit_repo(self.kit)

    def tearDown(self):
        self._tmp.cleanup()

    def setup(self, target: Path, *args: str, via_stdin: bool = False) -> subprocess.CompletedProcess:
        cmd = [sys.executable, "-X", "utf8", "-" if via_stdin else str(SETUP), str(target), *args]
        return subprocess.run(
            cmd,
            input=SETUP.read_text(encoding="utf-8") if via_stdin else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=self.env,
        )

    def assert_ok(self, res: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
        self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")
        return res

    def test_fresh_workspace(self):
        target = self.base / "新" / "伞仓库"  # 多级路径原先不存在
        res = self.assert_ok(self.setup(target, "--kit-url", str(self.kit)))

        self.assertTrue((target / ".git").exists())
        self.assertTrue((target / "lwk_v2" / "VERSION").is_file())
        for rel in (
            "AGENTS.md",
            "CLAUDE.md",
            "MAP.md",
            ".gitignore",
            ".gitattributes",
            ".gitmodules",
            ".lwk/config.json",
            ".agents/skills/lwk-dispatch/SKILL.md",
            "doc/.gitkeep",
        ):
            self.assertTrue((target / rel).is_file(), f"缺少 {rel}")
        self.assertIn("branch = v2", (target / ".gitmodules").read_text(encoding="utf-8"))

        self.assertEqual(len(git(target, "log", "--oneline").stdout.strip().splitlines()), 1, "应有一个初始化提交")
        self.assertEqual(git(target, "status", "--porcelain").stdout, "", "初始化提交后工作树应干净")
        self.assertIn("跟踪分支 v2", res.stdout)
        self.assertIn("初始化提交点已创建", res.stdout)
        self.assertIn("失败 0", res.stdout, "提交之后再自检，回显的是最终状态")
        self.assertNotIn("[WARN] assets", res.stdout, "自检紧接着就被提交，“尚未提交”的提醒是误报")

    def test_fresh_without_git_identity_skips_commit(self):
        self.ident.write_text("", encoding="utf-8")
        target = self.base / "无身份"
        res = self.assert_ok(self.setup(target, "--kit-url", str(self.kit)))
        self.assertIn("未配置 git user.email", res.stdout)
        self.assertNotEqual(git(target, "rev-parse", "--verify", "HEAD").returncode, 0, "不应产生提交")

    def test_fresh_no_commit(self):
        target = self.base / "不提交"
        self.assert_ok(self.setup(target, "--kit-url", str(self.kit), "--no-commit"))
        self.assertNotEqual(git(target, "rev-parse", "--verify", "HEAD").returncode, 0)
        self.assertIn("A  lwk_v2", git(target, "status", "--short").stdout, "子模块指针已暂存，等待提交")

    def fake_lwk_on_path(self, entry: Path):
        """造一个 lwk 命令代理（.cmd 与 POSIX 脚本各一），指向给定的套件入口。

        entry 必须是纯 ASCII 路径：cmd.exe 按 ANSI 码页解析 .cmd，UTF-8 的中文路径会变乱码。
        """
        bin_dir = self.base / "fake-bin"
        bin_dir.mkdir(exist_ok=True)
        (bin_dir / "lwk.cmd").write_bytes(f'@echo off\r\n"{sys.executable}" -X utf8 "{entry}" %*\r\n'.encode("ascii"))
        sh = bin_dir / "lwk"
        sh.write_text(f'#!/bin/sh\nexec "{sys.executable}" -X utf8 "{entry}" "$@"\n', encoding="utf-8")
        sh.chmod(0o755)
        return bin_dir

    def test_global_minimal_mode(self):
        """global + minimal：不挂子模块、零目录侵入，setup.py 经全局 lwk 命令完成接入。"""
        import json

        ascii_kit = self.base / "kit-global"  # .cmd 里要写死入口路径，套件目录用 ASCII 名
        make_kit_repo(ascii_kit)
        target = self.base / "全局接入"
        (target / "src").mkdir(parents=True)
        (target / "src" / "a.txt").write_bytes(b"1\r\n2\r\n")
        git(target, "init", "-b", "main")
        git(target, "-c", "user.name=t", "-c", "user.email=t@e.invalid", "add", "-A")
        git(target, "-c", "user.name=t", "-c", "user.email=t@e.invalid", "commit", "-q", "-m", "init")
        (target / ".gitmodules").write_text(
            '[submodule "vendor"]\n\tpath = vendor\n\turl = https://example.invalid/v.git\n', encoding="utf-8"
        )

        bin_dir = self.fake_lwk_on_path(ascii_kit / "bin" / "lwk.py")
        env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env.get('PATH', os.defpath)}"}
        res = subprocess.run(
            [sys.executable, "-X", "utf8", str(SETUP), str(target), "--mode", "global", "--profile", "minimal"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")

        cfg = json.loads((target / ".lwk" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["installMode"], "global")
        self.assertNotIn("kit", cfg)
        self.assertEqual(cfg["profile"], "minimal")
        for d in ("doc", "harness", "task", "tmp", "lwk_v2", "vendor"):
            self.assertFalse((target / d).exists(), f"global + minimal 不建 {d}")
        self.assertFalse((target / "MAP.md").exists())
        agents = (target / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("<!-- lwk:begin -->", agents)
        self.assertIn("以 `lwk` 调用", agents)
        self.assertNotIn("lwk_v2/bin/lwk.py", agents)
        self.assertEqual(git(target, "status", "--porcelain").stdout.count("src/a.txt"), 0, "原有 CRLF 文件不受影响")

        git(target, "-c", "user.name=t", "-c", "user.email=t@e.invalid", "add", "-A")
        git(target, "-c", "user.name=t", "-c", "user.email=t@e.invalid", "commit", "-q", "-m", "接入")
        doctor = subprocess.run(
            [sys.executable, "-X", "utf8", str(ascii_kit / "bin" / "lwk.py"), "--workspace", str(target), "doctor"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=self.env,
        )
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertIn("全局模式", doctor.stdout)
        self.assertIn("[OK  ] map：骨架不强制 MAP.md", doctor.stdout)

    def test_next_steps_follow_mode_and_profile(self):
        """结尾的“下一步”跟着安装方式与骨架走：全局安装提示 lwk doctor，minimal 骨架不提示去写 MAP.md。"""
        ascii_kit = self.base / "kit-global"  # .cmd 里要写死入口路径，套件目录用 ASCII 名
        make_kit_repo(ascii_kit)
        bin_dir = self.fake_lwk_on_path(ascii_kit / "bin" / "lwk.py")
        env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env.get('PATH', os.defpath)}"}
        res = subprocess.run(
            [sys.executable, "-X", "utf8", str(SETUP), str(self.base / "global-minimal"), "--mode", "global", "--profile", "minimal"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")
        hints = res.stdout.split("下一步：")[-1]
        self.assertIn("提交前运行 lwk doctor", hints)
        self.assertNotIn("lwk_v2/bin/lwk.py", hints, "global 模式没有套件子模块")
        self.assertNotIn("MAP.md 写明", hints, "minimal 骨架不强制 MAP.md")

        res = self.assert_ok(self.setup(self.base / "sub-workspace", "--kit-url", str(self.kit)))
        hints = res.stdout.split("下一步：")[-1]
        self.assertIn("在 MAP.md 写明", hints)
        self.assertIn("提交前运行 python -X utf8 lwk_v2/bin/lwk.py doctor", hints)

        # global 模式但目录里已有套件入口（就地初始化）：实际用的是入口脚本，提示也该是它
        with_kit = self.base / "global-with-kit"
        make_kit_repo(with_kit / "lwk_v2")
        res = self.assert_ok(self.setup(with_kit, "--mode", "global", "--profile", "minimal"))
        hints = res.stdout.split("下一步：")[-1]
        self.assertIn("提交之后运行 python -X utf8 lwk_v2/bin/lwk.py doctor", hints)
        self.assertNotIn("提交之后运行 lwk doctor", hints)

    def test_existing_project_is_not_committed(self):
        target = self.base / "已有项目"
        (target / "src").mkdir(parents=True)
        (target / "src" / "main.py").write_text("print(1)\n", encoding="utf-8")
        (target / "AGENTS.md").write_text("# 我的规范\n\n只写授权路径。\n", encoding="utf-8")
        git(target, "init", "-b", "main")
        git(target, "add", "-A")
        git(target, "commit", "-q", "-m", "init")
        head0 = git(target, "rev-parse", "HEAD").stdout

        res = self.assert_ok(self.setup(target, "--kit-url", str(self.kit)))

        self.assertEqual(git(target, "rev-parse", "HEAD").stdout, head0, "接入已有项目不自动提交")
        self.assertTrue((target / "lwk_v2" / "VERSION").is_file())
        self.assertEqual((target / "src" / "main.py").read_text(encoding="utf-8"), "print(1)\n")
        agents = (target / "AGENTS.md").read_text(encoding="utf-8")
        self.assertTrue(agents.startswith("# 我的规范\n\n只写授权路径。"), "原有规范保留在前，不被模板替换")
        self.assertIn("<!-- lwk:begin -->", agents)
        self.assertNotIn("## 一、Git 提交规范", agents)
        self.assertIn("git add .gitmodules lwk_v2 .lwk/config.json", res.stdout, "建议的 git add 须带上工作区配置")
        self.assertIn("[WARN] assets", res.stdout, "已有项目的文件尚未提交，自检如实提醒")

    def test_existing_project_keeps_line_endings(self):
        """接入已有项目不套用全仓库 * -text：否则 autocrlf=true 下原有的 CRLF 文件会显示为“已修改”。"""
        target = self.base / "已有项目CRLF"
        (target / "src").mkdir(parents=True)
        crlf = target / "src" / "a.txt"
        crlf.write_bytes(b"1\r\n2\r\n")
        git(target, "init", "-b", "main")
        git(target, "config", "core.autocrlf", "true")
        git(target, "add", "-A")
        git(target, "commit", "-q", "-m", "init")

        self.assert_ok(self.setup(target, "--kit-url", str(self.kit)))

        ga_lines = (target / ".gitattributes").read_text(encoding="utf-8").splitlines()
        self.assertNotIn("* -text", ga_lines, "全仓库规则不能套到已有项目上")
        self.assertIn("/.lwk/config.json -text", ga_lines)
        st = os.stat(crlf)
        os.utime(crlf, (st.st_atime + 5, st.st_mtime + 5))  # 时间戳变化后 git 会重新比对内容
        touched = [line for line in git(target, "status", "--porcelain").stdout.splitlines() if "src/a.txt" in line]
        self.assertEqual(touched, [], "项目原有的 CRLF 文件不应显示为已修改")

    def test_directory_with_files_but_no_repo(self):
        target = self.base / "散目录"
        target.mkdir()
        (target / "notes.md").write_text("hi\n", encoding="utf-8")
        res = self.assert_ok(self.setup(target, "--kit-url", str(self.kit)))
        self.assertTrue((target / ".git").exists())
        self.assertEqual((target / "notes.md").read_text(encoding="utf-8"), "hi\n")
        self.assertNotEqual(git(target, "rev-parse", "--verify", "HEAD").returncode, 0, "有既有内容时不做 git add -A")
        self.assertIn("git add .gitmodules lwk_v2", res.stdout)

    def test_rerun_is_idempotent(self):
        target = self.base / "重跑"
        self.assert_ok(self.setup(target, "--kit-url", str(self.kit)))
        head0 = git(target, "rev-parse", "HEAD").stdout

        res = self.assert_ok(self.setup(target, "--kit-url", str(self.kit)))

        self.assertIn("已存在，跳过添加", res.stdout)
        self.assertEqual(git(target, "rev-parse", "HEAD").stdout, head0)
        self.assertEqual(git(target, "status", "--porcelain").stdout, "")

    def test_stdin_invocation(self):
        target = self.base / "管道"
        self.assert_ok(self.setup(target, "--kit-url", str(self.kit), via_stdin=True))
        self.assertTrue((target / "lwk_v2" / "VERSION").is_file())
        self.assertTrue((target / "AGENTS.md").is_file())

    def test_corrupted_source_is_refused_before_touching_disk(self):
        """Windows PowerShell 5.1 的管道会把中文换成问号；被损坏的脚本必须在动盘前停下，且提示用 ASCII。"""
        target = self.base / "被损坏"
        text = SETUP.read_text(encoding="utf-8")
        corrupted = "".join(ch if ord(ch) < 128 else "?" for ch in text)
        res = subprocess.run(
            [sys.executable, "-X", "utf8", "-", str(target)],
            input=corrupted,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=self.env,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("Script corrupted in transit", res.stdout)
        self.assertIn(RAW_SETUP_URL, res.stdout)
        self.assertFalse(target.exists(), "被损坏的脚本不应动盘")
        self.assertTrue(all(ord(ch) < 128 for ch in res.stdout.strip()), "损坏时的提示应全为 ASCII")

    def test_refuses_when_kit_dir_is_occupied(self):
        target = self.base / "占位"
        (target / "lwk_v2").mkdir(parents=True)
        (target / "lwk_v2" / "x.txt").write_text("x", encoding="utf-8")
        res = self.setup(target, "--kit-url", str(self.kit))
        self.assertEqual(res.returncode, 1)
        self.assertIn("不是子模块", res.stdout)
        self.assertEqual((target / "lwk_v2" / "x.txt").read_text(encoding="utf-8"), "x", "不删除用户文件")

    def test_clone_existing_workspace(self):
        src = self.base / "源"
        self.assert_ok(self.setup(src, "--kit-url", str(self.kit)))
        bare = self.base / "remote.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(src), str(bare)], check=True, capture_output=True)

        dst = self.base / "克隆"
        res = self.assert_ok(self.setup(dst, "--workspace-repo", str(bare)))

        self.assertTrue((dst / "lwk_v2" / "VERSION").is_file())
        self.assertTrue((dst / ".claude" / "skills" / "lwk-dispatch" / "SKILL.md").is_file(), "sync 应恢复技能链接")
        self.assertEqual(git(dst, "status", "--porcelain").stdout, "")
        self.assertIn("伞仓库已克隆", res.stdout)
        self.assertIn("提交前运行 python -X utf8 lwk_v2/bin/lwk.py doctor", res.stdout.split("下一步：")[-1], "克隆模式跟着实际用过的套件入口")

    def test_clone_mode_requires_empty_target(self):
        target = self.base / "非空"
        target.mkdir()
        (target / "a.txt").write_text("a", encoding="utf-8")
        res = self.setup(target, "--workspace-repo", str(self.base / "nope.git"))
        self.assertEqual(res.returncode, 1)
        self.assertIn("目标目录非空", res.stdout)
        self.assertTrue((target / "a.txt").is_file())


if __name__ == "__main__":
    unittest.main()
