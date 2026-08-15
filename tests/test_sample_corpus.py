from __future__ import annotations

from collections import Counter
from pathlib import Path

from fs_tools import list_files, read_file, search_in_file

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESUME_DIR = PROJECT_ROOT / "resumes"


def test_corpus_has_seven_mixed_format_resumes() -> None:
    files = list_files(str(RESUME_DIR))
    extensions = Counter(item["extension"] for item in files)

    assert len(files) == 7
    assert extensions == {".txt": 3, ".pdf": 2, ".docx": 2}


def test_every_sample_resume_parses_and_identifies_itself_as_fictional() -> None:
    for file in list_files(str(RESUME_DIR)):
        result = read_file(file["path"])
        assert result["ok"] is True, file["name"]
        assert result["metadata"]["word_count"] >= 50
        assert "fictional" in result["content"].casefold(), file["name"]
        assert result["metadata"]["sha256"]


def test_python_search_has_intentional_positive_and_negative_controls() -> None:
    positive = {
        "amina_yusuf_backend.txt",
        "daniel_kim_platform_engineer.pdf",
        "lucas_meyer_data_engineer.pdf",
        "noor_hassan_security_engineer.docx",
        "priya_shah_ml_engineer.docx",
    }
    observed: set[str] = set()

    for file in list_files(str(RESUME_DIR)):
        result = search_in_file(file["path"], "python")
        assert result["ok"] is True
        if result["match_count"]:
            observed.add(file["name"])

    assert observed == positive
