"""LWK 套件全链路单元与真实 Git Submodule 挂载端到端集成测试。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
if str(KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(KIT_ROOT))

from lwk import sha256_file  # noqa: E402
from lwk.adapters import bootstrap_workspace, build_adapter_payload  # noqa: E402
from lwk.cli import main as cli_main  # noqa: E402
from lwk.memory import (  # noqa: E402
    add_decision,
    approve_inbox_item,
    get_automation_alerts,
    inbox_path,
    load_state,
    local_pitfalls_path,
    promote_pitfall_to_global,
    read_jsonl,
    recall_memories,
    write_json,
)
from lwk.packer import (  # noqa: E402
    accept_work_receipt,
    close_task,
    list_kit_roles,
    open_task,
    pack_work_order,
    parse_markdown_frontmatter,
)
from lwk.schema import classify_tier  # noqa: E402


class TestLWKSuite(unittest.TestCase):
    def test_01_tier_classification(self) -> None:
        s = classify_tier(files_count=1, sources_count=0)
        self.assertEqual(s["tier"], "S")
        self.assertFalse(s["requireHeterogeneousReview"])

        m = classify_tier(files_count=3, cross_module=True)
        self.assertEqual(m["tier"], "M")
        self.assertTrue(m["requireHeterogeneousReview"])

        l_tier = classify_tier(files_count=2, sources_count=3, requires_authority=True)
        self.assertEqual(l_tier["tier"], "L")
        self.assertTrue(l_tier["recommendInnerWorkflow"])

    def test_02_bootstrap_idempotency_and_pack_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "demo-swe"
            ws.mkdir()
            (ws / "AGENTS.md").write_text("# 业务原有头说明\n\n保留自定义规则。\n", encoding="utf-8")
            (ws / "spec.md").write_text("API v1 contract\n", encoding="utf-8")

            res = bootstrap_workspace(
                ws, packs=["core", "swe"], adapters=["t3", "claude", "codex"], kit_root=KIT_ROOT
            )
            self.assertIn("software-builder", res["projectedRoles"])
            self.assertTrue((ws / ".claude" / "agents" / "software-builder.md").is_file())
            self.assertTrue((ws / ".agents" / "skills" / "lwk-dispatch" / "SKILL.md").is_file())
            self.assertIn("保留自定义规则。", (ws / "AGENTS.md").read_text(encoding="utf-8"))

            # 重复执行 bootstrap 不会重复追加托管段
            bootstrap_workspace(ws, packs=["core", "swe"], adapters=["t3", "claude"], kit_root=KIT_ROOT)
            agents_txt = (ws / "AGENTS.md").read_text(encoding="utf-8")
            self.assertEqual(agents_txt.count("<!-- LWK:BEGIN -->"), 1)

            # 登记路径决策锚 + 角色微调 Overlay
            dec = add_decision(
                ws,
                title="接口错误统一格式",
                must_follow="所有 HTTP 错误响应必须遵循 RFC7807 JSON 结构",
                forbidden_alternatives="禁止返回裸字符串错误码",
                path_globs=["src/api/**"],
                tags=["api", "error"],
            )
            (ws / ".lwk" / "memory" / "roles" / "software-builder.md").write_text(
                "- 本项目测试命令：`pytest -q`", encoding="utf-8"
            )

            open_task(ws, task_id="T01", title="实现用户接口", goal="编写 Windows/Linux 兼容的路径解析与接口实现", tier="M")

            # 1) 派给 claude：原生已投射 .claude/agents/software-builder.md，不应重复内联角色长正文
            order_claude = pack_work_order(
                ws,
                package_id="pkg-claude",
                role="software-builder",
                target_engine="claude",
                goal="实现跨平台路径处理与 API 处理器，避免反斜杠漏件",
                input_files=["spec.md"],
                allowed_write_globs=["src/api/**"],
                kit_root=KIT_ROOT,
            )
            self.assertEqual(order_claude["roleDelivery"], "native_agent")
            self.assertIn(dec["id"], order_claude["injectedMemoryIds"])
            self.assertIn("GPIT-005", order_claude["injectedMemoryIds"])  # 命中路径/反斜杠触发词
            prompt_claude = (ws / order_claude["promptPath"]).read_text(encoding="utf-8")
            self.assertIn("系统提示已装载完整职责边界", prompt_claude)
            self.assertIn("pytest -q", prompt_claude)  # Overlay 依然保留

            # 2) 派给 codex：跨引擎自动内联完整角色正文
            order_codex = pack_work_order(
                ws,
                package_id="pkg-codex",
                role="security-reviewer",
                meta_role="challenger",
                target_engine="codex",
                forbid_engine="claude",
                goal="独立复核 API 路径边界与安全风险",
                input_files=["spec.md"],
                kit_root=KIT_ROOT,
            )
            self.assertEqual(order_codex["roleDelivery"], "inline_full")
            prompt_codex = (ws / order_codex["promptPath"]).read_text(encoding="utf-8")
            self.assertIn("你是代码质量与安全独立盲审员", prompt_codex)

            # 验证 T3 载荷导出
            t3_payload = build_adapter_payload(ws, package_id="pkg-codex", adapter="t3", model="gpt-6.2-sol")
            self.assertEqual(t3_payload["arguments"]["target"]["providerInstanceId"], "codex")
            self.assertEqual(t3_payload["arguments"]["role"], "review")

    def test_03_receipt_enforcement_inbox_and_promotion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            # 复制一份隔离母仓副本测试 promote 写入，避免污染真实母仓种子
            kit_copy = tmp_root / "kit-copy"
            kit_copy.mkdir()
            for sub in ("memory", "packs"):
                src = KIT_ROOT / sub
                dst = kit_copy / sub
                import shutil
                shutil.copytree(src, dst)

            ws = tmp_root / "biz-repo"
            bootstrap_workspace(ws, packs=["core", "planning", "research"], kit_root=kit_copy)
            open_task(ws, task_id="T02", title="成本与报价核查", goal="核查 2024-2026 器件价格与草案边界", tier="L")

            order = pack_work_order(
                ws,
                package_id="cost-pkg",
                role="hardware-cost-analyst",
                target_engine="claude",
                goal="核算 BOM 报价所属期并区分草案备选方案",
                kit_root=kit_copy,
            )
            sb_dir = ws / order["sandboxDir"]
            out_md = sb_dir / "bom_analysis.md"
            out_md.write_text("# BOM 核算\n\n已选配置与备选配置分列。\n", encoding="utf-8")
            real_sha = sha256_file(out_md)

            # 负例 A：漏填 memoryChecks 必须被拦截拒收
            bad_receipt = {
                "packageId": "cost-pkg",
                "taskId": "T02",
                "role": "hardware-cost-analyst",
                "engine": "claude",
                "executedModel": "claude-opus-5-5",
                "summary": "完成核算",
                "writtenFiles": [{"path": f"{order['sandboxDir']}/bom_analysis.md", "sha256": real_sha}],
                "memoryChecks": [],
                "selectedVsAlternativesSeparated": True,
                "pendingDecisions": [],
                "notRunChecks": [],
            }
            write_json(sb_dir / "receipt.json", bad_receipt)
            if order["injectedMemoryIds"]:
                with self.assertRaisesRegex(ValueError, "漏填已注入记忆"):
                    accept_work_receipt(ws, package_id="cost-pkg", kit_root=kit_copy)

            # 负例 B：越界写入未授权目录必须被拦截
            outside_file = ws / "unauthorized.txt"
            outside_file.write_text("hack", encoding="utf-8")
            bad_receipt["memoryChecks"] = [
                {"id": mid, "status": "applied", "preventedIssue": True, "evidenceOrReason": "已在第3节逐项核验所属年份"}
                for mid in order["injectedMemoryIds"]
            ]
            bad_receipt["writtenFiles"].append(
                {"path": "unauthorized.txt", "sha256": sha256_file(outside_file)}
            )
            write_json(sb_dir / "receipt.json", bad_receipt)
            with self.assertRaisesRegex(ValueError, "未获授权的写入路径"):
                accept_work_receipt(ws, package_id="cost-pkg", kit_root=kit_copy)

            # 负例 C：异构盲审违规（主笔 claude，challenger 也用 claude）必须被拦截
            rev_order = pack_work_order(
                ws,
                package_id="blind-rev",
                role="challenger",
                meta_role="challenger",
                target_engine="codex",
                forbid_engine="claude",
                goal="独立盲审 BOM 核算",
                kit_root=kit_copy,
            )
            rev_sb = ws / rev_order["sandboxDir"]
            same_engine_receipt = {
                "packageId": "blind-rev",
                "taskId": "T02",
                "role": "challenger",
                "engine": "claude",
                "executedModel": "claude-opus-5-5",
                "summary": "自审放行",
                "writtenFiles": [],
                "memoryChecks": [
                    {"id": mid, "status": "applied", "evidenceOrReason": "已核对盲审隔离条款"}
                    for mid in rev_order["injectedMemoryIds"]
                ],
                "selectedVsAlternativesSeparated": True,
                "pendingDecisions": [],
                "notRunChecks": ["未做实板温升测试"],
            }
            write_json(rev_sb / "receipt.json", same_engine_receipt)
            with self.assertRaisesRegex(ValueError, "违反异构盲审原则"):
                accept_work_receipt(ws, package_id="blind-rev", kit_root=kit_copy)

            # 正例：合法回执 + 上报新候选坑 + 原子落位到 docs/approved + 审批转正 + 晋升全局库
            good_receipt = dict(bad_receipt)
            good_receipt["writtenFiles"] = [
                {"path": f"{order['sandboxDir']}/bom_analysis.md", "sha256": real_sha}
            ]
            good_receipt["candidatePitfalls"] = [
                {
                    "title": "阶梯报价未注明最小起订量 MOQ",
                    "roles": ["hardware-cost-analyst"],
                    "triggers": ["moq", "起订量", "阶梯价"],
                    "pathGlobs": ["docs/**"],
                    "symptom": "直接引用 100k 量级单价测算首期 5k 试产成本导致毛利虚高。",
                    "action": "所有器件报价必须同时绑定 MOQ 与交期条件。",
                    "verify": "BOM 表每行均含对应量档列。",
                }
            ]
            write_json(sb_dir / "receipt.json", good_receipt)
            acc = accept_work_receipt(
                ws, package_id="cost-pkg", land_to="docs/approved", kit_root=kit_copy
            )
            self.assertTrue(acc["accepted"])
            self.assertTrue((ws / "docs" / "approved" / "bom_analysis.md").is_file())
            self.assertEqual(acc["inboxCreated"], ["INB-001"])

            # 审批 Inbox -> 生成 LPIT-001 -> 验证新查询可立即召回
            lpit = approve_inbox_item(ws, "INB-001")
            self.assertEqual(lpit["id"], "LPIT-001")
            recalled = recall_memories(
                ws, role="hardware-cost-analyst", query_text="核对试产阶梯价与起订量 MOQ", kit_root=kit_copy
            )
            self.assertIn("LPIT-001", recalled["injectedIds"])

            # 模拟三次命中触发“转硬闸”提醒
            l_recs = read_jsonl(local_pitfalls_path(ws))
            l_recs[0]["stats"]["applied"] = 3
            from lwk.memory import write_jsonl
            write_jsonl(local_pitfalls_path(ws), l_recs)
            alerts = get_automation_alerts(ws, kit_root=kit_copy)
            self.assertTrue(any(a["id"] == "LPIT-001" for a in alerts))

            # 晋升 LPIT-001 -> 母仓 GPIT-009
            gpit = promote_pitfall_to_global(ws, "LPIT-001", kit_root=kit_copy)
            self.assertEqual(gpit["id"], "GPIT-009")
            self.assertEqual(gpit["path_globs"], [])  # 默认已脱敏路径
            closed = close_task(ws, summary="BOM 核算与经验回流闭环")
            self.assertEqual(closed["status"], "completed")

    def test_04_real_git_submodule_clean_isolation(self) -> None:
        """验证业务仓通过真实 git submodule 挂载后，日常开包/召回/验收绝不弄脏子模块工作树。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            # 先在临时区建一个带首次提交的母仓克隆供 submodule 挂载
            kit_repo = tmp_root / "kit-origin"
            import shutil
            shutil.copytree(
                KIT_ROOT,
                kit_repo,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".lwk"),
            )
            subprocess.run(["git", "init", "-b", "master", str(kit_repo)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(kit_repo), "config", "user.name", "test"], check=True)
            subprocess.run(["git", "-C", str(kit_repo), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(kit_repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(kit_repo), "commit", "-m", "chore: init kit"], check=True, capture_output=True)

            # 新建业务仓库并挂载 .lwk-kit 子模块
            biz_repo = tmp_root / "new-app"
            biz_repo.mkdir()
            subprocess.run(["git", "init", "-b", "master", str(biz_repo)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(biz_repo), "config", "user.name", "test"], check=True)
            subprocess.run(["git", "-C", str(biz_repo), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(biz_repo),
                    "-c",
                    "protocol.file.allow=always",
                    "submodule",
                    "add",
                    str(kit_repo),
                    ".lwk-kit",
                ],
                check=True,
                capture_output=True,
            )

            lwk_bin = biz_repo / ".lwk-kit" / "bin" / "lwk.py"
            self.assertTrue(lwk_bin.is_file())

            # 通过真实子模块内的 bin/lwk.py 子进程执行 bootstrap / open-task / pack
            boot_proc = subprocess.run(
                [sys.executable, "-X", "utf8", str(lwk_bin), "--json", "bootstrap", "--packs", "core,swe"],
                cwd=str(biz_repo),
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            boot_data = json.loads(boot_proc.stdout)
            self.assertEqual(boot_data["cliInvoke"], "python -X utf8 .lwk-kit/bin/lwk.py")

            subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    str(lwk_bin),
                    "--json",
                    "open-task",
                    "--task",
                    "S01",
                    "--title",
                    "跨平台脚本",
                    "--goal",
                    "修复 Windows 反斜杠路径比对",
                    "--tier",
                    "M",
                ],
                cwd=str(biz_repo),
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            pack_proc = subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    str(lwk_bin),
                    "--json",
                    "pack",
                    "--pkg",
                    "fix-path",
                    "--role",
                    "software-builder",
                    "--engine",
                    "claude",
                    "--goal",
                    "归一化 Windows 反斜杠路径",
                ],
                cwd=str(biz_repo),
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            pack_data = json.loads(pack_proc.stdout)
            self.assertIn("GPIT-005", pack_data["injectedMemoryIds"])

            # 核心断言：日常操作后，.lwk-kit 子模块内部 git status 必须 100% 干净！
            sub_status = subprocess.run(
                ["git", "-C", str(biz_repo / ".lwk-kit"), "status", "--porcelain"],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(sub_status.stdout.strip(), "")
            st = load_state(biz_repo)
            self.assertGreaterEqual(st["globalStats"].get("GPIT-005", {}).get("injected", 0), 1)

            # 补充验证 Git Subtree 挂载模式同样开箱即跑
            subtree_repo = tmp_root / "subtree-app"
            subtree_repo.mkdir()
            subprocess.run(["git", "init", "-b", "master", str(subtree_repo)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(subtree_repo), "config", "user.name", "test"], check=True)
            subprocess.run(["git", "-C", str(subtree_repo), "config", "user.email", "test@example.com"], check=True)
            (subtree_repo / "README.md").write_text("# Subtree Host\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(subtree_repo), "add", "README.md"], check=True)
            subprocess.run(
                ["git", "-C", str(subtree_repo), "commit", "-m", "chore: host init"],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(subtree_repo),
                    "subtree",
                    "add",
                    "--prefix=.lwk-kit",
                    str(kit_repo),
                    "master",
                    "--squash",
                ],
                check=True,
                capture_output=True,
            )
            st_boot = subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    ".lwk-kit/bin/lwk.py",
                    "--json",
                    "bootstrap",
                    "--packs",
                    "core,planning,research",
                ],
                cwd=str(subtree_repo),
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            st_boot_data = json.loads(st_boot.stdout)
            self.assertEqual(st_boot_data["cliInvoke"], "python -X utf8 .lwk-kit/bin/lwk.py")
            self.assertIn("product-spec-owner", st_boot_data["projectedRoles"])
            self.assertIn("source-collector", st_boot_data["projectedRoles"])

    def test_05_specialist_catalog_anatomy_and_frontmatter_projection(self) -> None:
        """验证五大领域包 24 个生产级专家角色结构完备性、最小权限隔离及多端无损投射。"""
        roles = list_kit_roles(KIT_ROOT)
        self.assertEqual(len(roles), 24)

        by_pack = {}
        for r in roles:
            by_pack.setdefault(r["pack"], []).append(r["role"])
            self.assertGreaterEqual(r["lines"], 35, f"角色文档过薄: {r['role']}")
            self.assertTrue(r["tools"], f"角色漏配 tools: {r['role']}")
            raw_text = (KIT_ROOT / r["pack"] if False else Path(r["sourceFile"])).read_text(encoding="utf-8")
            for required_section in (
                "核心使命与不可妥协铁律",
                "标准四步执行工序",
                "反合理化与防偷懒拦截表",
                "岗位专属交付契约",
            ):
                self.assertIn(required_section, raw_text, f"{r['role']} 缺少章节 {required_section}")
            if r["metaRole"] == "challenger":
                self.assertIn(
                    "Edit",
                    r["disallowedTools"],
                    f"红审角色 {r['role']} 必须物理禁用 Edit 原地修改权限",
                )

        self.assertEqual(
            {k: len(v) for k, v in by_pack.items()},
            {"core": 4, "swe": 8, "planning": 6, "research": 4, "data-ai": 2},
        )

        # 核对每个 pack.json 的 roles 列表与目录内 .md 文件严格一一对应
        for pack_name, discovered_names in by_pack.items():
            pack_cfg = json.loads((KIT_ROOT / "packs" / pack_name / "pack.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(pack_cfg["roles"]), sorted(discovered_names))

        # 验证全包投射到 .claude/agents/*.md 时保留 tools / disallowedTools / model 映射，且 T3 载荷精确映射 t3_role
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "full-packs-ws"
            res = bootstrap_workspace(
                ws,
                packs=["core", "swe", "planning", "research", "data-ai"],
                adapters=["t3", "claude", "codex"],
                kit_root=KIT_ROOT,
            )
            self.assertEqual(len(res["projectedRoles"]), 24)

            sec_agent_txt = (ws / ".claude" / "agents" / "security-reviewer.md").read_text(encoding="utf-8")
            sec_meta, _ = parse_markdown_frontmatter(sec_agent_txt)
            self.assertIn("Read", sec_meta.get("tools", ""))
            self.assertIn("Edit", sec_meta.get("disallowedTools", ""))
            self.assertEqual(sec_meta.get("model"), "opus")

            collector_meta, _ = parse_markdown_frontmatter(
                (ws / ".claude" / "agents" / "source-collector.md").read_text(encoding="utf-8")
            )
            self.assertEqual(collector_meta.get("model"), "haiku")

            open_task(ws, task_id="T05", title="多角色映射核验", goal="验证 t3_role 与跨引擎工具边界注入", tier="M")

            ux_order = pack_work_order(
                ws,
                package_id="ux-pkg",
                role="ux-interaction-designer",
                target_engine="claude",
                goal="输出 HMI 状态机转换表与并发告警仲裁优先级",
                kit_root=KIT_ROOT,
            )
            ux_payload = build_adapter_payload(ws, package_id="ux-pkg", adapter="t3")
            self.assertEqual(ux_payload["arguments"]["role"], "design")
            self.assertEqual(ux_payload["recommendedModelTier"], "balanced")

            fact_order = pack_work_order(
                ws,
                package_id="fact-pkg",
                role="adversarial-fact-checker",
                meta_role="challenger",
                target_engine="codex",
                forbid_engine="claude",
                goal="独立核查研究报告中的 2025 财报引用与同源转载计数",
                kit_root=KIT_ROOT,
            )
            fact_prompt = (ws / fact_order["promptPath"]).read_text(encoding="utf-8")
            self.assertIn("物理禁用工具类", fact_prompt)
            self.assertIn("Edit", fact_prompt)
            fact_payload = build_adapter_payload(ws, package_id="fact-pkg", adapter="t3")
            self.assertEqual(fact_payload["arguments"]["role"], "review")
            self.assertEqual(fact_payload["recommendedModelTier"], "deep")
            self.assertIn("Edit", fact_payload["toolPolicy"]["disallowedTools"])

            self.assertEqual(cli_main(["--json", "roles", "--pack", "data-ai"]), 0)

    def test_06_external_state_mode_handoff_and_bootstrap(self) -> None:
        """验证 stateMode=external 保留自定义配置、消除 HANDOFF/CLAUDE/AGENTS 空闲误导，且 pack/accept 后不回退。"""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ext-state-ws"
            ws.mkdir()
            (ws / "input.md").write_text("frozen input\n", encoding="utf-8")
            (ws / ".lwk").mkdir()
            write_json(
                ws / ".lwk" / "config.json",
                {
                    "schemaVersion": 1,
                    "dispatchTargets": {"worker": {"providerInstanceId": "claudeAgent"}},
                },
            )
            # 模拟历史默认 CLAUDE.md（含 .lwk/HANDOFF.md 引导）
            (ws / "CLAUDE.md").write_text(
                "# Claude Code 入口桥接\n\n请完整读取并遵守同目录 [AGENTS.md](AGENTS.md) 与 `.lwk/HANDOFF.md`。\n",
                encoding="utf-8",
            )

            anchor = "项目/90_治理件/会话状态.yaml"
            res = bootstrap_workspace(
                ws,
                packs=["core"],
                adapters=["codex", "cli"],
                kit_root=KIT_ROOT,
                state_mode="external",
                external_state_anchor=anchor,
            )
            self.assertEqual(res["stateMode"], "external")
            self.assertEqual(res["externalStateAnchor"], anchor)

            cfg = json.loads((ws / ".lwk" / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["stateMode"], "external")
            self.assertEqual(cfg["externalStateAnchor"], anchor)
            self.assertEqual(cfg["dispatchTargets"]["worker"]["providerInstanceId"], "claudeAgent")

            claude_txt = (ws / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertNotIn("与 `.lwk/HANDOFF.md`", claude_txt)
            self.assertIn("外部真源维护", claude_txt)

            agents_txt = (ws / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("external", agents_txt)
            self.assertIn(anchor, agents_txt)
            self.assertNotIn("open-task", agents_txt)

            handoff_txt = (ws / ".lwk" / "HANDOFF.md").read_text(encoding="utf-8")
            self.assertNotIn("空闲（无在途任务）", handoff_txt)
            self.assertNotIn("建立在途上下文", handoff_txt)
            self.assertIn("不要执行 `lwk open-task`", handoff_txt)
            self.assertIn("stateMode=external", handoff_txt)
            self.assertIn(anchor, handoff_txt)

            # 不跑 open-task 直接 pack + accept，HANDOFF.md 仍维持 external 模式文案
            order = pack_work_order(
                ws,
                package_id="pkg-ext",
                inline_duty="按项目规程执行",
                inline_boundary="只写沙箱",
                target_engine="cli",
                goal="验证 external 模式 pack/accept 后 HANDOFF 不回退",
                input_files=["input.md"],
                kit_root=KIT_ROOT,
            )
            sb_dir = ws / order["sandboxDir"]
            out_md = sb_dir / "out.md"
            out_md.write_text("# 产出\n\n已完成。\n", encoding="utf-8")
            receipt = {
                "packageId": "pkg-ext",
                "taskId": "adhoc",
                "role": "inline-specialist",
                "engine": "cli",
                "executedModel": "cli",
                "summary": "external 模式验证交付",
                "writtenFiles": [{"path": f"{order['sandboxDir']}/out.md", "sha256": sha256_file(out_md)}],
                "memoryChecks": [
                    {"id": mid, "status": "applied", "evidenceOrReason": "已核对"}
                    for mid in order["injectedMemoryIds"]
                ],
                "selectedVsAlternativesSeparated": True,
                "pendingDecisions": [],
                "notRunChecks": [],
            }
            write_json(sb_dir / "receipt.json", receipt)
            acc = accept_work_receipt(ws, package_id="pkg-ext", kit_root=KIT_ROOT)
            self.assertTrue(acc["accepted"])

            handoff_after = (ws / ".lwk" / "HANDOFF.md").read_text(encoding="utf-8")
            self.assertNotIn("空闲（无在途任务）", handoff_after)
            self.assertIn("stateMode=external", handoff_after)
            self.assertIn(anchor, handoff_after)


if __name__ == "__main__":
    unittest.main()
