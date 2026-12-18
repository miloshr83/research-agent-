"""SQLite persistence helpers for fetched articles and feed validators."""

import sqlite3
from pathlib import Path
from typing import Any


SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    canonical_url TEXT NOT NULL UNIQUE,
    content_hash TEXT NOT NULL,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    snippet TEXT NOT NULL,
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    triage_score INTEGER,
    triage_category TEXT,
    triage_reason TEXT,
    triaged_at TEXT,
    digested_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_items_triage
    ON items(triaged_at, published_at, fetched_at);
CREATE INDEX IF NOT EXISTS idx_items_digest
    ON items(digested_at, triage_score);
CREATE TABLE IF NOT EXISTS feed_cache (
    source TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    etag TEXT,
    last_modified TEXT,
    fetched_at TEXT NOT NULL
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open and initialize the database, creating its parent directory."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    return connection


def insert_item(connection: sqlite3.Connection, item: dict[str, Any]) -> bool:
    """Insert an item once; return whether a new canonical URL was recorded."""
    cursor = connection.execute(
        """
        INSERT OR IGNORE INTO items
            (canonical_url, content_hash, source, title, snippet, published_at, fetched_at)
        VALUES
            (:canonical_url, :content_hash, :source, :title, :snippet, :published_at, :fetched_at)
        """,
        item,
    )
    connection.commit()
    return cursor.rowcount == 1


def get_feed_cache(connection: sqlite3.Connection, source: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT source, url, etag, last_modified, fetched_at FROM feed_cache WHERE source = ?",
        (source,),
    ).fetchone()
    return dict(row) if row else None


def set_feed_cache(
    connection: sqlite3.Connection,
    source: str,
    url: str,
    etag: str | None,
    last_modified: str | None,
    fetched_at: str,
) -> None:
    connection.execute(
        """
        INSERT INTO feed_cache (source, url, etag, last_modified, fetched_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(source) DO UPDATE SET
            url = excluded.url,
            etag = excluded.etag,
            last_modified = excluded.last_modified,
            fetched_at = excluded.fetched_at
        """,
        (source, url, etag, last_modified, fetched_at),
    )
    connection.commit()


def get_untriaged_items(
    connection: sqlite3.Connection, cutoff: str
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT * FROM items
        WHERE triaged_at IS NULL AND COALESCE(published_at, fetched_at) >= ?
        ORDER BY COALESCE(published_at, fetched_at) DESC
        """,
        (cutoff,),
    ).fetchall()
    return [dict(row) for row in rows]


def update_triage(
    connection: sqlite3.Connection,
    item_id: int,
    score: int,
    category: str,
    reason: str,
    triaged_at: str,
) -> None:
    connection.execute(
        """
        UPDATE items
        SET triage_score = ?, triage_category = ?, triage_reason = ?, triaged_at = ?
        WHERE id = ?
        """,
        (score, category, reason, triaged_at, item_id),
    )
    connection.commit()


def get_digest_items(
    connection: sqlite3.Connection, score_threshold: int, cutoff: str
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT * FROM items
        WHERE digested_at IS NULL
          AND triage_score >= ?
          AND COALESCE(published_at, fetched_at) >= ?
          AND triage_category != 'noise'
        ORDER BY triage_score DESC, COALESCE(published_at, fetched_at) DESC
        """,
        (score_threshold, cutoff),
    ).fetchall()
    return [dict(row) for row in rows]


def mark_digested(
    connection: sqlite3.Connection, item_ids: list[int], digested_at: str
) -> None:
    if not item_ids:
        return
    connection.executemany(
        "UPDATE items SET digested_at = ? WHERE id = ?",
        [(digested_at, item_id) for item_id in item_ids],
    )
    connection.commit()
