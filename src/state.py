"""State management for .shared-session/state.json."""

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .transcript import shared_dir, message_count


STATE_FILE = "state.json"


def state_path(workdir: Path) -> Path:
    return shared_dir(workdir) / STATE_FILE


def read_state(workdir: Path) -> dict:
    sp = state_path(workdir)
    if not sp.exists():
        return {}
    try:
        with open(sp, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise SystemExit(
            f"Shared session state is invalid: {sp}. Restore or remove the file."
        ) from exc
    if not isinstance(data, dict):
        raise SystemExit(f"Shared session state must be a JSON object: {sp}")
    return data


def write_state(workdir: Path, state: dict):
    sp = state_path(workdir)
    sp.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=sp.parent, prefix=".state-", delete=False
    ) as f:
        tmp_path = Path(f.name)
        try:
            json.dump(state, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
    os.replace(tmp_path, sp)


def mark_active_tool(
    workdir: Path, tool: str, session_id: Optional[str] = None
) -> dict:
    """Record the tool which owns the newest conversation.

    ``session_id`` is optional because a freshly launched CLI creates its
    native session only after Baton has exec'd into it.  Clearing stale IDs in
    that case ensures the next handoff discovers the newly-created session
    instead of exporting an older one.
    """
    if tool not in {"claude", "codex"}:
        raise ValueError(f"Unsupported tool: {tool}")

    state = read_state(workdir)
    state["last_active"] = datetime.now(timezone.utc).isoformat()
    state["last_source"] = tool
    state["message_count"] = message_count(workdir)

    session_key = f"{tool}_session_id"
    baton_key = f"baton_{tool}_session"
    if session_id:
        state[session_key] = session_id
        state[baton_key] = session_id
    else:
        state.pop(session_key, None)
        state.pop(baton_key, None)

    write_state(workdir, state)
    return state


def update_state(
    workdir: Path,
    source: str,
    claude_session_id: Optional[str] = None,
    codex_session_id: Optional[str] = None,
):
    """Update state after an export."""
    state = read_state(workdir)
    state["last_active"] = datetime.now(timezone.utc).isoformat()
    state["last_source"] = source
    state["message_count"] = message_count(workdir)

    if source == "claude":
        if claude_session_id:
            state["claude_session_id"] = claude_session_id
        else:
            state.pop("claude_session_id", None)
    if source == "codex":
        if codex_session_id:
            state["codex_session_id"] = codex_session_id
        else:
            state.pop("codex_session_id", None)

    write_state(workdir, state)
    return state


def format_status(workdir: Path) -> str:
    """Return a human-readable status string."""
    from .transcript import is_initialized

    if not is_initialized(workdir):
        return f"No shared session in {workdir}. Run 'baton init'."

    state = read_state(workdir)
    # The transcript is authoritative; state.json is only a pointer cache.
    count = message_count(workdir)
    last_source = state.get("last_source", "unknown")
    last_active = state.get("last_active", "never")

    lines = [
        f"Shared session: {workdir}/.shared-session/",
        f"  Messages: {count}",
        f"  Last active: {last_active} ({last_source})",
    ]

    if state.get("claude_session_id"):
        lines.append(f"  Claude session: {state['claude_session_id']}")
    if state.get("codex_session_id"):
        lines.append(f"  Codex session:  {state['codex_session_id']}")

    return "\n".join(lines)
