Besides `./tagmyrebase --help` and the tests (AGENTS.md, "Before committing"):

- The script is fully type-hinted and passes `uvx mypy --strict --scripts-are-modules tagmyrebase`; the tests pass `uvx --with pytest mypy --strict test/test_tag_upstream.py`. Keep new code fully annotated.
- pyright also passed on 2026-11-06 (copy the script to a `.py` file, then `uvx pyright --pythonversion 3.10 FILE.py`).
