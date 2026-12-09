"""Bring the database up to date: run every SQL file in sql/ that hasn't run yet.

    python -m scripts.migrate            # apply new migrations
    python -m scripts.migrate --seed     # ...then load the demo market and accounts if they're missing
    python -m scripts.migrate --status   # list what has and hasn't run

Files named NNN_*.sql run once each, in name order, and are recorded in the
schema_migrations table. Each file runs in one transaction (PostgreSQL can roll
back schema changes), so a failed migration leaves the database as it was.

To change the schema later, add the next file, for example sql/003_add_x.sql.
Never edit a file that has already run anywhere.

Safe to run on every deploy (the Docker image does).
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv

load_dotenv()

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
MIGRATION_NAME = re.compile(r"^\d{3}_[a-z0-9_]+\.sql$")


def migration_files() -> list[str]:
    return sorted(p.name for p in SQL_DIR.glob("*.sql") if MIGRATION_NAME.match(p.name))


def connect(retries: int = 30, wait: float = 2.0) -> psycopg.Connection:
    """Connect, waiting for the database to come up (in Docker it starts alongside the API)."""
    from app.database import conninfo

    last = None
    for _ in range(retries):
        try:
            return psycopg.connect(conninfo(), prepare_threshold=None)
        except psycopg.OperationalError as e:
            last = e
            time.sleep(wait)
    raise SystemExit(f"Could not connect to the database: {last}")


def applied(conn) -> set[str]:
    with conn.transaction():
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " filename VARCHAR(100) PRIMARY KEY, applied_at TIMESTAMP NOT NULL DEFAULT now())"
        )
    return {r[0] for r in conn.execute("SELECT filename FROM schema_migrations").fetchall()}


def run_file(conn, name: str) -> None:
    sql = (SQL_DIR / name).read_text(encoding="utf-8")
    try:
        with conn.transaction():
            conn.execute(sql)  # the whole file at once; functions with $$ bodies are fine
            conn.execute("INSERT INTO schema_migrations (filename) VALUES (%s)", (name,))
    except psycopg.Error as e:
        raise SystemExit(f"{name} failed and was rolled back:\n  {e}")
    print(f"Applied {name}")


def needs_seed() -> bool:
    from app.database import query

    stocks = query("SELECT COUNT(*) AS n FROM stocks WHERE active", fetch=True)[0]["n"]
    prices = query("SELECT COUNT(*) AS n FROM price_history", fetch=True)[0]["n"]
    demo = query("SELECT COUNT(*) AS n FROM users WHERE username LIKE 'demo\\_%'", fetch=True)[0]["n"]
    return stocks < 50 or prices < 1000 or demo < 3


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", action="store_true", help="load the demo market and accounts if missing")
    parser.add_argument("--status", action="store_true", help="show applied and pending migrations")
    args = parser.parse_args(argv)

    with connect() as conn:
        conn.autocommit = True  # each file gets its own explicit transaction
        done = applied(conn)
        files = migration_files()

        if args.status:
            for name in files:
                print(f"  {'applied' if name in done else 'pending'}  {name}")
            return 0

        pending = [f for f in files if f not in done]
        for name in pending:
            run_file(conn, name)
    print("Database is up to date." if not pending else f"{len(pending)} migration(s) applied.")

    if args.seed:
        if needs_seed():
            from scripts.seed_demo import main as seed

            seed([])
        else:
            print("Demo data already loaded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
