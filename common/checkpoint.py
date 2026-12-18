"""LangGraph checkpointer factory (short-term memory that survives restarts).

Locally the state lives in DATA_DIR/checkpoints.sqlite; on Azure DATA_DIR is an Azure Files share
mounted into the orchestrator container, so the same durable SQLite checkpoint survives restarts and
revisions (one orchestrator writer; scale-out of the orchestrator is limited to 1 replica for writes).
"""
from __future__ import annotations

import sqlite3

from common.config import get_settings


def get_checkpointer():
    from langgraph.checkpoint.sqlite import SqliteSaver

    path = get_settings().checkpoint_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    return saver


async def get_async_checkpointer():
    import aiosqlite
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    path = get_settings().checkpoint_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(str(path))
    saver = AsyncSqliteSaver(conn)
    await saver.setup()
    return saver
