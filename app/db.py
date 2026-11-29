"""Conversation memory: stores every inbound and outbound message in SQLite.

The AI reads a contact's recent history from here, so it "remembers"
earlier parts of the conversation.
"""

import sqlite3
import threading
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id  TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('customer', 'assistant')),
    text        TEXT NOT NULL,
    channel     TEXT NOT NULL DEFAULT 'sms',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_contact ON messages (contact_id, id);

-- Webhook providers retry deliveries. Remembering each event_id lets us
-- ignore duplicates instead of replying to the same message twice.
CREATE TABLE IF NOT EXISTS processed_events (
    event_id    TEXT PRIMARY KEY,
    contact_id  TEXT NOT NULL,
    reply_text  TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
"""


class ConversationStore:
    def __init__(self, db_path: str):
        # check_same_thread=False + a lock: FastAPI may call us from worker threads.
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def add_message(self, contact_id: str, role: str, text: str, channel: str = "sms") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages (contact_id, role, text, channel, created_at) VALUES (?, ?, ?, ?, ?)",
                (contact_id, role, text, channel, self._now()),
            )
            self._conn.commit()

    def history(self, contact_id: str, limit: int = 20) -> list[dict]:
        """Return the contact's last `limit` messages, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT role, text, channel, created_at FROM messages "
                "WHERE contact_id = ? ORDER BY id DESC LIMIT ?",
                (contact_id, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def get_processed_reply(self, event_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT reply_text FROM processed_events WHERE event_id = ?", (event_id,)
            ).fetchone()
        return row["reply_text"] if row else None

    def mark_processed(self, event_id: str, contact_id: str, reply_text: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO processed_events (event_id, contact_id, reply_text, created_at) "
                "VALUES (?, ?, ?, ?)",
                (event_id, contact_id, reply_text, self._now()),
            )
            self._conn.commit()
