"""LLM orchestration for the resume file tools.

This file keeps the function-calling loop visible on purpose.  The assignment is
about understanding tool use, so the important five steps are not delegated to
an agent framework: send schemas, receive calls, validate and execute them,
return call outputs, and repeat until the model answers.

Two providers use the same loop:

* ``openai`` calls the OpenAI Responses API.
* ``offline`` makes deterministic tool decisions for the included demo.  It is
  not presented as an LLM; it exists so tests and the video run without a secret
  key while still exercising the real dispatcher and file functions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from dotenv import load_dotenv
from jsonschema import Draft202012Validator
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from fs_tools import (
    MAX_SEARCH_KEYWORD_CHARS,
    FileToolError,
    list_files,
    read_file,
    search_in_file,
    write_file,
)

DEFAULT_MODEL = "gpt-5.4-mini"
MAX_TOOL_OUTPUT_CHARS = 250_000
FINAL_ANSWER_REQUEST = (
    "The file operations are complete. Give the user a final text answer based on "
    "the tool results above."
)


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "read_file",
        "description": (
            "Read one PDF, TXT, or DOCX resume. Returns extracted text, document "
            "metadata, validation warnings, and page/block provenance."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filepath": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Path inside the configured workspace.",
                }
            },
            "required": ["filepath"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "list_files",
        "description": (
            "List direct child files in a workspace directory. Returns stable file "
            "metadata order; use extension null to include every file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "directory": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Directory path inside the configured workspace.",
                },
                "extension": {
                    "type": ["string", "null"],
                    "description": "Optional extension such as .pdf, or null.",
                },
            },
            "required": ["directory", "extension"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "write_file",
        "description": (
            "Atomically write UTF-8 summary content under the workspace summaries "
            "directory, creating parent directories when needed."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filepath": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Destination under summaries/, normally .md or .txt.",
                },
                "content": {
                    "type": "string",
                    "description": "Complete text to write.",
                },
            },
            "required": ["filepath", "content"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "search_in_file",
        "description": (
            "Search a PDF, TXT, or DOCX resume for a literal keyword without case "
            "sensitivity. Returns context, line spans, and page/block provenance."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filepath": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Resume path inside the configured workspace.",
                },
                "keyword": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": MAX_SEARCH_KEYWORD_CHARS,
                    "description": "Literal word or phrase to find.",
                },
            },
            "required": ["filepath", "keyword"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]


SYSTEM_INSTRUCTIONS = """You are a local resume file assistant.

The included resume corpus is in `resumes`, relative to the configured workspace.
Use `resumes` when the user says "the resumes folder" or does not name another
directory. Use the supplied functions for every claim about a file. Never invent
a filename, skill, employer, date, or match. Preserve source filenames in the
answer and mention parser warnings that affect confidence.

For a folder-wide keyword request, call list_files once on the target directory
with extension set to null. From that result, select every .pdf, .txt, and .docx
file and call search_in_file once per file with the requested literal keyword.
Those searches may run in parallel. Use each path returned by list_files and
compare the search results by match_count. Continue to the answer after all
listed resume files have been searched.

When asked to create a summary, read the source first, keep the summary grounded
in that text, include the source filename and SHA-256 value, and write only under
summaries/. A failed tool result is evidence: explain it or choose a safe recovery
instead of pretending the operation succeeded.
"""


class ResponsesProvider(Protocol):
    """Small provider seam used by both the SDK and deterministic tests."""

    def create(self, **kwargs: Any) -> Any: ...


class PathPolicyError(Exception):
    def __init__(self, code: str, message: str, *, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def as_result(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            error["details"] = self.details
        return {"ok": False, "error": error}


def _workspace_relative_result_paths(value: Any, workspace: Path) -> Any:
    """Make path fields returned by a registered tool relative to its workspace."""

    if isinstance(value, dict):
        converted: dict[str, Any] = {}
        for key, item in value.items():
            if key in {"path", "filepath"} and isinstance(item, str):
                supplied = Path(item)
                if supplied.is_absolute():
                    candidate = Path(os.path.abspath(supplied))
                    try:
                        item = candidate.relative_to(workspace).as_posix() or "."
                    except ValueError:
                        pass
            converted[key] = _workspace_relative_result_paths(item, workspace)
        return converted
    if isinstance(value, list):
        return [_workspace_relative_result_paths(item, workspace) for item in value]
    return value


class WorkspacePolicy:
    """Resolve model-supplied paths and reject traversal or symlink escape."""

    def __init__(self, root: str | Path, writable_roots: Sequence[str] = ("summaries",)):
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError(f"Workspace is not a directory: {self.root}")
        self.writable_roots = tuple(self.resolve_path(item) for item in writable_roots)

    def resolve_path(self, value: str) -> Path:
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise PathPolicyError("invalid_path", "Path must be a non-empty string")
        supplied = Path(value).expanduser()
        candidate = supplied if supplied.is_absolute() else self.root / supplied
        candidate = candidate.resolve(strict=False)
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise PathPolicyError(
                "path_outside_workspace",
                "Path resolves outside the configured workspace",
                details={"path": value},
            ) from exc
        return candidate

    def resolve_write_path(self, value: str) -> Path:
        candidate = self.resolve_path(value)
        allowed = False
        for writable_root in self.writable_roots:
            try:
                candidate.relative_to(writable_root)
                allowed = True
                break
            except ValueError:
                continue
        if not allowed:
            raise PathPolicyError(
                "write_outside_allowed_area",
                "The assistant may write only under summaries/",
                details={"path": value},
            )
        if candidate.suffix.lower() not in {".md", ".txt", ".json"}:
            raise PathPolicyError(
                "write_format_not_allowed",
                "Assistant writes are limited to .md, .txt, or .json",
                details={"extension": candidate.suffix.lower() or None},
            )
        return candidate


class ToolRegistry:
    """Allow-listed dispatcher with a schema check at the application boundary."""

    def __init__(self, workspace: str | Path):
        self.policy = WorkspacePolicy(workspace)
        self._definitions = {tool["name"]: tool for tool in TOOL_DEFINITIONS}

    @property
    def workspace(self) -> Path:
        return self.policy.root

    def dispatch(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        definition = self._definitions.get(name)
        if definition is None:
            return {
                "ok": False,
                "error": {
                    "code": "unknown_tool",
                    "message": "Requested tool is not in the application allow-list",
                    "details": {"tool": name},
                },
            }

        validator = Draft202012Validator(definition["parameters"])
        validation_errors = sorted(
            validator.iter_errors(arguments), key=lambda item: list(item.path)
        )
        if validation_errors:
            first = validation_errors[0]
            return {
                "ok": False,
                "error": {
                    "code": "invalid_tool_arguments",
                    "message": first.message,
                    "details": {"tool": name, "path": list(first.path)},
                },
            }

        try:
            if name == "read_file":
                result = read_file(str(self.policy.resolve_path(arguments["filepath"])))
                return _workspace_relative_result_paths(result, self.workspace)
            if name == "search_in_file":
                result = search_in_file(
                    str(self.policy.resolve_path(arguments["filepath"])), arguments["keyword"]
                )
                return _workspace_relative_result_paths(result, self.workspace)
            if name == "list_files":
                files = list_files(
                    str(self.policy.resolve_path(arguments["directory"])), arguments["extension"]
                )
                safe_files: list[dict[str, Any]] = []
                skipped_entries = 0
                for item in files:
                    try:
                        resolved_item = self.policy.resolve_path(item["path"])
                    except PathPolicyError:
                        skipped_entries += 1
                        continue
                    if not resolved_item.is_file():
                        skipped_entries += 1
                        continue
                    safe_files.append(item)

                response: dict[str, Any] = {
                    "ok": True,
                    "count": len(safe_files),
                    "files": safe_files,
                }
                if skipped_entries:
                    response.update(
                        {
                            "skipped_entries": skipped_entries,
                            "warnings": [
                                f"Omitted {skipped_entries} link or changed entry because "
                                "it was not a safe workspace file"
                            ],
                        }
                    )
                return _workspace_relative_result_paths(response, self.workspace)
            if name == "write_file":
                result = write_file(
                    str(self.policy.resolve_write_path(arguments["filepath"])),
                    arguments["content"],
                )
                return _workspace_relative_result_paths(result, self.workspace)
        except PathPolicyError as exc:
            return exc.as_result()
        except FileToolError as exc:
            result = {"ok": False, "error": exc.as_dict()}
            return _workspace_relative_result_paths(result, self.workspace)
        except Exception as exc:
            return {
                "ok": False,
                "error": {
                    "code": "dispatch_error",
                    "message": "Tool dispatcher failed safely",
                    "details": {"reason": str(exc)},
                },
            }

        return {
            "ok": False,
            "error": {"code": "unreachable_dispatch", "message": "No handler was selected"},
        }


@dataclass
class TraceEvent:
    sequence: int
    timestamp: str
    round: int
    phase: str
    call_id: str | None = None
    tool: str | None = None
    arguments: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    replayed: bool = False


@dataclass
class RunResult:
    ok: bool
    answer: str
    rounds: int
    tool_calls: int
    events: list[TraceEvent] = field(default_factory=list)
    error: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["events"] = [asdict(event) for event in self.events]
        return value


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _field(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _redacted_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    safe = dict(arguments)
    content = safe.get("content")
    if isinstance(content, str):
        safe["content"] = {
            "character_count": len(content),
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "preview": content[:180] + ("..." if len(content) > 180 else ""),
        }
    return safe


def _result_preview(result: dict[str, Any]) -> dict[str, Any]:
    """Keep traces useful without copying whole resumes into JSONL logs."""

    if not result.get("ok"):
        return result
    preview: dict[str, Any] = {"ok": True}
    for key in (
        "status",
        "count",
        "match_count",
        "returned_match_count",
        "truncated",
        "keyword",
        "filepath",
        "warnings",
        "skipped_entries",
    ):
        if key in result:
            preview[key] = result[key]
    if "metadata" in result:
        preview["metadata"] = result["metadata"]
    if "files" in result:
        preview["files"] = [
            {key: item.get(key) for key in ("name", "extension", "size_bytes", "path")}
            for item in result["files"]
        ]
    if "matches" in result:
        preview["matches"] = [
            {
                "matched_text": item.get("matched_text"),
                "start_line": item.get("start_line"),
                "location": item.get("location"),
                "context": item.get("context"),
            }
            for item in result["matches"][:5]
        ]
    if "content" in result:
        content = result["content"]
        preview["content"] = {
            "character_count": len(content),
            "preview": content[:220] + ("..." if len(content) > 220 else ""),
        }
    return preview


def _portable_paths(value: Any, workspace: Path, *, field: str | None = None) -> Any:
    """Replace workspace paths in traces with a portable workspace token."""

    if isinstance(value, dict):
        return {key: _portable_paths(item, workspace, field=key) for key, item in value.items()}
    if isinstance(value, list):
        return [_portable_paths(item, workspace, field=field) for item in value]
    if isinstance(value, str):
        supplied = Path(value)
        if not supplied.is_absolute() and field in {"path", "filepath", "directory"}:
            supplied = workspace / supplied
        if not supplied.is_absolute():
            return value
        candidate = Path(os.path.abspath(supplied))
        try:
            relative = candidate.relative_to(workspace)
        except ValueError:
            return value
        if str(relative) == ".":
            return "$WORKSPACE"
        return f"$WORKSPACE/{relative.as_posix()}"
    return value


class FileAssistant:
    """Bounded Responses-style function-calling loop."""

    def __init__(
        self,
        provider: ResponsesProvider,
        registry: ToolRegistry,
        *,
        model: str = DEFAULT_MODEL,
        max_rounds: int = 8,
        max_calls: int = 24,
        max_calls_per_round: int = 12,
        event_sink: Callable[[TraceEvent], None] | None = None,
    ) -> None:
        if max_rounds < 1 or max_calls < 1 or max_calls_per_round < 1:
            raise ValueError("Round and call limits must be positive")
        self.provider = provider
        self.registry = registry
        self.model = model
        self.max_rounds = max_rounds
        self.max_calls = max_calls
        self.max_calls_per_round = max_calls_per_round
        self.event_sink = event_sink

    def run(self, query: str) -> RunResult:
        if not isinstance(query, str) or not query.strip():
            return RunResult(
                ok=False,
                answer="Query cannot be empty.",
                rounds=0,
                tool_calls=0,
                error={"code": "invalid_query", "message": "Query cannot be empty"},
            )

        input_items: list[Any] = [{"role": "user", "content": query.strip()}]
        events: list[TraceEvent] = []
        call_journal: dict[str, tuple[str, str]] = {}
        tool_call_count = 0
        sequence = 0
        synthesis_recovery_used = False
        synthesis_only_next_round = False

        def emit(**values: Any) -> None:
            nonlocal sequence
            sequence += 1
            event = TraceEvent(sequence=sequence, timestamp=_utc_now(), **values)
            events.append(event)
            if self.event_sink is not None:
                self.event_sink(event)

        for round_number in range(1, self.max_rounds + 1):
            request: dict[str, Any] = {
                "model": self.model,
                "instructions": SYSTEM_INSTRUCTIONS,
                "tools": TOOL_DEFINITIONS,
                "input": input_items,
                "parallel_tool_calls": True,
            }
            if synthesis_only_next_round:
                request["tool_choice"] = "none"
                synthesis_only_next_round = False
            try:
                response = self.provider.create(**request)
            except Exception as exc:
                error = {
                    "code": "provider_error",
                    "message": "Model provider request failed",
                    "details": {"reason": str(exc)},
                }
                return RunResult(
                    ok=False,
                    answer=f"Provider request failed: {exc}",
                    rounds=round_number,
                    tool_calls=tool_call_count,
                    events=events,
                    error=error,
                )

            output_items = list(_field(response, "output", []) or [])
            input_items.extend(output_items)
            calls = [item for item in output_items if _field(item, "type") == "function_call"]

            if not calls:
                answer = str(_field(response, "output_text", "") or "").strip()
                if not answer:
                    can_retry_synthesis = (
                        tool_call_count > 0
                        and not synthesis_recovery_used
                        and round_number < self.max_rounds
                    )
                    if can_retry_synthesis:
                        synthesis_recovery_used = True
                        synthesis_only_next_round = True
                        input_items.append({"role": "user", "content": FINAL_ANSWER_REQUEST})
                        continue
                    error = {
                        "code": "empty_model_response",
                        "message": "Model returned neither a function call nor text",
                    }
                    return RunResult(
                        ok=False,
                        answer=str(error["message"]),
                        rounds=round_number,
                        tool_calls=tool_call_count,
                        events=events,
                        error=error,
                    )
                emit(round=round_number, phase="assistant_answer")
                return RunResult(
                    ok=True,
                    answer=answer,
                    rounds=round_number,
                    tool_calls=tool_call_count,
                    events=events,
                )

            if len(calls) > self.max_calls_per_round:
                error = {
                    "code": "tool_batch_limit",
                    "message": "Model requested too many tools in one round",
                    "details": {
                        "requested": len(calls),
                        "limit": self.max_calls_per_round,
                    },
                }
                return RunResult(
                    ok=False,
                    answer=str(error["message"]),
                    rounds=round_number,
                    tool_calls=tool_call_count,
                    events=events,
                    error=error,
                )

            if round_number == self.max_rounds:
                error = {
                    "code": "round_limit",
                    "message": (
                        "Run stopped before executing the final-round tool batch because "
                        "no model round remains to receive its outputs"
                    ),
                    "details": {
                        "limit": self.max_rounds,
                        "requested_this_round": len(calls),
                        "executed_before_round": tool_call_count,
                    },
                }
                return RunResult(
                    ok=False,
                    answer=str(error["message"]),
                    rounds=round_number,
                    tool_calls=tool_call_count,
                    events=events,
                    error=error,
                )

            remaining_calls = self.max_calls - tool_call_count
            if len(calls) > remaining_calls:
                error = {
                    "code": "tool_call_limit",
                    "message": (
                        "Model requested a tool batch larger than the remaining tool-call budget"
                    ),
                    "details": {
                        "limit": self.max_calls,
                        "executed_before_round": tool_call_count,
                        "remaining": remaining_calls,
                        "requested_this_round": len(calls),
                    },
                }
                return RunResult(
                    ok=False,
                    answer=str(error["message"]),
                    rounds=round_number,
                    tool_calls=tool_call_count,
                    events=events,
                    error=error,
                )

            for call in calls:
                tool_call_count += 1
                call_id = str(_field(call, "call_id", ""))
                name = str(_field(call, "name", ""))
                raw_arguments = _field(call, "arguments", "{}")
                if not call_id:
                    call_id = f"missing-call-id-{tool_call_count}"

                try:
                    arguments = json.loads(raw_arguments)
                    if not isinstance(arguments, dict):
                        raise ValueError("Function arguments must decode to an object")
                except (json.JSONDecodeError, TypeError, ValueError) as exc:
                    arguments = {}
                    result = {
                        "ok": False,
                        "error": {
                            "code": "malformed_arguments",
                            "message": "Tool arguments are not a valid JSON object",
                            "details": {"reason": str(exc)},
                        },
                    }
                    fingerprint = hashlib.sha256(f"{name}\0{raw_arguments}".encode()).hexdigest()
                else:
                    canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"))
                    fingerprint = hashlib.sha256(f"{name}\0{canonical}".encode()).hexdigest()
                    result = {}

                emit(
                    round=round_number,
                    phase="tool_call",
                    call_id=call_id,
                    tool=name,
                    arguments=_portable_paths(
                        _redacted_arguments(arguments), self.registry.workspace
                    ),
                )

                replayed = False
                previous = call_journal.get(call_id)
                if previous is not None:
                    previous_fingerprint, previous_output = previous
                    if previous_fingerprint == fingerprint:
                        result_json = previous_output
                        result = json.loads(previous_output)
                        replayed = True
                    else:
                        result = {
                            "ok": False,
                            "error": {
                                "code": "call_id_conflict",
                                "message": "A call identifier was reused with different arguments",
                            },
                        }
                        result_json = json.dumps(result, ensure_ascii=False)
                else:
                    if not result:
                        result = self.registry.dispatch(name, arguments)
                    result_json = json.dumps(result, ensure_ascii=False, sort_keys=True)
                    if len(result_json) > MAX_TOOL_OUTPUT_CHARS:
                        result = {
                            "ok": False,
                            "error": {
                                "code": "tool_output_too_large",
                                "message": "Tool output exceeded the assistant context limit",
                                "details": {
                                    "characters": len(result_json),
                                    "limit": MAX_TOOL_OUTPUT_CHARS,
                                },
                            },
                        }
                        result_json = json.dumps(result, ensure_ascii=False, sort_keys=True)
                    call_journal[call_id] = (fingerprint, result_json)

                emit(
                    round=round_number,
                    phase="tool_result",
                    call_id=call_id,
                    tool=name,
                    result=_portable_paths(_result_preview(result), self.registry.workspace),
                    replayed=replayed,
                )
                input_items.append(
                    {"type": "function_call_output", "call_id": call_id, "output": result_json}
                )

        error = {
            "code": "round_limit",
            "message": "Run stopped before a final answer because the round limit was reached",
            "details": {"limit": self.max_rounds},
        }
        return RunResult(
            ok=False,
            answer=str(error["message"]),
            rounds=self.max_rounds,
            tool_calls=tool_call_count,
            events=events,
            error=error,
        )


class OpenAIResponsesProvider:
    """Thin adapter around ``client.responses.create`` for easy substitution."""

    def __init__(self, client: Any | None = None) -> None:
        if client is None:
            from openai import OpenAI

            client = OpenAI()
        self.client = client

    def create(self, **kwargs: Any) -> Any:
        return self.client.responses.create(**kwargs)


@dataclass
class _OfflineFunctionCall:
    name: str
    arguments: str
    call_id: str
    type: str = "function_call"


@dataclass
class _OfflineResponse:
    output: list[Any]
    output_text: str = ""


class OfflineDemoProvider:
    """Deterministic provider that plans calls from real preceding tool outputs."""

    def __init__(self, workspace: str | Path):
        self.workspace = Path(workspace).resolve()
        self.round = 0
        self.query = ""
        self.scenario = ""
        self.target_file = ""
        self.keyword = "Python"

    @staticmethod
    def _function(name: str, arguments: dict[str, Any], call_id: str) -> _OfflineFunctionCall:
        return _OfflineFunctionCall(
            name=name,
            arguments=json.dumps(arguments, ensure_ascii=False),
            call_id=call_id,
        )

    @staticmethod
    def _outputs(input_items: Sequence[Any]) -> dict[str, dict[str, Any]]:
        values: dict[str, dict[str, Any]] = {}
        for item in input_items:
            if isinstance(item, dict) and item.get("type") == "function_call_output":
                try:
                    parsed = json.loads(item.get("output", "{}"))
                except json.JSONDecodeError:
                    parsed = {"ok": False}
                values[str(item.get("call_id"))] = parsed
        return values

    def _relative(self, path: str) -> str:
        try:
            return str(Path(path).resolve().relative_to(self.workspace))
        except ValueError:
            return path

    def _choose_scenario(self, query: str) -> None:
        lowered = query.casefold()
        filename_match = re.search(r"([\w.-]+\.(?:pdf|docx|txt))", query, re.IGNORECASE)
        self.target_file = filename_match.group(1) if filename_match else ""
        if "summary" in lowered or "summar" in lowered:
            self.scenario = "summary"
        elif "find" in lowered or "mention" in lowered or "search" in lowered:
            self.scenario = "search"
            for candidate in ("Python", "Kubernetes", "SQL", "security", "React"):
                if candidate.casefold() in lowered:
                    self.keyword = candidate
                    break
        else:
            self.scenario = "read_all"

    @staticmethod
    def _resume_name_and_role(content: str, fallback: str) -> tuple[str, str]:
        lines = [line.strip(" |") for line in content.splitlines() if line.strip()]
        role_words = ("engineer", "analyst", "scientist", "developer", "architect")
        name_index: int | None = None
        for index, line in enumerate(lines):
            if "|" in line or any(word in line.casefold() for word in role_words):
                continue
            if re.fullmatch(r"[A-Z][\w'-]+(?: [A-Z][\w'-]+){1,3}", line):
                name_index = index
                break
        if name_index is None:
            name = Path(fallback).stem.replace("_", " ").title()
            role = "Role not stated"
            return name, role

        name = lines[name_index]
        role = "Role not stated"
        nearby = lines[name_index + 1 :] + list(reversed(lines[:name_index]))
        for line in nearby:
            if "|" not in line and any(word in line.casefold() for word in role_words):
                role = line.title() if line.isupper() else line
                break
        return name, role

    def _build_summary(self, read_result: dict[str, Any]) -> tuple[str, str]:
        metadata = read_result.get("metadata", {})
        source_name = metadata.get("name", self.target_file or "resume")
        content = read_result.get("content", "")
        name, role = self._resume_name_and_role(content, source_name)
        lines = [line.strip() for line in content.splitlines() if line.strip()]

        skill_terms = [
            term
            for term in (
                "Python",
                "SQL",
                "PyTorch",
                "Kubernetes",
                "AWS",
                "Docker",
                "React",
                "Terraform",
            )
            if re.search(rf"\b{re.escape(term)}\b", content, re.IGNORECASE)
        ]
        evidence = [
            line
            for line in lines
            if any(term.casefold() in line.casefold() for term in skill_terms)
        ][:4]
        if not evidence:
            evidence = lines[2:5]

        summary = [
            f"# Resume summary: {name}",
            "",
            f"**Source:** `{source_name}`  ",
            f"**Source SHA-256:** `{metadata.get('sha256', 'not available')}`  ",
            f"**Target role:** {role}",
            "",
            "## Snapshot",
            "",
            f"{name} is presented as a {role.lower()}. This note is limited to facts in the source resume.",
            "",
            "## Skills found",
            "",
            ", ".join(skill_terms) if skill_terms else "No skills were extracted reliably.",
            "",
            "## Evidence from the resume",
            "",
        ]
        summary.extend(f"- {line}" for line in evidence)
        summary.extend(
            [
                "",
                "## Verification note",
                "",
                "The source hash above ties this summary to the exact file that was read.",
                "",
            ]
        )
        output_path = f"summaries/{Path(source_name).stem}_summary.md"
        return output_path, "\n".join(summary)

    def create(self, **kwargs: Any) -> _OfflineResponse:
        input_items: Sequence[Any] = kwargs.get("input", [])
        self.round += 1
        if self.round == 1:
            for item in input_items:
                if isinstance(item, dict) and item.get("role") == "user":
                    self.query = str(item.get("content", ""))
                    break
            self._choose_scenario(self.query)
            if self.scenario == "summary" and self.target_file:
                return _OfflineResponse(
                    [
                        self._function(
                            "read_file", {"filepath": f"resumes/{self.target_file}"}, "demo-read"
                        )
                    ]
                )
            return _OfflineResponse(
                [
                    self._function(
                        "list_files", {"directory": "resumes", "extension": None}, "demo-list"
                    )
                ]
            )

        outputs = self._outputs(input_items)
        if self.scenario in {"read_all", "search"} and self.round == 2:
            listing = outputs.get("demo-list", {})
            if not listing.get("ok"):
                return _OfflineResponse([], "I could not list the resumes directory.")
            files = [
                item
                for item in listing.get("files", [])
                if item.get("extension") in {".pdf", ".txt", ".docx"}
            ]
            calls: list[_OfflineFunctionCall] = []
            for index, item in enumerate(files, start=1):
                filepath = self._relative(item["path"])
                if self.scenario == "read_all":
                    calls.append(
                        self._function("read_file", {"filepath": filepath}, f"demo-read-{index}")
                    )
                else:
                    calls.append(
                        self._function(
                            "search_in_file",
                            {"filepath": filepath, "keyword": self.keyword},
                            f"demo-search-{index}",
                        )
                    )
            return _OfflineResponse(calls)

        if self.scenario == "read_all" and self.round == 3:
            rows: list[str] = []
            warnings = 0
            for call_id, result in sorted(outputs.items()):
                if not call_id.startswith("demo-read-") or not result.get("ok"):
                    continue
                metadata = result.get("metadata", {})
                name, role = self._resume_name_and_role(
                    result.get("content", ""), metadata.get("name", "resume")
                )
                warnings += len(result.get("warnings", []))
                rows.append(
                    f"- {metadata.get('name')}: {name} — {role} ({metadata.get('word_count', 0)} words)"
                )
            answer = f"Read {len(rows)} resume files successfully.\n\n" + "\n".join(rows)
            if warnings:
                answer += f"\n\nParser warnings reported: {warnings}."
            return _OfflineResponse([], answer)

        if self.scenario == "search" and self.round == 3:
            matches: list[str] = []
            searched = 0
            for call_id, result in sorted(outputs.items()):
                if not call_id.startswith("demo-search-") or not result.get("ok"):
                    continue
                searched += 1
                if result.get("match_count", 0) < 1:
                    continue
                first = result.get("matches", [{}])[0]
                location = (first.get("location") or {}).get(
                    "label", f"line {first.get('start_line')}"
                )
                name = result.get("source", {}).get("name", Path(result.get("filepath", "")).name)
                context = " ".join(str(first.get("context", "")).split())
                matches.append(
                    f"- {name} — {result['match_count']} match(es), {location}: “{context}”"
                )
            if matches:
                answer = (
                    f"Found {self.keyword} in {len(matches)} of {searched} resumes.\n\n"
                    + "\n".join(matches)
                )
            else:
                answer = f"Searched {searched} resumes and found no mention of {self.keyword}."
            return _OfflineResponse([], answer)

        if self.scenario == "summary" and self.round == 2:
            source = outputs.get("demo-read", {})
            if not source.get("ok"):
                return _OfflineResponse(
                    [], "I could not read the requested resume, so no summary was written."
                )
            output_path, content = self._build_summary(source)
            return _OfflineResponse(
                [
                    self._function(
                        "write_file",
                        {"filepath": output_path, "content": content},
                        "demo-write",
                    )
                ]
            )

        if self.scenario == "summary" and self.round == 3:
            written = outputs.get("demo-write", {})
            if written.get("ok"):
                metadata = written.get("metadata", {})
                relative = self._relative(metadata.get("path", "summaries/summary.md"))
                return _OfflineResponse(
                    [],
                    f"Created `{relative}` atomically ({metadata.get('size_bytes', 0)} bytes). The summary includes the source filename, source hash, skills, and quoted evidence.",
                )
            return _OfflineResponse([], "The resume was read, but the summary write failed.")

        return _OfflineResponse([], "The offline demonstration reached an unexpected state.")


class TerminalReporter:
    def __init__(self, console: Console | None = None) -> None:
        self.console = console or Console()

    def __call__(self, event: TraceEvent) -> None:
        prefix = f"round {event.round}"
        if event.phase == "tool_call":
            args = json.dumps(event.arguments or {}, ensure_ascii=False)
            self.console.print(
                f"[dim]{prefix}[/dim]  [bold cyan]model → {event.tool}[/bold cyan] [dim]{args}[/dim]"
            )
        elif event.phase == "tool_result":
            result = event.result or {}
            status = "ok" if result.get("ok") else result.get("error", {}).get("code", "error")
            colour = "green" if result.get("ok") else "red"
            replay = " [journal replay]" if event.replayed else ""
            detail = self._detail(result)
            self.console.print(
                f"[dim]{prefix}[/dim]  [{colour}]tool  → {status}{replay}[/{colour}] [dim]{detail}[/dim]"
            )

    @staticmethod
    def _detail(result: dict[str, Any]) -> str:
        if not result.get("ok"):
            return str(result.get("error", {}).get("message", ""))
        if "count" in result:
            return f"{result['count']} files"
        if "match_count" in result:
            return f"{result['match_count']} matches"
        if "status" in result:
            return str(result["status"])
        metadata = result.get("metadata", {})
        if metadata:
            return f"{metadata.get('name', '')}, {metadata.get('word_count', metadata.get('size_bytes', ''))}"
        return ""


def _write_trace(path: Path, events: Sequence[TraceEvent]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        for event in events:
            stream.write(json.dumps(asdict(event), ensure_ascii=False, sort_keys=True) + "\n")


def _positive_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ask an LLM to work with local PDF, TXT, and DOCX resumes through explicit tools."
    )
    parser.add_argument("query", nargs="?", help="Natural-language request")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Workspace boundary (default: project directory)",
    )
    configured_model = os.getenv("OPENAI_MODEL", "").strip() or DEFAULT_MODEL
    parser.add_argument("--model", default=configured_model, help="OpenAI model name")
    parser.add_argument(
        "--offline-demo",
        action="store_true",
        help="Use the fixed offline provider; no API key is used",
    )
    parser.add_argument("--trace-file", type=Path, help="Write redacted JSONL tool events")
    parser.add_argument("--json", action="store_true", help="Print the final run as JSON")
    parser.add_argument("--max-rounds", type=_positive_integer, default=8)
    parser.add_argument("--max-calls", type=_positive_integer, default=24)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)
    console = Console()

    query = args.query
    if not query:
        if not sys.stdin.isatty():
            query = sys.stdin.read().strip()
        else:
            query = console.input("[bold]Request[/bold] › ").strip()
    if not query:
        parser.error("a query is required")

    workspace = args.workspace.expanduser().resolve()
    try:
        registry = ToolRegistry(workspace)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        return 2

    if args.offline_demo:
        provider: ResponsesProvider = OfflineDemoProvider(workspace)
        if not args.json:
            console.print(
                Panel(
                    "Deterministic provider for a key-free demonstration. "
                    "Tool calls, validation, parsing, and writes are real.",
                    title="OFFLINE PROTOCOL DEMO",
                    border_style="yellow",
                )
            )
    else:
        if not os.getenv("OPENAI_API_KEY"):
            console.print(
                "[red]OPENAI_API_KEY is not set.[/red] Add it to the environment or use --offline-demo."
            )
            return 2
        provider = OpenAIResponsesProvider()

    reporter = None if args.json else TerminalReporter(console)
    assistant = FileAssistant(
        provider,
        registry,
        model=args.model,
        max_rounds=args.max_rounds,
        max_calls=args.max_calls,
        event_sink=reporter,
    )
    result = assistant.run(query)

    if args.trace_file:
        _write_trace(args.trace_file, result.events)
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        style = "green" if result.ok else "red"
        title = "ANSWER" if result.ok else "RUN STOPPED"
        console.print(Panel(Text(result.answer), title=title, border_style=style))
        console.print(
            f"[dim]{result.rounds} model round(s) · "
            f"{result.tool_calls} tool call(s) · workspace $WORKSPACE[/dim]"
        )
        if args.trace_file:
            console.print(f"[dim]trace: {args.trace_file}[/dim]")
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "FileAssistant",
    "OfflineDemoProvider",
    "OpenAIResponsesProvider",
    "RunResult",
    "TOOL_DEFINITIONS",
    "ToolRegistry",
    "TraceEvent",
    "WorkspacePolicy",
    "main",
]
