from __future__ import annotations

"""Claude Code session adapter — parse/export between Claude JSONL and unified format."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .transcript import Message, ToolCall, ToolResult


CLAUDE_PROJECTS_DIR = Path.home() / ".claude" / "projects"


def encode_cwd(cwd: Path) -> str:
    """Convert a path to Claude's encoded project dir name.

    /Users/foo/bar → -Users-foo-bar
    """
    resolved = cwd.resolve()
    return str(resolved).replace("/", "-")


def claude_project_dir(cwd: Path) -> Path:
    return CLAUDE_PROJECTS_DIR / encode_cwd(cwd)


def find_recent_session(cwd: Path, session_id: Optional[str] = None) -> Optional[Path]:
    """Find the most recent Claude session for a working directory.

    If session_id is given, look for that specific one.
    Otherwise return the most recently modified .jsonl in the project dir.
    """
    proj_dir = claude_project_dir(cwd)
    if not proj_dir.is_dir():
        return None

    if session_id:
        candidate = proj_dir / f"{session_id}.jsonl"
        if candidate.is_file():
            return candidate
        return None

    # Find most recently modified jsonl
    jsonls = sorted(proj_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    return jsonls[0] if jsonls else None


def _extract_text_from_claude_content(content) -> str:
    """Extract plain text from Claude message.content (string or list of blocks)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    texts.append(block.get("text", ""))
                # tool_result content can be string or list
                if block.get("type") == "tool_result":
                    tc = block.get("content", "")
                    if isinstance(tc, str):
                        texts.append(tc)
                    elif isinstance(tc, list):
                        for item in tc:
                            if isinstance(item, dict) and item.get("type") == "text":
                                texts.append(item.get("text", ""))
        return "\n".join(t for t in texts if t)
    return ""


def _is_meta_user_message(obj: dict) -> bool:
    """Check if a user-type message is a meta/system message to skip."""
    if obj.get("isMeta"):
        return True
    msg = obj.get("message", {})
    content = msg.get("content", "")
    if isinstance(content, str):
        # Skip local-command-caveat wrappers
        if "<local-command-caveat>" in content or "<command-name>" in content:
            return True
    return False


def parse_claude_session(session_path: Path) -> tuple[list[Message], str]:
    """Parse a Claude Code jsonl session file into unified Messages.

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

            if not session_id:
                session_id = obj.get("sessionId", "")

            obj_type = obj.get("type", "")

            if obj_type == "user":
                if _is_meta_user_message(obj):
                    continue
                msg = obj.get("message", {})
                content = msg.get("content", "")

                # Check if this is a tool_result
                if isinstance(content, list):
                    has_tool_result = any(
                        isinstance(b, dict) and b.get("type") == "tool_result"
                        for b in content
                    )
                    if has_tool_result:
                        results = []
                        for block in content:
                            if not isinstance(block, dict) or block.get("type") != "tool_result":
                                continue
                            text = _extract_text_from_claude_content([block])
                            results.append(ToolResult(
                                name="",
                                output=text,
                                tool_call_id=block.get("tool_use_id", ""),
                            ))

                        # A Claude tool result belongs to the assistant turn
                        # immediately before it. Keeping that relationship is
                        # necessary for a later handoff to reconstruct history.
                        if results and messages and messages[-1].role == "assistant":
                            previous = messages[-1]
                            for result in results:
                                for call in previous.tool_calls:
                                    if call.id == result.tool_call_id:
                                        result.name = call.name
                                        break
                                previous.tool_results.append(result)
                        elif results:
                            messages.append(Message(
                                role="assistant",
                                content="",
                                source="claude",
                                timestamp=obj.get("timestamp", ""),
                                tool_results=results,
                            ))
                        continue

                # Regular user message
                text = _extract_text_from_claude_content(content) if content else ""
                if text and not text.startswith("<local-command"):
                    messages.append(Message(
                        role="user",
                        content=text,
                        source="claude",
                        timestamp=obj.get("timestamp", ""),
                    ))

            elif obj_type == "assistant":
                msg = obj.get("message", {})
                content = msg.get("content", [])
                if not isinstance(content, list):
                    continue

                text_parts = []
                tool_calls = []
                for block in content:
                    if isinstance(block, dict):
                        if block.get("type") == "text":
                            text_parts.append(block.get("text", ""))
                        elif block.get("type") == "tool_use":
                            tool_calls.append(ToolCall(
                                name=block.get("name", "unknown"),
                                input=block.get("input", {}),
                                id=block.get("id", ""),
                            ))

                text = "\n".join(t for t in text_parts if t)
                if text or tool_calls:
                    messages.append(Message(
                        role="assistant",
                        content=text,
                        source="claude",
                        timestamp=obj.get("timestamp", ""),
                        tool_calls=tool_calls,
                    ))

    return messages, session_id


def export_from_claude(cwd: Path, session_id: Optional[str] = None) -> tuple[list[Message], str]:
    """Export messages from Claude Code's most recent session.

    Returns (messages, session_id).
    """
    session_path = find_recent_session(cwd, session_id)
    if not session_path:
        raise SystemExit(
            f"No Claude Code session found for {cwd}. "
            "Start one with 'claude' in this directory first."
        )
    return parse_claude_session(session_path)


def generate_claude_session(
    cwd: Path,
    messages: list[Message],
    source_session_id: Optional[str] = None,
) -> tuple[Path, str]:
    """Generate a Claude Code-compatible jsonl session file from unified messages.

    Writes to ~/.claude/projects/<encoded-cwd>/baton-<timestamp>.jsonl
    Returns (path, session_id).
    """
    import uuid

    proj_dir = claude_project_dir(cwd)
    proj_dir.mkdir(parents=True, exist_ok=True)

    # Native CLIs treat UUIDs as direct session IDs.  Keep Baton provenance in
    # the handoff record instead of inventing a non-native ID format.
    new_session_id = str(uuid.uuid4())
    output_path = proj_dir / f"{new_session_id}.jsonl"

    now = datetime.now(timezone.utc).isoformat()
    version = "baton"
    cwd_str = str(cwd.resolve())

    lines = []
    parent_uuid = None

    # Initial meta lines
    lines.append(json.dumps({
        "type": "mode", "mode": "normal",
        "sessionId": new_session_id,
    }, ensure_ascii=False))

    # Add a system-style user message explaining this is a baton handoff
    handoff_msg = f"[Baton handoff] This session was imported from a shared session at {cwd_str}. "
    handoff_msg += f"Original session: {source_session_id or 'unknown'}. "
    handoff_msg += f"Imported at: {now}. Continue the conversation from where we left off."

    handoff_uuid = str(uuid.uuid4())
    lines.append(json.dumps({
        "type": "user",
        "message": {"role": "user", "content": handoff_msg},
        "uuid": handoff_uuid,
        "parentUuid": None,
        "timestamp": now,
        "userType": "external",
        "entrypoint": "cli",
        "cwd": cwd_str,
        "sessionId": new_session_id,
        "version": version,
        "gitBranch": "HEAD",
    }, ensure_ascii=False))
    parent_uuid = handoff_uuid

    # Add conversation messages
    for msg in messages:
        msg_uuid = str(uuid.uuid4())
        generated_calls: list[tuple[ToolCall, str]] = []

        if msg.role == "user":
            entry = {
                "type": "user",
                "message": {"role": "user", "content": msg.content},
                "uuid": msg_uuid,
                "parentUuid": parent_uuid,
                "timestamp": msg.timestamp or now,
                "userType": "external",
                "entrypoint": "cli",
                "cwd": cwd_str,
                "sessionId": new_session_id,
                "version": version,
                "gitBranch": "HEAD",
            }

        elif msg.role == "assistant":
            content = []
            if msg.content:
                content.append({"type": "text", "text": msg.content})
            for tc in msg.tool_calls:
                tool_call_id = tc.id or f"baton-{tc.name}-{uuid.uuid4().hex[:8]}"
                generated_calls.append((tc, tool_call_id))
                content.append({
                    "type": "tool_use",
                    "id": tool_call_id,
                    "name": tc.name,
                    "input": tc.input,
                })

            entry = {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": content,
                    "id": f"msg_{uuid.uuid4().hex[:12]}",
                    "model": "baton-imported",
                    "stop_reason": "end_turn",
                    "type": "message",
                },
                "uuid": msg_uuid,
                "parentUuid": parent_uuid,
                "timestamp": msg.timestamp or now,
                "cwd": cwd_str,
                "sessionId": new_session_id,
                "version": version,
                "gitBranch": "HEAD",
            }

        elif msg.role == "system":
            continue  # Skip system messages in this simple version

        else:
            continue

        lines.append(json.dumps(entry, ensure_ascii=False))
        parent_uuid = msg_uuid

        if msg.role == "assistant" and msg.tool_results:
            tool_ids_by_name = {call.name: call_id for call, call_id in generated_calls}
            result_content = []
            for result in msg.tool_results:
                tool_use_id = result.tool_call_id or tool_ids_by_name.get(result.name, "")
                if not tool_use_id:
                    # Claude requires an ID for tool_result. An unmatched
                    # result is still preserved as text rather than discarded.
                    tool_use_id = f"baton-result-{uuid.uuid4().hex[:8]}"
                result_content.append({
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "content": result.output,
                })

            result_uuid = str(uuid.uuid4())
            lines.append(json.dumps({
                "type": "user",
                "message": {"role": "user", "content": result_content},
                "uuid": result_uuid,
                "parentUuid": parent_uuid,
                "timestamp": msg.timestamp or now,
                "userType": "external",
                "entrypoint": "cli",
                "cwd": cwd_str,
                "sessionId": new_session_id,
                "version": version,
                "gitBranch": "HEAD",
            }, ensure_ascii=False))
            parent_uuid = result_uuid

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    return output_path, new_session_id


def list_claude_sessions(cwd: Path) -> list[dict]:
    """List all Claude sessions for a working directory.

    Returns list of dicts with: id, title, updated_at, is_baton, message_count.
    """
    proj_dir = claude_project_dir(cwd)
    if not proj_dir.is_dir():
        return []

    sessions = []
    for jsonl_path in sorted(proj_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True):
        session_id = jsonl_path.stem
        is_baton = session_id.startswith("baton-")
        updated_at = datetime.fromtimestamp(jsonl_path.stat().st_mtime, tz=timezone.utc)

        # Try to extract a title and count messages
        title = ""
        msg_count = 0
        try:
            with open(jsonl_path, "r", encoding="utf-8") as f:
                for line in f:
                    try:
                        obj = json.loads(line)
                        t = obj.get("type", "")
                        if t == "ai-title":
                            title = obj.get("title", "")
                        elif t in ("user", "assistant"):
                            msg_count += 1
                            if not title and t == "user":
                                msg = obj.get("message", {})
                                content = msg.get("content", "")
                                if isinstance(content, str):
                                    title = content[:60]
                                    if content.startswith("[Baton handoff]"):
                                        is_baton = True
                                elif isinstance(content, list):
                                    for block in content:
                                        if isinstance(block, dict) and block.get("type") == "text":
                                            title = block.get("text", "")[:60]
                                            break
                    except json.JSONDecodeError:
                        continue
        except (IOError, OSError):
            pass

        if not title:
            title = session_id

        sessions.append({
            "id": session_id,
            "title": title,
            "updated_at": updated_at,
            "is_baton": is_baton,
            "message_count": msg_count,
            "path": str(jsonl_path),
        })

    return sessions
