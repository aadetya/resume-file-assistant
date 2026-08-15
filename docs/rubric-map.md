# Rubric map

The tables connect each assignment item to its code, tests, and video scene.

## Part A: Core File System Tools (60%)

| Brief item | Code evidence | Test evidence | Video evidence |
|---|---|---|---|
| `fs_tools.py` module | `fs_tools.py` | Entire `tests/test_fs_tools.py` | Direct `from fs_tools import list_files` call |
| Read PDF | `_validate_pdf_signature`, `_extract_pdf`, `read_file` | encrypted PDF, two-page extraction, corpus PDFs | Read-all route includes both PDF files |
| Read TXT | `_extract_txt` | UTF-8, non-UTF-8, binary TXT | Dataset and read-all run |
| Read DOCX | `_validate_docx_package`, `_iter_docx_blocks`, `_extract_docx` | corrupt DOCX, ordered table, table provenance, corpus DOCX | Read-all and summary routes use DOCX files |
| Extract text | `_Extraction.content` and format extractors | all parser and corpus tests | Read-all answer shows word counts |
| Structured content and metadata | `_base_metadata`, `segments`, format metadata | metadata, hash, JSON serialization tests | Summary route displays the source SHA-256 |
| Graceful errors | `FileToolError`, `_error_result`, tool exception boundaries | missing, format mismatch, encrypted, corrupt, size-limit tests | Traversal/error scene |
| List directory | `list_files` | sorting, direct children, invalid directory | `list_files` call and seven-file result |
| Extension filter | normalization in `list_files` | case-insensitive filter test | Direct `.pdf` filter call |
| File metadata | `_base_metadata` | name, extension, modified UTC, symlink tests | Redacted `list_files` trace saved during the run |
| Write content | `write_file` | create/overwrite test | Summary write call |
| Create directories | `path.parent.mkdir` | nested output path test | Summary target under `summaries/` |
| Success/failure status | write result envelope | created, overwritten, invalid-content tests | `tool -> created` result |
| Search keyword | `search_in_file` | literal `C++`, PDF, DOCX, corpus tests | Python query |
| Context | fixed character window with line-span mapping | context-bound assertions | Evidence snippets |
| Case-insensitive | `re.IGNORECASE` | lowercase query vs uppercase source | Python search across seven files |

## Part B: LLM Integration (40%)

| Brief item | Code evidence | Test evidence | Video evidence |
|---|---|---|---|
| Integrate with an LLM | `OpenAIResponsesProvider` | provider injection and failure tests | Live-provider handoff scene |
| LLM calls tools from queries | `TOOL_DEFINITIONS`, `FileAssistant.run` | multi-call turn, malformed args, unknown tool, limits | Three query runs |
| Read all resumes | provider lists then reads every returned supported file | offline provider scenario test, corpus test | list + seven `read_file` calls |
| Find Python resumes | provider lists then searches each file | five-positive/two-negative corpus test | five-of-seven result with evidence |
| Create summary | read source, build grounded content, call `write_file` | summary scenario and source-hash assertion | read -> write -> preview |

## Submission deliverables

| Deliverable | Location | Verification |
|---|---|---|
| Source code | `fs_tools.py`, `llm_file_assistant.py` | Ruff, mypy, pytest |
| Documentation | docstrings, `README.md`, `docs/` | link and command review |
| `requirements.txt` | repository root | clean virtual environment install |
| 5-10 dummy resumes | `resumes/` (7 files) | corpus count and parse tests |
| README setup and usage | `README.md` | key-free and live quickstarts |
| Demo video | `demo/resume_file_assistant_demo.mp4` | Terminal demonstration of all four tools, the three example queries, errors, path checks, traces, and tests |

## Additional implementation details

- page and Word-block source locations;
- PDF signature and DOCX package validation;
- DOCX decompression limits;
- SHA-256 source hashes;
- atomic writes and call-ID replay handling;
- workspace and symlink checks;
- application-side JSON Schema validation;
- limits for rounds, calls, matches, file sizes, pages, and tool output;
- redacted JSONL traces with portable paths;
- repeatable sample-file generation;
- page-image checks for the generated PDF and Word files;
- an offline protocol demonstration and an OpenAI provider.
