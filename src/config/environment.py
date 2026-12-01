"""Canonical deployment environment predicates.

Security boundaries share this function so a value such as " production "
cannot activate the API exposure gate while disabling the authentication
startup requirement. The deployment environment is a security input.
"""

from __future__ import annotations


def is_production_environment(value: str) -> bool:
    return value.strip().lower() in {"prod", "production"}
