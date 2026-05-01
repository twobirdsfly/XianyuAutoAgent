import sqlite3
import tempfile
import unittest
from pathlib import Path

from xianyu_webui.app.memory_store import (
    delete_conversation_memory,
    enqueue_outbound_command,
    get_conversation_detail,
    list_memory_conversations,
    list_recent_conversations,
    list_audit_events,
    search_conversations,
    set_conversation_mode,
)
from xianyu_webui.app.rule_store import list_rules, save_rules
from xianyu_webui.app.product_store import (
    build_profile_prompt,
    draft_profile,
    get_enabled_profile_prompt,
    list_product_catalog,
    list_profiles,
    upsert_profile,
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
        self.assertEqual(detail["summary"]["buyer_user_id"], "buyer-a")
        self.assertEqual(detail["summary"]["latest_item_id"], "item-1")
        self.assertEqual(detail["summary"]["mode"], "auto")
        self.assertEqual([message["content"] for message in detail["messages"]], ["在的，可以拍", "能便宜点吗"])

    def test_list_recent_conversations_includes_latest_preview_and_mode(self):
        set_conversation_mode(self.db_path, "chat-a", "manual", operator="admin")

        rows = list_recent_conversations(self.db_path)

        self.assertEqual([row["chat_id"] for row in rows], ["chat-b", "chat-a"])
        chat_a = rows[1]
        self.assertEqual(chat_a["latest_content"], "能便宜点吗")
        self.assertEqual(chat_a["buyer_user_id"], "buyer-a")
        self.assertEqual(chat_a["latest_item_id"], "item-1")
        self.assertEqual(chat_a["mode"], "manual")

    def test_list_memory_conversations_includes_recent_and_bargain_only_rows(self):
        rows = list_memory_conversations(self.db_path)
        by_chat_id = {row["chat_id"]: row for row in rows}

        self.assertIn("chat-a", by_chat_id)
        self.assertIn("chat-b", by_chat_id)
        self.assertIn("chat-orphan", by_chat_id)
        self.assertEqual(by_chat_id["chat-a"]["message_count"], 3)
        self.assertEqual(by_chat_id["chat-a"]["bargain_count"], 2)
        self.assertEqual(by_chat_id["chat-orphan"]["message_count"], 0)
        self.assertEqual(by_chat_id["chat-orphan"]["bargain_count"], 1)

    def test_enqueue_outbound_command_records_pending_command(self):
        result = enqueue_outbound_command(
            self.db_path,
            chat_id="chat-a",
            to_user_id="buyer-a",
            item_id="item-1",
            command_type="text",
            content="好的，稍等",
            operator="admin",
        )

        self.assertTrue(result["ok"])
        detail = get_conversation_detail(self.db_path, "chat-a")
        self.assertEqual(detail["commands"][0]["status"], "pending")
        self.assertEqual(detail["commands"][0]["content"], "好的，稍等")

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

    def test_keyword_rule_store_normalizes_rules(self):
        path = Path(self.tmpdir.name) / "keyword_rules.json"

        saved = save_rules(path, [
            {
                "name": "问发货",
                "enabled": True,
                "keywords": "发货\n邮寄",
                "action": "llm_guidance",
                "intent": "default",
                "priority": "5",
            }
        ])

        self.assertEqual(saved[0]["keywords"], ["发货", "邮寄"])
        self.assertEqual(saved[0]["priority"], 5)
        self.assertEqual(list_rules(path)[0]["action"], "llm_guidance")

    def test_product_profile_store_builds_item_specific_prompt(self):
        path = Path(self.tmpdir.name) / "product_profiles.json"

        profile = draft_profile("item-1", "测试商品")
        profile["selling_points"] = "成色好，配件齐"
        saved = upsert_profile(path, profile)

        self.assertEqual(list_profiles(path)[0]["item_id"], "item-1")
        prompt = get_enabled_profile_prompt(path, "item-1")
        self.assertIn("【商品专属配置】", prompt)
        self.assertIn("测试商品", prompt)
        self.assertIn("成色好，配件齐", prompt)
        self.assertIn("全局安全规则", build_profile_prompt(saved))

    def test_product_profile_prompt_scopes_expert_sections_by_intent(self):
        profile = draft_profile("item-1", "测试商品")
        profile["selling_points"] = "成色好，配件齐"
        profile["price_guidance"] = "标价就是底价，不降价。"
        profile["tech_guidance"] = "只回答实物能确认的信息。"
        profile["fulfillment_guidance"] = "默认快递发货。"
        profile["aftersale_guidance"] = "签收后按平台规则处理。"

        classify_prompt = build_profile_prompt(profile, intent="classify")
        price_prompt = build_profile_prompt(profile, intent="price")
        tech_prompt = build_profile_prompt(profile, intent="tech")
        default_prompt = build_profile_prompt(profile, intent="default")

        self.assertIn("成色好，配件齐", price_prompt)
        self.assertIn("标价就是底价", price_prompt)
        self.assertNotIn("技术答疑边界", price_prompt)
        self.assertNotIn("物流/自提/履约", price_prompt)

        self.assertIn("只回答实物能确认", tech_prompt)
        self.assertIn("价格策略摘要", tech_prompt)
        self.assertIn("标价就是底价", tech_prompt)
        self.assertNotIn("物流/自提/履约", tech_prompt)

        self.assertIn("默认快递发货", default_prompt)
        self.assertIn("签收后按平台规则", default_prompt)
        self.assertIn("价格策略摘要", default_prompt)
        self.assertIn("标价就是底价", default_prompt)
        self.assertNotIn("技术答疑边界", default_prompt)

        self.assertIn("商品卖点", classify_prompt)
        self.assertNotIn("价格策略", classify_prompt)
        self.assertNotIn("技术答疑边界", classify_prompt)
        self.assertNotIn("物流/自提/履约", classify_prompt)

    def test_product_catalog_merges_cached_items_messages_and_profiles(self):
        path = Path(self.tmpdir.name) / "product_profiles.json"
        profile = draft_profile("item-1", "商品1专属话术")
        upsert_profile(path, profile)
        upsert_profile(path, draft_profile("item-3", "仅配置商品"))

        catalog = list_product_catalog(self.db_path, path)
        by_item_id = {row["item_id"]: row for row in catalog}

        self.assertEqual(by_item_id["item-1"]["title"], "商品1")
        self.assertEqual(by_item_id["item-1"]["message_count"], 3)
        self.assertEqual(by_item_id["item-1"]["conversation_count"], 1)
        self.assertTrue(by_item_id["item-1"]["has_profile"])
        self.assertEqual(by_item_id["item-2"]["title"], "商品2")
        self.assertEqual(by_item_id["item-3"]["source"], "profile")
        self.assertTrue(by_item_id["item-3"]["has_profile"])


if __name__ == "__main__":
    unittest.main()
