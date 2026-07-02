from __future__ import annotations

"""Codex session adapter — parse/export between Codex rollout and unified format."""

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .transcript import Message, ToolCall, ToolResult


CODEX_SESSIONS_DIR = Path.home() / ".codex" / "sessions"
CODEX_STATE_DB = Path.home() / ".codex" / "state_5.sqlite"


def _today_rollout_dir() -> Path:
    now = datetime.now()
    return CODEX_SESSIONS_DIR / now.strftime("%Y/%m/%d")


def find_recent_codex_session(
    cwd: Path, session_id: Optional[str] = None
) -> Optional[Path]:
    """Find the most recent Codex rollout file matching the criteria.

    If session_id is given, search all date dirs for that session.
    Otherwise find the most recent rollout whose session_meta cwd matches.
    """
    if not CODEX_SESSIONS_DIR.is_dir():
        return None

    if session_id:
        # Search all date directories
        for year_dir in sorted(CODEX_SESSIONS_DIR.iterdir(), reverse=True):
            if not year_dir.is_dir():
                continue
            for month_dir in sorted(year_dir.iterdir(), reverse=True):
                if not month_dir.is_dir():
                    continue
                for day_dir in sorted(month_dir.iterdir(), reverse=True):
                    if not day_dir.is_dir():
                        continue
                    for f in day_dir.glob(f"rollout-*-{session_id}.jsonl"):
                        return f
        return None

    # Find most recent by looking at today and recent days
    cwd_str = str(cwd.resolve())
    candidates = []

    for year_dir in sorted(CODEX_SESSIONS_DIR.iterdir(), reverse=True):
        if not year_dir.is_dir() or not year_dir.name.isdigit():
            continue
        for month_dir in sorted(year_dir.iterdir(), reverse=True):
            if not month_dir.is_dir():
                continue
            for day_dir in sorted(month_dir.iterdir(), reverse=True):
                if not day_dir.is_dir():
                    continue
                for f in sorted(day_dir.glob("rollout-*.jsonl"), reverse=True):
                    # Quick check: read first line for session_meta cwd
                    try:
                        with open(f, "r", encoding="utf-8") as fh:
                            first_line = fh.readline()
                            if first_line:
                                meta = json.loads(first_line)
                                meta_cwd = meta.get("payload", {}).get("cwd", "")
                                if meta_cwd == cwd_str:
                                    candidates.append((f.stat().st_mtime, f))
                    except (json.JSONDecodeError, IOError):
                        continue

    if not candidates:
        # Fallback: return most recent file regardless of cwd
        for year_dir in sorted(CODEX_SESSIONS_DIR.iterdir(), reverse=True):
            if not year_dir.is_dir() or not year_dir.name.isdigit():
                continue
            for month_dir in sorted(year_dir.iterdir(), reverse=True):
                if not month_dir.is_dir():
                    continue
                for day_dir in sorted(month_dir.iterdir(), reverse=True):
                    if not day_dir.is_dir():
                        continue
                    files = sorted(day_dir.glob("rollout-*.jsonl"), reverse=True)
                    if files:
                        return files[0]

    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    return None


def _extract_text_from_codex_content(content_items: list) -> str:
    """Extract text from Codex message content items list."""
    texts = []
    for item in content_items:
        if isinstance(item, dict):
            item_type = item.get("type", "")
            if item_type in ("input_text", "output_text", "text"):
                texts.append(item.get("text", ""))
    return "\n".join(t for t in texts if t)


def parse_codex_session(session_path: Path) -> tuple[list[Message], str]:
    """Parse a Codex rollout jsonl into unified Messages.

    Returns (messages, session_id).
    """
    messages = []
    session_id = ""

    with open(session_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            obj_type = obj.get("type", "")
            timestamp = obj.get("timestamp", "")

            if obj_type == "session_meta":
                session_id = obj.get("payload", {}).get("session_id", "")
                # Also add base_instructions as system message
                base_instructions = obj.get("payload", {}).get("base_instructions", {})
                if isinstance(base_instructions, dict) and base_instructions.get("text"):
                    messages.append(Message(
                        role="system",
                        content=base_instructions["text"][:500],  # Truncate long system prompts
                        source="codex",
                        timestamp=timestamp,
                    ))

            elif obj_type == "response_item":
                payload = obj.get("payload", {})
                payload_type = payload.get("type", "")

                if payload_type == "message":
                    role = payload.get("role", "")
                    content_items = payload.get("content", [])

                    if role == "developer":
                        # System/developer instructions — skip
                        continue

                    text = _extract_text_from_codex_content(content_items)
                    if not text:
                        continue

                    # Skip environment context injections
                    if text.startswith("<environment_context>"):
                        continue

                    mapped_role = "user" if role == "user" else "assistant"
                    messages.append(Message(
                        role=mapped_role,
                        content=text,
                        source="codex",
                        timestamp=timestamp,
                    ))

                elif payload_type == "function_call":
                    name = payload.get("name", "unknown")
                    args_str = payload.get("arguments", "{}")
                    try:
                        args = json.loads(args_str) if isinstance(args_str, str) else args_str
                    except json.JSONDecodeError:
                        args = {"raw": args_str}

                    # Attach tool call to the last assistant message if it exists
                    # or create a new one
                    if messages and messages[-1].role == "assistant":
                        messages[-1].tool_calls.append(ToolCall(name=name, input=args))
                    else:
                        messages.append(Message(
                            role="assistant",
                            content="",
                            source="codex",
                            timestamp=timestamp,
                            tool_calls=[ToolCall(name=name, input=args)],
                        ))

                elif payload_type == "function_call_output":
                    output = payload.get("output", "")
                    if isinstance(output, str) and output:
                        # Attach to last user message or create one
                        if messages and messages[-1].role == "user":
                            # Append to existing user message's tool results
                            pass  # For simplicity, we don't track per-tool results
                        # Create a user message with the output
                        # (but skip very long outputs to keep transcript clean)
                        if len(output) < 2000:
                            messages.append(Message(
                                role="user",
                                content=f"[Tool output] {output[:500]}",
                                source="codex",
                                timestamp=timestamp,
                            ))

    return messages, session_id


def export_from_codex(cwd: Path, session_id: Optional[str] = None) -> tuple[list[Message], str]:
    """Export messages from Codex's most recent session.

    Returns (messages, session_id).
    """
    session_path = find_recent_codex_session(cwd, session_id)
    if not session_path:
        raise SystemExit(
            f"No Codex session found for {cwd}. "
            "Start one with 'codex' in this directory first."
        )
    return parse_codex_session(session_path)


def generate_codex_session(
    cwd: Path,
    messages: list[Message],
    source_session_id: Optional[str] = None,
) -> tuple[Path, str]:
    """Generate a Codex-compatible rollout jsonl from unified messages.

    Writes to ~/.codex/sessions/YYYY/MM/DD/rollout-baton-*.jsonl
    Returns (path, session_id).
    """
    import time

    out_dir = _today_rollout_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    new_session_id = f"baton-{int(time.time())}"
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    now_epoch = int(now.timestamp())
    cwd_str = str(cwd.resolve())

    output_path = out_dir / f"rollout-{now.strftime('%Y-%m-%dT%H-%M-%S')}-{new_session_id}.jsonl"

    lines = []

    # Session meta
    lines.append(json.dumps({
        "timestamp": now_iso,
        "type": "session_meta",
        "payload": {
            "session_id": new_session_id,
            "id": new_session_id,
            "timestamp": now_iso,
            "cwd": cwd_str,
            "originator": "baton-import",
            "cli_version": "baton-1.0",
            "source": "cli",
            "thread_source": "user",
            "model_provider": "baton",
            "base_instructions": {
                "text": (
                    f"[Baton handoff] Imported from shared session at {cwd_str}. "
                    f"Original session: {source_session_id or 'unknown'}. "
                    "Continue the conversation from where we left off."
                )
            },
        },
    }, ensure_ascii=False))

    # Task started event
    lines.append(json.dumps({
        "timestamp": now_iso,
        "type": "event_msg",
        "payload": {
            "type": "task_started",
            "turn_id": f"{new_session_id}-turn-0",
            "started_at": now_epoch,
            "model_context_window": 256000,
            "collaboration_mode_kind": "default",
        },
    }, ensure_ascii=False))

    # Turn context
    lines.append(json.dumps({
        "timestamp": now_iso,
        "type": "turn_context",
        "payload": {
            "turn_id": f"{new_session_id}-turn-0",
            "cwd": cwd_str,
            "workspace_roots": [cwd_str],
            "current_date": now.strftime("%Y-%m-%d"),
            "timezone": "Asia/Shanghai",
            "approval_policy": "never",
            "sandbox_policy": {"type": "danger-full-access"},
            "model": "baton-imported",
        },
    }, ensure_ascii=False))

    # Add messages as response_items
    for msg in messages:
        if msg.role == "system":
            continue

        if msg.role == "user":
            content_type = "input_text"
            role = "user"
        else:
            content_type = "output_text"
            role = "assistant"

        # Message item
        lines.append(json.dumps({
            "timestamp": msg.timestamp or now_iso,
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": role,
                "content": [{"type": content_type, "text": msg.content}],
            },
        }, ensure_ascii=False))

        # Tool calls (if any)
        for tc in msg.tool_calls:
            lines.append(json.dumps({
                "timestamp": msg.timestamp or now_iso,
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "id": f"baton-fc-{uuid.uuid4().hex[:12]}",
                    "name": tc.name,
                    "arguments": json.dumps(tc.input, ensure_ascii=False),
                    "call_id": f"baton-call-{uuid.uuid4().hex[:8]}",
                },
            }, ensure_ascii=False))

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    # Try to register in state_5.sqlite
    try:
        _register_codex_thread(output_path, new_session_id, cwd_str, messages)
    except Exception:
        pass  # Non-fatal: session file still works without DB registration

    return output_path, new_session_id


def list_codex_sessions(cwd: Path) -> list[dict]:
    """List all Codex sessions for a working directory.

    Returns list of dicts with: id, title, updated_at, is_baton, message_count.
    """
    import sqlite3

    cwd_str = str(cwd.resolve())
    sessions = []

    # Try state_5.sqlite first (richest metadata)
    if CODEX_STATE_DB.is_file():
        try:
            conn = sqlite3.connect(str(CODEX_STATE_DB))
            rows = conn.execute("""
                SELECT id, title, preview, updated_at, first_user_message, rollout_path
                FROM threads
                WHERE cwd = ? AND archived = 0
                ORDER BY updated_at DESC
                LIMIT 50
            """, (cwd_str,)).fetchall()
            conn.close()

            for row in rows:
                sid, title, preview, updated_at, first_msg, rollout = row
                is_baton = sid.startswith("baton-") or (rollout and "baton-" in rollout)
                display_title = title or first_msg or preview or sid
                if display_title and len(display_title) > 80:
                    display_title = display_title[:77] + "..."

                sessions.append({
                    "id": sid,
                    "title": display_title,
                    "updated_at": updated_at,
                    "is_baton": is_baton,
                    "message_count": 0,  # would need to parse rollout
                    "path": rollout or "",
                })

            if sessions:
                return sessions
        except Exception:
            pass  # Fall through to file scanning

    if not CODEX_SESSIONS_DIR.is_dir():
        return sessions

    # Fallback: scan rollout files for matching cwd
    for year_dir in sorted(CODEX_SESSIONS_DIR.iterdir(), reverse=True):
        if not year_dir.is_dir() or not year_dir.name.isdigit():
            continue
        for month_dir in sorted(year_dir.iterdir(), reverse=True):
            if not month_dir.is_dir():
                continue
            for day_dir in sorted(month_dir.iterdir(), reverse=True):
                if not day_dir.is_dir():
                    continue
                for f in sorted(day_dir.glob("rollout-*.jsonl"), reverse=True):
                    try:
                        with open(f, "r", encoding="utf-8") as fh:
                            first_line = fh.readline()
                            if not first_line:
                                continue
                            meta = json.loads(first_line)
                            meta_cwd = meta.get("payload", {}).get("cwd", "")
                            if meta_cwd != cwd_str:
                                continue

                            sid = meta.get("payload", {}).get("session_id", f.stem)
                            is_baton = "baton-" in f.name
                            updated_at = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)

                            # Count messages
                            msg_count = 0
                            fh.seek(0)
                            for line in fh:
                                try:
                                    obj = json.loads(line)
                                    if obj.get("type") == "response_item":
                                        p = obj.get("payload", {})
                                        if p.get("type") == "message" and p.get("role") in ("user", "assistant"):
                                            msg_count += 1
                                except json.JSONDecodeError:
                                    continue

                            sessions.append({
                                "id": sid,
                                "title": f"Session {sid[:12]}...",
                                "updated_at": updated_at,
                                "is_baton": is_baton,
                                "message_count": msg_count,
                                "path": str(f),
                            })
                    except (json.JSONDecodeError, IOError):
                        continue

    return sessions


def _register_codex_thread(
    rollout_path: Path,
    session_id: str,
    cwd: str,
    messages: list[Message],
):
    """Insert a thread record into Codex's state_5.sqlite."""
    import sqlite3

    if not CODEX_STATE_DB.is_file():
        return

    # Get first user message as title
    first_user_msg = ""
    for msg in messages:
        if msg.role == "user":
            first_user_msg = msg.content[:100]
            break

    now = datetime.now(timezone.utc).isoformat()
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    conn = sqlite3.connect(str(CODEX_STATE_DB))
    try:
        conn.execute("""
            INSERT OR IGNORE INTO threads (
                id, rollout_path, created_at, updated_at, source,
                model_provider, cwd, title, model, first_user_message,
                preview, created_at_ms, updated_at_ms, recency_at_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            session_id,
            str(rollout_path),
            now, now, "baton",
            "baton", cwd, f"[baton] {first_user_msg[:50]}",
            "baton-imported", first_user_msg,
            first_user_msg[:200],
            now_ms, now_ms, now_ms,
        ))
        conn.commit()
    finally:
        conn.close()
