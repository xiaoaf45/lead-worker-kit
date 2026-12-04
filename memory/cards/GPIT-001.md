---
id: GPIT-001
kind: pitfall
title: 异步子任务超时或状态滞后不等于未送达
status: active
keywords: timeout, stalled, delegate, subagent, 超时, 重发, 派发, 轮询
created: 2026-11-27
updated: 2026-11-27
roles: lead, *
automatable: false
---

## 现象

异步派发子任务在短窗口内未显示运行中或返回等待超时，盲目重发导致两个实例同时写同一目标文件产生覆盖冲突。

## 做法

严禁盲目重发或循环轮询；先检查子任务真实状态、会话记录及分配沙箱目录内是否已有落盘痕迹，确认未送达或已取消后再重派。

## 核验

重派操作前须附原任务状态核查记录或调用取消接口确认旧实例终止。

## 来源

实战提炼自多代理并发调度 PIT-001
