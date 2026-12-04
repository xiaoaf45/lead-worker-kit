---
id: GPIT-005
kind: pitfall
title: 跨平台工作流对账前须统一做 POSIX 正斜杠路径归一化
status: active
keywords: path, backslash, windows, missing, workflow, 路径, 反斜杠, 漏件
created: 2026-11-27
updated: 2026-11-27
roles: software-builder, integrator, lead, *
automatable: true
path_globs: **/*.js, **/*.py, **/*.ts
---

## 现象

Windows 环境下输入参数含反斜杠 `\` 而子代理返回正斜杠 `/`，脚本直接用 `===` 比较字符串导致已交文件被误判为缺失。

## 做法

所有文件路径进入集合比对、白名单匹配或回执登记前，统一转换为相对项目根的 POSIX 正斜杠格式（去除前导 `./`）。

## 核验

路径比对逻辑在 Windows 反斜杠与 POSIX 正斜杠混合输入下均零误报。

## 来源

实战提炼自 13-Agent 动态工作流实跑复盘
