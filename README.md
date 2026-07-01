# Baton 🏃

**Claude Code ↔ Codex 共享 Session 接力工具**

在同一个工作目录下，用 Claude Code 聊到一半，切到 Codex 继续（反之亦然），上下文不丢失。

## 快速开始

```bash
# 1. 在你的项目目录初始化
cd ~/myproject
/path/to/baton init

# 2. 用 Claude Code 工作...

# 3. 导出并接力给 Codex（一键）
/path/to/baton export --from claude --handoff

# 4. 切到 Codex
cd ~/myproject
codex --resume
# 选择 [baton] 开头的 session

# 5. 从 Codex 切回 Claude
/path/to/baton export --from codex --handoff
claude --continue
```

## 命令

| 命令 | 说明 |
|------|------|
| `baton init` | 在当前目录创建 `.shared-session/` 锚点 |
| `baton export --from claude` | 导出 Claude 当前对话到共享存储 |
| `baton export --from codex` | 导出 Codex 当前对话到共享存储 |
| `baton export --from <tool> --handoff` | 导出 + 生成对方工具的可恢复 session |
| `baton handoff --to claude` | 从共享存储生成 Claude 可 resume 的 session |
| `baton handoff --to codex` | 从共享存储生成 Codex 可 resume 的 session |
| `baton status` | 查看共享 session 状态 |
| `baton log [--tail N]` | 查看最近 N 条对话 |

## 工作原理

```
工作目录/
├── .shared-session/
│   ├── transcript.jsonl   ← 统一格式对话历史（唯一真相源）
│   └── state.json         ← 元数据（最后活跃工具、时间戳）
└── (项目文件...)
```

- `export` 读取当前工具的 session 文件，转换为统一格式写入 `transcript.jsonl`
- `handoff` 读取 `transcript.jsonl`，生成目标工具能直接 resume 的 session 文件
- 不是实时同步——每次 `export` 是一次快照

## 安装

```bash
# 方式一：加到 PATH
export PATH="/path/to/baton:$PATH"

# 方式二：symlink
ln -s /path/to/baton/baton /usr/local/bin/baton
```

## 作为 Skill 使用

`skills/claude/SKILL.md` 和 `skills/codex/SKILL.md` 可以安装到各自的 skills 目录。

## 测试

```bash
cd baton
python3 -m pytest tests/ -v
```

## 限制

- 每次 export 会覆盖 transcript（取最新完整对话）
- 不支持实时协作/并发写入
- 工具调用的输出结果可能被截断（避免 transcript 过大）
