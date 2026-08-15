"""Check the tool routes saved during the live screen recording."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Sequence
from pathlib import Path


def _portable_value(value: object, workspace: Path) -> object:
    if isinstance(value, dict):
        return {key: _portable_value(item, workspace) for key, item in value.items()}
    if isinstance(value, list):
        return [_portable_value(item, workspace) for item in value]
    if isinstance(value, str):
        return value.replace(str(workspace.resolve()), "$WORKSPACE")
    return value


def copy_portable_trace(source: Path, destination: Path, workspace: Path) -> None:
    """Copy a JSONL trace after replacing its workspace prefix."""

    rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()]
    portable = [_portable_value(row, workspace) for row in rows]
    text = "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in portable
    )
    destination.write_text(text, encoding="utf-8")


def _load_trace(path: Path) -> list[dict[str, object]]:
    try:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read live trace {path.name}: {exc}") from exc
    if not rows or not all(isinstance(row, dict) for row in rows):
        raise RuntimeError(f"Live trace {path.name} is empty or malformed")
    expected = list(range(1, len(rows) + 1))
    actual = [row.get("sequence") for row in rows]
    if actual != expected:
        raise RuntimeError(f"Live trace {path.name} has a non-contiguous sequence")
    return rows


def _trace_events(
    rows: Sequence[dict[str, object]], phase: str, tool: str | None = None
) -> list[dict[str, object]]:
    return [
        row
        for row in rows
        if row.get("phase") == phase and (tool is None or row.get("tool") == tool)
    ]


def _require_successful_pairs(
    rows: Sequence[dict[str, object]], expected_tools: Sequence[str], trace_name: str
) -> list[dict[str, object]]:
    calls = _trace_events(rows, "tool_call")
    results = _trace_events(rows, "tool_result")
    call_tools = [str(row.get("tool")) for row in calls]
    result_tools = [str(row.get("tool")) for row in results]
    if call_tools != list(expected_tools) or result_tools != list(expected_tools):
        raise RuntimeError(
            f"{trace_name} tool route was {call_tools}; expected {list(expected_tools)}"
        )
    if [row.get("call_id") for row in calls] != [row.get("call_id") for row in results]:
        raise RuntimeError(f"{trace_name} call IDs do not pair with its results")
    for row in results:
        result = row.get("result")
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise RuntimeError(f"{trace_name} contains a failed tool result")
    return results


def validate_live_run(workspace: Path) -> dict[Path, str]:
    """Check the read, search, and summary routes from the live recording."""

    trace_paths = {
        "read": Path("demo/live_read_trace.jsonl"),
        "search": Path("demo/live_search_trace.jsonl"),
        "summary": Path("demo/live_summary_trace.jsonl"),
    }
    summary_path = workspace / "summaries/priya_live_demo.md"
    required = [workspace / relative for relative in trace_paths.values()] + [summary_path]
    missing = [str(path.relative_to(workspace)) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError(f"The live session did not produce: {', '.join(missing)}")

    summary_text = summary_path.read_text(encoding="utf-8").strip()
    source_path = workspace / "resumes/priya_shah_ml_engineer.docx"
    source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
    if not summary_text:
        raise RuntimeError("The live summary is empty")
    if source_path.name not in summary_text or source_hash not in summary_text:
        raise RuntimeError("The live summary does not identify its source filename and hash")

    read_rows = _load_trace(workspace / trace_paths["read"])
    read_results = _require_successful_pairs(
        read_rows,
        ["list_files", *(["read_file"] * 7)],
        "Read trace",
    )
    listing = read_results[0].get("result")
    if not isinstance(listing, dict) or listing.get("count") != 7:
        raise RuntimeError("Read trace did not list seven resumes")

    search_rows = _load_trace(workspace / trace_paths["search"])
    search_results = _require_successful_pairs(
        search_rows,
        ["list_files", *(["search_in_file"] * 7)],
        "Search trace",
    )
    search_listing = search_results[0].get("result")
    if not isinstance(search_listing, dict) or search_listing.get("count") != 7:
        raise RuntimeError("Search trace did not list seven resumes")
    positive = 0
    for event in search_results[1:]:
        result = event.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("match_count"), int):
            raise RuntimeError("Search trace is missing a match count")
        if int(result["match_count"]) > 0:
            positive += 1
    if positive != 5:
        raise RuntimeError(f"Search trace found matches in {positive} resumes; expected 5")

    summary_rows = _load_trace(workspace / trace_paths["summary"])
    summary_results = _require_successful_pairs(
        summary_rows,
        ["read_file", "write_file"],
        "Summary trace",
    )
    write_result = summary_results[1].get("result")
    if not isinstance(write_result, dict) or write_result.get("status") != "created":
        raise RuntimeError("Summary trace did not create a new file")

    portable: dict[Path, str] = {}
    root = str(workspace.resolve())
    for relative in trace_paths.values():
        rows = _load_trace(workspace / relative)
        portable_rows = [_portable_value(row, workspace) for row in rows]
        text = "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
            for row in portable_rows
        )
        if root in text:
            raise RuntimeError(f"The workspace path remained in {relative}")
        portable[relative] = text
    return portable


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", nargs="?", type=Path, default=Path.cwd())
    args = parser.parse_args()
    validated = validate_live_run(args.workspace.resolve())
    for path in sorted(validated):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
