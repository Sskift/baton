---
name: baton
description: "Share and relay sessions between Codex and Claude Code. Use when the user wants to switch between Codex and Claude while continuing the same conversation in the same directory. Triggers on keywords: baton, shared session, relay, handoff, switch to claude, switch to codex, 接力, 切换."
---

# Baton — Shared Session Relay

Baton lets you hand off a conversation between Codex and Claude Code in the same working directory.

## Quick Start

1. **Initialize** in your project directory:
   ```bash
   baton init
   ```

2. **Work** in Codex as usual.

3. **When ready to hand off to Claude**:
   ```bash
   baton export --from codex --handoff
   ```
   This exports the current conversation to `.shared-session/` and generates a Claude session.

4. **Switch to Claude**, `cd` to the same directory, and run `claude --continue` to resume the `baton-*` session.

5. **To hand off back to Codex**:
   ```bash
   baton export --from claude --handoff
   ```

## Commands

| Command | What it does |
|---------|-------------|
| `baton init` | Create `.shared-session/` anchor in current directory |
| `baton export --from codex` | Export current Codex session to shared transcript |
| `baton export --from claude` | Export current Claude session to shared transcript |
| `baton handoff --to claude` | Generate a Claude-resumable session from transcript |
| `baton handoff --to codex` | Generate a Codex-resumable session from transcript |
| `baton status` | Show shared session info |
| `baton log --tail 10` | View recent messages |

## How It Works

- `.shared-session/transcript.jsonl` is the single source of truth
- `export` reads Codex's rollout jsonl + state DB and converts to unified format
- `handoff` creates a session file Claude can resume
- No real-time sync — point-in-time snapshots when you run `export`

## Installation

```bash
# Ensure baton is in your PATH
export PATH="/path/to/baton:$PATH"
```

## Tips

- `baton export --from codex --handoff` does export + handoff in one step
- Generated sessions are named `baton-*` for easy identification
