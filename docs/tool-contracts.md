# Tool contracts

`TOOL_DEFINITIONS` contains the four schemas sent to the model. Each schema uses `strict: true`, closes the object properties, and lists every property under `required`. A nullable field represents an optional value, such as `extension: string | null`.

## Shared error shape

```json
{
  "ok": false,
  "error": {
    "code": "stable_machine_code",
    "message": "Short message for a person or model",
    "filepath": "optional path",
    "details": {
      "optional": "bounded diagnostic values"
    }
  }
}
```

Tool errors omit Python stack traces. The tool boundary converts an unexpected exception to a message and a bounded reason.

## `read_file(filepath: str) -> dict`

Accepted extensions: `.txt`, `.pdf`, `.docx`, compared case-insensitively.

Success example:

```json
{
  "ok": true,
  "content": "Priya Shah\nMachine Learning Engineer\n...",
  "metadata": {
    "name": "priya_shah_ml_engineer.docx",
    "path": "/resolved/workspace/resumes/priya_shah_ml_engineer.docx",
    "extension": ".docx",
    "size_bytes": 38998,
    "modified_at": "2026-08-15T09:00:00Z",
    "is_symlink": false,
    "sha256": "db87eeda...",
    "extractor": "python-docx",
    "paragraph_count": 18,
    "table_count": 0,
    "segment_count": 20,
    "character_count": 1083,
    "word_count": 138
  },
  "segments": [
    {
      "kind": "paragraph",
      "index": 6,
      "label": "paragraph 6",
      "style": "Normal",
      "text": "Machine learning engineer ... Python ..."
    }
  ],
  "warnings": []
}
```

Format-specific metadata:

| Format | Extra fields |
|---|---|
| TXT | `encoding` |
| PDF | `page_count`, `blank_page_count` |
| DOCX | `paragraph_count`, `table_count`, `segment_count` |

Representative errors: `not_found`, `not_a_file`, `unsupported_format`, `file_too_large`, `format_mismatch`, `binary_text_file`, `encoding_error`, `encrypted_document`, `document_too_long`, `corrupt_document`, `unsafe_document`, `permission_denied`, `io_error`.

## `list_files(directory: str, extension: str = None) -> list`

Direct Python success example:

```json
[
  {
    "name": "lucas_meyer_data_engineer.pdf",
    "path": "/resolved/workspace/resumes/lucas_meyer_data_engineer.pdf",
    "extension": ".pdf",
    "size_bytes": 2885,
    "modified_at": "2026-08-15T09:00:00Z",
    "is_symlink": false,
    "readable": true
  }
]
```

The extension may be passed as `pdf` or `.pdf`. Directories are omitted. Sorting uses a case-folded name and the original name as a tie-breaker.

A direct Python listing keeps symlink entries and reads their metadata from the link. `path` is the lexical link path, `size_bytes` and `modified_at` come from `lstat`, and `readable` is `null`. Building this metadata does not resolve the target.

The assistant checks every listed entry against its workspace policy. Outside, broken, directory-targeting, and concurrently changed links are omitted with a generic warning.

The assignment requires a list return value. An invalid directory therefore raises `FileToolError`, which the assistant registry converts to this provider result:

```json
{
  "ok": false,
  "error": {
    "code": "not_found",
    "message": "Directory does not exist"
  }
}
```

On success the assistant wraps the list:

```json
{"ok": true, "count": 7, "files": []}
```

## `write_file(filepath: str, content: str) -> dict`

Success example:

```json
{
  "ok": true,
  "status": "created",
  "metadata": {
    "name": "priya_shah_ml_engineer_summary.md",
    "path": "/resolved/workspace/summaries/priya_shah_ml_engineer_summary.md",
    "extension": ".md",
    "size_bytes": 945,
    "modified_at": "2026-08-15T07:17:47Z",
    "is_symlink": false,
    "sha256": "0692cefb...",
    "encoding": "utf-8",
    "character_count": 945
  }
}
```

Write sequence:

1. validate path and content type;
2. create parent directories;
3. create a temporary file in the same directory;
4. write UTF-8 and `fsync` the file;
5. replace the destination atomically;
6. attempt a directory `fsync`;
7. return metadata from the final path.

Calls made through the assistant must write under `summaries/` and use `.md`, `.txt`, or `.json`. Direct Python calls to `write_file()` use the path supplied by the caller.

Representative errors: `invalid_argument`, `not_a_file`, `permission_denied`, `io_error`, `write_outside_allowed_area`, `write_format_not_allowed`.

## `search_in_file(filepath: str, keyword: str) -> dict`

Success example:

```json
{
  "ok": true,
  "keyword": "Python",
  "filepath": "/resolved/workspace/resumes/daniel_kim_platform_engineer.pdf",
  "match_count": 2,
  "returned_match_count": 2,
  "truncated": false,
  "matches": [
    {
      "match_number": 1,
      "matched_text": "Python",
      "start_offset": 528,
      "end_offset": 534,
      "start_line": 15,
      "end_line": 15,
      "context_start_offset": 408,
      "context_end_offset": 654,
      "context_start_line": 13,
      "context_end_line": 17,
      "context": "…Created Go controllers for namespace policy and Python checks for deployment manifests.…",
      "location": {
        "kind": "page",
        "index": 1,
        "label": "page 1"
      }
    }
  ],
  "source": {
    "name": "daniel_kim_platform_engineer.pdf",
    "extension": ".pdf",
    "sha256": "7fa7c074..."
  },
  "warnings": []
}
```

The keyword is escaped before regular-expression compilation, which makes the search literal. Empty keywords and keywords longer than 256 characters return `invalid_keyword`.

The search counts occurrences as it runs and stores at most 100 match records. Each context contains up to 120 characters before and after the match, with an ellipsis where text was clipped.

Parser and file failures pass through from `read_file()`.

## Assistant errors

The assistant returns these codes while handling tool calls:

| Code | Meaning |
|---|---|
| `unknown_tool` | Name is not in the four-tool allow-list |
| `invalid_tool_arguments` | JSON object fails the registered schema |
| `malformed_arguments` | Provider arguments are not valid JSON object text |
| `path_outside_workspace` | Resolved path escapes the root |
| `call_id_conflict` | Same call ID arrived with different name/arguments |
| `tool_output_too_large` | Serialized result exceeds the context limit |
| `tool_batch_limit` | One provider turn requested too many calls |
| `tool_call_limit` | A whole requested batch exceeds the remaining run-wide call budget; none of that batch executes |
| `round_limit` | No synthesis round remains; a final-round tool batch is rejected before execution |
| `provider_error` | Provider request raised an exception |
| `empty_model_response` | Provider returned neither calls nor answer text |
