"""PostgreSQL access: a small helper API over a psycopg 3 connection pool.

Connection settings, in order of preference:
    DATABASE_URL=postgresql://user:password@host:5432/dbname?sslmode=require
or the separate DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME, DB_SSLMODE.

Hosted poolers (Supabase, Neon) often run in transaction mode, which doesn't
support server-side prepared statements; they're switched off here
(prepare_threshold=None) so either kind of connection string works.

Rows come back as dicts. Queries use %s placeholders; a literal % in SQL that
also has parameters is written %%.
"""
from __future__ import annotations

import os
import threading

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

load_dotenv()

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()


def conninfo() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    return psycopg.conninfo.make_conninfo(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
        dbname=os.getenv("DB_NAME", "dalal_street_pro"),
        sslmode=os.getenv("DB_SSLMODE", "prefer"),
        application_name="dalal-street-pro",
    )


CONNECTION_KWARGS = {"row_factory": dict_row, "prepare_threshold": None}


def _get_pool() -> ConnectionPool:
    """The pool opens on first use, so importing this module needs no database."""
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = ConnectionPool(
                    conninfo(),
                    min_size=1,
                    max_size=int(os.getenv("DB_POOL_SIZE", "10")),
                    kwargs=CONNECTION_KWARGS,
                    open=True,
                    timeout=30,
                )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def query(sql: str, params: tuple = (), fetch: bool = False, return_lastrowid: bool = False):
    """Run one statement in its own transaction.

    fetch=True             -> list of row dicts
    return_lastrowid=True  -> the new row's id (the table's first column, via RETURNING)
    otherwise              -> number of rows affected
    """
    if return_lastrowid:
        sql = sql.rstrip().rstrip(";") + " RETURNING *"
    try:
        with _get_pool().connection() as conn, conn.cursor() as cur:
            cur.execute(sql, params or None)
            if return_lastrowid:
                row = cur.fetchone()
                return next(iter(row.values())) if row else None
            if fetch:
                return cur.fetchall()
            return cur.rowcount
    except psycopg.Error as e:
        raise RuntimeError(f"DB Error: {e}") from e


def query_many(sql: str, rows: list[tuple]) -> int:
    """Run one statement for many rows in a single transaction (fast bulk inserts)."""
    if not rows:
        return 0
    try:
        with _get_pool().connection() as conn, conn.cursor() as cur:
            cur.executemany(sql, rows)
            return cur.rowcount
    except psycopg.Error as e:
        raise RuntimeError(f"DB Error: {e}") from e


class Tx:
    """One database transaction. Use with `with transaction() as tx:`.

    Everything inside commits together or not at all. Use `FOR UPDATE` in a
    SELECT to lock the rows you're about to change, so two requests can't both
    spend the same cash or sell the same shares.
    """

    def __init__(self, conn):
        self._cur = conn.cursor()

    def fetch(self, sql: str, params: tuple = ()) -> list[dict]:
        self._cur.execute(sql, params or None)
        return self._cur.fetchall()

    def one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self.fetch(sql, params)
        return rows[0] if rows else None

    def run(self, sql: str, params: tuple = ()) -> int:
        self._cur.execute(sql, params or None)
        return self._cur.rowcount

    def insert(self, sql: str, params: tuple = ()) -> int:
        """INSERT and return the new row's id (the table's first column)."""
        self._cur.execute(sql.rstrip().rstrip(";") + " RETURNING *", params or None)
        return next(iter(self._cur.fetchone().values()))


class transaction:
    def __enter__(self) -> Tx:
        self._ctx = _get_pool().connection()
        conn = self._ctx.__enter__()  # commits on a clean exit, rolls back on an exception
        self._tx = Tx(conn)
        return self._tx

    def __exit__(self, exc_type, exc, tb):
        try:
            self._tx._cur.close()
        finally:
            self._ctx.__exit__(exc_type, exc, tb)
        return False
