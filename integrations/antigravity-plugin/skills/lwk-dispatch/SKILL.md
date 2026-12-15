---
name: lwk-dispatch
description: Lead 拆解任务、派单、收件、复核和恢复进度，Worker 认领交件，项目记忆召回与裁定。
---

# LWK 派单与执行

遵守工作区 AGENTS.md 的业务授权、宿主、评审和停止约定。本文由套件同步。命令中的 lwk 使用本项目登记的入口。

## 1 先定边界

S 级确定性小修直接验证。prototype 单会话按需建包，按项目要求纳管并行、高风险和指定复核。production 的 M 级模块与 L 级跨模块任务须建包并独立复核。两种模式都要执行常驻协议。写作者、独立评审者和批准人职责分离。收件只确认交付符合本包判据。负面审查报告可以收件，被审对象仍要按结论处理。

## 2 Lead：派单与收件八步

1. **定目标**。读主任务档案、授权和 `lwk status`，确认交给谁、交什么、哪些不能碰、到哪里停。接班先核对未收件包、当前尝试和真实文件。
2. **找能力**。读适用 Skill，运行 `lwk memory recall --stage <阶段> --role lead --query <词>`，带入当前任务必须遵守的条件。
3. **定体量**。选择 S/M/L 和隔离方式。复核用独立新上下文，尽量由宿主撤销写能力。无法核实的模型、隔离或启动情况写明未核。
4. **拆责任**。大任务在原主档案写目标、分波、前置条件、待裁定和停靠点。每个输出只给一个写入者。正式代码并行用宿主独立工作树。获授权的共享写作只用独占临时目录，最终目录由整合者独写。
5. **发任务**。`lwk pkg create --id <编号> --tier M --role builder --goal "目标及判据" --allow "目录/**" --inputs <只读文件> --output <必交文件> --require-test`。按需加阶段及关键词。复核包另填 `--role challenger --executor <执行器> --review-mode cross_engine|same_host_isolated`。直派按第 5 节执行。等宿主通知，不轮询。
6. **验收件**。核实实际内容、版本和例外。用 `lwk pkg check <编号> --run 程序 参数…` 跑可信检查，成功后 `lwk pkg accept <编号>`。禁止从回执拼接命令。缺项、归属不明或版本变化先核实，严禁扩大白名单放过问题。
7. **交叉复核**。让业务 Skill 对账，在干净上下文审查语义、反例和可读性。记录问题、位置、影响、验收条件和复验结果。仅 P0 可常规退修，用 `lwk pkg reject <编号> --severity P0 --reason "反例与修复要求"`。P1/P2 按业务交付标准处理。超过上限转 escalated，先请有权人裁定。更换评审不重置计数。
8. **交付停靠**。复核受影响项并执行最终检查。主档案保留业务决定、阶段与下一步，任务事实查包记录。不得替人签批、越过阶段门槛或把未验证事项写成已通过。

## 3 Worker：执行与交件

- 核对输入、范围、判据和本次尝试。按宿主能力用环境变量 `LWK_ACTIVE_PKG=<编号>` 认领。共享环境不要用全局 activate 代替各会话身份。Hook 只覆盖实际收到的事件。
- 只写授权文件与本包回执。原件和其他包受保护。范围不够先报告，不改包元数据。完成前实际验证，未执行的如实写 NOT_RUN。只读评审由 Lead 原样保存结论。
- 常规包填 receipt.md 六节或在该文件写简式 JSON。直派包填 delivery.json。异常与待决项逐条保留，不限长度。报告送达后由 Lead 复检和收件。

## 4 记忆

常驻协议全文注入，简式回执 memory 按 ID 记录文件位置或不适用理由。经验仅给索引，用 `lwk memory show <ID>` 展开。历史包按原注入清单核销。收件当场通过 `lwk inbox list` 和 adopt / dismiss 裁定候选。重要决定用 `lwk memory add`。停靠执行 `lwk memory review`，将重复问题转为检查并登记接管者。生效坑卡建议不超过 15 张。

## 5 轻量直派

在 create 上加 `--light --host <宿主>`，指定模型时加 `--requested-model <型号>`。首次 attempt 为 1。创建只准备 meta.json，Lead 将简报和必要约束交宿主。按真实事件使用 `lwk pkg event <编号> <事件> --attempt <次数>`。

- 发出前登记 requested，未确认时先核实，切勿重复派出。
- 宿主返回任务身份后登记 dispatched，交件后登记 delivered。两次均带 `--task-id <身份>`，按宿主实报填 `--actual-model <型号>`。独立复核实际核实后才加 `--independent`。失败或取消按事实登记 failed / cancelled。退修后按新的 attempt 交件。
- 简式 JSON 字段为 task、attempt、result（delivered）、artifacts、exceptions、decisions_needed、lessons、memory。四个列表即使为空也要保留。复核另填 verdict（pass、revise 或 blocked）和 findings。完整示例、版本边界及回退见套件 README。
