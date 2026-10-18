"""Small mobile web client for the same API used by voice and iOS."""

from pathlib import Path

WEB_DIR = Path(__file__).with_name("web")


def dashboard_html() -> str:
    return (WEB_DIR / "index.html").read_text(encoding="utf-8")
