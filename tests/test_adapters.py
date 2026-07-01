"""Tests for baton session adapters."""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.transcript import (
    Message, ToolCall, init_shared_dir, is_initialized,
    append_messages, read_messages, message_count,
)
from src.claude_adapter import (
    parse_claude_session, generate_claude_session, encode_cwd,
)
from src.codex_adapter import (
    parse_codex_session, generate_codex_session,
)


FIXTURES = Path(__file__).parent / "fixtures"


class TestTranscript:
    def test_init_and_read(self):
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            assert not is_initialized(cwd)

            init_shared_dir(cwd)
            assert is_initialized(cwd)
            assert (cwd / ".shared-session" / "transcript.jsonl").is_file()

    def test_append_and_count(self):
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            init_shared_dir(cwd)

            msgs = [
                Message(role="user", content="Hello", source="test"),
                Message(role="assistant", content="Hi there!", source="test"),
            ]
            append_messages(cwd, msgs)

            assert message_count(cwd) == 2
            read = read_messages(cwd)
            assert len(read) == 2
            assert read[0].content == "Hello"
            assert read[1].content == "Hi there!"

    def test_message_with_tool_calls(self):
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            init_shared_dir(cwd)

            msg = Message(
                role="assistant",
                content="Let me run that.",
                source="test",
                tool_calls=[ToolCall(name="Bash", input={"command": "echo hi"})],
            )
            append_messages(cwd, [msg])

            read = read_messages(cwd)
            assert len(read) == 1
            assert len(read[0].tool_calls) == 1
            assert read[0].tool_calls[0].name == "Bash"
            assert read[0].tool_calls[0].input["command"] == "echo hi"


class TestClaudeAdapter:
    def test_parse_sample(self):
        path = FIXTURES / "sample-claude.jsonl"
        messages, session_id = parse_claude_session(path)

        assert session_id == "test-claude-session-001"
        # Should have: user (fib question), assistant (text + tool), user (tool result), assistant (follow-up), user (memo request), assistant (response)
        # But tool_result user message might be skipped or merged
        user_msgs = [m for m in messages if m.role == "user"]
        assistant_msgs = [m for m in messages if m.role == "assistant"]

        assert len(user_msgs) >= 2  # fib question + memo request (possibly tool result too)
        assert len(assistant_msgs) >= 2  # first response + memoized version

        # Check first user message
        assert "fibonacci" in user_msgs[0].content.lower()

        # Check assistant has tool call
        first_assistant = assistant_msgs[0]
        assert first_assistant.tool_calls
        assert first_assistant.tool_calls[0].name == "Bash"

    def test_roundtrip(self):
        """Parse Claude session → unified → generate Claude session → parse again."""
        src = FIXTURES / "sample-claude.jsonl"
        messages, orig_id = parse_claude_session(src)

        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td) / "test-project"
            cwd.mkdir()

            generated, _ = generate_claude_session(cwd, messages, orig_id)
            assert generated.is_file()

            # Parse the generated file
            parsed, new_id = parse_claude_session(generated)
            assert len(parsed) > 0

            # The handoff message + original messages
            user_contents = [m.content for m in parsed if m.role == "user"]
            assert any("Baton handoff" in c for c in user_contents)

    def test_encode_cwd(self):
        # On macOS /tmp resolves to /private/tmp
        resolved = str(Path("/tmp/foo").resolve())
        expected = resolved.replace("/", "-")
        assert encode_cwd(Path("/tmp/foo")) == expected
        assert encode_cwd(Path("/Users/test/project")) == "-Users-test-project"


class TestCodexAdapter:
    def test_parse_sample(self):
        path = FIXTURES / "sample-codex.jsonl"
        messages, session_id = parse_codex_session(path)

        assert session_id == "test-codex-session-001"

        user_msgs = [m for m in messages if m.role == "user"]
        assistant_msgs = [m for m in messages if m.role == "assistant"]
        system_msgs = [m for m in messages if m.role == "system"]

        # Should have system (base instructions), user (URL shortener), assistant (response),
        # user (stats endpoint), assistant (stats response)
        assert len(system_msgs) >= 1  # base_instructions
        assert len(user_msgs) >= 2  # URL shortener + stats
        assert len(assistant_msgs) >= 2  # project structure + handler

        # Check content
        assert any("url shortener" in m.content.lower() for m in user_msgs)
        assert any("stats" in m.content.lower() for m in user_msgs)

    def test_tool_calls_extracted(self):
        path = FIXTURES / "sample-codex.jsonl"
        messages, _ = parse_codex_session(path)

        # The assistant message about "project structure" should have a tool call
        # (exec_command for mkdir + go mod init)
        assistant_with_tc = [m for m in messages if m.role == "assistant" and m.tool_calls]
        # Note: tool calls might be attached to the message before or after
        # depending on parsing order
        assert any(len(m.tool_calls) > 0 for m in messages if m.role == "assistant")

    def test_roundtrip(self):
        """Parse Codex session → unified → generate Codex session → parse again."""
        src = FIXTURES / "sample-codex.jsonl"
        messages, orig_id = parse_codex_session(src)

        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td) / "test-project"
            cwd.mkdir()

            generated, _ = generate_codex_session(cwd, messages, orig_id)
            assert generated.is_file()

            # Parse the generated file
            parsed, new_id = parse_codex_session(generated)
            assert len(parsed) > 0

            # Should contain the original messages
            user_contents = [m.content for m in parsed if m.role == "user"]
            assert any("url shortener" in c.lower() for c in user_contents)


class TestEndToEnd:
    def test_claude_to_codex_handoff(self):
        """Simulate: Claude session → transcript → Codex session."""
        # Parse Claude
        claude_msgs, claude_id = parse_claude_session(FIXTURES / "sample-claude.jsonl")

        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td) / "myproject"
            cwd.mkdir()

            # Init shared session
            init_shared_dir(cwd)
            append_messages(cwd, claude_msgs)

            # Generate Codex session
            codex_path, _ = generate_codex_session(cwd, claude_msgs, claude_id)
            assert codex_path.is_file()

            # Parse generated Codex session
            codex_msgs, codex_id = parse_codex_session(codex_path)

            # Verify content survived the round trip
            codex_user = [m.content for m in codex_msgs if m.role == "user"]
            assert any("fibonacci" in c.lower() for c in codex_user)

    def test_codex_to_claude_handoff(self):
        """Simulate: Codex session → transcript → Claude session."""
        codex_msgs, codex_id = parse_codex_session(FIXTURES / "sample-codex.jsonl")

        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td) / "myproject"
            cwd.mkdir()

            init_shared_dir(cwd)
            append_messages(cwd, codex_msgs)

            claude_path, _ = generate_claude_session(cwd, codex_msgs, codex_id)
            assert claude_path.is_file()

            claude_msgs, claude_id = parse_claude_session(claude_path)
            claude_user = [m.content for m in claude_msgs if m.role == "user"]
            assert any("url shortener" in c.lower() for c in claude_user)


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
