---
id: GPIT-007
kind: pitfall
title: 多源批处理抽样复核严禁按展平顺序直接 slice(0, N) 截断
status: active
keywords: slice, sample, cap, truncate, parallel, 抽样, 截断, 配额, 多源
created: 2026-11-27
updated: 2026-11-27
roles: lead, integrator, adversarial-fact-checker, challenger
automatable: true
path_globs: workflows/**, **/*.js, **/*.py
---

## 现象

多份文件合并后直接取前 N 条送审，导致配额被排在第一位的文档完全垄断，后续文档零条受检却看似已完成抽检。

## 做法

设复核上限时必须按来源文件或模块分桶均衡分配配额（或轮询交错抽样），并将未覆盖条数显式记入日志与回执，严禁静默截断。

## 核验

抽样结果覆盖全部非空输入分片，且未检余量显式披露。

## 来源

实战提炼自三库并行工作流实跑复盘
