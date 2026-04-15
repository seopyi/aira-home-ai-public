# UTF-8 Workflow

This repo now treats UTF-8 as the default text encoding for source files and docs.

## What was added

- `.editorconfig` asks editors to save text as UTF-8.
- `.gitattributes` keeps common text files on stable line endings across platforms.
- `tools/normalize_utf8.py` audits tracked text files and can normalize BOM or UTF-16 files to plain UTF-8.

## Daily commands

Check the repo:

```bash
python tools/normalize_utf8.py --check
```

Normalize clean files only:

```bash
python tools/normalize_utf8.py --fix
```

Normalize even files with local edits after you have reviewed them:

```bash
python tools/normalize_utf8.py --fix --include-dirty
```

If an older file is truly stored in CP949 or another legacy encoding, convert it explicitly:

```bash
python tools/normalize_utf8.py --fix --convert-non-utf8 --legacy-encoding cp949
```

## Safety defaults

- The script skips files with uncommitted changes unless `--include-dirty` is passed.
- Runtime-heavy folders from `AGENTS.md` and `PROJECT_CONTEXT.md` are ignored.
- UTF-8 BOM and UTF-16 files are converted automatically because that conversion is deterministic.
