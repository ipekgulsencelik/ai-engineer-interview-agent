"""Text file I/O must name its encoding.

Without one, Python uses the platform default: cp1252 on Windows, where
reading the UTF-8 reports ("—", "≥", "×") fails with UnicodeDecodeError.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXT_IO = {"read_text", "write_text"}


def _missing_encoding(tree: ast.AST) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr not in TEXT_IO:
            continue
        keywords = {k.arg for k in node.keywords}
        # pathlib's signature; keyword-only calls are project writers with
        # their own API (e.g. write_text(output_path=..., content=...)).
        is_pathlib_call = bool(node.args) or not node.keywords
        if is_pathlib_call and "encoding" not in keywords:
            lines.append(node.lineno)
    return lines


def test_every_read_text_and_write_text_names_an_encoding() -> None:
    offenders = []
    for folder in ("src", "tests"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            offenders += [f"{path.relative_to(ROOT)}:{line}" for line in _missing_encoding(tree)]
    assert offenders == [], "Pass encoding='utf-8':\n" + "\n".join(offenders)
