# Testing

The current automated baseline covers the FastAPI route contract, iOS assistant
streaming behavior, memory persistence, and core SQLite event/task/chat behavior.
It does not yet cover physical audio, iOS UI, Mac-specific adapters, PostgreSQL,
push delivery, or real model calls.

## Supported local Python

Use Python 3.11 or 3.12. The checked-in `.python-version` selects 3.12 on tools
that support it, while the server Docker image currently uses Python 3.11.

## Windows setup and test

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:DATABASE_URL = ""
$env:OPENAI_API_KEY = ""
.\.venv\Scripts\python.exe -m compileall -q aria_core apps db tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## macOS/Linux setup and test

```bash
python3.12 -m venv .venv
./.venv/bin/python -m pip install -r requirements-dev.txt
DATABASE_URL='' OPENAI_API_KEY='' ./.venv/bin/python -m compileall -q aria_core apps db tests
DATABASE_URL='' OPENAI_API_KEY='' ./.venv/bin/python -m unittest discover -s tests -v
```

The DB tests force a disposable SQLite file even if the developer shell has a
database URL configured. They do not require or authorize remote database access.
