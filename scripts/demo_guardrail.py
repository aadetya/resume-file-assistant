"""Print the workspace error used at the end of the demo recording."""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from llm_file_assistant import ToolRegistry  # noqa: E402


def main() -> int:
    result = ToolRegistry(PROJECT_ROOT).dispatch(
        "read_file",
        {"filepath": "../outside.txt"},
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    error = result.get("error", {})
    return 0 if error.get("code") == "path_outside_workspace" else 1


if __name__ == "__main__":
    raise SystemExit(main())
