import json
import re
import uuid
from pathlib import Path
from typing import Dict, List


VALID_ACTIONS = {"fixed_reply", "llm_guidance", "image"}
VALID_INTENTS = {"default", "price", "tech"}
VALID_MATCH_TYPES = {"contains", "exact", "regex"}


def list_rules(path: Path) -> List[Dict[str, object]]:
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    rules = payload.get("rules", []) if isinstance(payload, dict) else []
    return [normalize_rule(rule) for rule in rules if isinstance(rule, dict)]


def save_rules(path: Path, rules: List[Dict[str, object]]) -> List[Dict[str, object]]:
    normalized = [normalize_rule(rule) for rule in rules]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"rules": normalized}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return normalized


def normalize_rule(rule: Dict[str, object]) -> Dict[str, object]:
    keywords = rule.get("keywords", [])
    if isinstance(keywords, str):
        keywords = re.split(r"[\n,，]+", keywords)
    keywords = [str(keyword).strip() for keyword in keywords if str(keyword).strip()]

    action = str(rule.get("action", "fixed_reply")).strip()
    intent = str(rule.get("intent", "default")).strip()
    match_type = str(rule.get("match_type", "contains")).strip()

    return {
        "id": str(rule.get("id") or uuid.uuid4()),
        "name": str(rule.get("name") or "未命名规则").strip(),
        "enabled": bool(rule.get("enabled", True)),
        "priority": _int_value(rule.get("priority"), 100),
        "item_id": str(rule.get("item_id") or "").strip(),
        "keywords": keywords,
        "match_type": match_type if match_type in VALID_MATCH_TYPES else "contains",
        "action": action if action in VALID_ACTIONS else "fixed_reply",
        "intent": intent if intent in VALID_INTENTS else "default",
        "reply_text": str(rule.get("reply_text") or "").strip(),
        "guidance": str(rule.get("guidance") or "").strip(),
        "image_url": str(rule.get("image_url") or "").strip(),
        "image_width": _int_value(rule.get("image_width"), 800),
        "image_height": _int_value(rule.get("image_height"), 600),
        "stop_after_match": bool(rule.get("stop_after_match", True)),
    }


def _int_value(value: object, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(1, parsed)
