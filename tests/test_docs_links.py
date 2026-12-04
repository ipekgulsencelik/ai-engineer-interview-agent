"""Relative links in README.md and docs/ point to files that exist."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_resolve(doc: Path) -> None:
    text = doc.read_text(encoding="utf-8")
    broken = [
        link
        for link in LINK.findall(text)
        if not re.match(r"[a-z]+:", link) and not (doc.parent / link).exists()
    ]
    assert broken == [], f"{doc.relative_to(ROOT)}: broken links {broken}"
