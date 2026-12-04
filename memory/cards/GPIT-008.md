---
id: GPIT-008
kind: pitfall
title: 正式独立复核须保持作者与红审上下文隔离且优先异构模型
status: active
keywords: review, audit, red-team, blind, 复核, 红审, 盲审, 自检
created: 2026-11-27
updated: 2026-11-27
roles: lead, challenger, security-reviewer, adversarial-fact-checker
automatable: true
---

## 现象

在原作者同一会话或完全同构模型上顺向审稿，极易顺着生成惯性放过隐蔽逻辑漏洞，或将未做校准的普通读审包装为全面通过。

## 做法

每次复核均新建独立洁净上下文并优先路由至异构模型引擎（如 Claude/Gemini 主笔交 Codex 盲审）；未执行基准校准或实机测试的项一律如实标入 notRunChecks。

## 核验

challenger 回执引擎与主笔引擎满足异构隔离要求，且未执行项零隐瞒。

## 来源

实战提炼自跨模型红蓝复核制度
