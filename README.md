# Baton 🏃

**一条命令，在 Claude Code 和 Codex 之间接力对话。**

在同一个目录下，`baton codex` 直接启动 Codex 并加载共享 session，`baton claude` 直接启动 Claude。不用翻 session 列表，不会看到其他项目的 session。

## 就两条命令

```bash
cd ~/myproject

# 用 Codex 干活
baton codex

# 想切到 Claude？
baton claude

# 想切回来？
baton codex
```

就这样。Baton 自动处理：
- 第一次自动初始化 `.shared-session/`
- 检测到对方工具有新内容时自动同步
- 直接打开对应的 session，不弹选择器

## 它怎么知道要同步？

Baton 记录上次用的哪个工具。如果你在 Claude 里聊了半天，跑 `baton codex` 时它会自动从 Claude 导出最新对话，生成 Codex session 然后启动。反过来也一样。

如果你只是想直接 resume 上次的 baton session（不重新导入），用 `resume`：

```bash
baton codex resume    # 直接 resume，不检查对方工具
baton claude resume
```

## 其他命令

| 命令 | 说明 |
|------|------|
| `baton status` | 查看共享 session 状态 |
| `baton log` | 看最近 20 条对话 |
| `baton log --tail 5` | 看最近 5 条 |
| `baton init` | 手动初始化（通常不需要） |

## 例子

```bash
# 新项目，直接开始
cd ~/myapp
baton claude
# → Claude 启动，新 session

# 在 Claude 里聊了半天，想切 Codex 试试
# 退出 Claude，然后：
baton codex
# → 自动从 Claude 导出最新对话 → 生成 Codex session → 启动 Codex
# → Codex 里能看到和 Claude 聊的所有内容

# Codex 里又聊了一阵，切回 Claude
baton claude
# → 自动从 Codex 导出 → 生成 Claude session → 启动 Claude
```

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
    └── state.json         ← 上次用的工具、baton session ID
```

每次 `baton codex` / `baton claude`：
1. 检查上次活跃工具是不是"对方"
2. 如果是，从对方导出最新对话到 transcript
3. 生成目标工具的 session 文件
4. 用 `os.execvp` 直接启动目标工具，替换 baton 进程

## 测试

```bash
cd baton
python3 -m pytest tests/ -v
```
