from __future__ import annotations

"""Codex session adapter — parse/export between Codex rollout and unified format."""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .transcript import Message, ToolCall, ToolResult


CODEX_SESSIONS_DIR = Path.home() / ".codex" / "sessions"


def _today_rollout_dir() -> Path:
    now = datetime.now()
    return CODEX_SESSIONS_DIR / now.strftime("%Y/%m/%d")


def _read_session_meta(path: Path) -> dict:
    """Read a rollout's session metadata without parsing the whole file."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            first_line = fh.readline()
        obj = json.loads(first_line) if first_line else {}
    except (OSError, json.JSONDecodeError):
        return {}
    if obj.get("type") != "session_meta":
        return {}
    payload = obj.get("payload", {})
    return payload if isinstance(payload, dict) else {}


def _iter_rollouts() -> list[Path]:
    """Return rollout files newest-first, tolerating partially-created dirs."""
    if not CODEX_SESSIONS_DIR.is_dir():
        return []
    return sorted(
        CODEX_SESSIONS_DIR.glob("*/*/*/rollout-*.jsonl"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )


def find_recent_codex_session(
    cwd: Path, session_id: Optional[str] = None
) -> Optional[Path]:
    """Find the most recent Codex rollout file matching the criteria.

    If session_id is given, search all date dirs for that session.
    Otherwise find the most recent rollout whose session_meta cwd matches.
    """
    if session_id:
        for path in _iter_rollouts():
            meta = _read_session_meta(path)
            if meta.get("session_id") == session_id and meta.get("cwd") == str(cwd.resolve()):
                return path
        return None

    cwd_str = str(cwd.resolve())
    for path in _iter_rollouts():
        if _read_session_meta(path).get("cwd") == cwd_str:
            return path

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


def _text_from_tool_output(output) -> str:
    """Normalize legacy and current Codex tool outputs to transcript text."""
    if isinstance(output, str):
        return output
    if isinstance(output, list):
        parts = []
        for item in output:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content")
                if isinstance(text, str):
                    parts.append(text)
                else:
                    parts.append(json.dumps(item, ensure_ascii=False))
            else:
                parts.append(str(item))
        return "\n".join(part for part in parts if part)
    if output is None:
        return ""
    return str(output)


def _parse_tool_input(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {"raw": value}
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    return {"value": value}


def _append_tool_result(messages: list[Message], result: ToolResult, timestamp: str):
    """Attach an output to the assistant call with the matching call ID."""
    for message in reversed(messages):
        if message.role != "assistant":
            continue
        for call in message.tool_calls:
            if call.id == result.tool_call_id:
                result.name = call.name
                message.tool_results.append(result)
                return

    # Keep unmatched outputs rather than silently turning them into a user turn.
    messages.append(Message(
        role="assistant",
        content="",
        source="codex",
        timestamp=timestamp,
        tool_results=[result],
    ))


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
                # Keep this metadata in the transcript for inspection, but it
                # is never replayed as another tool's system prompt.
                base_instructions = obj.get("payload", {}).get("base_instructions", {})
                if isinstance(base_instructions, dict) and base_instructions.get("text"):
                    messages.append(Message(
                        role="system",
                        content=base_instructions["text"],
                        source="codex",
                        timestamp=timestamp,
                    ))

            elif obj_type == "response_item":
                payload = obj.get("payload", {})
                payload_type = payload.get("type", "")

                if payload_type == "message":
                    role = payload.get("role", "")
                    content_items = payload.get("content", [])

                    if role in ("developer", "system"):
                        # Tool-owned instructions must never become a prompt
                        # in a session for the other tool.
                        continue

                    text = _extract_text_from_codex_content(content_items)
                    if not text:
                        continue

                    # Skip environment context injections
                    if text.startswith("<environment_context>"):
                        continue

                    if role not in ("user", "assistant"):
                        continue
                    messages.append(Message(
                        role=role,
                        content=text,
                        source="codex",
                        timestamp=timestamp,
                    ))

                elif payload_type in ("function_call", "custom_tool_call"):
                    name = payload.get("name", "unknown")
                    args = _parse_tool_input(
                        payload.get("arguments", payload.get("input", "{}"))
                    )
                    call_id = payload.get("call_id", payload.get("id", ""))

                    # Attach tool call to the last assistant message if it exists
                    # or create a new one
                    if messages and messages[-1].role == "assistant":
                        messages[-1].tool_calls.append(
                            ToolCall(name=name, input=args, id=call_id)
                        )
                    else:
                        messages.append(Message(
                            role="assistant",
                            content="",
                            source="codex",
                            timestamp=timestamp,
                            tool_calls=[ToolCall(name=name, input=args, id=call_id)],
                        ))

                elif payload_type in ("function_call_output", "custom_tool_call_output"):
                    output = _text_from_tool_output(payload.get("output", ""))
                    if output:
                        _append_tool_result(messages, ToolResult(
                            name="",
                            output=output,
                            tool_call_id=payload.get("call_id", ""),
                        ), timestamp)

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

    Writes to ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl
    Returns (path, session_id).
    """
    out_dir = _today_rollout_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    # `codex resume <id>` recognizes UUID session IDs directly. Baton
    # provenance is stored in `originator`, not in a custom ID format.
    new_session_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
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
            "history_mode": "legacy",
            "context_window": {"limit": 256000},
            "base_instructions": {
                "text": (
                    f"[Baton handoff] Imported from shared session at {cwd_str}. "
                    f"Original session: {source_session_id or 'unknown'}. "
                    "Continue the conversation from where we left off."
                )
            },
        },
    }, ensure_ascii=False))

    # Add messages as response_items. Do not serialize a turn_context: the
    # resumed Codex process must use the caller's current approval and sandbox
    # settings, never settings inherited from a history file.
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

        # Tool calls and their outputs are represented using the current
        # `custom_tool_call` format. Historical calls are completed records;
        # resuming the session will not execute them again.
        generated_call_ids: list[tuple[ToolCall, str]] = []
        for tc in msg.tool_calls:
            call_id = tc.id or f"baton-call-{uuid.uuid4().hex}"
            generated_call_ids.append((tc, call_id))
            lines.append(json.dumps({
                "timestamp": msg.timestamp or now_iso,
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call",
                    "id": f"baton-fc-{uuid.uuid4().hex}",
                    "status": "completed",
                    "name": tc.name,
                    "input": json.dumps(tc.input, ensure_ascii=False),
                    "call_id": call_id,
                },
            }, ensure_ascii=False))

        ids_by_name = {call.name: call_id for call, call_id in generated_call_ids}
        for result in msg.tool_results:
            call_id = result.tool_call_id or ids_by_name.get(result.name, "")
            if not call_id:
                # Preserve unmatched output as an assistant message below
                # rather than emitting an invalid tool-output record.
                lines.append(json.dumps({
                    "timestamp": msg.timestamp or now_iso,
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "content": [{
                            "type": "output_text",
                            "text": f"[Tool output] {result.output}",
                        }],
                    },
                }, ensure_ascii=False))
                continue
            lines.append(json.dumps({
                "timestamp": msg.timestamp or now_iso,
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call_output",
                    "call_id": call_id,
                    "output": [{"type": "output_text", "text": result.output}],
                },
            }, ensure_ascii=False))

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    return output_path, new_session_id


def list_codex_sessions(cwd: Path) -> list[dict]:
    """List all Codex sessions for a working directory.

    Returns list of dicts with: id, title, updated_at, is_baton, message_count.
    """
    cwd_str = str(cwd.resolve())
    sessions: list[dict] = []

    # Rollouts are the stable, user-visible source of truth.  Codex's SQLite
    # schema is intentionally private and changes across versions, so Baton
    # neither writes to it nor relies on it for discovering its own sessions.
    for path in _iter_rollouts():
        meta = _read_session_meta(path)
        if meta.get("cwd") != cwd_str:
            continue

        session_id = meta.get("session_id", path.stem)
        originator = meta.get("originator", "")
        message_count = 0
        title = ""
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if obj.get("type") != "response_item":
                        continue
                    payload = obj.get("payload", {})
                    if payload.get("type") != "message":
                        continue
                    role = payload.get("role")
                    if role not in ("user", "assistant"):
                        continue
                    message_count += 1
                    if not title and role == "user":
                        title = _extract_text_from_codex_content(
                            payload.get("content", [])
                        )[:80]
        except OSError:
            continue

        if not title:
            title = f"Session {session_id[:12]}..."
        sessions.append({
            "id": session_id,
            "title": title,
            "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc),
            "is_baton": (
                session_id.startswith("baton-")
                or originator.startswith("baton")
            ),
            "message_count": message_count,
            "path": str(path),
        })

    return sessions
