# Resume File Assistant

Resume File Assistant connects the OpenAI Responses API to four Python file tools:

- `read_file()` extracts text from PDF, TXT, and DOCX files;
- `list_files()` returns files and their metadata;
- `write_file()` creates UTF-8 text files;
- `search_in_file()` finds case-insensitive keyword matches and returns nearby text.

`llm_file_assistant.py` sends these tool definitions to the OpenAI Responses API. When the model requests a tool, the program validates the arguments, runs the matching Python function, and returns the result using the same call ID.

The model then uses the result in its next response or requests another tool.

The file operations remain in `fs_tools.py`, where they run without an API connection. The assistant applies path restrictions, schema validation, call limits, and retry handling before it calls those functions.

## Requirements

| Assignment item | Where it is implemented |
|---|---|
| Read PDF, TXT, and DOCX resumes | `read_file()` in `fs_tools.py` |
| Return text and metadata | Format extractors and `_base_metadata()` |
| List files with an extension filter | `list_files()` |
| Write files and create parent folders | `write_file()` |
| Search without case sensitivity and return context | `search_in_file()` |
| Let an LLM choose and call tools | `TOOL_DEFINITIONS` and `FileAssistant.run()` |
| Handle the three example queries | Live provider and offline demonstration provider |
| Include 5–10 sample resumes | Seven files in `resumes/` |
| Document and test the work | `README.md`, `docs/`, and `tests/` |
| Supply a demonstration video | `demo/resume_file_assistant_demo.mp4` |

## Setup

Python 3.11 or newer is required.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
```

### Run with OpenAI

Copy the environment template:

```bash
cp .env.example .env
```

Add an API key and a model name to `.env`:

```dotenv
OPENAI_API_KEY=your_key_here
OPENAI_MODEL=gpt-5.4-mini
```

Run a query:

```bash
python llm_file_assistant.py "Find resumes mentioning Python experience"
```

The model name stays configurable because model access depends on the OpenAI account. The request format follows the [OpenAI function-calling guide](https://developers.openai.com/api/docs/guides/function-calling): tools use the flat function shape, and tool results return as `function_call_output` items.

### Run without an API key

The offline option covers the three assignment examples with fixed tool-call decisions. Offline calls pass through the same schemas, registry, parsers, path checks, and file functions.

```bash
python llm_file_assistant.py --offline-demo \
  "Read all resumes in the resumes folder"

python llm_file_assistant.py --offline-demo \
  "Find resumes mentioning Python experience"

python llm_file_assistant.py --offline-demo \
  "Create a summary file for priya_shah_ml_engineer.docx"
```

Save a redacted JSONL trace with `--trace-file`:

```bash
python llm_file_assistant.py --offline-demo \
  --trace-file demo/my_run.jsonl \
  "Find resumes mentioning Python experience"
```

## How a query runs

```mermaid
sequenceDiagram
    participant U as User
    participant M as OpenAI model
    participant A as FileAssistant
    participant R as ToolRegistry
    participant F as fs_tools.py

    U->>A: Find resumes mentioning Python
    A->>M: Query and four tool schemas
    M-->>A: list_files call with call_id
    A->>R: Validate tool name, JSON, and path
    R->>F: list_files(resumes, null)
    F-->>R: Seven file records
    R-->>A: Structured result
    A->>M: function_call_output with the same call_id
    M-->>A: Seven search_in_file calls
    A->>R: Validate and run every call
    R->>F: Search each resume
    F-->>A: Counts, context, and source locations
    A->>M: Seven function_call_output items
    M-->>A: Final answer
    A-->>U: Five matching resumes
```

The assistant handles every call returned in one model response before sending the results back. One round can list the folder, and the next can search each returned file.

A run ends when the model returns text, a round or tool-call limit is reached, or the provider raises an error.

The application validates tool arguments with JSON Schema before dispatch. JSON Schema rejects malformed JSON, unexpected properties, unknown tool names, and invalid path requests before any file function runs.

## File tools

The required module-level signatures are available directly:

```python
from fs_tools import list_files, read_file, search_in_file, write_file

files = list_files("resumes", ".pdf")
resume = read_file("resumes/lucas_meyer_data_engineer.pdf")
matches = search_in_file("resumes/lucas_meyer_data_engineer.pdf", "Python")
saved = write_file("summaries/lucas.md", "# Summary\n...")
```

| Tool | Successful result | Error handling |
|---|---|---|
| `read_file(filepath)` | `ok`, extracted `content`, `metadata`, `segments`, and `warnings` | Returns a stable error code and message |
| `list_files(directory, extension=None)` | A name-sorted list of metadata dictionaries | Raises `FileToolError`; the registry turns it into JSON |
| `write_file(filepath, content)` | `status` is `created` or `overwritten`, with output metadata | Returns a structured error |
| `search_in_file(filepath, keyword)` | Counts, context, offsets, line spans, and a source location | Returns parser or search errors in the same shape |

The full field definitions and examples are in [`docs/tool-contracts.md`](docs/tool-contracts.md).

## Document parsing

### TXT

- The parser tries UTF-8 first.
- `charset-normalizer` detects other text encodings.
- A NUL byte in the first 8 KiB returns a binary-file error.
- Line endings are normalized so search offsets remain stable.

### PDF

- The first bytes must match the `%PDF-` signature.
- An encrypted file is accepted only if an empty password opens it.
- The parser limits the number of pages.
- Text is extracted one page at a time and stored as page segments.
- Blank and image-only pages produce warnings.

### DOCX

- The file must be a valid ZIP package containing Word content types and `word/document.xml`.
- Entry count, uncompressed size, and compression ratio are checked before parsing.
- Paragraphs and table rows keep their order from the document body.
- Headers and footers are included.
- Search results retain locations such as `paragraph 6` and `table 1, row 2`.

Successful reads include file size, UTC modification time, SHA-256, character count, word count, parser name, and format-specific counts. A summary can store the hash to identify the exact source file it used.

## Search results

Search terms are literal and case-insensitive. For example, `C++` searches for those three characters. The result reports the total match count and keeps up to 100 match records.

A PDF match has this shape:

```json
{
  "matched_text": "Python",
  "start_line": 15,
  "context": "Created Go controllers ... and Python checks ...",
  "location": {
    "kind": "page",
    "index": 1,
    "label": "page 1"
  }
}
```

Extraction records the original page or DOCX block for each text segment. Search uses those segments to attach a source location to each match.

## File access rules used by the assistant

The four functions can be imported as regular Python utilities. Calls made through the assistant have these additional rules:

- read, list, and search paths must resolve inside `--workspace`;
- existing symlinks are resolved before the workspace check;
- a listing records a link without following it, then removes links that do not resolve to a safe workspace file;
- writes must stay under `summaries/`;
- write targets must use `.md`, `.txt`, or `.json`;
- only the four registered tool names can run;
- JSON Schema rejects unknown arguments;
- traces store a write length, hash, and short preview instead of the full body;
- traces replace the absolute workspace path with `$WORKSPACE/...`.

The assistant applies these checks to every model-selected file operation. A direct call to `write_file()` uses any path allowed by the operating system.

## Retries and duplicate calls

The provider assigns a `call_id` to each function call. The assistant records:

```text
call_id -> hash(tool name + canonical arguments) -> serialized result
```

When the same call ID arrives with the same arguments, the assistant returns the recorded result and skips the function call.

Reusing the ID with different arguments returns `call_id_conflict`. The journal prevents duplicate writes during one process.

## Sample resumes

All names, companies, contact details, and metrics are fictional. Email addresses use the reserved `.test` domain.

| File | Format | Search terms included | Contains Python? |
|---|---|---|---|
| `amina_yusuf_backend.txt` | TXT | FastAPI, Kafka, observability | Yes |
| `lucas_meyer_data_engineer.pdf` | PDF | Spark, dbt, Snowflake | Yes |
| `priya_shah_ml_engineer.docx` | DOCX | PyTorch, MLflow, Kubernetes | Yes |
| `sofia_alvarez_product_analyst.txt` | TXT | SQL, Tableau, experiments | No |
| `daniel_kim_platform_engineer.pdf` | PDF | Go, Terraform, Kubernetes | Yes |
| `noor_hassan_security_engineer.docx` | DOCX | Splunk, threat modeling | Yes |
| `emma_wilson_frontend.txt` | TXT | React, TypeScript, accessibility | No |

Five of the seven resumes contain `Python`, which gives the search example a fixed expected result. [`docs/sample-manifest.json`](docs/sample-manifest.json) records the hashes and expected fields.

Regenerate the files with:

```bash
python scripts/generate_sample_resumes.py
```

The generator fixes DOCX ZIP timestamps and uses invariant PDF output. Repeated runs produce the same file hashes.

## Tests

Install the development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

Run all checks:

```bash
make verify
```

Run them separately:

```bash
python -m pytest -q --cov=fs_tools --cov=llm_file_assistant --cov-report=term-missing
python -m ruff check .
python -m mypy fs_tools.py llm_file_assistant.py tests
```

Test result: 66 passed. The test groups cover:

- PDF, TXT, and DOCX parsing, including encodings, signatures, encryption, corrupt files, body order, and source locations;
- search counts, literal terms, context bounds, and the five expected Python matches;
- atomic create and overwrite, path traversal, and symlink listing;
- schemas, malformed calls, multi-call rounds, call replay, conflicting retries, provider errors, and run limits;
- `.env` loading, CLI validation, the three offline examples, the recording gate, and the seven sample files.

The DOCX and PDF sample tests include page-image checks for clipped or misplaced text.

## Demonstration video

The Terminal demonstration covers:

- Python 3.12 and the seven-file TXT, PDF, and DOCX corpus;
- `list_files("resumes", ".pdf")`, including extension filtering and file metadata;
- `read_file()` extraction and metadata for each supported format;
- PDF page locations and DOCX paragraph, heading, and table locations;
- `search_in_file()` with case-insensitive matching, context, line numbers, and page locations;
- a live OpenAI request that calls `list_files()` once and `read_file()` for all seven resumes;
- a live OpenAI request that calls `list_files()` once and `search_in_file()` for all seven resumes;
- a live OpenAI request that calls `read_file()` before `write_file()` to create a Markdown summary;
- the saved summary and its source filename and SHA-256;
- the JSONL function-call trace, including tool names, arguments, results, and matching call IDs;
- parent-directory creation and `created` and `overwritten` write statuses;
- the structured `not_found` response from `read_file()`;
- the `path_outside_workspace` response for `../outside.txt`;
- the complete test suite.

During each OpenAI request, the CLI prints every `model → tool` call and its corresponding `tool → result`.

- The read route contains one listing and seven reads.
- The search route contains one listing and seven searches, with five matching resumes.
- The summary route reads the DOCX source before writing the Markdown file.

[`demo/resume_file_assistant_demo.mp4`](demo/resume_file_assistant_demo.mp4)

The three OpenAI runs shown in the demonstration produced these redacted traces:

- [`demo/live_read_trace.jsonl`](demo/live_read_trace.jsonl)
- [`demo/live_search_trace.jsonl`](demo/live_search_trace.jsonl)
- [`demo/live_summary_trace.jsonl`](demo/live_summary_trace.jsonl)

Video SHA-256: `ebb025e61bbabd41fbb3ddb29f00ac25e2924b5bb2833a1dfbb61de0200f8120`

The trace files replace the local project path with `$WORKSPACE`. They contain the tool-call sequence and bounded result previews. Complete resume bodies are omitted.

## Project files

```text
resume-file-assistant/
├── fs_tools.py                    # File reading, listing, writing, and search
├── llm_file_assistant.py          # Tool schemas, call loop, path policy, and CLI
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml
├── Makefile
├── resumes/                       # Seven fictional resume files
├── summaries/                     # Example summary created by a tool call
├── tests/                         # Parser, protocol, policy, and sample tests
├── scripts/
│   ├── generate_sample_resumes.py
│   ├── demo_core_tools.py
│   ├── demo_guardrail.py
│   └── validate_demo_traces.py
├── demo/                          # MP4 and redacted JSONL traces
└── docs/
    ├── architecture.md
    ├── tool-contracts.md
    ├── security-notes.md
    ├── rubric-map.md
    └── sample-manifest.json
```

## Current limits

- Image-only PDF pages are reported without OCR.
- `list_files()` reads one directory level.
- The tool interfaces do not accept document passwords.
- Search matches text literally; `ML` and `machine learning` are different queries.
- Extraction reports what a resume contains and does not verify the claims.
- The offline provider uses fixed decisions for three example queries. The OpenAI provider is required to demonstrate model-selected tool calls.

## Additional documentation

- [`docs/architecture.md`](docs/architecture.md): components and call sequence
- [`docs/tool-contracts.md`](docs/tool-contracts.md): request, response, and error fields
- [`docs/security-notes.md`](docs/security-notes.md): path, document, and resource limits
- [`docs/rubric-map.md`](docs/rubric-map.md): assignment items mapped to code, tests, and video
