# 通用内环批处理工作流模板库（Inner Workflows）

本目录提供与具体业务解耦的**确定性高扇出批处理模板**，同时提供 **Claude JS Workflow（`.js`）** 与 **Antigravity Python `run_workflow`（`.py`）** 双运行时版本，共用 `schemas/` 下的标准 JSON Schema。

## 何时用内环 Workflow，何时用外环跨引擎盲审？

| 维度 | 内环 Workflow（本目录脚本） | 外环编排（CLI 跨引擎派单） |
|---|---|---|
| **适用任务** | `>= 3` 个结构同构的分片采集、跨文件扫描、需求/模块全分母逐片穿透核查 | 跨模型异构红审（如 Claude/Gemini 主笔交 Codex 盲审）、多轮取舍、架构/主笔合稿 |
| **核心优势** | 中间合稿、POSIX 路径归一、时效过滤、均衡抽样全由**零 Token 纯代码**执行，不丢分母 | 支持跨 Provider 异构模型隔离、Worktree 独立检出、有权人审批停靠 |
| **边界纪律** | 脚本内 `agent()` 仅派生当前宿主同引擎子代理（`args.model`／`args.typeName` 可调档位与代理类型，缺省 `flash`／`research`），**只做采集与初筛，不替代外环异构终审** | 每次复核新建洁净上下文，走 `lwk pkg check` → `lwk pkg accept` 做回执终验 |

## 内置防呆机制（固化自 GPIT-004 / 005 / 007）

1. **POSIX 正斜杠路径归一（防 `GPIT-005`）**：所有输入与返回路径先经 `normPath()` 转换再对账，彻底消除 Windows `\` 与 `/` 误报漏件。
2. **代码级时效硬闸门（防 `GPIT-004`）**：`parallel-extract` 支持传入 `args.minYear`（如 `2024`），凡含数值/价格但年份缺失或早于下限的条目自动拦截进 `expiredBlocked[]`。
3. **分桶均衡抽样（防 `GPIT-007`）**：严禁展平后直接 `slice(0, N)`，改为按每个源文件独立分配 `perFileVerifyCap` 配额，保证全部分片均匀受检，并显式输出未检余量。

## `parallel()` 的 fail-fast 边界

`parallel()` 是**快速失败**的：同批任何一片抛出异常（含子代理超时），整批任务会被取消，已产生的部分结果不保证交付。
要容错就分批容错：外层把输入切成小批，逐批调用工作流并 try／except 单批失败——失败批重跑或降级人工，已成功的批次照常入账；
不要指望一个千片大 `parallel()` 自己吐出部分结果。
