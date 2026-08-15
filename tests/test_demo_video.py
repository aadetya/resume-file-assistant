from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import validate_demo_traces


def _write_trace(path: Path, tools: list[str], results: list[dict[str, object]]) -> None:
    rows: list[dict[str, object]] = []
    sequence = 0
    for index, (tool, result) in enumerate(zip(tools, results, strict=True), start=1):
        call_id = f"call-{index}"
        sequence += 1
        rows.append(
            {
                "sequence": sequence,
                "phase": "tool_call",
                "tool": tool,
                "call_id": call_id,
                "arguments": {},
            }
        )
        sequence += 1
        rows.append(
            {
                "sequence": sequence,
                "phase": "tool_result",
                "tool": tool,
                "call_id": call_id,
                "result": result,
            }
        )
    sequence += 1
    rows.append({"sequence": sequence, "phase": "assistant_answer"})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )


def _write_valid_live_bundle(workspace: Path) -> None:
    source = workspace / "resumes/priya_shah_ml_engineer.docx"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"fixture resume bytes")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    summary = workspace / "summaries/priya_live_demo.md"
    summary.parent.mkdir(parents=True)
    summary.write_text(
        f"# Summary\n\nSource: {source.name}\n\nSHA-256: {source_hash}\n",
        encoding="utf-8",
    )

    read_results: list[dict[str, object]] = [{"ok": True, "count": 7}]
    read_results.extend({"ok": True} for _ in range(7))
    _write_trace(
        workspace / "demo/live_read_trace.jsonl",
        ["list_files", *(["read_file"] * 7)],
        read_results,
    )
    _write_trace(
        workspace / "demo/live_search_trace.jsonl",
        ["list_files", *(["search_in_file"] * 7)],
        [
            {"ok": True, "count": 7},
            *[
                {"ok": True, "match_count": count, "path": str(workspace / "resumes")}
                for count in (1, 2, 1, 0, 3, 1, 0)
            ],
        ],
    )
    _write_trace(
        workspace / "demo/live_summary_trace.jsonl",
        ["read_file", "write_file"],
        [{"ok": True}, {"ok": True, "status": "created"}],
    )


def test_demo_guardrail_script_prints_workspace_error() -> None:
    completed = subprocess.run(
        [sys.executable, "scripts/demo_guardrail.py"],
        check=True,
        capture_output=True,
        text=True,
    )
    result = json.loads(completed.stdout)

    assert result["ok"] is False
    assert result["error"]["code"] == "path_outside_workspace"


def test_portable_trace_replaces_workspace_path(tmp_path: Path) -> None:
    workspace = tmp_path / "recording"
    source = tmp_path / "source.jsonl"
    destination = tmp_path / "copied.jsonl"
    source.write_text(
        json.dumps(
            {
                "arguments": {"filepath": str(workspace / "resumes/sample.pdf")},
                "result": {"path": str(workspace)},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    validate_demo_traces.copy_portable_trace(source, destination, workspace)

    copied = json.loads(destination.read_text(encoding="utf-8"))
    assert copied["arguments"]["filepath"] == "$WORKSPACE/resumes/sample.pdf"
    assert copied["result"]["path"] == "$WORKSPACE"
    assert str(tmp_path) not in destination.read_text(encoding="utf-8")


def test_live_run_gate_accepts_complete_assignment_route(tmp_path: Path) -> None:
    workspace = tmp_path / "valid"
    _write_valid_live_bundle(workspace)

    portable = validate_demo_traces.validate_live_run(workspace)

    assert set(portable) == {
        Path("demo/live_read_trace.jsonl"),
        Path("demo/live_search_trace.jsonl"),
        Path("demo/live_summary_trace.jsonl"),
    }
    joined = "".join(portable.values())
    assert str(workspace) not in joined
    assert "$WORKSPACE/resumes" in joined


def test_live_run_gate_rejects_search_without_search_calls(tmp_path: Path) -> None:
    workspace = tmp_path / "recording"
    _write_valid_live_bundle(workspace)
    _write_trace(
        workspace / "demo/live_search_trace.jsonl",
        ["list_files"],
        [{"ok": True, "count": 7}],
    )

    with pytest.raises(RuntimeError, match="Search trace tool route"):
        validate_demo_traces.validate_live_run(workspace)


def test_live_run_gate_rejects_sequence_gap(tmp_path: Path) -> None:
    workspace = tmp_path / "recording"
    _write_valid_live_bundle(workspace)
    trace = workspace / "demo/live_read_trace.jsonl"
    rows = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
    rows[1]["sequence"] = 99
    trace.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    with pytest.raises(RuntimeError, match="non-contiguous"):
        validate_demo_traces.validate_live_run(workspace)


def test_live_run_gate_rejects_summary_without_source_hash(tmp_path: Path) -> None:
    workspace = tmp_path / "recording"
    _write_valid_live_bundle(workspace)
    (workspace / "summaries/priya_live_demo.md").write_text(
        "# Summary\nMissing source information\n",
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="source filename and hash"):
        validate_demo_traces.validate_live_run(workspace)


def test_live_run_gate_requires_five_positive_searches(tmp_path: Path) -> None:
    workspace = tmp_path / "recording"
    _write_valid_live_bundle(workspace)
    results: list[dict[str, object]] = [{"ok": True, "count": 7}]
    results.extend(
        {"ok": True, "match_count": count} for count in (1, 1, 1, 1, 0, 0, 0)
    )
    _write_trace(
        workspace / "demo/live_search_trace.jsonl",
        ["list_files", *(["search_in_file"] * 7)],
        results,
    )

    with pytest.raises(RuntimeError, match="matches in 4 resumes"):
        validate_demo_traces.validate_live_run(workspace)


def test_live_run_gate_requires_created_summary(tmp_path: Path) -> None:
    workspace = tmp_path / "recording"
    _write_valid_live_bundle(workspace)
    _write_trace(
        workspace / "demo/live_summary_trace.jsonl",
        ["read_file", "write_file"],
        [{"ok": True}, {"ok": True, "status": "overwritten"}],
    )

    with pytest.raises(RuntimeError, match="did not create"):
        validate_demo_traces.validate_live_run(workspace)


def test_live_run_gate_rejects_failed_tool_result(tmp_path: Path) -> None:
    workspace = tmp_path / "recording"
    _write_valid_live_bundle(workspace)
    trace = workspace / "demo/live_read_trace.jsonl"
    rows = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
    rows[3]["result"] = {"ok": False}
    trace.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    with pytest.raises(RuntimeError, match="failed tool result"):
        validate_demo_traces.validate_live_run(workspace)


def test_submitted_video_properties() -> None:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        pytest.skip("ffprobe is not installed")
    video = Path("demo/resume_file_assistant_demo.mp4")
    completed = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(video),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    metadata = json.loads(completed.stdout)
    video_streams = [
        stream for stream in metadata["streams"] if stream["codec_type"] == "video"
    ]
    audio_streams = [
        stream for stream in metadata["streams"] if stream["codec_type"] == "audio"
    ]

    assert 472 <= float(metadata["format"]["duration"]) <= 474
    assert len(video_streams) == 1
    assert audio_streams == []
    assert video_streams[0]["codec_name"] == "h264"
    assert video_streams[0]["width"] == 1920
    assert video_streams[0]["height"] == 1112
    assert video_streams[0]["pix_fmt"] == "yuv420p"
    assert video_streams[0]["r_frame_rate"] == "30/1"


def test_documented_video_hash_matches_file() -> None:
    video = Path("demo/resume_file_assistant_demo.mp4")
    digest = hashlib.sha256(video.read_bytes()).hexdigest()

    assert digest in Path("README.md").read_text(encoding="utf-8")
