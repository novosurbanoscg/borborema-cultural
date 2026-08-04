from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    title TEXT,
    event_url TEXT,
    ticket_url TEXT,
    short_description TEXT,
    starts_at TEXT,
    venue TEXT,
    address TEXT,
    city TEXT,
    raw_text TEXT NOT NULL,
    source_type TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def connect(path: str) -> sqlite3.Connection:
    database = Path(path)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute(SCHEMA)
    return connection


def save_event(connection: sqlite3.Connection, event: dict[str, Any], source_type: str) -> dict[str, Any]:
    columns = ["title", "event_url", "ticket_url", "short_description", "starts_at", "venue", "address", "city", "raw_text"]
    values = [event.get(column) for column in columns]
    cursor = connection.execute(
        f"INSERT INTO events ({', '.join(columns)}, source_type) VALUES ({', '.join('?' for _ in columns)}, ?)",
        [*values, source_type],
    )
    connection.commit()
    return dict(connection.execute("SELECT * FROM events WHERE id = ?", (cursor.lastrowid,)).fetchone())


def list_events(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(row) for row in connection.execute("SELECT * FROM events ORDER BY starts_at IS NULL, starts_at, id DESC")]


def to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)
