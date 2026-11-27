"""Verify saved source excerpts against public-domain editions (never at runtime).

Usage: python tools/verify_daily_quotes.py --source-dir /tmp/aria-quote-sources
Omit --source-dir to fetch the three fixed source texts from Gutenberg.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
SOURCES = {"45109": "epictetus", "3330": "analects", "216": "laozi"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path)
    args = parser.parse_args()
    path = ROOT / "aria_core/content/daily_quotes.json"
    entries = json.loads(path.read_text(encoding="utf-8"))
    texts = {}
    for number, name in SOURCES.items():
        if args.source_dir:
            text = (args.source_dir / f"{name}.txt").read_text(encoding="utf-8-sig")
        else:
            with urlopen(f"https://www.gutenberg.org/ebooks/{number}.txt.utf-8", timeout=30) as response:
                text = response.read().decode("utf-8-sig")
        texts[f"https://www.gutenberg.org/ebooks/{number}"] = " ".join(text.split())
    failures = [q["id"] for q in entries if q["original_text"] not in texts.get(q["source_url"], "")]
    if failures:
        raise SystemExit("Source mismatch: " + ", ".join(failures))
    print(json.dumps({"verified_quotes": len(entries), "works": len(texts),
                      "catalog_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}, indent=2))


if __name__ == "__main__":
    main()
