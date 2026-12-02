"""SQLite storage for clipboard history, shared by clipd (writer) and `v clip` (reader)."""
from __future__ import annotations

import sqlite3
import time

from .config import DATA_DIR

DB_PATH = DATA_DIR / "clipboard.db"
MAX_CHARS = 200_000  # skip giant clips (logs, base64 blobs)


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        """CREATE TABLE IF NOT EXISTS clips(
               id INTEGER PRIMARY KEY,
               text TEXT NOT NULL UNIQUE,
               created_at REAL NOT NULL)"""
    )
    con.execute("CREATE INDEX IF NOT EXISTS clips_created ON clips(created_at)")
    return con


def add(con: sqlite3.Connection, text: str, max_items: int) -> None:
    """Insert or bump to the top; trim history to max_items."""
    con.execute(
        "INSERT INTO clips(text, created_at) VALUES(?, ?) "
        "ON CONFLICT(text) DO UPDATE SET created_at = excluded.created_at",
        (text, time.time()),
    )
    con.execute(
        "DELETE FROM clips WHERE id NOT IN "
        "(SELECT id FROM clips ORDER BY created_at DESC LIMIT ?)",
        (max_items,),
    )
    con.commit()


def recent(con: sqlite3.Connection, limit: int) -> list[tuple[int, str, float]]:
    return con.execute(
        "SELECT id, text, created_at FROM clips ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()


def search(con: sqlite3.Connection, query: str, limit: int) -> list[tuple[int, str, float]]:
    return con.execute(
        "SELECT id, text, created_at FROM clips WHERE instr(lower(text), lower(?)) > 0 "
        "ORDER BY created_at DESC LIMIT ?",
        (query, limit),
    ).fetchall()


def clear(con: sqlite3.Connection) -> None:
    con.execute("DELETE FROM clips")
    con.commit()
