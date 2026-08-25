"""Runtime compatibility shims."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Coroutine
from typing import Any, TypeVar

T = TypeVar("T")


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """``asyncio.run`` with an event loop psycopg's async mode can use.

    Windows defaults to ProactorEventLoop, which psycopg refuses outright.
    SelectorEventLoop is already the default on Linux and macOS, so asking for it
    unconditionally fixes Windows without adding a platform branch to reason
    about later.

    Note for local development on Windows: run uvicorn with ``--reload``.
    Uvicorn selects SelectorEventLoop only when it is supervising a subprocess,
    which reload mode implies. Without it you will hit the same psycopg error.
    Render runs Linux, so this affects development only.
    """
    if sys.version_info >= (3, 12):
        return asyncio.run(coro, loop_factory=asyncio.SelectorEventLoop)
    if sys.platform == "win32":  # pragma: no cover - 3.11 fallback
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(coro)
