"""Print compact demonstrations of the public file-tool responses."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fs_tools import list_files, read_file, search_in_file, write_file  # noqa: E402


def _print(value: object) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def _short_hash(value: object) -> object:
    if isinstance(value, str) and len(value) == 64:
        return f"{value[:16]}…{value[-8:]}"
    return value


def show_listing(extension: str | None) -> None:
    files = list_files("resumes", extension)
    _print(
        {
            "count": len(files),
            "extension_filter": extension,
            "files": [
                {
                    "name": item["name"],
                    "size_bytes": item["size_bytes"],
                    "modified_at": item["modified_at"],
                }
                for item in files
            ],
        }
    )


def show_read(filepath: str) -> None:
    result = read_file(filepath)
    if not result.get("ok"):
        _print(result)
        return

    metadata = result["metadata"]
    content = str(result["content"])
    structure_keys = (
        "encoding",
        "page_count",
        "blank_page_count",
        "paragraph_count",
        "table_count",
        "segment_count",
    )
    first_segment: dict[str, Any] = result["segments"][0]
    _print(
        {
            "ok": True,
            "file": filepath,
            "extractor": metadata["extractor"],
            "size_bytes": metadata["size_bytes"],
            "word_count": metadata["word_count"],
            "sha256": _short_hash(metadata["sha256"]),
            "structure": {
                key: metadata[key] for key in structure_keys if key in metadata
            },
            "first_location": {
                key: first_segment[key] for key in ("kind", "index", "label")
            },
            "content_preview": " ".join(content.split())[:150] + "…",
        }
    )


def show_search(filepath: str, keyword: str) -> None:
    result = search_in_file(filepath, keyword)
    if not result.get("ok"):
        _print(result)
        return

    _print(
        {
            "ok": True,
            "file": filepath,
            "keyword_supplied": keyword,
            "match_count": result["match_count"],
            "matches": [
                {
                    "matched_text": match["matched_text"],
                    "start_line": match["start_line"],
                    "location": match["location"],
                    "context": " ".join(str(match["context"]).split())[:170] + "…",
                }
                for match in result["matches"]
            ],
        }
    )


def show_write_cycle(filepath: str) -> None:
    path = Path(filepath)
    if path.exists():
        path.unlink()
    first = write_file(filepath, "Created by the direct write_file demonstration.\n")
    second = write_file(filepath, "Updated by the second write_file call.\n")
    _print(
        {
            "parent_created": path.parent.is_dir(),
            "first_call": {
                "ok": first["ok"],
                "status": first["status"],
                "size_bytes": first["metadata"]["size_bytes"],
            },
            "second_call": {
                "ok": second["ok"],
                "status": second["status"],
                "size_bytes": second["metadata"]["size_bytes"],
            },
            "file": filepath,
        }
    )


def show_missing(filepath: str) -> None:
    _print(read_file(filepath))


def show_trace(filepath: str) -> None:
    rows = [
        json.loads(line)
        for line in Path(filepath).read_text(encoding="utf-8").splitlines()
    ]
    display_rows: list[dict[str, object]] = []
    for row in rows:
        phase = row.get("phase")
        if phase not in {"tool_call", "tool_result", "assistant_answer"}:
            continue
        item: dict[str, object] = {
            "sequence": row.get("sequence"),
            "round": row.get("round"),
            "phase": phase,
        }
        if row.get("tool") is not None:
            item["tool"] = row["tool"]
        if row.get("call_id") is not None:
            item["call_id"] = row["call_id"]
        result = row.get("result")
        if phase == "tool_result" and isinstance(result, dict):
            item["ok"] = result.get("ok")
            if result.get("status") is not None:
                item["status"] = result["status"]
        display_rows.append(item)
    _print(display_rows)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list")
    list_parser.add_argument("extension", nargs="?", default=None)

    read_parser = subparsers.add_parser("read")
    read_parser.add_argument("filepath")

    search_parser = subparsers.add_parser("search")
    search_parser.add_argument("filepath")
    search_parser.add_argument("keyword")

    write_parser = subparsers.add_parser("write-cycle")
    write_parser.add_argument("filepath")

    missing_parser = subparsers.add_parser("missing")
    missing_parser.add_argument("filepath")

    trace_parser = subparsers.add_parser("trace")
    trace_parser.add_argument("filepath")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "list":
        show_listing(args.extension)
    elif args.command == "read":
        show_read(args.filepath)
    elif args.command == "search":
        show_search(args.filepath, args.keyword)
    elif args.command == "write-cycle":
        show_write_cycle(args.filepath)
    elif args.command == "missing":
        show_missing(args.filepath)
    elif args.command == "trace":
        show_trace(args.filepath)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
