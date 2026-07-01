# Baton 🏃

**Claude Code ↔ Codex 共享 Session 接力工具**

在同一个目录下，用 Claude Code 聊到一半，一条命令切到 Codex 继续，上下文不丢失。

## 就一条命令

```bash
cd ~/myproject

# 想切到 Codex？
baton switch codex

# 想切回 Claude？
baton switch claude

# 懒得打？自动检测方向
baton switch
# 或更短: baton go
```

就这样。自动初始化、自动导出、自动生成对方的 session。

## 完整流程

```bash
cd ~/myproject

# 用 Claude Code 干活
claude
# ...聊了半天...

# 一条命令切到 Codex
baton switch codex
# → 🔄 Switching: claude → codex
# → ✓ 8 messages synced to transcript
# → ✓ Session created: rollout-...-baton-xxx.jsonl
# → 🏁 Done! codex --resume

# 启动 Codex 继续
codex --resume
# 选 [baton] 那个 session，上下文全在

# 聊够了，切回 Claude
baton switch claude
claude --continue
```

## 命令速查

| 命令 | 说明 |
|------|------|
| `baton switch` / `baton go` | 自动检测，一键切换 |
| `baton switch claude` | 切到 Claude（从 Codex 导出） |
| `baton switch codex` | 切到 Codex（从 Claude 导出） |
| `baton status` | 查看状态 |
| `baton log` | 看最近对话 |
| `baton init` | 手动初始化（通常不需要，switch 会自动做） |

## 安装

```bash
ln -s /path/to/baton/baton /usr/local/bin/baton
# 或
export PATH="/path/to/baton:$PATH"
```

## 原理

```
项目目录/
└── .shared-session/
    ├── transcript.jsonl   ← 统一格式对话历史
    └── state.json         ← 上次用的哪个工具
```

`baton switch` 做了三件事：
1. 从当前工具的 session 文件导出对话
2. 写入 `.shared-session/transcript.jsonl`
3. 生成目标工具能直接 `/resume` 的 session 文件

## 测试

```bash
cd baton
python3 -m pytest tests/ -v
```
