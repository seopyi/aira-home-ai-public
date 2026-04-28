from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent

TEXT_SUFFIXES = {
    ".bat",
    ".cmd",
    ".css",
    ".editorconfig",
    ".gitignore",
    ".gitattributes",
    ".gradle",
    ".html",
    ".java",
    ".js",
    ".json",
    ".jsx",
    ".kt",
    ".kts",
    ".md",
    ".pbxproj",
    ".plist",
    ".properties",
    ".ps1",
    ".py",
    ".sh",
    ".sql",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".xcworkspacedata",
    ".xcschememanagement",
    ".xml",
    ".yaml",
    ".yml",
}

TEXT_FILENAMES = {
    ".dockerignore",
    ".editorconfig",
    ".env",
    ".gitattributes",
    ".gitignore",
}

SKIP_PARTS = {
    ".git",
    ".next",
    ".pydeps",
    ".tmp-py",
    ".venv",
    "__pycache__",
    "backups",
    "build",
    "coverage",
    "dist",
    "logs",
    "node_modules",
    "venv",
}

SKIP_PREFIXES = (
    Path("apps/pc-assistant/data"),
    Path("backups/sqlite"),
)

UTF8 = "utf8"
UTF8_BOM = "utf8-bom"
UTF16_LE = "utf16-le"
UTF16_BE = "utf16-be"
NON_UTF8 = "non-utf8"


@dataclass(frozen=True)
class FileReport:
    path: Path
    encoding: str
    dirty: bool


def run_git_bytes(*args: str) -> bytes:
    completed = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return completed.stdout


def parse_null_paths(raw: bytes) -> list[Path]:
    if not raw:
        return []
    return [Path(chunk.decode("utf-8", errors="replace")) for chunk in raw.split(b"\0") if chunk]


def tracked_paths() -> list[Path]:
    return parse_null_paths(run_git_bytes("ls-files", "--cached", "--others", "--exclude-standard", "-z"))


def dirty_paths() -> set[Path]:
    changed = parse_null_paths(run_git_bytes("diff", "--name-only", "-z"))
    staged = parse_null_paths(run_git_bytes("diff", "--cached", "--name-only", "-z"))
    untracked = parse_null_paths(run_git_bytes("ls-files", "--others", "--exclude-standard", "-z"))
    return {path for path in [*changed, *staged, *untracked]}


def is_candidate(path: Path) -> bool:
    if any(part in SKIP_PARTS for part in path.parts):
        return False
    if any(path == prefix or prefix in path.parents for prefix in SKIP_PREFIXES):
        return False
    if path.name.startswith(".env"):
        return True
    if path.name in TEXT_FILENAMES:
        return True
    return path.suffix.lower() in TEXT_SUFFIXES


def detect_encoding(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return UTF8_BOM
    if data.startswith(b"\xff\xfe"):
        return UTF16_LE
    if data.startswith(b"\xfe\xff"):
        return UTF16_BE
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return NON_UTF8
    return UTF8


def read_reports(path_filters: list[str] | None) -> list[FileReport]:
    filters = [Path(item) for item in path_filters or []]
    dirty = dirty_paths()
    reports: list[FileReport] = []
    for relative_path in tracked_paths():
        if filters and not any(relative_path.as_posix().startswith(item.as_posix()) for item in filters):
            continue
        if not is_candidate(relative_path):
            continue
        absolute_path = REPO_ROOT / relative_path
        if not absolute_path.is_file():
            continue
        encoding = detect_encoding(absolute_path.read_bytes())
        reports.append(FileReport(relative_path, encoding, relative_path in dirty))
    return sorted(reports, key=lambda item: item.path.as_posix())


def rewrite_text(path: Path, *, source_encoding: str) -> None:
    with path.open("r", encoding=source_encoding, newline="") as handle:
        text = handle.read()
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def normalize_reports(
    reports: list[FileReport],
    *,
    include_dirty: bool,
    convert_non_utf8: bool,
    legacy_encoding: str,
) -> list[Path]:
    updated: list[Path] = []
    for report in reports:
        if report.dirty and not include_dirty:
            continue
        absolute_path = REPO_ROOT / report.path
        if report.encoding == UTF8_BOM:
            rewrite_text(absolute_path, source_encoding="utf-8-sig")
            updated.append(report.path)
        elif report.encoding in {UTF16_LE, UTF16_BE}:
            rewrite_text(absolute_path, source_encoding="utf-16")
            updated.append(report.path)
        elif report.encoding == NON_UTF8 and convert_non_utf8:
            rewrite_text(absolute_path, source_encoding=legacy_encoding)
            updated.append(report.path)
    return updated


def print_summary(reports: list[FileReport]) -> None:
    counts = Counter(report.encoding for report in reports)
    print(f"Scanned {len(reports)} text-like files.")
    for key in (UTF8, UTF8_BOM, UTF16_LE, UTF16_BE, NON_UTF8):
        if counts[key]:
            print(f"  {key}: {counts[key]}")


def print_issues(reports: list[FileReport]) -> None:
    problems = [report for report in reports if report.encoding != UTF8]
    skipped_dirty = [report for report in problems if report.dirty]
    remaining_clean = [report for report in problems if not report.dirty]

    if remaining_clean:
        print("")
        print("Files that still need normalization:")
        for report in remaining_clean:
            print(f"  {report.path.as_posix()} [{report.encoding}]")

    if skipped_dirty:
        print("")
        print("Dirty files skipped by default:")
        for report in skipped_dirty:
            print(f"  {report.path.as_posix()} [{report.encoding}]")


def unresolved_clean_issues(reports: list[FileReport]) -> bool:
    return any(report.encoding != UTF8 and not report.dirty for report in reports)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Audit and normalize repo text files to UTF-8.")
    parser.add_argument("--check", action="store_true", help="Only inspect files and report issues.")
    parser.add_argument("--fix", action="store_true", help="Normalize clean files to UTF-8 without BOM.")
    parser.add_argument(
        "--include-dirty",
        action="store_true",
        help="Allow --fix to rewrite files with local uncommitted changes.",
    )
    parser.add_argument(
        "--convert-non-utf8",
        action="store_true",
        help="Also convert non-UTF files using --legacy-encoding.",
    )
    parser.add_argument(
        "--legacy-encoding",
        default="cp949",
        help="Encoding to use when --convert-non-utf8 is enabled. Default: cp949.",
    )
    parser.add_argument(
        "--path",
        action="append",
        help="Limit the audit to one or more repo-relative paths.",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if not args.check and not args.fix:
        args.check = True

    reports = read_reports(args.path)
    print_summary(reports)

    if args.fix:
        updated = normalize_reports(
            reports,
            include_dirty=args.include_dirty,
            convert_non_utf8=args.convert_non_utf8,
            legacy_encoding=args.legacy_encoding,
        )
        print("")
        print(f"Normalized {len(updated)} file(s) to UTF-8.")
        for path in updated:
            print(f"  {path.as_posix()}")
        reports = read_reports(args.path)
        print("")
        print_summary(reports)

    print_issues(reports)
    return 1 if unresolved_clean_issues(reports) else 0


if __name__ == "__main__":
    sys.exit(main())
