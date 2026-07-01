---
name: baton
description: "Share and relay sessions between Claude Code and Codex. Use when the user wants to switch between Claude and Codex while continuing the same conversation in the same directory. Triggers on keywords: baton, shared session, relay, handoff, switch to codex, switch to claude, 接力, 切换."
---

# Baton — Shared Session Relay

Baton lets you hand off a conversation between Claude Code and Codex in the same working directory.

## Quick Start

1. **Initialize** in your project directory:
   ```
   baton init
   ```

2. **Work** in Claude Code as usual.

3. **When ready to hand off to Codex**:
   ```
   baton export --from claude --handoff
   ```
   This exports the current conversation to `.shared-session/` and generates a Codex session.

4. **Switch to Codex**, `cd` to the same directory, and resume the `[baton]` session.

5. **To hand off back to Claude**:
   ```
   baton export --from codex --handoff
   ```

## Commands

| Command | What it does |
|---------|-------------|
| `baton init` | Create `.shared-session/` anchor in current directory |
| `baton export --from claude` | Export current Claude session to shared transcript |
| `baton export --from codex` | Export current Codex session to shared transcript |
| `baton handoff --to codex` | Generate a Codex-resumable session from transcript |
| `baton handoff --to claude` | Generate a Claude-resumable session from transcript |
| `baton status` | Show shared session info |
| `baton log --tail 10` | View recent messages |

## How It Works

- `.shared-session/transcript.jsonl` is the single source of truth for the conversation
- `export` reads your current tool's session files and converts to unified format
- `handoff` reads the transcript and creates a session file the target tool can resume
- No real-time sync — it's point-in-time snapshots when you run `export`

## Installation

```bash
# Clone or symlink baton to a directory in your PATH
ln -s /path/to/baton/baton /usr/local/bin/baton

# Or add to PATH
export PATH="/path/to/baton:$PATH"
```

## Tips

- Run `baton export --from claude --handoff` to do export + handoff in one step
- The generated session name starts with `baton-` so you can easily find it in `/resume`
- Each `export` overwrites the transcript with the latest full conversation
