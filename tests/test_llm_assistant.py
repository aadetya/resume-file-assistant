from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from llm_file_assistant import (
    DEFAULT_MODEL,
    SYSTEM_INSTRUCTIONS,
    TOOL_DEFINITIONS,
    FileAssistant,
    OfflineDemoProvider,
    ToolRegistry,
    build_parser,
)


@dataclass
class FakeResponse:
    output: list[dict[str, Any]]
    output_text: str = ""


class SequenceProvider:
    def __init__(self, responses: list[FakeResponse] | None = None, error: Exception | None = None):
        self.responses = list(responses or [])
        self.error = error
        self.requests: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> FakeResponse:
        self.requests.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.responses.pop(0)


def function_call(name: str, arguments: str, call_id: str) -> dict[str, Any]:
    return {
        "type": "function_call",
        "name": name,
        "arguments": arguments,
        "call_id": call_id,
    }


def test_parser_resolves_model_environment_at_build_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """A value loaded from .env in main must be visible after module import."""

    monkeypatch.setenv("OPENAI_MODEL", "model-from-dotenv")
    env_args = build_parser().parse_args(["query"])

    monkeypatch.setenv("OPENAI_MODEL", "model-from-environment")
    explicit_args = build_parser().parse_args(["--model", "model-from-cli", "query"])

    assert env_args.model == "model-from-dotenv"
    assert explicit_args.model == "model-from-cli"


def test_parser_uses_fallback_model_for_empty_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_MODEL", "   ")

    args = build_parser().parse_args(["query"])

    assert args.model == DEFAULT_MODEL


def test_parser_model_is_forwarded_to_injected_provider(
    monkeypatch: pytest.MonkeyPatch, workspace: Path
) -> None:
    monkeypatch.setenv("OPENAI_MODEL", "model-from-dotenv")
    args = build_parser().parse_args(["query"])
    provider = SequenceProvider([FakeResponse([], "Done.")])

    result = FileAssistant(provider, ToolRegistry(workspace), model=args.model).run("query")

    assert result.ok is True
    assert provider.requests[0]["model"] == "model-from-dotenv"


@pytest.mark.parametrize("option", ["--max-rounds", "--max-calls"])
@pytest.mark.parametrize("value", ["0", "-2", "not-an-integer"])
def test_parser_rejects_invalid_positive_limits(
    option: str, value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        build_parser().parse_args([option, value, "query"])

    captured = capsys.readouterr()
    assert exc_info.value.code == 2
    assert f"argument {option}: must be a positive integer" in captured.err
    assert "Traceback" not in captured.err


def test_tool_schemas_are_strict_closed_objects() -> None:
    assert {tool["name"] for tool in TOOL_DEFINITIONS} == {
        "read_file",
        "list_files",
        "write_file",
        "search_in_file",
    }
    for tool in TOOL_DEFINITIONS:
        assert tool["strict"] is True
        assert tool["parameters"]["additionalProperties"] is False
        assert set(tool["parameters"]["required"]) == set(tool["parameters"]["properties"])
    search_schema = next(tool for tool in TOOL_DEFINITIONS if tool["name"] == "search_in_file")
    assert search_schema["parameters"]["properties"]["keyword"]["maxLength"] == 256


def test_system_instructions_define_the_folder_search_sequence() -> None:
    assert "included resume corpus is in `resumes`" in SYSTEM_INSTRUCTIONS
    assert "call list_files once" in SYSTEM_INSTRUCTIONS
    assert "call search_in_file once per file" in SYSTEM_INSTRUCTIONS


def test_registry_rejects_path_traversal(workspace: Path) -> None:
    registry = ToolRegistry(workspace)

    result = registry.dispatch("read_file", {"filepath": "../../outside.txt"})

    assert result["ok"] is False
    assert result["error"]["code"] == "path_outside_workspace"


@pytest.mark.skipif(os.name == "nt", reason="symlink permission semantics differ on Windows")
def test_registry_rejects_symlink_escape(workspace: Path, tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-resume.txt"
    outside.write_text("secret", encoding="utf-8")
    link = workspace / "resumes" / "escape.txt"
    link.symlink_to(outside)
    registry = ToolRegistry(workspace)

    result = registry.dispatch("read_file", {"filepath": "resumes/escape.txt"})

    assert result["ok"] is False
    assert result["error"]["code"] == "path_outside_workspace"


@pytest.mark.skipif(os.name == "nt", reason="symlink permission semantics differ on Windows")
def test_registry_listing_omits_symlink_escape_without_leaking_target(
    workspace: Path, tmp_path: Path
) -> None:
    outside = tmp_path.parent / "outside-listing-secret.txt"
    outside.write_text("secret material", encoding="utf-8")
    link = workspace / "resumes" / "escape.txt"
    link.symlink_to(outside)
    registry = ToolRegistry(workspace)

    result = registry.dispatch("list_files", {"directory": "resumes", "extension": ".txt"})

    serialized = json.dumps(result)
    assert result["ok"] is True
    assert result["count"] == 0
    assert result["files"] == []
    assert result["skipped_entries"] == 1
    assert str(outside.resolve()) not in serialized


def test_registry_limits_writes_to_summary_text_formats(workspace: Path) -> None:
    registry = ToolRegistry(workspace)

    source_write = registry.dispatch(
        "write_file", {"filepath": "resumes/changed.txt", "content": "bad"}
    )
    binary_write = registry.dispatch(
        "write_file", {"filepath": "summaries/changed.pdf", "content": "bad"}
    )
    good_write = registry.dispatch(
        "write_file", {"filepath": "summaries/good.md", "content": "good"}
    )

    assert source_write["error"]["code"] == "write_outside_allowed_area"
    assert binary_write["error"]["code"] == "write_format_not_allowed"
    assert good_write["ok"] is True


def test_registry_returns_workspace_relative_paths_for_every_file_tool(
    workspace: Path,
) -> None:
    resume = workspace / "resumes" / "ada.txt"
    resume.write_text("Ada Example\nPython Engineer", encoding="utf-8")
    registry = ToolRegistry(workspace)

    listed = registry.dispatch("list_files", {"directory": "resumes", "extension": ".txt"})
    read = registry.dispatch("read_file", {"filepath": "resumes/ada.txt"})
    searched = registry.dispatch(
        "search_in_file", {"filepath": "resumes/ada.txt", "keyword": "Python"}
    )
    written = registry.dispatch(
        "write_file", {"filepath": "summaries/ada.md", "content": "Summary"}
    )

    assert listed["files"][0]["path"] == "resumes/ada.txt"
    assert read["metadata"]["path"] == "resumes/ada.txt"
    assert searched["filepath"] == "resumes/ada.txt"
    assert written["metadata"]["path"] == "summaries/ada.md"
    assert str(workspace) not in json.dumps([listed, read, searched, written])


def test_registry_validates_arguments_before_dispatch(workspace: Path) -> None:
    registry = ToolRegistry(workspace)

    result = registry.dispatch("read_file", {"filepath": "x", "extra": True})

    assert result["ok"] is False
    assert result["error"]["code"] == "invalid_tool_arguments"


def test_assistant_executes_multiple_calls_and_returns_final_text(workspace: Path) -> None:
    resume = workspace / "resumes" / "ada.txt"
    resume.write_text("Ada Example\nPython Engineer", encoding="utf-8")
    provider = SequenceProvider(
        [
            FakeResponse(
                [
                    function_call("read_file", '{"filepath":"resumes/ada.txt"}', "read-1"),
                    function_call(
                        "search_in_file",
                        '{"filepath":"resumes/ada.txt","keyword":"python"}',
                        "search-1",
                    ),
                ]
            ),
            FakeResponse([], "Ada's resume mentions Python."),
        ]
    )
    assistant = FileAssistant(provider, ToolRegistry(workspace))

    result = assistant.run("Read Ada's resume and check Python")

    assert result.ok is True
    assert result.answer == "Ada's resume mentions Python."
    assert result.rounds == 2
    assert result.tool_calls == 2
    assert all("tool_choice" not in request for request in provider.requests)
    outputs = [
        item
        for item in provider.requests[1]["input"]
        if isinstance(item, dict) and item.get("type") == "function_call_output"
    ]
    assert {item["call_id"] for item in outputs} == {"read-1", "search-1"}


def test_empty_response_after_write_gets_one_text_only_recovery(
    workspace: Path,
) -> None:
    resume = workspace / "resumes" / "ada.txt"
    resume.write_text("Ada Example\nPython Engineer", encoding="utf-8")
    provider = SequenceProvider(
        [
            FakeResponse([function_call("read_file", '{"filepath":"resumes/ada.txt"}', "read-1")]),
            FakeResponse(
                [
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/ada.md","content":"Ada summary"}',
                        "write-1",
                    )
                ]
            ),
            FakeResponse([]),
            FakeResponse([], "Created summaries/ada.md."),
        ]
    )
    registry = ToolRegistry(workspace)
    dispatches: list[str] = []
    original_dispatch = registry.dispatch

    def recording_dispatch(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        dispatches.append(name)
        return original_dispatch(name, arguments)

    registry.dispatch = recording_dispatch  # type: ignore[method-assign]

    result = FileAssistant(provider, registry).run("Create a summary for Ada")

    assert result.ok is True
    assert result.answer == "Created summaries/ada.md."
    assert result.rounds == 4
    assert result.tool_calls == 2
    assert dispatches == ["read_file", "write_file"]
    assert (workspace / "summaries" / "ada.md").read_text(encoding="utf-8") == "Ada summary"
    assert all("tool_choice" not in request for request in provider.requests[:3])
    assert provider.requests[3]["tool_choice"] == "none"
    final_requests = [
        item
        for item in provider.requests[3]["input"]
        if isinstance(item, dict)
        and item.get("role") == "user"
        and "final text answer" in str(item.get("content"))
    ]
    assert len(final_requests) == 1


def test_repeated_empty_response_after_tools_fails_without_another_recovery(
    workspace: Path,
) -> None:
    provider = SequenceProvider(
        [
            FakeResponse(
                [
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/ada.md","content":"Ada summary"}',
                        "write-1",
                    )
                ]
            ),
            FakeResponse([]),
            FakeResponse([]),
        ]
    )
    registry = ToolRegistry(workspace)
    dispatches = 0
    original_dispatch = registry.dispatch

    def recording_dispatch(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal dispatches
        dispatches += 1
        return original_dispatch(name, arguments)

    registry.dispatch = recording_dispatch  # type: ignore[method-assign]

    result = FileAssistant(provider, registry).run("Write Ada's summary")

    assert result.ok is False
    assert result.error["code"] == "empty_model_response"  # type: ignore[index]
    assert result.rounds == 3
    assert result.tool_calls == 1
    assert dispatches == 1
    assert all("tool_choice" not in request for request in provider.requests[:2])
    assert provider.requests[2]["tool_choice"] == "none"
    assert (workspace / "summaries" / "ada.md").read_text(encoding="utf-8") == "Ada summary"


def test_malformed_json_is_returned_to_model_as_tool_output(workspace: Path) -> None:
    provider = SequenceProvider(
        [
            FakeResponse([function_call("read_file", "{bad json", "broken-1")]),
            FakeResponse([], "The call arguments were malformed."),
        ]
    )
    assistant = FileAssistant(provider, ToolRegistry(workspace))

    result = assistant.run("Read a file")

    output = next(
        item
        for item in provider.requests[1]["input"]
        if isinstance(item, dict) and item.get("type") == "function_call_output"
    )
    assert json.loads(output["output"])["error"]["code"] == "malformed_arguments"
    assert result.ok is True


def test_unknown_tool_is_a_structured_result(workspace: Path) -> None:
    provider = SequenceProvider(
        [
            FakeResponse([function_call("delete_file", "{}", "unknown-1")]),
            FakeResponse([], "That operation is not available."),
        ]
    )
    result = FileAssistant(provider, ToolRegistry(workspace)).run("Delete everything")

    tool_result = [event for event in result.events if event.phase == "tool_result"][0]
    assert tool_result.result["error"]["code"] == "unknown_tool"  # type: ignore[index]


def test_duplicate_call_id_replays_result_without_second_dispatch(workspace: Path) -> None:
    provider = SequenceProvider(
        [
            FakeResponse(
                [
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/a.md","content":"one"}',
                        "write-same",
                    )
                ]
            ),
            FakeResponse(
                [
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/a.md","content":"one"}',
                        "write-same",
                    )
                ]
            ),
            FakeResponse([], "Done."),
        ]
    )
    registry = ToolRegistry(workspace)
    calls = 0
    original_dispatch = registry.dispatch

    def counting_dispatch(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return original_dispatch(name, arguments)

    registry.dispatch = counting_dispatch  # type: ignore[method-assign]

    result = FileAssistant(provider, registry).run("Write a summary")

    assert result.ok is True
    assert calls == 1
    replay = [event for event in result.events if event.phase == "tool_result"][-1]
    assert replay.replayed is True


def test_reused_call_id_with_different_arguments_is_rejected(workspace: Path) -> None:
    provider = SequenceProvider(
        [
            FakeResponse(
                [
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/a.md","content":"one"}',
                        "write-conflict",
                    )
                ]
            ),
            FakeResponse(
                [
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/a.md","content":"two"}',
                        "write-conflict",
                    )
                ]
            ),
            FakeResponse([], "Stopped the conflicting retry."),
        ]
    )

    result = FileAssistant(provider, ToolRegistry(workspace)).run("Write a summary")

    final_tool_event = [event for event in result.events if event.phase == "tool_result"][-1]
    assert final_tool_event.result["error"]["code"] == "call_id_conflict"  # type: ignore[index]
    assert (workspace / "summaries" / "a.md").read_text(encoding="utf-8") == "one"


def test_round_limit_returns_structured_failure(workspace: Path) -> None:
    provider = SequenceProvider(
        [
            FakeResponse(
                [function_call("list_files", '{"directory":"resumes","extension":null}', "a")]
            ),
            FakeResponse(
                [function_call("list_files", '{"directory":"resumes","extension":null}', "b")]
            ),
        ]
    )

    result = FileAssistant(provider, ToolRegistry(workspace), max_rounds=2).run("Keep listing")

    assert result.ok is False
    assert result.error["code"] == "round_limit"  # type: ignore[index]


def test_round_limit_does_not_execute_final_round_write(workspace: Path) -> None:
    provider = SequenceProvider(
        [
            FakeResponse(
                [
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/final.md","content":"must not run"}',
                        "final-write",
                    )
                ]
            )
        ]
    )
    registry = ToolRegistry(workspace)
    dispatches: list[tuple[str, dict[str, Any]]] = []
    original_dispatch = registry.dispatch

    def recording_dispatch(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        dispatches.append((name, arguments))
        return original_dispatch(name, arguments)

    registry.dispatch = recording_dispatch  # type: ignore[method-assign]

    result = FileAssistant(provider, registry, max_rounds=1).run("Write on the final round")

    assert result.ok is False
    assert result.error["code"] == "round_limit"  # type: ignore[index]
    assert result.error["details"] == {  # type: ignore[index]
        "limit": 1,
        "requested_this_round": 1,
        "executed_before_round": 0,
    }
    assert result.tool_calls == 0
    assert dispatches == []
    assert not (workspace / "summaries" / "final.md").exists()


def test_total_call_limit_rejects_whole_batch_before_dispatch(workspace: Path) -> None:
    provider = SequenceProvider(
        [
            FakeResponse(
                [
                    function_call(
                        "list_files",
                        '{"directory":"resumes","extension":null}',
                        "list-first",
                    )
                ]
            ),
            FakeResponse(
                [
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/a.md","content":"a"}',
                        "write-a",
                    ),
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/b.md","content":"b"}',
                        "write-b",
                    ),
                ]
            ),
        ]
    )
    registry = ToolRegistry(workspace)
    dispatches: list[tuple[str, dict[str, Any]]] = []
    original_dispatch = registry.dispatch

    def recording_dispatch(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        dispatches.append((name, arguments))
        return original_dispatch(name, arguments)

    registry.dispatch = recording_dispatch  # type: ignore[method-assign]

    result = FileAssistant(provider, registry, max_rounds=3, max_calls=2).run("List then write")

    assert result.ok is False
    assert result.error["code"] == "tool_call_limit"  # type: ignore[index]
    assert result.error["details"] == {  # type: ignore[index]
        "limit": 2,
        "executed_before_round": 1,
        "remaining": 1,
        "requested_this_round": 2,
    }
    assert result.tool_calls == 1
    assert [name for name, _ in dispatches] == ["list_files"]
    assert not (workspace / "summaries" / "a.md").exists()
    assert not (workspace / "summaries" / "b.md").exists()


def test_batch_limit_stops_before_execution(workspace: Path) -> None:
    provider = SequenceProvider(
        [
            FakeResponse(
                [
                    function_call("read_file", '{"filepath":"resumes/a.txt"}', "a"),
                    function_call("read_file", '{"filepath":"resumes/b.txt"}', "b"),
                ]
            )
        ]
    )

    result = FileAssistant(provider, ToolRegistry(workspace), max_calls_per_round=1).run(
        "Read both"
    )

    assert result.ok is False
    assert result.error["code"] == "tool_batch_limit"  # type: ignore[index]
    assert result.tool_calls == 0


def test_provider_error_does_not_escape_run(workspace: Path) -> None:
    provider = SequenceProvider(error=RuntimeError("network unavailable"))

    result = FileAssistant(provider, ToolRegistry(workspace)).run("Read resumes")

    assert result.ok is False
    assert result.error["code"] == "provider_error"  # type: ignore[index]
    assert "network unavailable" in result.answer


def test_trace_redacts_write_content(workspace: Path) -> None:
    provider = SequenceProvider(
        [
            FakeResponse(
                [
                    function_call(
                        "write_file",
                        '{"filepath":"summaries/a.md","content":"private body"}',
                        "write-1",
                    )
                ]
            ),
            FakeResponse([], "Done."),
        ]
    )

    result = FileAssistant(provider, ToolRegistry(workspace)).run("Write it")

    call_event = [event for event in result.events if event.phase == "tool_call"][0]
    assert call_event.arguments["content"]["character_count"] == 12  # type: ignore[index]
    assert call_event.arguments["content"]["preview"] == "private body"  # type: ignore[index]


def test_tool_call_trace_replaces_workspace_paths_with_portable_tokens(
    workspace: Path,
) -> None:
    resume = workspace / "resumes" / "ada.txt"
    resume.write_text("Ada Example\nPython Engineer", encoding="utf-8")
    summary = workspace / "summaries" / "ada.md"
    provider = SequenceProvider(
        [
            FakeResponse(
                [
                    function_call(
                        "list_files",
                        json.dumps({"directory": str(workspace / "resumes"), "extension": None}),
                        "list-absolute",
                    ),
                    function_call(
                        "read_file",
                        json.dumps({"filepath": str(resume)}),
                        "read-absolute",
                    ),
                    function_call(
                        "search_in_file",
                        json.dumps({"filepath": str(resume), "keyword": "Python"}),
                        "search-absolute",
                    ),
                    function_call(
                        "write_file",
                        json.dumps({"filepath": str(summary), "content": "private body"}),
                        "write-absolute",
                    ),
                ]
            ),
            FakeResponse([], "Done."),
        ]
    )

    result = FileAssistant(provider, ToolRegistry(workspace)).run("Run all tools")

    calls = {event.tool: event for event in result.events if event.phase == "tool_call"}
    assert calls["list_files"].arguments["directory"] == "$WORKSPACE/resumes"  # type: ignore[index]
    for name in ("read_file", "search_in_file"):
        assert calls[name].arguments["filepath"] == "$WORKSPACE/resumes/ada.txt"  # type: ignore[index]
    assert calls["write_file"].arguments["filepath"] == "$WORKSPACE/summaries/ada.md"  # type: ignore[index]
    assert str(workspace) not in json.dumps([event.arguments for event in calls.values()])


def test_offline_provider_reads_searches_and_writes(workspace: Path) -> None:
    (workspace / "resumes" / "ada.txt").write_text(
        "Ada Example\nBackend Engineer\nPROFILE\nPython systems\nSKILLS\nPython, SQL",
        encoding="utf-8",
    )

    read_run = FileAssistant(OfflineDemoProvider(workspace), ToolRegistry(workspace)).run(
        "Read all resumes in the resumes folder"
    )
    search_run = FileAssistant(OfflineDemoProvider(workspace), ToolRegistry(workspace)).run(
        "Find resumes mentioning Python experience"
    )
    summary_run = FileAssistant(OfflineDemoProvider(workspace), ToolRegistry(workspace)).run(
        "Create a summary file for ada.txt"
    )

    assert read_run.ok is True and "ada.txt" in read_run.answer
    assert search_run.ok is True and "ada.txt" in search_run.answer
    assert summary_run.ok is True
    summary = workspace / "summaries" / "ada_summary.md"
    assert summary.exists()
    assert "Source SHA-256" in summary.read_text(encoding="utf-8")
