import os
from pathlib import Path
from typing import Dict, Iterable, List

from dotenv import dotenv_values

from .default_prompts import DEFAULT_PROMPTS, PROMPT_NAMES


BOT_CONFIG_FIELDS = [
    {
        "key": "API_KEY",
        "label": "模型 API Key",
        "description": "模型服务商提供的鉴权 Key。",
        "secret": True,
        "required": True,
        "type": "password",
    },
    {
        "key": "COOKIES_STR",
        "label": "闲鱼 Cookie",
        "description": "复制浏览器请求头里的 Cookie 原始字符串，不要带 Cookie: 前缀。",
        "secret": True,
        "required": True,
        "type": "textarea",
    },
    {
        "key": "MODEL_BASE_URL",
        "label": "模型 Base URL",
        "description": "OpenAI-compatible 接口地址。",
        "secret": False,
        "required": True,
        "type": "text",
    },
    {
        "key": "MODEL_NAME",
        "label": "模型名称",
        "description": "例如 qwen-max、deepseek-chat 或其他兼容模型名。",
        "secret": False,
        "required": True,
        "type": "text",
    },
    {
        "key": "TOGGLE_KEYWORDS",
        "label": "人工接管关键词",
        "description": "卖家发送该内容时切换人工/AI 接管。",
        "secret": False,
        "required": False,
        "type": "text",
    },
    {
        "key": "SIMULATE_HUMAN_TYPING",
        "label": "模拟人工输入延迟",
        "description": "开启后机器人会按回复长度延迟发送。",
        "secret": False,
        "required": False,
        "type": "select",
        "options": ["False", "True"],
    },
    {
        "key": "LOG_LEVEL",
        "label": "日志级别",
        "description": "生产建议 INFO，排障时可临时改 DEBUG。",
        "secret": False,
        "required": False,
        "type": "select",
        "options": ["INFO", "DEBUG", "WARNING", "ERROR"],
    },
    {
        "key": "HEARTBEAT_INTERVAL",
        "label": "心跳间隔秒数",
        "description": "机器人 WebSocket 心跳间隔。",
        "secret": False,
        "required": False,
        "type": "number",
    },
    {
        "key": "TOKEN_REFRESH_INTERVAL",
        "label": "Token 刷新间隔秒数",
        "description": "默认 3600。",
        "secret": False,
        "required": False,
        "type": "number",
    },
    {
        "key": "MANUAL_MODE_TIMEOUT",
        "label": "人工接管超时秒数",
        "description": "超过该时间后自动恢复 AI 接管。",
        "secret": False,
        "required": False,
        "type": "number",
    },
    {
        "key": "MESSAGE_EXPIRE_TIME",
        "label": "消息过期毫秒数",
        "description": "超过该时间的旧消息会被丢弃。",
        "secret": False,
        "required": False,
        "type": "number",
    },
    {
        "key": "WEBUI_PUBLIC_BASE_URL",
        "label": "WebUI 公网图片地址",
        "description": "用于把本地上传图片转换为买家可访问的绝对 URL，例如 https://your-domain.com。留空时本地上传图只能在 WebUI 预览，不能由机器人发给买家。",
        "secret": False,
        "required": False,
        "type": "text",
    },
]

WEB_CONFIG_KEYS = {
    "WEBUI_SECRET_KEY",
    "WEBUI_ADMIN_USERNAME",
    "WEBUI_ADMIN_PASSWORD_HASH",
    "WEBUI_ADMIN_PASSWORD",
    "WEBUI_COOKIE_SECURE",
    "WEBUI_SESSION_HOURS",
}


def ensure_runtime_dirs(webui_dir: Path) -> None:
    for name in ("data", "logs", "prompts", "runtime"):
        (webui_dir / name).mkdir(parents=True, exist_ok=True)
    (webui_dir / "static" / "uploads").mkdir(parents=True, exist_ok=True)
    ensure_prompt_examples(webui_dir / "prompts")


def ensure_prompt_examples(prompt_dir: Path) -> None:
    prompt_dir.mkdir(parents=True, exist_ok=True)
    for name, content in DEFAULT_PROMPTS.items():
        path = prompt_dir / f"{name}_example.txt"
        if not path.exists():
            path.write_text(content, encoding="utf-8")


def read_env(env_path: Path) -> Dict[str, str]:
    if not env_path.exists():
        return {}
    return {key: value or "" for key, value in dotenv_values(env_path).items()}


def _clean_value(value: str) -> str:
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def _format_env_line(key: str, value: str) -> str:
    return f"{key}={_clean_value(value)}"


def update_env(env_path: Path, updates: Dict[str, str], allowed_keys: Iterable[str]) -> None:
    allowed = set(allowed_keys)
    filtered = {key: value for key, value in updates.items() if key in allowed}
    env_path.parent.mkdir(parents=True, exist_ok=True)

    lines: List[str] = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    written = set()
    next_lines = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            next_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in filtered:
            next_lines.append(_format_env_line(key, filtered[key]))
            written.add(key)
        else:
            next_lines.append(line)

    missing = [key for key in filtered if key not in written]
    if missing and next_lines and next_lines[-1].strip():
        next_lines.append("")
    for key in missing:
        next_lines.append(_format_env_line(key, filtered[key]))

    env_path.write_text("\n".join(next_lines).rstrip() + "\n", encoding="utf-8")


def config_snapshot(env_path: Path) -> Dict[str, object]:
    values = read_env(env_path)
    fields = []
    for field in BOT_CONFIG_FIELDS:
        key = field["key"]
        value = values.get(key, "")
        public_field = dict(field)
        public_field["has_value"] = bool(value)
        public_field["value"] = "" if field.get("secret") else value
        fields.append(public_field)
    return {"fields": fields, "ready": config_readiness(env_path)}


def config_readiness(env_path: Path) -> Dict[str, object]:
    values = read_env(env_path)
    missing = []
    placeholders = {"your_api_key_here", "your_cookies_here", "默认使用通义千问,apikey通过百炼模型平台获取"}
    for field in BOT_CONFIG_FIELDS:
        if not field.get("required"):
            continue
        value = values.get(field["key"], "").strip()
        if not value or value in placeholders:
            missing.append(field["key"])
    return {"ok": not missing, "missing": missing}


def web_auth_config(env_path: Path) -> Dict[str, str]:
    values = read_env(env_path)
    return {key: os.getenv(key, values.get(key, "")) for key in WEB_CONFIG_KEYS}


def list_prompts(prompt_dir: Path) -> List[Dict[str, str]]:
    ensure_prompt_examples(prompt_dir)
    prompts = []
    for name in PROMPT_NAMES:
        custom = prompt_dir / f"{name}.txt"
        example = prompt_dir / f"{name}_example.txt"
        active = custom if custom.exists() else example
        prompts.append(
            {
                "name": name,
                "customized": custom.exists(),
                "path": active.name,
                "content": active.read_text(encoding="utf-8"),
            }
        )
    return prompts


def read_prompt(prompt_dir: Path, name: str) -> Dict[str, object]:
    if name not in PROMPT_NAMES:
        raise ValueError("未知 prompt")
    ensure_prompt_examples(prompt_dir)
    custom = prompt_dir / f"{name}.txt"
    example = prompt_dir / f"{name}_example.txt"
    active = custom if custom.exists() else example
    return {
        "name": name,
        "customized": custom.exists(),
        "content": active.read_text(encoding="utf-8"),
    }


def write_prompt(prompt_dir: Path, name: str, content: str) -> None:
    if name not in PROMPT_NAMES:
        raise ValueError("未知 prompt")
    ensure_prompt_examples(prompt_dir)
    (prompt_dir / f"{name}.txt").write_text(content.rstrip() + "\n", encoding="utf-8")
