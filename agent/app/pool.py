"""The database connection pool, shared by the store and LangGraph's checkpointer. The app and the Postgres tests both
build it here, so the tests run with exactly the settings the app uses (they once didn't, and a bug got through)."""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

# What LangGraph's PostgresSaver needs on its connections (its docs): autocommit (it runs its own transactions and
# migrations) and rows as dicts. prepare_threshold=0: every query is prepared on its first run and reused after
# (None would switch prepared statements off). Our own queries must therefore be one statement each.
POOL_KWARGS: dict[str, Any] = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}


def open_pool(max_size: int = 4) -> Any:
    """conninfo "" = everything from the PG* variables (libpq reads them; our code never sees the password)."""
    import psycopg_pool

    return psycopg_pool.ConnectionPool("", min_size=1, max_size=max_size, kwargs=POOL_KWARGS, open=True)
