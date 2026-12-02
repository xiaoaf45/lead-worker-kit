"""多端执行器适配层（T3 Code MCP / Claude / Codex / Antigravity / Headless CLI）与一键工作区投射（Bootstrap）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import KIT_ROOT, __version__, norm_posix, now_iso
from .memory import (
    default_state,
    load_config,
    lwk_dir,
    read_json,
    save_state,
    state_path,
    sync_all_views,
    write_json,
    write_text_atomic,
)
from .packer import _extract_role_metadata
from .schema import CLAUDE_MODEL_TIER_MAP

LWK_BEGIN = "<!-- LWK:BEGIN -->"
LWK_END = "<!-- LWK:END -->"
SUPPORTED_ADAPTERS = ("t3", "claude", "codex", "antigravity", "cli")
SUPPORTED_STATE_MODES = ("lwk", "external")


def _discover_kit_packs(kit_root: Path) -> List[str]:
    packs_dir = kit_root / "packs"
    if not packs_dir.is_dir():
        return []
    return sorted(p.name for p in packs_dir.iterdir() if (p / "pack.json").is_file())


def _kit_invoke_prefix(workspace_root: Path, kit_root: Path) -> str:
    """生成在业务工作区根执行 lwk CLI 的最简相对或绝对路径表达式。"""
    try:
        rel = (kit_root / "bin" / "lwk.py").resolve().relative_to(workspace_root.resolve())
        return f"python -X utf8 {rel.as_posix()}"
    except ValueError:
        return f'python -X utf8 "{norm_posix(kit_root / "bin" / "lwk.py")}"'


def render_agents_protocol_section(
    cmd_prefix: str,
    packs: List[str],
    adapters: List[str],
    state_mode: str = "lwk",
    external_state_anchor: str = "",
) -> str:
    is_ext = state_mode == "external"
    anchor_desc = (
        f"`{external_state_anchor.strip()}`"
        if external_state_anchor and external_state_anchor.strip()
        else "业务项目状态真源"
    )
    meta_line = f"- **已挂载领域包**：`{', '.join(packs)}` ｜ **已启用适配层**：`{', '.join(adapters)}`"
    if is_ext:
        meta_line += " ｜ **状态模式**：`external`"
        first_action = (
            f"- **接班第一动作**：任何新会话、压缩恢复或切换模型后，先读 {anchor_desc} 与 `.lwk/memory/DECISIONS.md`"
            "（`.lwk/HANDOFF.md` 仅为派单容器视图，不作业务恢复锚点；隔离发散/盲审工单按项目规程执行）。"
        )
        tier_l_line = (
            f"  3. **Tier L（多源取证/跨模块基线战役）**：按业务状态真源分阶段派单 → 内环批处理 Workflow（同构高扇出）"
            f"+ 外环跨引擎专业主笔 → 异构引擎盲审 → `{cmd_prefix} accept` 强校验回执 → 有权人拍板停靠。"
        )
    else:
        first_action = "- **接班第一动作**：任何新会话、压缩恢复或切换模型后，先读 `.lwk/HANDOFF.md` 与 `.lwk/memory/DECISIONS.md`，10 秒对齐当前在途状态与不可推翻决策锚。"
        tier_l_line = f"  3. **Tier L（多源取证/跨模块基线战役）**：`open-task` → 内环批处理 Workflow（同构高扇出）+ 外环跨引擎专业主笔 → 异构引擎盲审 → `{cmd_prefix} accept` → 有权人拍板停靠。"
    return "\n".join(
        [
            LWK_BEGIN,
            "## Lead-Worker 通用协同与记忆避坑协议（LWK 托管段）",
            "",
            meta_line,
            first_action,
            "- **任务三档分级（严禁小活穿重甲）**：",
            f"  1. **Tier S（单点快修/确定性脚本）**：Lead 直接完成 + 本地验证闭环，无需拆多包。",
            f"  2. **Tier M（模块开发/单册重构/UI评审）**：`{cmd_prefix} pack` 组装工作包 → 隔离写入（代码用 `worktree`，文档用 `.lwk/sandboxes/`）→ 1 次异构模型 Challenger 独立盲审 → `{cmd_prefix} accept` 强校验回执。",
            tier_l_line,
            "- **三权分立铁律**：唯一写入者（Builder）≠ 独立复核者（Challenger，须异构上下文，严禁改稿）≠ 真实范围/预算批准人（Human Authority）。已选与备选必须分列。",
            "- **双层记忆闭环**：派单前由 `lwk pack` 自动扫描注入命中的 `DEC/GPIT/LPIT`；交件回执必须逐条填写 `memoryChecks` 核销证据，新发现的坑或决策随回执填入 `candidatePitfalls` / `candidateDecisions` 自动入 `.lwk/inbox.jsonl`，由 Lead 执行 `inbox approve` 转正；普适经验用 `promote` 回流 `.lwk-kit` 母仓。",
            LWK_END,
        ]
    )


def render_dispatch_skill_md(
    cmd_prefix: str,
    packs: List[str],
    state_mode: str = "lwk",
    external_state_anchor: str = "",
) -> str:
    is_ext = state_mode == "external"
    anchor_desc = (
        f"`{external_state_anchor.strip()}`"
        if external_state_anchor and external_state_anchor.strip()
        else "外部业务状态真源"
    )
    if is_ext:
        step1_lines = [
            "1. **对齐外部状态与定级（stateMode=external）**：",
            f"   - 先读取 {anchor_desc} 对齐阶段与目标（不以 `.lwk/HANDOFF.md` 作业务恢复锚点，也不执行 `open-task` / `close-task`）；",
            f"   - 用 `{cmd_prefix} tier --files <N> --sources <M> [--cross-module] [--requires-authority]` 判定 Tier S/M/L。",
        ]
    else:
        step1_lines = [
            "1. **定级与开单**：",
            f"   - 先运行 `{cmd_prefix} status`（或读 `.lwk/HANDOFF.md`）确认现场；",
            f"   - 用 `{cmd_prefix} tier --files <N> --sources <M> [--cross-module] [--requires-authority]` 判定 Tier S/M/L；",
            f"   - Tier M/L 执行 `{cmd_prefix} open-task --task <ID> --title <标题> --goal <目标> --tier <M|L>`。",
        ]
    return "\n".join(
        [
            "---",
            "name: lwk-dispatch",
            "description: 通用 Lead-Worker 分级派单、跨引擎编排（T3 MCP / Workflow / CLI）与双层记忆避坑闭环执行技能。当需要拆解多角色任务、派发子代理、组织异构盲审、恢复断点或管理项目踩坑记忆时使用。",
            "---",
            "",
            "# LWK 通用分级调度与记忆闭环规程",
            "",
            f"本工作区已挂载 `lwk` 通用套件（启用领域包：`{', '.join(packs)}`）。所有 CLI 命令均在工作区根目录运行：`{cmd_prefix} <subcommand>`。",
            "",
            "## 1. 标准五步执行流",
            "",
            *step1_lines,
            "2. **单源打包与自动召回记忆**：",
            f"   - 运行 `{cmd_prefix} pack --pkg <包名> --role <角色> --engine <claude|codex|antigravity|cli> --goal <包目标> [--inputs ...] [--write-globs ...]`；",
            "   - 打包器会自动冻结输入文件 SHA256、扫描注入 Global+Local 命中的 `DEC/PIT`、对原生 Claude 角色自动省去正文重复粘贴，并在 `.lwk/sandboxes/<task>/<pkg>/` 生成 `prompt.md` 与 `work_order.json`。",
            "3. **按当前宿主环境选择投递手段（不锁死单一工具）**：",
            "   - **在 T3 Code 外环跨引擎编排中**：先调一次 `orchestrator_capabilities`；用 `delegate_task(mode='async', isolation='worktree'|'shared', target={providerInstanceId, model}, task=<prompt.md全文>)` 并发派发；**严禁轮询**，直接结束轮次等待完成事件自动唤醒。",
            "   - **在同构高扇出批处理中（>=3 个同结构分片）**：优先调用 `.lwk-kit/workflows/parallel-extract` 或 `matrix-audit`（Claude 用 `.js` 命名并发池版，Antigravity 用 `.py` `run_workflow` 版），在纯代码层完成路径归一、去重与均衡抽样，再把异常汇总交外环处理。",
            "   - **在纯命令行 / CI 无头环境中**：使用 `lwk payload --pkg <包名> --adapter cli` 导出标准命令执行。",
            "4. **异构独立盲审（Challenger）**：",
            f"   - Tier M/L 必须新建独立复核包：`{cmd_prefix} pack --pkg review-1 --role challenger --meta-role challenger --engine codex --forbid-engine <主笔引擎> ...`，在洁净上下文中盲审，严禁在原主笔会话自审。",
            "5. **强回执核销与记忆沉淀**：",
            f"   - 收件运行 `{cmd_prefix} accept --pkg <包名> [--land <正式目标目录>]`；脚本自动核验写入白名单、磁盘真实 SHA256 与每条注入 `DEC/PIT` 的核销说明，并将回执上报的 `candidatePitfalls` 收入 `.lwk/inbox.jsonl`；",
            f"   - 用 `{cmd_prefix} inbox list` / `inbox approve <INB-ID>` 一键转正项目记忆；跨项目通用坑用 `{cmd_prefix} promote <LPIT-ID>` 晋升回母仓。",
            "",
        ]
    )


def bootstrap_workspace(
    workspace_root: Path,
    packs: Optional[List[str]] = None,
    adapters: Optional[List[str]] = None,
    project_name: Optional[str] = None,
    kit_root: Path = KIT_ROOT,
    state_mode: str = "lwk",
    external_state_anchor: str = "",
) -> Dict[str, Any]:
    """在目标工作区初始化或幂等更新 `.lwk/` 状态目录、角色投射与多端协议入口。"""
    ws = workspace_root.resolve()
    ws.mkdir(parents=True, exist_ok=True)

    req_state_mode = (state_mode or "lwk").strip().lower()
    if req_state_mode not in SUPPORTED_STATE_MODES:
        raise ValueError(f"未知状态模式: {state_mode}（支持: {SUPPORTED_STATE_MODES}）")
    eff_anchor = (external_state_anchor or "").strip()

    available_packs = _discover_kit_packs(kit_root)
    req_packs = [p.strip() for p in (packs or ["core"]) if p.strip()]
    if "core" not in req_packs:
        req_packs.insert(0, "core")
    unknown_packs = [p for p in req_packs if p not in available_packs]
    if unknown_packs:
        raise ValueError(f"未知领域包: {unknown_packs}（可用包: {available_packs}）")

    req_adapters = [a.strip().lower() for a in (adapters or ["t3", "claude", "codex"]) if a.strip()]
    unknown_adapters = [a for a in req_adapters if a not in SUPPORTED_ADAPTERS]
    if unknown_adapters:
        raise ValueError(f"未知适配器: {unknown_adapters}（支持: {SUPPORTED_ADAPTERS}）")

    # 1. 初始化 .lwk/ 目录与空 JSONL（若已存在则完整保留历史记忆与状态！）
    base = lwk_dir(ws)
    (base / "memory" / "roles").mkdir(parents=True, exist_ok=True)
    (base / "sandboxes").mkdir(parents=True, exist_ok=True)
    (base / "tasks").mkdir(parents=True, exist_ok=True)

    for jsonl_rel in ("inbox.jsonl", "memory/decisions.jsonl", "memory/pitfalls.jsonl"):
        f = base / jsonl_rel
        if not f.is_file():
            write_text_atomic(f, "")

    p_name = (project_name or ws.name).strip()
    existing_cfg = load_config(ws)
    cfg = dict(existing_cfg)
    cfg.update(
        {
            "schemaVersion": 1,
            "projectName": p_name,
            "kitVersion": __version__,
            "packs": req_packs,
            "adapters": req_adapters,
            "stateMode": req_state_mode,
            "updatedAt": now_iso(),
        }
    )
    if eff_anchor or req_state_mode == "external":
        cfg["externalStateAnchor"] = eff_anchor
    write_json(base / "config.json", cfg)

    if not state_path(ws).is_file():
        save_state(ws, default_state(p_name))

    cmd_prefix = _kit_invoke_prefix(ws, kit_root)

    # 2. 按启用领域包投射 .claude/agents/<role>.md（后加载包覆盖先加载包同名角色，完整映射工具权限与模型档位）
    projected_roles: List[str] = []
    if "claude" in req_adapters or "t3" in req_adapters:
        agents_dir = ws / ".claude" / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        for pack_name in req_packs:
            r_dir = kit_root / "packs" / pack_name / "roles"
            if not r_dir.is_dir():
                continue
            for rf in sorted(r_dir.glob("*.md")):
                info = _extract_role_metadata(rf.stem, pack_name, rf)
                r_name = info["role"]
                fm_lines = [
                    "---",
                    f"name: {r_name}",
                    f"description: {info['description']}",
                ]
                if info["tools"]:
                    fm_lines.append(f"tools: {', '.join(info['tools'])}")
                if info["disallowedTools"]:
                    fm_lines.append(f"disallowedTools: {', '.join(info['disallowedTools'])}")
                claude_model = CLAUDE_MODEL_TIER_MAP.get(info["modelTier"])
                if claude_model:
                    fm_lines.append(f"model: {claude_model}")
                if info["permissionMode"]:
                    fm_lines.append(f"permissionMode: {info['permissionMode']}")
                fm_lines.append("---")
                rendered = "\n".join(fm_lines) + f"\n\n{info['body']}\n"
                write_text_atomic(agents_dir / f"{r_name}.md", rendered)
                if r_name not in projected_roles:
                    projected_roles.append(r_name)

    # 3. 投射通用调度 Skill（同时覆盖 .agents/skills 与 .claude/skills）
    skill_md = render_dispatch_skill_md(
        cmd_prefix,
        req_packs,
        state_mode=req_state_mode,
        external_state_anchor=eff_anchor,
    )
    write_text_atomic(ws / ".agents" / "skills" / "lwk-dispatch" / "SKILL.md", skill_md)
    if "claude" in req_adapters or "t3" in req_adapters:
        write_text_atomic(ws / ".claude" / "skills" / "lwk-dispatch" / "SKILL.md", skill_md)

    # 4. 幂等注入或创建 AGENTS.md 与 CLAUDE.md（保留业务仓原有自定义段落）
    protocol_block = render_agents_protocol_section(
        cmd_prefix,
        req_packs,
        req_adapters,
        state_mode=req_state_mode,
        external_state_anchor=eff_anchor,
    )
    agents_md_path = ws / "AGENTS.md"
    if agents_md_path.is_file():
        existing = agents_md_path.read_text(encoding="utf-8")
        if LWK_BEGIN in existing and LWK_END in existing:
            pre = existing.split(LWK_BEGIN, 1)[0].rstrip()
            post = existing.split(LWK_END, 1)[1].lstrip()
            updated = "\n\n".join(x for x in (pre, protocol_block, post) if x) + "\n"
        else:
            updated = existing.rstrip() + "\n\n" + protocol_block + "\n"
        write_text_atomic(agents_md_path, updated)
    else:
        write_text_atomic(
            agents_md_path,
            f"# {p_name} 工作区协作规范\n\n所有会话遵守格赖斯语用准则，简明沟通，以可复现验证结果作为交付依据。\n\n{protocol_block}\n",
        )

    claude_md_path = ws / "CLAUDE.md"
    if req_state_mode == "external":
        ext_claude_md = (
            "# Claude Code 入口桥接\n\n"
            "请完整读取并遵守同目录 [AGENTS.md](AGENTS.md)"
            "（本工作区业务状态由外部真源维护，不以 `.lwk/HANDOFF.md` 为恢复入口）。\n"
        )
        if not claude_md_path.is_file() or ".lwk/HANDOFF.md" in claude_md_path.read_text(encoding="utf-8"):
            write_text_atomic(claude_md_path, ext_claude_md)
    elif not claude_md_path.is_file():
        write_text_atomic(
            claude_md_path,
            "# Claude Code 入口桥接\n\n请完整读取并遵守同目录 [AGENTS.md](AGENTS.md) 与 `.lwk/HANDOFF.md`。\n",
        )

    # 5. 输出 T3 Code 推荐项目快捷脚本配置
    if "t3" in req_adapters:
        t3_scripts = [
            {
                "id": "lwk-status",
                "name": "LWK 在途状态与告警",
                "command": f"{cmd_prefix} status",
                "icon": "debug",
                "runOnWorktreeCreate": False,
            },
            {
                "id": "lwk-inbox",
                "name": "LWK 待审避坑收件箱",
                "command": f"{cmd_prefix} inbox list",
                "icon": "lint",
                "runOnWorktreeCreate": False,
            },
            {
                "id": "lwk-sync",
                "name": "LWK 刷新记忆视图",
                "command": f"{cmd_prefix} sync-views",
                "icon": "configure",
                "runOnWorktreeCreate": True,
            },
        ]
        write_json(base / "t3_project_scripts.json", t3_scripts)

    sync_all_views(ws, kit_root=kit_root, update_kit_view=False)
    return {
        "workspace": norm_posix(ws),
        "projectName": p_name,
        "packs": req_packs,
        "adapters": req_adapters,
        "stateMode": req_state_mode,
        "externalStateAnchor": eff_anchor,
        "projectedRoles": projected_roles,
        "cliInvoke": cmd_prefix,
    }


def build_adapter_payload(
    workspace_root: Path,
    package_id: str,
    adapter: str = "t3",
    task_id: Optional[str] = None,
    provider_instance_id: Optional[str] = None,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """根据已打包的 WorkOrder 导出对应执行器的标准化调用参数（T3 delegate_task / CLI 等）。"""
    st = read_json(state_path(workspace_root), default={}) or {}
    active = st.get("activeTask")
    eff_task_id = (task_id or (active["taskId"] if active else "adhoc")).strip()
    sb_dir = workspace_root / ".lwk" / "sandboxes" / eff_task_id / package_id.strip()
    order = read_json(sb_dir / "work_order.json")
    if not order:
        raise FileNotFoundError(f"未找到已打包的 WorkOrder: {norm_posix(sb_dir / 'work_order.json')}")
    prompt_text = (sb_dir / "prompt.md").read_text(encoding="utf-8")

    kind = adapter.strip().lower()
    eng = order["targetEngine"]
    provider_map = {
        "claude": "claudeAgent",
        "codex": "codex",
        "antigravity": "antigravity",
    }
    role_map = {
        "lead": "general",
        "builder": "implementation",
        "challenger": "review",
        "integrator": "test",
    }

    if kind == "t3":
        target: Dict[str, Any] = {}
        if provider_instance_id or eng in provider_map:
            target["providerInstanceId"] = provider_instance_id or provider_map[eng]
        if model:
            target["model"] = model
        eff_t3_role = order.get("t3Role") or role_map.get(order["metaRole"], "general")
        return {
            "tool": "mcp_t3-code_delegate_task",
            "recommendedModelTier": order.get("modelTier", "balanced"),
            "toolPolicy": {
                "tools": order.get("allowedTools", []),
                "disallowedTools": order.get("disallowedTools", []),
            },
            "arguments": {
                "title": f"[{order['taskId']}/{order['packageId']}] {order['role']}",
                "role": eff_t3_role,
                "mode": "async",
                "isolation": "worktree" if order["isolation"] == "worktree" else "shared",
                "target": target,
                "task": prompt_text,
                "toolSummary": f"Dispatch {order['packageId']} ({order['role']})",
            },
        }

    if kind == "cli":
        prompt_rel = order["promptPath"]
        if eng == "claude":
            agent_flag = (
                f"--agent {order['role']} " if order["roleDelivery"] == "native_agent" else ""
            )
            cmd = f'claude {agent_flag}-p "$(cat {prompt_rel})"'
        elif eng == "codex":
            cmd = f'codex exec "$(cat {prompt_rel})"'
        else:
            cmd = f'# 将 {prompt_rel} 喂给目标 CLI 执行器，完成后运行 lwk accept --pkg {order["packageId"]}'
        return {"adapter": "cli", "engine": eng, "command": cmd, "promptFile": prompt_rel}

    raise ValueError(f"不支持的载荷导出类型: {adapter!r}（支持 t3 / cli）")
