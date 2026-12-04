"""Registry of the PostgreSQL connection pools this process opened.

Pools keep connections (and a maintenance thread) until closed. The API
closes them on shutdown through ServiceContainer.close(); the registry also
lets a test run close every pool it created.
"""

from __future__ import annotations

import weakref
from typing import Any

_POOLS: weakref.WeakSet[Any] = weakref.WeakSet()


def register(pool: Any) -> Any:
    _POOLS.add(pool)
    return pool


def close_all() -> None:
    for pool in list(_POOLS):
        try:
            pool.close()
        finally:
            _POOLS.discard(pool)
