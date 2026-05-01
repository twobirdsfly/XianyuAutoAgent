import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterator, List, Optional


TEXT_FIELDS = (
    "selling_points",
    "condition_notes",
    "price_guidance",
    "tech_guidance",
    "fulfillment_guidance",
    "aftersale_guidance",
    "risk_notes",
    "faq",
    "extra_prompt",
)

BOOL_FIELDS = (
    "allow_bargain",
    "allow_free_shipping",
)

COMMON_PROFILE_SECTIONS = (
    ("商品卖点", "selling_points"),
    ("成色/瑕疵/配件", "condition_notes"),
)

INTENT_PROFILE_SECTIONS = {
    "classify": (),
    "price": (("价格策略", "price_guidance"),),
    "tech": (("技术答疑边界", "tech_guidance"),),
    "default": (
        ("物流/自提/履约", "fulfillment_guidance"),
        ("售后/保修", "aftersale_guidance"),
    ),
}

SHARED_REPLY_SECTIONS = (
    ("风险与禁忌", "risk_notes"),
    ("常见问答", "faq"),
    ("额外话术要求", "extra_prompt"),
)


def list_profiles(path: Path) -> List[Dict[str, object]]:
    payload = _read_payload(path)
    profiles = payload.get("profiles", []) if isinstance(payload, dict) else []
    normalized = [normalize_profile(profile) for profile in profiles if isinstance(profile, dict)]
    return sorted(normalized, key=lambda item: (item.get("title") or item["item_id"]))


def list_product_catalog(
    db_path: Path,
    profile_path: Path,
    limit: int = 200,
) -> List[Dict[str, object]]:
    profiles = {profile["item_id"]: profile for profile in list_profiles(profile_path) if profile["item_id"]}
    catalog: Dict[str, Dict[str, object]] = {}

    if db_path.exists():
        with _connect(db_path) as conn:
            if _table_exists(conn, "items"):
                rows = conn.execute(
                    """
                    SELECT item_id, data, price, description, last_updated
                    FROM items
                    WHERE item_id IS NOT NULL AND item_id <> ''
                    ORDER BY last_updated DESC, item_id ASC
                    LIMIT ?
                    """,
                    (_limit(limit, default=200, maximum=500),),
                ).fetchall()
                for row in rows:
                    record = _product_from_item_row(row)
                    catalog[record["item_id"]] = record

            if _table_exists(conn, "messages"):
                rows = conn.execute(
                    """
                    SELECT
                        item_id,
                        COUNT(*) AS message_count,
                        COUNT(DISTINCT chat_id) AS conversation_count,
                        MAX(timestamp) AS latest_message_at
                    FROM messages
                    WHERE item_id IS NOT NULL AND item_id <> ''
                    GROUP BY item_id
                    ORDER BY latest_message_at DESC, item_id ASC
                    LIMIT ?
                    """,
                    (_limit(limit, default=200, maximum=500),),
                ).fetchall()
                for row in rows:
                    item_id = str(row["item_id"] or "").strip()
                    if not item_id:
                        continue
                    record = catalog.setdefault(item_id, _empty_catalog_record(item_id))
                    record["message_count"] = int(row["message_count"] or 0)
                    record["conversation_count"] = int(row["conversation_count"] or 0)
                    record["latest_message_at"] = row["latest_message_at"] or ""
                    record["seen_in_messages"] = True
                    if record.get("source") == "profile":
                        record["source"] = "messages"

    for item_id, profile in profiles.items():
        record = catalog.setdefault(item_id, _empty_catalog_record(item_id))
        record["has_profile"] = True
        record["profile_enabled"] = bool(profile.get("enabled", True))
        record["profile_updated_at"] = profile.get("updated_at") or ""
        record["profile_title"] = profile.get("title") or item_id
        if not record.get("title") or record["title"] == item_id:
            record["title"] = profile.get("title") or item_id
        if record.get("source") == "unknown":
            record["source"] = "profile"

    rows = list(catalog.values())
    rows.sort(
        key=lambda item: (
            item.get("latest_message_at") or item.get("last_updated") or item.get("profile_updated_at") or "",
            item.get("title") or item.get("item_id") or "",
        ),
        reverse=True,
    )
    return rows[:_limit(limit, default=200, maximum=500)]


def get_profile(path: Path, item_id: str) -> Optional[Dict[str, object]]:
    item_id = (item_id or "").strip()
    if not item_id:
        return None
    for profile in list_profiles(path):
        if profile["item_id"] == item_id:
            return profile
    return None


def get_enabled_profile_prompt(path: Path, item_id: str, intent: Optional[str] = None) -> str:
    profile = get_profile(path, item_id)
    if not profile or not profile.get("enabled", True):
        return ""
    return build_profile_prompt(profile, intent=intent)


def upsert_profile(path: Path, profile: Dict[str, object]) -> Dict[str, object]:
    normalized = normalize_profile(profile)
    if not normalized["item_id"]:
        raise ValueError("商品 ID 不能为空")

    profiles = [item for item in list_profiles(path) if item["item_id"] != normalized["item_id"]]
    existing = get_profile(path, normalized["item_id"])
    now = datetime.now().isoformat(timespec="seconds")
    normalized["created_at"] = existing.get("created_at") if existing else now
    normalized["updated_at"] = now
    profiles.append(normalized)
    _write_payload(path, profiles)
    return normalized


def delete_profile(path: Path, item_id: str) -> bool:
    item_id = (item_id or "").strip()
    profiles = list_profiles(path)
    next_profiles = [profile for profile in profiles if profile["item_id"] != item_id]
    if len(next_profiles) == len(profiles):
        return False
    _write_payload(path, next_profiles)
    return True


def draft_profile(item_id: str = "", title: str = "") -> Dict[str, object]:
    return normalize_profile(
        {
            "item_id": item_id,
            "title": title or "新商品",
            "enabled": True,
            "allow_bargain": False,
            "allow_free_shipping": False,
            "selling_points": "",
            "condition_notes": "",
            "price_guidance": "价格回复的表达方式写在这里；是否允许议价、是否允许包邮以上方硬约束为准，文本不得覆盖硬约束。",
            "tech_guidance": "只回答商品描述或实物能确认的信息；不确定时说明以页面描述或实物为准。",
            "fulfillment_guidance": "默认平台内下单和快递发货；自提、面交、到付等以商品描述和平台规则为准。",
            "aftersale_guidance": "售后、保修、退换以商品描述、官方政策和平台规则为准。",
            "risk_notes": "不引导微信、QQ、支付宝、银行卡或线下交易。",
            "faq": "",
            "extra_prompt": "",
        }
    )


def normalize_profile(profile: Dict[str, object]) -> Dict[str, object]:
    item_id = str(profile.get("item_id") or "").strip()
    title = str(profile.get("title") or item_id or "未命名商品").strip()
    normalized = {
        "item_id": item_id,
        "title": title,
        "enabled": bool(profile.get("enabled", True)),
        "allow_bargain": _coerce_bool(profile.get("allow_bargain"), default=False),
        "allow_free_shipping": _coerce_bool(profile.get("allow_free_shipping"), default=False),
        "created_at": str(profile.get("created_at") or ""),
        "updated_at": str(profile.get("updated_at") or ""),
    }
    for field in TEXT_FIELDS:
        normalized[field] = str(profile.get(field) or "").strip()
    return normalized


def build_profile_prompt(profile: Dict[str, object], intent: Optional[str] = None) -> str:
    profile = normalize_profile(profile)
    scoped_intent = intent if intent in INTENT_PROFILE_SECTIONS else None
    lines = [
        "【商品专属配置】",
        f"商品ID：{profile.get('item_id', '')}",
        f"商品名称：{profile.get('title', '')}",
        _profile_priority_line(scoped_intent),
    ]
    if scoped_intent != "classify":
        lines.extend(
            [
                "",
                "【交易硬约束】",
                f"议价：{_allowed_text(profile.get('allow_bargain'))}",
                f"包邮：{_allowed_text(profile.get('allow_free_shipping'))}",
                "以上硬约束优先级高于价格策略、履约话术、额外话术和通用提示词。",
            ]
        )
    sections = _profile_sections(profile, scoped_intent)
    for title, value in sections:
        if value:
            lines.append(f"\n【{title}】\n{value}")
    return "\n".join(lines)


def _profile_priority_line(intent: Optional[str]) -> str:
    if intent == "classify":
        return "以下仅提供意图分流所需的商品共性信息；不要在分类阶段执行价格、技术或履约话术。"
    if intent:
        return (
            f"以下是当前商品在 {intent} 场景下的回复依据；除全局安全规则外，"
            "优先级高于通用专家模板，未写明的让步、承诺或服务不要自行扩展。"
        )
    return "以下内容是当前商品的差异化配置，优先级高于通用商品描述，但不能覆盖全局安全规则。"


def _profile_sections(profile: Dict[str, object], intent: Optional[str]) -> List[tuple]:
    if intent == "classify":
        section_fields = COMMON_PROFILE_SECTIONS + (("风险与禁忌", "risk_notes"),)
    elif intent in INTENT_PROFILE_SECTIONS:
        shared_price_summary = ()
        if intent in {"tech", "default"}:
            shared_price_summary = (("价格策略摘要", "price_guidance"),)
        section_fields = (
            COMMON_PROFILE_SECTIONS
            + shared_price_summary
            + INTENT_PROFILE_SECTIONS[intent]
            + SHARED_REPLY_SECTIONS
        )
    else:
        section_fields = (
            COMMON_PROFILE_SECTIONS
            + INTENT_PROFILE_SECTIONS["price"]
            + INTENT_PROFILE_SECTIONS["tech"]
            + INTENT_PROFILE_SECTIONS["default"]
            + SHARED_REPLY_SECTIONS
        )
    return [(title, profile.get(field)) for title, field in section_fields]


def _allowed_text(value: object) -> str:
    return "允许" if bool(value) else "不允许"


def _coerce_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value or "").strip().lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "on", "allow", "allowed", "允许", "是", "可以", "支持"}:
        return True
    if text in {"0", "false", "no", "off", "deny", "denied", "不允许", "否", "不可以", "不支持"}:
        return False
    return default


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


def _limit(value: int, default: int = 200, maximum: int = 500) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(1, min(parsed, maximum))


def _empty_catalog_record(item_id: str) -> Dict[str, object]:
    return {
        "item_id": item_id,
        "title": item_id,
        "price": None,
        "description": "",
        "last_updated": "",
        "message_count": 0,
        "conversation_count": 0,
        "latest_message_at": "",
        "seen_in_messages": False,
        "has_profile": False,
        "profile_enabled": False,
        "profile_updated_at": "",
        "profile_title": "",
        "source": "unknown",
    }


def _product_from_item_row(row: sqlite3.Row) -> Dict[str, object]:
    item_id = str(row["item_id"] or "").strip()
    data = _decode_item_data(row["data"])
    description = str(row["description"] or data.get("desc") or "").strip()
    title = _extract_title(data, description, item_id)
    record = _empty_catalog_record(item_id)
    record.update(
        {
            "title": title,
            "price": row["price"],
            "description": description,
            "last_updated": row["last_updated"] or "",
            "source": "items",
        }
    )
    return record


def _decode_item_data(raw: object) -> Dict[str, object]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw or "{}"))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _extract_title(data: Dict[str, object], description: str, item_id: str) -> str:
    direct_title = _title_from_mapping(data)
    if direct_title:
        return direct_title

    first_line = (description or "").strip().splitlines()[0:1]
    if first_line and first_line[0].strip():
        return first_line[0].strip()[:80]
    return item_id or "未命名商品"


def _title_from_mapping(data: Dict[str, object]) -> str:
    for key in ("title", "name", "subject", "itemTitle"):
        value = str(data.get(key) or "").strip()
        if value:
            return value

    for key in ("item", "detail", "data"):
        nested = data.get(key)
        if isinstance(nested, dict):
            value = _title_from_mapping(nested)
            if value:
                return value
    return ""


def _read_payload(path: Path) -> Dict[str, object]:
    if not path.exists():
        return {"profiles": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"profiles": []}


def _write_payload(path: Path, profiles: List[Dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"profiles": profiles}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
