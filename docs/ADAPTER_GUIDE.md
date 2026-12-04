# 新增一个宿主适配器（10 分钟指南）

LWK 的门禁逻辑（写白名单守界、提交前核查、回执核查、会话注入）只在 `lwk/hooks.py` 写一遍。
接入新宿主时**只写一个适配器**：声明宿主的能力与字段名，实现几个薄方法做配置生成与 JSON 翻译。
不允许把业务判断复制进适配器——评审看到适配器里出现白名单校验或记忆召回，直接退修。

## 一、四步清单

1. **读宿主的 Hook 文档**，记下：配置文件放哪、事件名、stdin 字段、stdout 输出格式、退出码语义。
   字段名照抄官方文档，不要凭印象写。
2. **新建 `lwk/adapters/<宿主名>.py`**，继承 `HarnessAdapter`，填能力声明与字段映射
   （照下面的骨架），实现 4 个抽象方法。
3. **在 `lwk/adapters/__init__.py` 的 `ADAPTERS` 注册**，键名用小写加连字符（如 `"windsurf"`）。
4. **在 `tests/test_adapters.py` 补协议用例**：stdin 翻译、三种裁决的 stdout JSON、配置文件的合并与
   清理（用户内容必须原样保留）、读不出的文件不许动。契约层（`ContractTests`）会自动遍历你的适配器。

## 二、最小代码骨架

```python
"""<宿主名> 的适配器。协议依据官方文档 <URL>（<读取日期> 读取）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Tuple

from .base import (
    AdapterCapabilities,
    CanonicalHookDecision,
    HarnessAdapter,
    dumps_line,
)


class MyHostAdapter(HarnessAdapter):
    capabilities = AdapterCapabilities(
        name="my-host",
        display_name="My Host",
        rule_file="AGENTS.md",
        supports_hooks=True,          # 宿主支持原生 Hook 才为 True；False 时 hook_config_files 返回 {}
        supports_subagent_isolation=True,
        supports_readonly_subagent=True,
    )
    command_tools = ("run_cmd",)      # 调用它们等于要跑命令 → 标准事件 pre-commit
    command_field = "cmd"             # 工具参数里放命令行的键
    path_fields = ("path",)           # 工具参数里放目标路径的键，别名就多写几个
    workspace_keys = ("cwd",)         # stdin 里指明工作区的键，先找到的先用；值可以是列表
    continuing_flag = "resuming"      # 宿主表示“已在因 stop hook 续跑”的键（防死循环）；没有就留空

    def detect(self, ws: Path) -> bool:
        return (ws / ".myhost").is_dir()

    def dispatch_guide(self, ctx: Dict[str, str]) -> str:
        return (
            "### 在 My Host 里派单\n\n"
            "- **派发**：…（怎么起子代理、怎么隔离）\n"
            "- **只读复核**：…\n"
            "- **盲审**：能换引擎就跨引擎盲审；换不了用独立干净上下文加只读的 challenger。\n"
            f"- **Hook**：启用后由 `{ctx['cli']} sync` 维护 …。"
        )

    def hook_config_files(self, ws: Path, cli_cmd: str) -> Dict[str, str]:
        # 与用户共用的文件：只增删 LWK 自己的条目；读不出时 raise ValueError（sync/doctor 会判失败）。
        # 只写工作区内的项目级配置，绝不写用户级配置（~/.myhost/...）——那是既定决策。
        ...

    def translate_hook_out(self, event: str, decision: CanonicalHookDecision) -> Tuple[str, int]:
        # 放行且无注入内容：return "", 0（对宿主来说与没装 hook 一样）。
        ...
```

stdin 翻译不用自己写：基类的 `translate_hook_in` 已实现“事件名归一 → 按工具名细分 pre-write／
pre-commit → 取路径与命令行 → 提取工作区提示 → 防死循环标记”。宿主 stdin 的字段名不同时，重写
`read_tool_call`（返回 `(工具名, 参数字典)`）就够了；结构差异更大时才整体重写 `translate_hook_in`。

## 三、Canonical Event / Decision 字段对照

| 标准事件 | 宿主事件（示例） | 触发时机 | 内核做什么 |
|---|---|---|---|
| `session-start` | Antigravity `SessionStart`、Claude Code `SessionStart` | 会话开始 | 注入常驻协议与活跃派发包摘要（`inject_text`） |
| `pre-write` | `PreToolUse`（工具是写文件／编辑） | 写文件之前 | 活跃包的 `allowedWriteGlobs` 白名单守界，越界拒绝 |
| `pre-commit` | `PreToolUse`（工具是跑命令）且命令是 `git commit` | 提交之前 | 暂存区运行态核查 + 记忆卡失败级核查 |
| `pre-stop` | Antigravity `Stop`、Claude Code `Stop` | 会话要收工 | 执行者（`LWK_ACTIVE_PKG`）回执未落盘或还是占位模板时拦下 |

`CanonicalHookEvent`：`event`（标准事件名）、`workspace_hint`（宿主给的 cwd，用于定位工作区）、
`tool_name`、`target_paths`（待写路径，原样）、`command_line`、`raw_meta`（防死循环标记等）。

`CanonicalHookDecision`：`allow`（放行／拦下；pre-stop 的“拦下”是“阻止停止”）、`reason`（人类可读）、
`inject_text`（session-start 注入的文本）、`metadata`（诊断信息，`--dry-run` 会输出）。

两条铁律：

- **非 LWK 工作区零干扰**：目录里没有 `.lwk/config.json` 时一切事件静默放行（空输出、退出码 0）。
  这由内核保证，适配器只要保证“放行时输出空文本、退出码 0”。
- **Hook 只注册项目级**：配置只写工作区内，不写用户级（`~/.claude`、`~/.gemini`）。已记入工作区
  决策卡 DEC-007。

## 四、契约测试怎么跑

```bash
cd <套件仓库>
python -X utf8 -m py_compile lwk/adapters/<宿主名>.py tests/test_adapters.py
python -X utf8 -m unittest discover -s tests -p "test_adapters.py" -v
python -X utf8 -m unittest discover -s tests -v   # 提交前全量
```

`ContractTests` 自动覆盖所有已注册适配器：能力字段齐全、派单指引必含盲审降级、九种坏 stdin 不崩、
放行静默、配置只落工作区内。你只需补自己宿主的协议细节用例（参照 `AntigravityProtocolTests` 与
`ClaudeCodeProtocolTests` 的写法）。
