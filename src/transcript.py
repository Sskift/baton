from __future__ import annotations

"""Unified transcript format — the single source of truth for shared sessions."""

import json
import os
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


SHARED_DIR_NAME = ".shared-session"
TRANSCRIPT_FILE = "transcript.jsonl"


@dataclass
class ToolCall:
    name: str
    input: dict = field(default_factory=dict)


@dataclass
class ToolResult:
    name: str
    output: str = ""


@dataclass
class Message:
    role: str  # "user" | "assistant" | "system"
    content: str
    timestamp: str = ""
    source: str = ""  # "claude" | "codex"
    id: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)

    def __post_init__(self):
        if not self.id:
            self.id = f"msg_{uuid.uuid4().hex[:12]}"
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "role": self.role,
            "content": self.content,
            "timestamp": self.timestamp,
            "source": self.source,
        }
        if self.tool_calls:
            d["tool_calls"] = [asdict(tc) for tc in self.tool_calls]
        if self.tool_results:
            d["tool_results"] = [asdict(tr) for tr in self.tool_results]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Message":
        tool_calls = [ToolCall(**tc) for tc in d.get("tool_calls", [])]
        tool_results = [ToolResult(**tr) for tr in d.get("tool_results", [])]
        return cls(
            role=d["role"],
            content=d["content"],
            timestamp=d.get("timestamp", ""),
            source=d.get("source", ""),
            id=d.get("id", ""),
            tool_calls=tool_calls,
            tool_results=tool_results,
        )


def shared_dir(workdir: Path) -> Path:
    """Return the .shared-session directory for a working directory."""
    return workdir / SHARED_DIR_NAME


def transcript_path(workdir: Path) -> Path:
    return shared_dir(workdir) / TRANSCRIPT_FILE


def init_shared_dir(workdir: Path) -> Path:
    """Create .shared-session/ anchor in workdir. Returns the path."""
    sd = shared_dir(workdir)
    sd.mkdir(parents=True, exist_ok=True)
    tp = sd / TRANSCRIPT_FILE
    if not tp.exists():
        tp.touch()
    return sd


def is_initialized(workdir: Path) -> bool:
    return shared_dir(workdir).is_dir()


def require_initialized(workdir: Path):
    if not is_initialized(workdir):
        raise SystemExit(
            f"No shared session in {workdir}. Run 'baton init' first."
        )


def append_messages(workdir: Path, messages: list[Message]):
    """Append messages to transcript.jsonl."""
    tp = transcript_path(workdir)
    with open(tp, "a", encoding="utf-8") as f:
        for msg in messages:
            f.write(json.dumps(msg.to_dict(), ensure_ascii=False) + "\n")


def read_messages(workdir: Path) -> list[Message]:
    """Read all messages from transcript.jsonl."""
    tp = transcript_path(workdir)
    if not tp.exists():
        return []
    messages = []
    with open(tp, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                messages.append(Message.from_dict(json.loads(line)))
            except json.JSONDecodeError:
                continue
    return messages


def message_count(workdir: Path) -> int:
    tp = transcript_path(workdir)
    if not tp.exists():
        return 0
    count = 0
    with open(tp, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                count += 1
    return count


def tail_messages(workdir: Path, n: int = 10) -> list[Message]:
    """Read the last n messages."""
    all_msgs = read_messages(workdir)
    return all_msgs[-n:] if n < len(all_msgs) else all_msgs
