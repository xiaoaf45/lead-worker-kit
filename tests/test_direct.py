"""直派的真实命令与本地模拟通知。仅使用临时仓库，不访问外部宿主。"""
import json
import os
import unittest
from unittest.mock import patch

import test_pkg
from test_pkg import PKG, pkg, hooks


class DirectTests(unittest.TestCase):
    setUp = test_pkg.PkgTests.setUp
    tearDown = test_pkg.PkgTests.tearDown
    write = test_pkg.PkgTests.write
    ok = test_pkg.PkgTests.ok
    create = test_pkg.PkgTests.create

    def light(self, ident=PKG, **extra):
        opt = dict(outputs=(f"tmp/{ident}/body.md",), allow=[f"tmp/{ident}/**"],
                   light=True, host="test-host", requested_model="chosen")
        opt.update(extra)
        return self.create(ident, **opt)

    def deliver(self, ident=PKG, model="chosen", independent=False, task=None, attempt=1):
        task = task or "job-" + ident
        pkg.host_event(self.ws, ident, "requested", attempt)
        pkg.host_event(self.ws, ident, "dispatched", attempt, task_id=task)
        return pkg.host_event(self.ws, ident, "delivered", attempt,
                              task_id=task, model=model, independent=independent)

    def receipt(self, ident=PKG, **extra):
        m = pkg.load_meta(self.ws, ident)
        for out in m["outputs"]:
            self.write(out, "正文")
        data = dict(task=ident, attempt=m.get("attempt", 1), result="delivered", artifacts=m["outputs"],
                    exceptions=["逐条保留"] * 500, decisions_needed=["需负责人判断"], lessons=[],
                    memory={"PRO-001": "不适用：无推送操作"})
        data.update(extra)
        return self.write(f".lwk/records/{ident}/delivery.json", json.dumps(data, ensure_ascii=False))

    def test_real_cli_and_duplicate_completion(self):
        self.ok("pkg", "create", "--id", PKG, "--light", "--host", "test", "--tier", "M",
                "--role", "builder", "--goal", "核对", "--allow", "doc/**", "--output", "doc/b.md")
        self.assertIn("已准备 1", self.ok("status"))
        self.assertIn(PKG, self.ok("pkg", "list", "--status", "prepared"))
        base = pkg.pkg_dir(self.ws, PKG)
        self.assertEqual([p.name for p in base.iterdir()], ["meta.json"])
        self.ok("pkg", "show", PKG)
        self.ok("pkg", "event", PKG, "requested", "--attempt", "1")
        self.assertIn("禁止重复派发", self.ok("status"))
        with self.assertRaises(pkg.PkgError):
            pkg.host_event(self.ws, PKG, "delivered", 1, task_id="job1")
        self.ok("pkg", "event", PKG, "dispatched", "--attempt", "1", "--task-id", "job1")
        self.receipt()
        self.assertFalse(pkg.check_pkg(self.ws, PKG)["ok"])
        args = ("pkg", "event", PKG, "delivered", "--task-id", "job1", "--attempt", "1")
        self.ok(*args)
        self.ok("pkg", "check", PKG)
        self.ok("pkg", "accept", PKG)
        before = (base / "meta.json").read_bytes()
        self.ok(*args)
        self.assertEqual((base / "meta.json").read_bytes(), before)
        self.assertEqual(pkg.load_meta(self.ws, PKG)["actualModel"], "unknown")

    def test_three_writers_in_separate_ignored_dirs(self):
        self.write(".gitignore", "tmp/\n")
        for key in ("first", "second", "third"):
            self.light(key, batch="batch1")
            self.deliver(key)
        with self.assertRaisesRegex(pkg.PkgError, "冲突"):
            self.light("clash", batch="batch1", allow=["tmp/third/sub/**"], outputs=("tmp/third/sub/b",))
        for key in ("third", "first", "second"):
            self.receipt(key)
            report = pkg.check_pkg(self.ws, key)
            self.assertTrue(report["ok"], report)
        other = self.write(".lwk/records/second/unrelated.md", "unauthorized")
        self.assertFalse(pkg.check_pkg(self.ws, "first")["ok"])
        other.unlink()
        self.assertTrue(pkg.check_pkg(self.ws, "first")["ok"])
        for key in ("first", "second", "third"):
            pkg.accept_pkg(self.ws, key)

    def test_cancelled_or_late_receipt(self):
        self.light()
        pkg.host_event(self.ws, PKG, "requested", 1)
        pkg.host_event(self.ws, PKG, "dispatched", 1, task_id="old")
        pkg.host_event(self.ws, PKG, "cancelled", 1, task_id="old")
        with self.assertRaises(pkg.PkgError):
            pkg.host_event(self.ws, PKG, "delivered", 1, task_id="old")
        self.receipt()
        pkg.reject_pkg(self.ws, PKG, "撤回后重新派发")
        pkg.host_event(self.ws, PKG, "requested", 2)
        with self.assertRaises(pkg.PkgError):
            pkg.host_event(self.ws, PKG, "dispatched", 2, task_id="old")
        pkg.host_event(self.ws, PKG, "dispatched", 2, task_id="new")
        with self.assertRaises(pkg.PkgError):
            pkg.host_event(self.ws, PKG, "delivered", 1, task_id="old")
        pkg.host_event(self.ws, PKG, "delivered", 2, task_id="new", model="chosen")
        self.assertFalse(pkg.check_pkg(self.ws, PKG)["ok"])
        path = pkg.pkg_dir(self.ws, PKG) / "delivery.json"
        receipt = json.loads(path.read_text(encoding="utf-8"))
        receipt["attempt"] = 2
        path.write_text(json.dumps(receipt), encoding="utf-8")  # 不触碰上轮文件
        self.assertFalse(pkg.check_pkg(self.ws, PKG)["ok"], "不能沿用上一尝试的文件")
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            with self.assertRaisesRegex(pkg.PkgError, "Lead"):
                pkg.check_pkg(self.ws, PKG, reuse=[f"tmp/{PKG}/body.md"])
        self.ok("pkg", "check", PKG, "--reuse", f"tmp/{PKG}/body.md")
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            with self.assertRaisesRegex(pkg.PkgError, "Lead"):
                pkg.accept_pkg(self.ws, PKG)
        pkg.accept_pkg(self.ws, PKG)

    def test_model_or_independence_unverified(self):
        for key, actual, independent in (("aa", "", True), ("bb", "other", True), ("cc", "chosen", False),
                                         ("dd", "chosen", True)):
            self.light(key, role="challenger", executor="reviewer", review_mode="cross_engine",
                       outputs=(), allow=[])
            self.deliver(key, actual, independent)
            self.receipt(key, verdict="revise", findings="证据不足，不能放行")
            host = next(c for c in pkg.check_pkg(self.ws, key)["checks"] if c["name"] == "host")
            self.assertEqual(host["status"], "ok" if key == "dd" else "fail")
        # 可接收负面审查报告，未签批的对象没有批准文件。
        pkg.accept_pkg(self.ws, "dd")
        self.assertFalse(list(self.ws.rglob("approved_constraints.json")))

    def test_hook_and_memory_evidence(self):
        self.light()
        self.deliver()
        ev = hooks.CanonicalHookEvent(event="pre-stop")
        with patch.dict(os.environ, {"LWK_ACTIVE_PKG": PKG}):
            def allowed():
                return hooks.evaluate_hook(self.ws, ev).allow
            self.assertFalse(allowed())
            self.receipt(memory={})
            self.assertFalse(allowed())
            self.receipt(artifacts=[])
            self.assertFalse(allowed())
            self.receipt(memory={"PRO-001":"已阅读"})
            self.assertFalse(pkg.check_pkg(self.ws, PKG)["ok"])
            self.receipt()
            (self.ws / f"tmp/{PKG}/body.md").unlink()
            self.assertFalse(allowed(), "只有清单没有产物也要拦截")
            ev.raw_meta["stop_hook_active"] = True
            self.assertFalse(allowed(), "续跑仍须核实产物")
            self.receipt()
            self.assertTrue(allowed())
            self.assertTrue(pkg.check_pkg(self.ws, PKG)["ok"])

    def test_short_receipt_for_regular_task(self):
        test_pkg.add_card(self.ws, kind="pitfall", title="经验索引", keywords=("关键词",),
                          body="## 现象\n\n首句提示\n\n不应全文重复" + "x"*800)
        m = self.create(query=("关键词",), outputs=("doc/result.md",))
        body = (pkg.pkg_dir(self.ws, PKG) / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("首句提示", body)
        self.assertNotIn("不应全文重复", body)
        self.assertIn("报给用户，同意后再推", body)
        self.assertEqual(m["requiredMemoryIds"], ["PRO-001"])
        self.receipt().replace(pkg.receipt_path(self.ws, PKG))
        self.assertTrue(pkg.check_pkg(self.ws, PKG)["ok"])
