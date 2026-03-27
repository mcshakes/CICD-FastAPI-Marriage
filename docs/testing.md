# Testing Guide

This project uses `pytest` for API tests, including authentication and authorization coverage.

## Install dependencies

This project is managed with `uv`.

Install all dependencies (including dev/test dependencies):

```bash
uv sync --all-groups
```

If you only want the default group and then add dev tools explicitly:

```bash
uv sync
uv add --dev pytest pytest-asyncio
```

## Run tests

Run all tests:

```bash
uv run pytest
```

Run only authentication/authorization tests:

```bash
uv run pytest tests/test_authentication_authorization.py
```

Show verbose test output:

```bash
uv run pytest -v
```

## Notes

- Test configuration lives in `tests/conftest.py`.
- Tests use an isolated SQLite database file (`test_blog.db`) created for test runs.
- The database schema is reset for each test to keep tests independent.
