import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional


@contextmanager
def _connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _ensure_audit_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS memory_audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            chat_id TEXT NOT NULL,
            message_count INTEGER NOT NULL,
            bargain_count INTEGER NOT NULL,
            operator TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def _split_group_concat(value: Optional[str]) -> List[str]:
    if not value:
        return []
    return sorted({part for part in value.split(",") if part})


def _limit(value: int, default: int = 20, maximum: int = 100) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(1, min(parsed, maximum))


def search_conversations(db_path: Path, query: str, limit: int = 20) -> List[Dict[str, object]]:
    query = (query or "").strip()
    if not query:
        return []

    with _connect(db_path) as conn:
        if not _table_exists(conn, "messages"):
            return []

        like = f"%{query}%"
        rows = conn.execute(
            """
            SELECT
                chat_id,
                COUNT(*) AS message_count,
                MIN(timestamp) AS first_message_at,
                MAX(timestamp) AS latest_message_at,
                GROUP_CONCAT(DISTINCT item_id) AS item_ids,
                GROUP_CONCAT(DISTINCT user_id) AS user_ids
            FROM messages
            WHERE chat_id LIKE ?
               OR user_id LIKE ?
               OR item_id LIKE ?
               OR content LIKE ?
            GROUP BY chat_id
            ORDER BY latest_message_at DESC, chat_id ASC
            LIMIT ?
            """,
            (like, like, like, like, _limit(limit)),
        ).fetchall()

        return [
            {
                "chat_id": row["chat_id"],
                "message_count": int(row["message_count"] or 0),
                "first_message_at": row["first_message_at"],
                "latest_message_at": row["latest_message_at"],
                "item_ids": _split_group_concat(row["item_ids"]),
                "user_ids": _split_group_concat(row["user_ids"]),
            }
            for row in rows
            if row["chat_id"]
        ]


def get_conversation_detail(
    db_path: Path,
    chat_id: str,
    message_limit: int = 50,
) -> Optional[Dict[str, object]]:
    chat_id = (chat_id or "").strip()
    if not chat_id:
        return None

    with _connect(db_path) as conn:
        has_messages = _table_exists(conn, "messages")
        has_bargains = _table_exists(conn, "chat_bargain_counts")

        message_count = 0
        first_message_at = None
        latest_message_at = None
        item_ids: List[str] = []
        user_ids: List[str] = []
        messages: List[Dict[str, object]] = []

        if has_messages:
            summary = conn.execute(
                """
                SELECT
                    COUNT(*) AS message_count,
                    MIN(timestamp) AS first_message_at,
                    MAX(timestamp) AS latest_message_at,
                    GROUP_CONCAT(DISTINCT item_id) AS item_ids,
                    GROUP_CONCAT(DISTINCT user_id) AS user_ids
                FROM messages
                WHERE chat_id = ?
                """,
                (chat_id,),
            ).fetchone()
            message_count = int(summary["message_count"] or 0)
            first_message_at = summary["first_message_at"]
            latest_message_at = summary["latest_message_at"]
            item_ids = _split_group_concat(summary["item_ids"])
            user_ids = _split_group_concat(summary["user_ids"])

            preview_rows = conn.execute(
                """
                SELECT id, user_id, item_id, role, content, timestamp, chat_id
                FROM (
                    SELECT id, user_id, item_id, role, content, timestamp, chat_id
                    FROM messages
                    WHERE chat_id = ?
                    ORDER BY timestamp DESC, id DESC
                    LIMIT ?
                )
                ORDER BY timestamp ASC, id ASC
                """,
                (chat_id, _limit(message_limit, default=50, maximum=200)),
            ).fetchall()
            messages = [
                {
                    "id": row["id"],
                    "user_id": row["user_id"],
                    "item_id": row["item_id"],
                    "role": row["role"],
                    "content": row["content"],
                    "timestamp": row["timestamp"],
                    "chat_id": row["chat_id"],
                }
                for row in preview_rows
            ]

        bargain_count = 0
        bargain_exists = False
        if has_bargains:
            row = conn.execute(
                "SELECT count FROM chat_bargain_counts WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()
            if row:
                bargain_exists = True
                bargain_count = int(row["count"] or 0)

        if message_count == 0 and not bargain_exists:
            return None

        return {
            "summary": {
                "chat_id": chat_id,
                "message_count": message_count,
                "bargain_count": bargain_count,
                "first_message_at": first_message_at,
                "latest_message_at": latest_message_at,
                "item_ids": item_ids,
                "user_ids": user_ids,
            },
            "messages": messages,
        }


def delete_conversation_memory(
    db_path: Path,
    chat_id: str,
    operator: str = "",
) -> Dict[str, object]:
    chat_id = (chat_id or "").strip()
    if not chat_id:
        return {"found": False, "deleted_messages": 0, "deleted_bargain_counts": 0}

    with _connect(db_path) as conn:
        _ensure_audit_table(conn)
        has_messages = _table_exists(conn, "messages")
        has_bargains = _table_exists(conn, "chat_bargain_counts")

        message_count = 0
        if has_messages:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM messages WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()
            message_count = int(row["count"] or 0)

        bargain_count = 0
        bargain_exists = False
        if has_bargains:
            row = conn.execute(
                "SELECT count FROM chat_bargain_counts WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()
            if row:
                bargain_exists = True
                bargain_count = int(row["count"] or 0)

        if message_count == 0 and not bargain_exists:
            return {"found": False, "deleted_messages": 0, "deleted_bargain_counts": 0}

        deleted_messages = 0
        deleted_bargain_counts = 0
        with conn:
            if has_messages:
                cursor = conn.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
                deleted_messages = cursor.rowcount
            if has_bargains:
                cursor = conn.execute("DELETE FROM chat_bargain_counts WHERE chat_id = ?", (chat_id,))
                deleted_bargain_counts = cursor.rowcount
            conn.execute(
                """
                INSERT INTO memory_audit_events
                    (action, chat_id, message_count, bargain_count, operator)
                VALUES (?, ?, ?, ?, ?)
                """,
                ("physical_delete", chat_id, message_count, bargain_count, operator or ""),
            )

        return {
            "found": True,
            "deleted_messages": deleted_messages,
            "deleted_bargain_counts": deleted_bargain_counts,
        }


def list_audit_events(db_path: Path, limit: int = 20) -> List[Dict[str, object]]:
    with _connect(db_path) as conn:
        _ensure_audit_table(conn)
        rows = conn.execute(
            """
            SELECT id, action, chat_id, message_count, bargain_count, operator, created_at
            FROM memory_audit_events
            ORDER BY id DESC
            LIMIT ?
            """,
            (_limit(limit),),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "action": row["action"],
                "chat_id": row["chat_id"],
                "message_count": int(row["message_count"] or 0),
                "bargain_count": int(row["bargain_count"] or 0),
                "operator": row["operator"] or "",
                "created_at": row["created_at"],
            }
            for row in rows
        ]
