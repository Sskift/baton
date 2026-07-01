---
name: baton
description: "Share and relay sessions between Codex and Claude Code. Use when the user wants to switch between Codex and Claude while continuing the same conversation. Triggers: baton, switch, relay, handoff, shared session, 接力, 切换."
---

# Baton — 一键切换

一条命令在 Codex 和 Claude Code 之间接力对话。

## 用法

```bash
# 切到 Claude（从 Codex 导出当前对话）
baton switch claude

# 切回 Codex
baton switch codex

# 自动检测方向
baton go
```

## 例子

```bash
# 在 Codex 里工作了一阵
# 想切到 Claude 试试
baton switch claude
# → 🔄 Switching: codex → claude
# → ✓ 12 messages synced
# → 🏁 claude --continue

# 启动 Claude，选 baton-* session，继续
# 聊够了切回来
baton switch codex
codex --resume
```

## 其他命令

| 命令 | 说明 |
|------|------|
| `baton status` | 查看共享 session 状态 |
| `baton log --tail 10` | 看最近 10 条对话 |
