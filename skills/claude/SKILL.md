---
name: baton
description: "Share and relay sessions between Claude Code and Codex. Use when the user wants to switch between Claude and Codex while continuing the same conversation. Triggers: baton, switch, relay, handoff, shared session, 接力, 切换."
---

# Baton — 一键切换

一条命令在 Claude Code 和 Codex 之间接力对话。

## 用法

```bash
# 切到 Codex（从 Claude 导出当前对话）
baton switch codex

# 切回 Claude
baton switch claude

# 自动检测方向
baton go
```

就这样。会自动初始化、导出、生成对方的 session。

## 例子

```bash
# 在 Claude 里工作了一阵
# 想切到 Codex 试试
baton switch codex
# → 🔄 Switching: claude → codex
# → ✓ 12 messages synced
# → 🏁 codex --resume

# 启动 Codex，选 [baton] session，继续
# 聊够了切回来
baton switch claude
claude --continue
```

## 其他命令

| 命令 | 说明 |
|------|------|
| `baton status` | 查看共享 session 状态 |
| `baton log --tail 10` | 看最近 10 条对话 |
