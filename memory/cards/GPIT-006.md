---
id: GPIT-006
kind: pitfall
title: 禁止在临时 Scratch 会话中充当正式项目 Lead 派发共享目录任务
status: active
keywords: scratch, workspace, worktree, cwd, 工作区, 目录错位
created: 2026-11-27
updated: 2026-11-27
roles: lead
automatable: true
---

## 现象

在未绑定业务仓库的 Scratch 临时会话中发起子任务，导致相对路径解析与子代理产物全部落入临时目录而非目标项目仓。

## 做法

派单前先核验解析到的工作区根路径与目标项目一致；共享检出任务必须在绑定该项目的正式线程内发起。

## 核验

派发卡记录的工作区根路径与目标 Git 仓库一致。

## 来源

实战提炼自 T3 多项目线程调度复盘
