"""State management for .shared-session/state.json."""

import json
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
    with open(sp, "r", encoding="utf-8") as f:
        return json.load(f)


def write_state(workdir: Path, state: dict):
    sp = state_path(workdir)
    sp.parent.mkdir(parents=True, exist_ok=True)
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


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

    if claude_session_id:
        state["claude_session_id"] = claude_session_id
    if codex_session_id:
        state["codex_session_id"] = codex_session_id

    write_state(workdir, state)
    return state


def format_status(workdir: Path) -> str:
    """Return a human-readable status string."""
    from .transcript import is_initialized

    if not is_initialized(workdir):
        return f"No shared session in {workdir}. Run 'baton init'."

    state = read_state(workdir)
    count = state.get("message_count", message_count(workdir))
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
