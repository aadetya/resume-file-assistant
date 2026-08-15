# Architecture

The model chooses from four file operations. Python validates each request, runs the function, and returns the result under the model's call ID.

The project has two main modules:

- `fs_tools.py` contains the file operations and has no model or network dependency.
- `llm_file_assistant.py` contains the OpenAI connection, tool schemas, call loop, workspace rules, and command-line interface.

The file functions and model-call loop can be tested independently. File access rules still apply when a provider returns malformed JSON or an unknown tool name.

## Components

```mermaid
flowchart LR
    Q["CLI query"] --> P{"Provider"}
    P -->|live| O["OpenAI Responses API"]
    P -->|offline| D["Deterministic demonstration provider"]
    O --> L["FileAssistant loop"]
    D --> L
    L --> V["JSON Schema validation"]
    V --> W["Workspace and write policy"]
    W --> J["Call-ID journal"]
    J --> R["ToolRegistry allow-list"]
    R --> F["fs_tools.py"]
    F --> T["TXT decoder"]
    F --> PDF["PDF page extractor"]
    F --> DOCX["DOCX ordered block extractor"]
    F --> A["Atomic writer"]
    F --> S["Literal contextual search"]
    F --> L
    L --> X["Redacted JSONL trace"]
    L --> P
    P --> Z["Final answer"]
```

### `fs_tools.py`

This module validates documents, extracts text, and calculates metadata and hashes. It also lists files, writes files, and searches extracted text. The four public function signatures match Part A of the assignment and can be imported directly.

### `ToolRegistry`

The registry maps four tool names to the four file functions. It handles a call in this order:

1. check the name against the allow-list;
2. validate the arguments against the schema sent to the provider;
3. resolve file paths against the workspace;
4. apply the write restrictions;
5. run the function and convert typed failures to JSON.

`list_files()` returns a list when called directly. The registry wraps that list as `{ok, count, files}` before sending it to the model.

### `WorkspacePolicy`

`Path.resolve(strict=False)` resolves existing symlinks and new write targets. `relative_to(root)` then checks that the resolved path stays inside the workspace. This also checks paths that pass through an in-workspace symlink, such as `resumes/link/../../outside.txt`.

Write targets must resolve under `summaries/` and end in `.md`, `.txt`, or `.json`.

### `FileAssistant`

`FileAssistant` runs the multi-turn tool protocol:

```text
input = [user query]
repeat up to max_rounds:
    response = provider.create(input, instructions, tools)
    append every response output item to input
    if there are no function calls: return response.output_text
    reject a batch that exceeds the per-round tool limit
    reject the entire batch if it exceeds the remaining run limit
    reject calls in the last round because no answer round remains
    for every function call:
        parse the JSON arguments
        check the call-ID journal
        validate and run a new call
        append function_call_output with the same call_id
return a round-limit error
```

Every call in an accepted response runs before the next provider request. All results are returned together.

The assistant checks the complete batch before dispatch. An over-limit batch does not run any file functions.

### Providers

`OpenAIResponsesProvider` passes requests to `client.responses.create`.

`OfflineDemoProvider` uses the same `create(**kwargs)` interface for the three assignment examples. Its call choices are fixed, and each choice uses the result from the preceding tool call. It is used in tests and runs without an API key.

## Search query sequence

```mermaid
sequenceDiagram
    autonumber
    participant User
    participant Provider
    participant Loop
    participant Registry
    participant Files

    User->>Loop: Find resumes mentioning Python
    Loop->>Provider: Query and four tool schemas
    Provider-->>Loop: list_files(resumes, null), call_id=list-1
    Loop->>Registry: Dispatch list-1
    Registry->>Files: list_files()
    Files-->>Registry: Seven metadata records
    Registry-->>Loop: {ok:true,count:7,files:[...]}
    Loop->>Provider: function_call_output(list-1)
    Provider-->>Loop: Seven search_in_file calls
    par Per resume
        Loop->>Registry: Validate and dispatch
        Registry->>Files: Extract and search
        Files-->>Loop: Count, context, and location
    end
    Loop->>Provider: Seven function_call_output items
    Provider-->>Loop: Final answer
    Loop-->>User: Five of seven resumes match
```

## Data passed between components

The program uses these data shapes:

1. file-tool results documented in `tool-contracts.md`;
2. provider function calls with `type`, `name`, JSON `arguments`, and `call_id`;
3. provider continuations with `type=function_call_output`, the same `call_id`, and a serialized tool result;
4. smaller trace records containing arguments, result summaries, counts, hashes, warnings, and short previews.

Trace records omit complete resume bodies and replace the absolute workspace path with `$WORKSPACE`.

## Source locations

Extraction returns joined `content` and ordered `segments`:

- TXT: one document segment;
- PDF: one segment per page;
- DOCX: header, footer, paragraph, and table-row segments with indices.

Search runs over the joined text and maps each match offset back to its segment. The returned match includes readable context and its original page or Word block.

## Errors

Expected file and parser failures return structured values:

```json
{
  "ok": false,
  "error": {
    "code": "format_mismatch",
    "message": "File extension is .pdf but the PDF signature is missing",
    "filepath": "resumes/renamed.pdf"
  }
}
```

Provider and run-limit failures return a `RunResult` with `ok=false`, an error code, completed round count, tool-call count, and the events recorded before the run stopped.

## Direct Responses API loop

The direct Responses API loop in `FileAssistant.run()` handles the request, call ID, argument validation, tool result, and next provider turn.
