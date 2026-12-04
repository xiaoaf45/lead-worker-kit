---
id: GPIT-002
kind: pitfall
title: 草案与备选方案严禁混同为已批准生效行为
status: active
keywords: draft, alternative, backup, option, 草案, 初稿, 备选, 授权, 立项, 采购
created: 2026-11-27
updated: 2026-11-27
roles: builder, product-spec-owner, product-planner, system-architect, *
automatable: true
---

## 现象

上游仅批准起草方案或保留多条备选路线，执行者在规格或代码中把未采纳备选写成已启用默认回退，甚至越权派下游改实现。

## 做法

正文与回执必须将已选定项、备选项、待有权人裁决项严格分列；授权不随交接自动放大，仅执行本工作包明示允许动作。

## 核验

交件回执把已选定项与备选项分列，待批事项全部单列。

## 来源

实战提炼自多角色交接审计 PIT-002
