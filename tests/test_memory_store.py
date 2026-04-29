import sqlite3
import tempfile
import unittest
from pathlib import Path

from xianyu_webui.app.memory_store import (
    delete_conversation_memory,
    get_conversation_detail,
    list_audit_events,
    search_conversations,
)


class MemoryStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "chat_history.db"
        self._init_db()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _init_db(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                item_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                chat_id TEXT
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE chat_bargain_counts (
                chat_id TEXT PRIMARY KEY,
                count INTEGER DEFAULT 0,
                last_updated DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE items (
                item_id TEXT PRIMARY KEY,
                data TEXT NOT NULL,
                price REAL,
                description TEXT,
                last_updated DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        rows = [
            ("buyer-a", "item-1", "user", "你好，还在吗", "2026-04-28T10:00:00", "chat-a"),
            ("seller", "item-1", "assistant", "在的，可以拍", "2026-04-28T10:01:00", "chat-a"),
            ("buyer-a", "item-1", "user", "能便宜点吗", "2026-04-28T10:02:00", "chat-a"),
            ("buyer-b", "item-2", "user", "参数是什么", "2026-04-28T11:00:00", "chat-b"),
        ]
        cursor.executemany(
            """
            INSERT INTO messages (user_id, item_id, role, content, timestamp, chat_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        cursor.executemany(
            "INSERT INTO chat_bargain_counts (chat_id, count, last_updated) VALUES (?, ?, ?)",
            [
                ("chat-a", 2, "2026-04-28T10:02:30"),
                ("chat-orphan", 1, "2026-04-28T12:00:00"),
            ],
        )
        cursor.executemany(
            "INSERT INTO items (item_id, data, price, description) VALUES (?, ?, ?, ?)",
            [
                ("item-1", '{"title":"商品1"}', 100.0, "商品1"),
                ("item-2", '{"title":"商品2"}', 200.0, "商品2"),
            ],
        )
        conn.commit()
        conn.close()

    def test_search_conversations_matches_content_user_item_and_chat_id(self):
        by_keyword = search_conversations(self.db_path, "便宜")
        self.assertEqual([row["chat_id"] for row in by_keyword], ["chat-a"])

        by_user = search_conversations(self.db_path, "buyer-b")
        self.assertEqual([row["chat_id"] for row in by_user], ["chat-b"])

        by_item = search_conversations(self.db_path, "item-1")
        self.assertEqual([row["chat_id"] for row in by_item], ["chat-a"])

        by_chat = search_conversations(self.db_path, "chat-b")
        self.assertEqual([row["chat_id"] for row in by_chat], ["chat-b"])

    def test_get_conversation_detail_includes_summary_messages_and_bargain_count(self):
        detail = get_conversation_detail(self.db_path, "chat-a", message_limit=2)

        self.assertIsNotNone(detail)
        self.assertEqual(detail["summary"]["chat_id"], "chat-a")
        self.assertEqual(detail["summary"]["message_count"], 3)
        self.assertEqual(detail["summary"]["bargain_count"], 2)
        self.assertEqual(detail["summary"]["item_ids"], ["item-1"])
        self.assertEqual([message["content"] for message in detail["messages"]], ["在的，可以拍", "能便宜点吗"])

    def test_get_conversation_detail_returns_bargain_only_conversation(self):
        detail = get_conversation_detail(self.db_path, "chat-orphan")

        self.assertIsNotNone(detail)
        self.assertEqual(detail["summary"]["chat_id"], "chat-orphan")
        self.assertEqual(detail["summary"]["message_count"], 0)
        self.assertEqual(detail["summary"]["bargain_count"], 1)
        self.assertEqual(detail["messages"], [])

    def test_delete_conversation_memory_physically_removes_only_messages_and_bargain_count(self):
        result = delete_conversation_memory(self.db_path, "chat-a", operator="admin")

        self.assertTrue(result["found"])
        self.assertEqual(result["deleted_messages"], 3)
        self.assertEqual(result["deleted_bargain_counts"], 1)

        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM messages WHERE chat_id = 'chat-a'")
        self.assertEqual(cursor.fetchone()[0], 0)
        cursor.execute("SELECT COUNT(*) FROM chat_bargain_counts WHERE chat_id = 'chat-a'")
        self.assertEqual(cursor.fetchone()[0], 0)
        cursor.execute("SELECT COUNT(*) FROM messages WHERE chat_id = 'chat-b'")
        self.assertEqual(cursor.fetchone()[0], 1)
        cursor.execute("SELECT COUNT(*) FROM items")
        self.assertEqual(cursor.fetchone()[0], 2)
        conn.close()

    def test_delete_conversation_memory_writes_audit_without_message_content(self):
        delete_conversation_memory(self.db_path, "chat-a", operator="admin")

        events = list_audit_events(self.db_path)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "physical_delete")
        self.assertEqual(events[0]["chat_id"], "chat-a")
        self.assertEqual(events[0]["message_count"], 3)
        self.assertEqual(events[0]["bargain_count"], 2)
        self.assertEqual(events[0]["operator"], "admin")
        self.assertNotIn("能便宜点吗", str(events[0]))

    def test_delete_missing_conversation_reports_not_found_and_does_not_audit(self):
        result = delete_conversation_memory(self.db_path, "missing-chat", operator="admin")

        self.assertFalse(result["found"])
        self.assertEqual(result["deleted_messages"], 0)
        self.assertEqual(result["deleted_bargain_counts"], 0)
        self.assertEqual(list_audit_events(self.db_path), [])


if __name__ == "__main__":
    unittest.main()
