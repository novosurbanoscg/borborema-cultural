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
    ends_at TEXT,
    venue TEXT,
    address TEXT,
    city TEXT,
    llm_status TEXT NOT NULL DEFAULT 'not_attempted',
    llm_model TEXT,
    llm_request_id TEXT,
    llm_input_tokens INTEGER,
    llm_output_tokens INTEGER,
    llm_total_tokens INTEGER,
    llm_error TEXT,
    raw_text TEXT NOT NULL,
    source_type TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS llm_usage (
    id INTEGER PRIMARY KEY,
    usage_date TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_tokens INTEGER NOT NULL DEFAULT 0,
    request_id TEXT,
    error TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

EVENT_MIGRATIONS = {
    "ends_at": "TEXT",
    "llm_status": "TEXT NOT NULL DEFAULT 'not_attempted'",
    "llm_model": "TEXT",
    "llm_request_id": "TEXT",
    "llm_input_tokens": "INTEGER",
    "llm_output_tokens": "INTEGER",
    "llm_total_tokens": "INTEGER",
    "llm_error": "TEXT",
}

USAGE_MIGRATIONS = {"estimated_tokens": "INTEGER NOT NULL DEFAULT 0"}


def connect(path: str) -> sqlite3.Connection:
    database = Path(path)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    known_columns = {row[1] for row in connection.execute("PRAGMA table_info(events)")}
    for column, definition in EVENT_MIGRATIONS.items():
        if column not in known_columns:
            connection.execute(f"ALTER TABLE events ADD COLUMN {column} {definition}")
    usage_columns = {row[1] for row in connection.execute("PRAGMA table_info(llm_usage)")}
    for column, definition in USAGE_MIGRATIONS.items():
        if column not in usage_columns:
            connection.execute(f"ALTER TABLE llm_usage ADD COLUMN {column} {definition}")
    connection.commit()
    return connection


def save_event(connection: sqlite3.Connection, event: dict[str, Any], source_type: str) -> dict[str, Any]:
    llm = event.get("llm", {})
    event = {
        **event,
        "llm_status": llm.get("status", "not_attempted"),
        "llm_model": llm.get("model"),
        "llm_request_id": llm.get("request_id"),
        "llm_input_tokens": llm.get("input_tokens"),
        "llm_output_tokens": llm.get("output_tokens"),
        "llm_total_tokens": llm.get("total_tokens"),
        "llm_error": llm.get("error"),
    }
    columns = [
        "title", "event_url", "ticket_url", "short_description", "starts_at", "ends_at", "venue", "address", "city", "raw_text",
        "llm_status", "llm_model", "llm_request_id", "llm_input_tokens", "llm_output_tokens", "llm_total_tokens", "llm_error",
    ]
    values = [event.get(column) for column in columns]
    cursor = connection.execute(
        f"INSERT INTO events ({', '.join(columns)}, source_type) VALUES ({', '.join('?' for _ in columns)}, ?)",
        [*values, source_type],
    )
    connection.commit()
    return dict(connection.execute("SELECT * FROM events WHERE id = ?", (cursor.lastrowid,)).fetchone())


def list_events(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(row) for row in connection.execute("SELECT * FROM events ORDER BY starts_at IS NULL, starts_at, id DESC")]


def get_event(connection: sqlite3.Connection, event_id: int) -> dict[str, Any] | None:
    row = connection.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    return dict(row) if row else None


def daily_llm_tokens(connection: sqlite3.Connection, usage_date: str) -> int:
    return connection.execute(
        "SELECT COALESCE(SUM(CASE WHEN total_tokens > 0 THEN total_tokens ELSE estimated_tokens END), 0) FROM llm_usage WHERE usage_date = ?",
        (usage_date,),
    ).fetchone()[0]


def record_llm_usage(connection: sqlite3.Connection, usage_date: str, model: str, status: str, input_tokens: int, output_tokens: int, total_tokens: int, request_id: str | None, error: str | None = None, estimated_tokens: int = 0) -> None:
    connection.execute(
        "INSERT INTO llm_usage (usage_date, model, status, input_tokens, output_tokens, total_tokens, estimated_tokens, request_id, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (usage_date, model, status, input_tokens, output_tokens, total_tokens, estimated_tokens, request_id, error),
    )
    connection.commit()


def to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)
