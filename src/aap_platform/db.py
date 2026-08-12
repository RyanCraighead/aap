from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class Database:
    """Small SQLite repository with JSON records and a dedicated audit table."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._initialize()

    def _initialize(self) -> None:
        with self._lock, self._connection:
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.execute("PRAGMA foreign_keys=ON")
            self._connection.execute("PRAGMA busy_timeout=5000")
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS objects (
                    kind TEXT NOT NULL,
                    id TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (kind, id)
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    context_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    body TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (context_id, agent_id)
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT NOT NULL UNIQUE,
                    timestamp TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT NOT NULL,
                    details TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL,
                    signature TEXT NOT NULL
                );
                """
            )

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Serialize a multi-step read/validate/write operation in this process.

        SQLite still provides the durable transaction boundary; the outer re-entrant
        lock prevents another AAP request in this process from interleaving between
        security-sensitive reads and writes such as grant consumption or audit append.
        """
        with self._lock:
            yield

    @staticmethod
    def _json(value: BaseModel | dict[str, Any] | list[Any]) -> str:
        if isinstance(value, BaseModel):
            payload = value.model_dump(mode="json")
        else:
            payload = value
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)

    def upsert(self, kind: str, object_id: str, value: BaseModel | dict[str, Any]) -> None:
        body = self._json(value)
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO objects(kind, id, body) VALUES (?, ?, ?)
                ON CONFLICT(kind, id) DO UPDATE SET
                    body=excluded.body,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (kind, object_id, body),
            )

    def get_raw(self, kind: str, object_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT body FROM objects WHERE kind=? AND id=?", (kind, object_id)
            ).fetchone()
        return json.loads(row["body"]) if row else None

    def get(self, kind: str, object_id: str, model: type[T]) -> T | None:
        raw = self.get_raw(kind, object_id)
        return model.model_validate(raw) if raw is not None else None

    def list_raw(self, kind: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT body FROM objects WHERE kind=? ORDER BY updated_at DESC", (kind,)
            ).fetchall()
        return [json.loads(row["body"]) for row in rows]

    def list(self, kind: str, model: type[T]) -> list[T]:
        return [model.model_validate(item) for item in self.list_raw(kind)]

    def delete(self, kind: str, object_id: str) -> bool:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "DELETE FROM objects WHERE kind=? AND id=?", (kind, object_id)
            )
        return cursor.rowcount > 0

    def count(self, kind: str) -> int:
        with self._lock:
            row = self._connection.execute(
                "SELECT COUNT(*) AS count FROM objects WHERE kind=?", (kind,)
            ).fetchone()
        return int(row["count"])

    def save_conversation(self, context_id: str, agent_id: str, messages: Iterable[BaseModel]) -> None:
        body = self._json([message.model_dump(mode="json") for message in messages])
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO conversations(context_id, agent_id, body) VALUES (?, ?, ?)
                ON CONFLICT(context_id, agent_id) DO UPDATE SET
                    body=excluded.body,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (context_id, agent_id, body),
            )

    def load_conversation(self, context_id: str, agent_id: str) -> list[dict[str, Any]]:
        with self._lock:
            row = self._connection.execute(
                "SELECT body FROM conversations WHERE context_id=? AND agent_id=?",
                (context_id, agent_id),
            ).fetchone()
        return json.loads(row["body"]) if row else []

    def last_audit_hash(self) -> str:
        with self._lock:
            row = self._connection.execute(
                "SELECT event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
        return str(row["event_hash"]) if row else ""

    def append_audit(self, event: BaseModel) -> int:
        payload = event.model_dump(mode="json")
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                INSERT INTO audit_events(
                    id, timestamp, actor, action, target, details,
                    previous_hash, event_hash, signature
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload["id"],
                    payload["timestamp"],
                    payload["actor"],
                    payload["action"],
                    payload["target"],
                    json.dumps(payload["details"], separators=(",", ":"), ensure_ascii=False),
                    payload["previous_hash"],
                    payload["event_hash"],
                    payload["signature"],
                ),
            )
        return int(cursor.lastrowid)

    def list_audit_raw(self, limit: int = 100, ascending: bool = False) -> list[dict[str, Any]]:
        order = "ASC" if ascending else "DESC"
        with self._lock:
            rows = self._connection.execute(
                f"SELECT * FROM audit_events ORDER BY sequence {order} LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "sequence": row["sequence"],
                "id": row["id"],
                "timestamp": row["timestamp"],
                "actor": row["actor"],
                "action": row["action"],
                "target": row["target"],
                "details": json.loads(row["details"]),
                "previous_hash": row["previous_hash"],
                "event_hash": row["event_hash"],
                "signature": row["signature"],
            }
            for row in rows
        ]

    def close(self) -> None:
        with self._lock:
            self._connection.close()
