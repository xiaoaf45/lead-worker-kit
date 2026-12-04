---
id: GPIT-004
kind: pitfall
title: 时效敏感数据须核定指标所属期而非采集或转载日期
status: active
keywords: price, cost, bom, financial, year, expired, 价格, 报价, 财报, 成本, 年份, 所属期
created: 2026-11-27
updated: 2026-11-27
roles: source-collector, cross-verifier, hardware-cost-analyst, product-planner, challenger
automatable: true
---

## 现象

新近网页或汇总表重述多年前的旧报价、旧财报均价，执行者按网页发布日期误判为最新行情，甚至用新分母配过期分子做派生计算。

## 做法

财报看指标所属报告期、价格看实际报价/成交时点、统计看测量期；超出项目有效时间窗或所属期不明的数值一律标缺口并封存，禁止据此估价或排序。

## 核验

所有核心数值与派生公式输入均标明真实所属期间，无跨期错配计算。

## 来源

实战提炼自商业与BOM成本复核 PIT-004
