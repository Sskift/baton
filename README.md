# Baton 🏃

**在 Claude Code 和 Codex 之间接力对话。**

同一个目录下，`baton codex` 直接启动 Codex，`baton claude` 直接启动 Claude。自动同步上下文。

## 用法

```bash
cd ~/myproject

# 直接启动（自动同步 + 恢复上次的 baton session）
baton codex
baton claude

# 选择这个目录下的某个 session（包括手动创建的）
baton codex resume
baton claude resume

# 查看这个目录下所有 session（两个工具的）
baton sessions
```

## 它怎么工作的

```
baton codex        # 检测到上次在 Claude 里聊过 → 自动导出 → 生成 Codex session → 启动
baton claude       # 检测到上次在 Codex 里聊过 → 自动导出 → 生成 Claude session → 启动
```

- 第一次自动创建 `.shared-session/` 锚点
- 自动检测对方工具有没有新内容，有就同步
- `baton codex resume` 列出这个目录下**所有** Codex session（不只是 baton 创建的），让你选
- 选中的 session 会被记住，下次 `baton codex` 直接 resume 它

## 命令速查

| 命令 | 说明 |
|------|------|
| `baton codex` | 启动 Codex（自动同步，恢复 baton session） |
| `baton codex resume` | 选择这个目录下的任意 Codex session |
| `baton claude` | 启动 Claude（自动同步，恢复 baton session） |
| `baton claude resume` | 选择这个目录下的任意 Claude session |
| `baton sessions` | 列出目录下所有 session（两边都有） |
| `baton status` | 查看共享 session 状态 |
| `baton log` | 查看最近对话 |
| `baton init` | 手动初始化（通常不需要） |

## 例子

```bash
# 开始一个新项目
cd ~/myapp
baton claude
# → Claude 启动，新 session

# 在 Claude 里聊了半天
# 退出，切到 Codex
baton codex
# → 自动从 Claude 同步最新对话 → 生成 Codex session → 启动
# → Codex 里能看到完整上下文

# Codex 里又聊了一阵
# 想换一个之前手动开的 Codex session
baton codex resume
# → 显示选择器，列出这个目录下所有 Codex session
# → 选中后，下次 baton codex 直接 resume 这个

# 切回 Claude
baton claude
```

## Session 选择器

`baton codex resume` / `baton claude resume` 会显示：

```
📋 Codex sessions in /Users/foo/myapp:
  #  Title                                              Msgs  Age        标记
─────────────────────────────────────────────────────────────────────────────
  1  实现用户注册接口                                     128  2h ago     🏃⭐
  2  修复登录 bug                                        45   5h ago
  3  baton-imported                                      6    1d ago     🏃

Select session (1-3, Enter=new, q=quit):
```

- 🏃 = baton 创建的 session
- ⭐ = 当前 baton 默认 session（`baton codex` 直接恢复的那个）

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
    └── state.json         ← 上次活跃工具、baton session ID
```

每次 `baton codex` / `baton claude`：
1. 读 `state.json` 看上次用的哪个工具
2. 如果对方更新过，从对方最新 session 导出到 transcript
3. 生成目标工具的 session 文件
4. `os.execvp` 启动目标工具，替换 baton 进程

## 测试

```bash
cd baton
python3 -m pytest tests/ -v
```
