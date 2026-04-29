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


def _ensure_control_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS conversation_states (
            chat_id TEXT PRIMARY KEY,
            mode TEXT NOT NULL DEFAULT 'auto',
            operator TEXT,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS outbound_commands (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL,
            to_user_id TEXT NOT NULL,
            item_id TEXT,
            command_type TEXT NOT NULL,
            content TEXT,
            image_url TEXT,
            image_width INTEGER DEFAULT 800,
            image_height INTEGER DEFAULT 600,
            status TEXT NOT NULL DEFAULT 'pending',
            error TEXT,
            operator TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            sent_at DATETIME
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_outbound_status ON outbound_commands (status, id)"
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
        return list_memory_conversations(db_path, limit)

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
                "bargain_count": 0,
                "first_message_at": row["first_message_at"],
                "latest_message_at": row["latest_message_at"],
                "item_ids": _split_group_concat(row["item_ids"]),
                "user_ids": _split_group_concat(row["user_ids"]),
            }
            for row in rows
            if row["chat_id"]
        ]


def list_memory_conversations(db_path: Path, limit: int = 50) -> List[Dict[str, object]]:
    with _connect(db_path) as conn:
        if not _table_exists(conn, "messages") and not _table_exists(conn, "chat_bargain_counts"):
            return []

        conversations: Dict[str, Dict[str, object]] = {}

        if _table_exists(conn, "messages"):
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
                WHERE chat_id IS NOT NULL AND chat_id <> ''
                GROUP BY chat_id
                ORDER BY latest_message_at DESC, chat_id ASC
                LIMIT ?
                """,
                (_limit(limit, default=50, maximum=200),),
            ).fetchall()
            for row in rows:
                conversations[row["chat_id"]] = {
                    "chat_id": row["chat_id"],
                    "message_count": int(row["message_count"] or 0),
                    "bargain_count": 0,
                    "first_message_at": row["first_message_at"],
                    "latest_message_at": row["latest_message_at"],
                    "item_ids": _split_group_concat(row["item_ids"]),
                    "user_ids": _split_group_concat(row["user_ids"]),
                }

        if _table_exists(conn, "chat_bargain_counts"):
            rows = conn.execute(
                """
                SELECT chat_id, count, last_updated
                FROM chat_bargain_counts
                WHERE chat_id IS NOT NULL AND chat_id <> ''
                ORDER BY last_updated DESC, chat_id ASC
                LIMIT ?
                """,
                (_limit(limit, default=50, maximum=200),),
            ).fetchall()
            for row in rows:
                chat_id = row["chat_id"]
                conversation = conversations.setdefault(
                    chat_id,
                    {
                        "chat_id": chat_id,
                        "message_count": 0,
                        "bargain_count": 0,
                        "first_message_at": None,
                        "latest_message_at": row["last_updated"],
                        "item_ids": [],
                        "user_ids": [],
                    },
                )
                conversation["bargain_count"] = int(row["count"] or 0)
                if not conversation.get("latest_message_at"):
                    conversation["latest_message_at"] = row["last_updated"]

        rows = list(conversations.values())
        rows.sort(key=lambda item: (item.get("latest_message_at") or "", item["chat_id"]), reverse=True)
        return rows[:_limit(limit, default=50, maximum=200)]


def list_recent_conversations(db_path: Path, limit: int = 50) -> List[Dict[str, object]]:
    with _connect(db_path) as conn:
        _ensure_control_tables(conn)
        if not _table_exists(conn, "messages"):
            return []

        rows = conn.execute(
            """
            SELECT
                m.chat_id,
                COUNT(*) AS message_count,
                MIN(m.timestamp) AS first_message_at,
                MAX(m.timestamp) AS latest_message_at,
                GROUP_CONCAT(DISTINCT m.item_id) AS item_ids,
                GROUP_CONCAT(DISTINCT m.user_id) AS user_ids,
                (
                    SELECT content
                    FROM messages latest
                    WHERE latest.chat_id = m.chat_id
                    ORDER BY latest.timestamp DESC, latest.id DESC
                    LIMIT 1
                ) AS latest_content,
                (
                    SELECT user_id
                    FROM messages buyer
                    WHERE buyer.chat_id = m.chat_id AND buyer.role = 'user'
                    ORDER BY buyer.timestamp DESC, buyer.id DESC
                    LIMIT 1
                ) AS buyer_user_id,
                (
                    SELECT item_id
                    FROM messages item_msg
                    WHERE item_msg.chat_id = m.chat_id AND item_msg.item_id IS NOT NULL
                    ORDER BY item_msg.timestamp DESC, item_msg.id DESC
                    LIMIT 1
                ) AS latest_item_id,
                COALESCE(s.mode, 'auto') AS mode,
                s.updated_at AS mode_updated_at
            FROM messages m
            LEFT JOIN conversation_states s ON s.chat_id = m.chat_id
            WHERE m.chat_id IS NOT NULL AND m.chat_id <> ''
            GROUP BY m.chat_id
            ORDER BY latest_message_at DESC, m.chat_id ASC
            LIMIT ?
            """,
            (_limit(limit, default=50, maximum=200),),
        ).fetchall()

        return [_conversation_row(row) for row in rows]


def get_conversation_detail(
    db_path: Path,
    chat_id: str,
    message_limit: int = 50,
) -> Optional[Dict[str, object]]:
    chat_id = (chat_id or "").strip()
    if not chat_id:
        return None

    with _connect(db_path) as conn:
        _ensure_control_tables(conn)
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

            meta = conn.execute(
                """
                SELECT
                    (
                        SELECT user_id
                        FROM messages buyer
                        WHERE buyer.chat_id = ? AND buyer.role = 'user'
                        ORDER BY buyer.timestamp DESC, buyer.id DESC
                        LIMIT 1
                    ) AS buyer_user_id,
                    (
                        SELECT item_id
                        FROM messages item_msg
                        WHERE item_msg.chat_id = ? AND item_msg.item_id IS NOT NULL
                        ORDER BY item_msg.timestamp DESC, item_msg.id DESC
                        LIMIT 1
                    ) AS latest_item_id
                """,
                (chat_id, chat_id),
            ).fetchone()
            buyer_user_id = meta["buyer_user_id"] or ""
            latest_item_id = meta["latest_item_id"] or ""
        else:
            buyer_user_id = ""
            latest_item_id = ""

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

        state = conn.execute(
            "SELECT mode, updated_at, operator FROM conversation_states WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()
        mode = state["mode"] if state and state["mode"] in {"auto", "manual"} else "auto"
        mode_updated_at = state["updated_at"] if state else None

        command_rows = conn.execute(
            """
            SELECT id, command_type, content, image_url, image_width, image_height,
                   status, error, operator, created_at, sent_at
            FROM outbound_commands
            WHERE chat_id = ?
            ORDER BY id DESC
            LIMIT 20
            """,
            (chat_id,),
        ).fetchall()
        commands = [_command_row(row) for row in command_rows]

        return {
            "summary": {
                "chat_id": chat_id,
                "message_count": message_count,
                "bargain_count": bargain_count,
                "first_message_at": first_message_at,
                "latest_message_at": latest_message_at,
                "item_ids": item_ids,
                "user_ids": user_ids,
                "buyer_user_id": buyer_user_id,
                "latest_item_id": latest_item_id,
                "mode": mode,
                "mode_updated_at": mode_updated_at,
            },
            "messages": messages,
            "commands": commands,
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
        _ensure_control_tables(conn)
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


def set_conversation_mode(
    db_path: Path,
    chat_id: str,
    mode: str,
    operator: str = "",
) -> Dict[str, object]:
    chat_id = (chat_id or "").strip()
    mode = mode if mode in {"auto", "manual"} else "auto"
    if not chat_id:
        return {"ok": False, "detail": "chat_id 不能为空"}

    with _connect(db_path) as conn:
        _ensure_control_tables(conn)
        with conn:
            conn.execute(
                """
                INSERT INTO conversation_states (chat_id, mode, operator, updated_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(chat_id)
                DO UPDATE SET mode = excluded.mode,
                              operator = excluded.operator,
                              updated_at = CURRENT_TIMESTAMP
                """,
                (chat_id, mode, operator or ""),
            )
        row = conn.execute(
            "SELECT chat_id, mode, operator, updated_at FROM conversation_states WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()
        return {
            "ok": True,
            "state": {
                "chat_id": row["chat_id"],
                "mode": row["mode"],
                "operator": row["operator"] or "",
                "updated_at": row["updated_at"],
            },
        }


def enqueue_outbound_command(
    db_path: Path,
    chat_id: str,
    to_user_id: str,
    item_id: str = "",
    command_type: str = "text",
    content: str = "",
    image_url: str = "",
    image_width: int = 800,
    image_height: int = 600,
    operator: str = "",
) -> Dict[str, object]:
    chat_id = (chat_id or "").strip()
    to_user_id = (to_user_id or "").strip()
    command_type = command_type if command_type in {"text", "image"} else "text"
    content = (content or "").strip()
    image_url = (image_url or "").strip()

    if not chat_id:
        return {"ok": False, "detail": "chat_id 不能为空"}
    if not to_user_id:
        return {"ok": False, "detail": "缺少买家 user_id，无法发送"}
    if command_type == "text" and not content:
        return {"ok": False, "detail": "文本内容不能为空"}
    if command_type == "image" and not image_url:
        return {"ok": False, "detail": "图片 URL 不能为空"}

    with _connect(db_path) as conn:
        _ensure_control_tables(conn)
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO outbound_commands
                    (chat_id, to_user_id, item_id, command_type, content, image_url,
                     image_width, image_height, operator)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chat_id,
                    to_user_id,
                    item_id or "",
                    command_type,
                    content,
                    image_url,
                    _positive_int(image_width, 800),
                    _positive_int(image_height, 600),
                    operator or "",
                ),
            )
        return {"ok": True, "command_id": cursor.lastrowid}


def _conversation_row(row: sqlite3.Row) -> Dict[str, object]:
    return {
        "chat_id": row["chat_id"],
        "message_count": int(row["message_count"] or 0),
        "first_message_at": row["first_message_at"],
        "latest_message_at": row["latest_message_at"],
        "item_ids": _split_group_concat(row["item_ids"]),
        "user_ids": _split_group_concat(row["user_ids"]),
        "latest_content": row["latest_content"] or "",
        "buyer_user_id": row["buyer_user_id"] or "",
        "latest_item_id": row["latest_item_id"] or "",
        "mode": row["mode"] if row["mode"] in {"auto", "manual"} else "auto",
        "mode_updated_at": row["mode_updated_at"],
    }


def _command_row(row: sqlite3.Row) -> Dict[str, object]:
    return {
        "id": row["id"],
        "command_type": row["command_type"],
        "content": row["content"] or "",
        "image_url": row["image_url"] or "",
        "image_width": int(row["image_width"] or 800),
        "image_height": int(row["image_height"] or 600),
        "status": row["status"],
        "error": row["error"] or "",
        "operator": row["operator"] or "",
        "created_at": row["created_at"],
        "sent_at": row["sent_at"],
    }


def _positive_int(value: int, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(1, parsed)
