---
name: baton
description: "Share sessions between Claude Code and Codex. Use when switching between the two tools in the same directory. Triggers: baton, switch, relay, shared session, 接力, 切换."
---

# Baton

一条命令在 Claude Code 和 Codex 之间接力。

```bash
baton codex    # 启动 Codex，自动加载共享 session
baton claude   # 启动 Claude，自动加载共享 session
```

自动检测对方工具有没有新内容，有就同步。不用手动 `--resume` 翻列表。

其他命令：`baton status`、`baton log`、`baton init`
