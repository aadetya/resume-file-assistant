PYTHON ?= python3

.PHONY: install test quality demo samples verify

install:
	$(PYTHON) -m pip install -r requirements-dev.txt

test:
	$(PYTHON) -m pytest -q

quality:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m mypy fs_tools.py llm_file_assistant.py tests

demo:
	$(PYTHON) llm_file_assistant.py --offline-demo "Find resumes mentioning Python experience"

samples:
	$(PYTHON) scripts/generate_sample_resumes.py

verify: quality test
