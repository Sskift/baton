"""Adapter and relay regression tests."""

import importlib.machinery
import importlib.util
import json
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.transcript import (
    Message, ToolCall, init_shared_dir, is_initialized,
    ToolResult, append_messages, read_messages, message_count, replace_messages,
)
from src.claude_adapter import (
    parse_claude_session, generate_claude_session, encode_cwd,
)
from src.codex_adapter import (
    find_recent_codex_session, list_codex_sessions,
    parse_codex_session, generate_codex_session,
)
from src.state import mark_active_tool, read_state
import src.claude_adapter as claude_adapter
import src.codex_adapter as codex_adapter


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def isolated_session_dirs(tmp_path, monkeypatch):
    """Keep generated native sessions inside the pytest temporary directory."""
    monkeypatch.setattr(claude_adapter, "CLAUDE_PROJECTS_DIR", tmp_path / "claude")
    monkeypatch.setattr(codex_adapter, "CODEX_SESSIONS_DIR", tmp_path / "codex")
    return tmp_path


def load_cli_module():
    """Load the executable script as an importable module for relay tests."""
    script = Path(__file__).resolve().parent.parent / "baton"
    loader = importlib.machinery.SourceFileLoader("baton_cli_test", str(script))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class TestTranscript:
    def test_init_and_read(self, tmp_path):
        cwd = tmp_path
        assert not is_initialized(cwd)

        init_shared_dir(cwd)
        assert is_initialized(cwd)
        assert (cwd / ".shared-session" / "transcript.jsonl").is_file()

    def test_append_and_count(self, tmp_path):
        cwd = tmp_path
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

    def test_message_with_tool_calls(self, tmp_path):
        cwd = tmp_path
        init_shared_dir(cwd)

        msg = Message(
            role="assistant",
            content="Let me run that.",
            source="test",
            tool_calls=[ToolCall(name="Bash", input={"command": "echo hi"}, id="call-1")],
            tool_results=[ToolResult(name="Bash", output="hi", tool_call_id="call-1")],
        )
        append_messages(cwd, [msg])

        read = read_messages(cwd)
        assert len(read) == 1
        assert len(read[0].tool_calls) == 1
        assert read[0].tool_calls[0].id == "call-1"
        assert read[0].tool_results[0].output == "hi"

    def test_replace_is_atomic_and_replaces_prior_messages(self, tmp_path):
        init_shared_dir(tmp_path)
        append_messages(tmp_path, [Message(role="user", content="old")])
        replace_messages(tmp_path, [Message(role="user", content="new")])
        assert [message.content for message in read_messages(tmp_path)] == ["new"]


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
        assert first_assistant.tool_results[0].output == "55"
        assert first_assistant.tool_results[0].tool_call_id == "toolu_01"

    def test_roundtrip(self, tmp_path, isolated_session_dirs):
        """Parse Claude session → unified → generate Claude session → parse again."""
        src = FIXTURES / "sample-claude.jsonl"
        messages, orig_id = parse_claude_session(src)

        cwd = tmp_path / "test-project"
        cwd.mkdir()

        generated, session_id = generate_claude_session(cwd, messages, orig_id)
        assert generated.is_file()
        assert str(uuid.UUID(session_id)) == session_id
        assert "bypassPermissions" not in generated.read_text(encoding="utf-8")

        # Parse the generated file
        parsed, new_id = parse_claude_session(generated)
        assert len(parsed) > 0

        # The handoff message + original messages
        user_contents = [m.content for m in parsed if m.role == "user"]
        assert any("Baton handoff" in c for c in user_contents)
        assert any(m.tool_results and m.tool_results[0].output == "55" for m in parsed)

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
        assert any(m.tool_results and m.tool_results[0].output == "go: creating new go.mod" for m in assistant_msgs)

    def test_tool_calls_extracted(self):
        path = FIXTURES / "sample-codex.jsonl"
        messages, _ = parse_codex_session(path)

        # The assistant message about "project structure" should have a tool call
        # (exec_command for mkdir + go mod init)
        assistant_with_tc = [m for m in messages if m.role == "assistant" and m.tool_calls]
        # Note: tool calls might be attached to the message before or after
        # depending on parsing order
        assert any(len(m.tool_calls) > 0 for m in messages if m.role == "assistant")

    def test_roundtrip(self, tmp_path, isolated_session_dirs):
        """Parse Codex session → unified → generate Codex session → parse again."""
        src = FIXTURES / "sample-codex.jsonl"
        messages, orig_id = parse_codex_session(src)

        cwd = tmp_path / "test-project"
        cwd.mkdir()

        generated, session_id = generate_codex_session(cwd, messages, orig_id)
        assert generated.is_file()
        assert str(uuid.UUID(session_id)) == session_id
        generated_text = generated.read_text(encoding="utf-8")
        assert "danger-full-access" not in generated_text
        assert '"approval_policy"' not in generated_text

        # Parse the generated file
        parsed, new_id = parse_codex_session(generated)
        assert len(parsed) > 0

        # Should contain the original messages
        user_contents = [m.content for m in parsed if m.role == "user"]
        assert any("url shortener" in c.lower() for c in user_contents)
        assert any(m.tool_results and "go: creating" in m.tool_results[0].output for m in parsed)

    def test_current_custom_tool_format(self, tmp_path):
        session = tmp_path / "current-codex.jsonl"
        session.write_text("\n".join([
            json.dumps({
                "type": "session_meta",
                "timestamp": "2026-07-01T10:00:00Z",
                "payload": {"session_id": "current-session", "cwd": str(tmp_path)},
            }),
            json.dumps({
                "type": "response_item",
                "timestamp": "2026-07-01T10:00:01Z",
                "payload": {
                    "type": "message", "role": "assistant",
                    "content": [{"type": "output_text", "text": "I will inspect it."}],
                },
            }),
            json.dumps({
                "type": "response_item",
                "timestamp": "2026-07-01T10:00:02Z",
                "payload": {
                    "type": "custom_tool_call", "id": "fc-1", "call_id": "call-1",
                    "name": "exec_command", "status": "completed",
                    "input": '{"cmd":"git status --short"}',
                },
            }),
            json.dumps({
                "type": "response_item",
                "timestamp": "2026-07-01T10:00:03Z",
                "payload": {
                    "type": "custom_tool_call_output", "call_id": "call-1",
                    "output": [{"type": "output_text", "text": "clean"}],
                },
            }),
        ]) + "\n", encoding="utf-8")

        messages, session_id = parse_codex_session(session)
        assert session_id == "current-session"
        assert messages[0].tool_calls[0].id == "call-1"
        assert messages[0].tool_results[0].output == "clean"


class TestCodexDiscovery:
    def test_never_falls_back_to_another_working_directory(
        self, tmp_path, isolated_session_dirs
    ):
        cwd = tmp_path / "project-a"
        other_cwd = tmp_path / "project-b"
        cwd.mkdir()
        other_cwd.mkdir()
        rollout_dir = codex_adapter.CODEX_SESSIONS_DIR / "2026" / "07" / "01"
        rollout_dir.mkdir(parents=True)
        rollout = rollout_dir / "rollout-foreign.jsonl"
        rollout.write_text(json.dumps({
            "type": "session_meta",
            "payload": {
                "session_id": "foreign-session",
                "cwd": str(other_cwd.resolve()),
            },
        }) + "\n", encoding="utf-8")

        assert find_recent_codex_session(cwd) is None
        assert find_recent_codex_session(cwd, "foreign-session") is None

    def test_generated_sessions_are_listed_without_sqlite(
        self, tmp_path, isolated_session_dirs
    ):
        cwd = tmp_path / "project"
        cwd.mkdir()
        _, session_id = generate_codex_session(
            cwd, [Message(role="user", content="Keep this context")]
        )

        sessions = list_codex_sessions(cwd)
        assert [session["id"] for session in sessions] == [session_id]
        assert sessions[0]["is_baton"] is True


class TestRelay:
    def test_first_switch_exports_the_other_native_session(self, tmp_path, monkeypatch):
        cli = load_cli_module()
        monkeypatch.chdir(tmp_path)
        launches = []
        exports = []

        def export_claude(cwd, session_id=None):
            exports.append((cwd, session_id))
            return [Message(role="user", content="Continue from Claude")], "claude-native"

        monkeypatch.setattr(cli, "export_from_claude", export_claude)
        monkeypatch.setattr(
            cli, "generate_codex_session",
            lambda cwd, messages, source_id: (cwd / "generated.jsonl", "codex-handoff"),
        )
        monkeypatch.setattr(
            cli, "_launch",
            lambda tool, session_id, cwd: launches.append((tool, session_id, cwd)),
        )
        monkeypatch.setattr(
            cli, "_launch_fresh",
            lambda tool, cwd: launches.append((tool, "fresh", cwd)),
        )

        cli._launch_with_shared_session("codex")

        assert exports == [(tmp_path, None)]
        assert launches == [("codex", "codex-handoff", tmp_path)]
        state = read_state(tmp_path)
        assert state["last_source"] == "codex"
        assert state["claude_session_id"] == "claude-native"
        assert state["baton_codex_session"] == "codex-handoff"

    def test_selected_session_is_exported_on_the_next_switch(self, tmp_path, monkeypatch):
        cli = load_cli_module()
        init_shared_dir(tmp_path)
        mark_active_tool(tmp_path, "claude", "claude-selected")
        monkeypatch.chdir(tmp_path)
        exports = []

        def export_claude(cwd, session_id=None):
            exports.append(session_id)
            return [Message(role="user", content="Selected session")], "claude-selected"

        monkeypatch.setattr(cli, "export_from_claude", export_claude)
        monkeypatch.setattr(
            cli, "generate_codex_session",
            lambda cwd, messages, source_id: (cwd / "generated.jsonl", "codex-handoff"),
        )
        monkeypatch.setattr(cli, "_launch", lambda *args: None)

        cli._launch_with_shared_session("codex")
        assert exports == ["claude-selected"]

    def test_short_resume_alias_and_explicit_session_are_routed(self, monkeypatch):
        cli = load_cli_module()
        calls = []
        monkeypatch.setattr(cli, "_launch_with_shared_session", lambda *args, **kwargs: calls.append((args, kwargs)))

        monkeypatch.setattr(sys, "argv", ["baton", "cx", "r"])
        cli.main()
        assert calls[-1] == (("codex",), {"pick": True, "selected_session_id": None})

        monkeypatch.setattr(sys, "argv", ["baton", "cc", "claude-id"])
        cli.main()
        assert calls[-1] == (("claude",), {"pick": False, "selected_session_id": "claude-id"})


class TestEndToEnd:
    def test_claude_to_codex_handoff(self, tmp_path, isolated_session_dirs):
        """Simulate: Claude session → transcript → Codex session."""
        # Parse Claude
        claude_msgs, claude_id = parse_claude_session(FIXTURES / "sample-claude.jsonl")

        cwd = tmp_path / "myproject"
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

    def test_codex_to_claude_handoff(self, tmp_path, isolated_session_dirs):
        """Simulate: Codex session → transcript → Claude session."""
        codex_msgs, codex_id = parse_codex_session(FIXTURES / "sample-codex.jsonl")

        cwd = tmp_path / "myproject"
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
