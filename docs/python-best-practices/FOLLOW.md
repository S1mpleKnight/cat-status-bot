# Python best practices for this project

These rules are the working subset of the official documents stored in
`sources/`. When this file and a source disagree, the source wins. When a
project convention and PEP 8 disagree, follow the project convention only if
it is written here.

Sources kept next to the project:

- `sources/pep-0008.rst` — PEP 8, Style Guide for Python Code
- `sources/pep-0020.rst` — PEP 20, The Zen of Python
- `sources/pep-0257.rst` — PEP 257, Docstring Conventions
- `sources/pep-0484.rst` — PEP 484, Type Hints
- `sources/writing-pyproject-toml.html` — PyPA guide for `pyproject.toml`
- `sources/venv-tutorial.html` — Python docs, virtual environments and packages
- `sources/logging-howto.html` — Python docs, logging HOWTO
- `sources/programming-faq.html` — Python docs, programming FAQ

## Always follow

1. Readability counts. Prefer a clear name and a short function over a clever one-liner.
2. Use 4 spaces, UTF-8, and a maximum line length of 88 characters. Docstrings and comments wrap at 72 characters when practical.
3. Put imports at the top of the file, one import per line for `from` imports of several names only when it stays readable. Group stdlib, third party, then local imports.
4. Name modules and functions `snake_case`, classes `CapWords`, constants `UPPER_CASE`.
5. Every module, public function, and public class gets a PEP 257 docstring: a one-line command ending with a period, or a summary line plus a blank line and details.
6. Annotate public function arguments and return values. Prefer `X | None` over `Optional[X]` on Python 3.12+.
7. Do not silence errors. Catch the specific exception you can handle. Log unexpected failures; do not use bare `except:` or a silent `except Exception`.
8. Use the `logging` module in library and application code. Do not use `print` for diagnostics.
9. Keep secrets and machine-local settings in environment variables or `.env`. Never commit `.env`.
10. Develop inside a virtual environment named `.venv`. Install with `python -m pip install -e ".[dev]"`.
11. Declare project metadata and dependencies in `pyproject.toml`. Keep `requirements.txt` only as an install helper that matches those dependencies.
12. Format and lint with Ruff before considering a Python change finished: `ruff format` and `ruff check`.
13. Tests call the real production API. Do not add production helpers only to shorten tests.
14. Prefer `pathlib.Path` for filesystem paths.

## Checks

```bash
python -m ruff format --check .
python -m ruff check .
python -m pytest
```
