import os
import secrets
from pathlib import Path
from typing import Dict, Iterable, List

from dotenv import dotenv_values

from . import auth
from .default_prompts import DEFAULT_PROMPTS, PROMPT_NAMES


DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "changepassword"

PLACEHOLDER_VALUES = {
    "replace_with_scripts_create_admin_output",
    "replace_with_secret_key",
    "replace_with_password_hash",
    "your_api_key_here",
    "your_cookies_here",
    "默认使用通义千问,apikey通过百炼模型平台获取",
}

CONFIG_SECTIONS = [
    {
        "key": "webui-security",
        "title": "WebUI 安全",
        "description": "控制登录会话、管理员身份和首次部署的默认改密状态。",
        "fields": [
            {
                "key": "WEBUI_SECRET_KEY",
                "label": "会话密钥",
                "description": "用于签名登录 Cookie；首次启动会自动生成，修改后已有登录会失效。",
                "secret": True,
                "required": True,
                "type": "password",
            },
            {
                "key": "WEBUI_ADMIN_USERNAME",
                "label": "管理员用户名",
                "description": "默认 admin。首次默认密码登录后必须修改密码。",
                "secret": False,
                "required": True,
                "type": "text",
            },
            {
                "key": "WEBUI_ADMIN_PASSWORD_HASH",
                "label": "管理员密码哈希",
                "description": "首次启动会写入 admin/changepassword 的哈希；推荐通过登录页改密，不手动编辑。",
                "secret": True,
                "required": True,
                "type": "password",
            },
            {
                "key": "WEBUI_PASSWORD_CHANGE_REQUIRED",
                "label": "强制管理员改密",
                "description": "默认账号首次登录时为 true；改密成功后自动变为 false。",
                "secret": False,
                "required": False,
                "type": "select",
                "options": ["true", "false"],
            },
            {
                "key": "WEBUI_COOKIE_SECURE",
                "label": "仅 HTTPS 发送 Cookie",
                "description": "公网 HTTPS 部署时设为 true；本机 HTTP 调试保持 false。",
                "secret": False,
                "required": False,
                "type": "select",
                "options": ["false", "true"],
            },
            {
                "key": "WEBUI_SESSION_HOURS",
                "label": "登录有效期小时数",
                "description": "管理员登录 Cookie 的过期时间，默认 12。",
                "secret": False,
                "required": False,
                "type": "number",
                "min": 1,
            },
        ],
    },
    {
        "key": "model-account",
        "title": "模型与闲鱼账号",
        "description": "机器人真正对外工作的必填凭据，缺失时不能启动机器人。",
        "fields": [
            {
                "key": "API_KEY",
                "label": "模型 API Key",
                "description": "模型服务商提供的鉴权 Key。",
                "secret": True,
                "required": True,
                "type": "password",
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
                "key": "COOKIES_STR",
                "label": "闲鱼 Cookie",
                "description": "复制浏览器请求头里的 Cookie 原始字符串，不要带 Cookie: 前缀。",
                "secret": True,
                "required": True,
                "type": "textarea",
            },
        ],
    },
    {
        "key": "bot-runtime",
        "title": "机器人运行参数",
        "description": "影响心跳、Token 刷新、人工接管和消息时效的运行时参数。",
        "fields": [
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
                "description": "机器人 WebSocket 心跳间隔，默认 15。",
                "secret": False,
                "required": False,
                "type": "number",
                "min": 1,
            },
            {
                "key": "HEARTBEAT_TIMEOUT",
                "label": "心跳超时秒数",
                "description": "心跳等待超时时间，默认 5。",
                "secret": False,
                "required": False,
                "type": "number",
                "min": 1,
            },
            {
                "key": "TOKEN_REFRESH_INTERVAL",
                "label": "Token 刷新间隔秒数",
                "description": "登录 Token 定时刷新间隔，默认 3600。",
                "secret": False,
                "required": False,
                "type": "number",
                "min": 1,
            },
            {
                "key": "TOKEN_RETRY_INTERVAL",
                "label": "Token 重试间隔秒数",
                "description": "Token 刷新失败后的重试间隔，默认 300。",
                "secret": False,
                "required": False,
                "type": "number",
                "min": 1,
            },
            {
                "key": "MANUAL_MODE_TIMEOUT",
                "label": "人工接管超时秒数",
                "description": "超过该时间后自动恢复 AI 接管，默认 3600。",
                "secret": False,
                "required": False,
                "type": "number",
                "min": 1,
            },
            {
                "key": "MESSAGE_EXPIRE_TIME",
                "label": "消息过期毫秒数",
                "description": "超过该时间的旧消息会被丢弃，默认 300000。",
                "secret": False,
                "required": False,
                "type": "number",
                "min": 1,
            },
        ],
    },
    {
        "key": "deployment",
        "title": "部署与图片访问",
        "description": "只处理 WebUI 对外访问边界；端口类配置通常需要重启或重新执行 docker compose。",
        "fields": [
            {
                "key": "WEBUI_HOST_PORT",
                "label": "Docker 主机端口",
                "description": "docker compose 端口映射使用的主机端口，默认 8080；容器启动后修改需重新部署生效。",
                "secret": False,
                "required": False,
                "type": "number",
                "min": 1,
            },
            {
                "key": "WEBUI_PUBLIC_BASE_URL",
                "label": "WebUI 公网图片地址",
                "description": "把本地上传图片转换为买家可访问的绝对 URL，例如 https://your-domain.com。留空时仅能在 WebUI 预览。",
                "secret": False,
                "required": False,
                "type": "text",
            },
        ],
    },
]

BOT_CONFIG_FIELDS = [
    {**field, "section": section["key"], "section_label": section["title"]}
    for section in CONFIG_SECTIONS
    for field in section["fields"]
]

WEB_CONFIG_KEYS = {
    "WEBUI_SECRET_KEY",
    "WEBUI_ADMIN_USERNAME",
    "WEBUI_ADMIN_PASSWORD_HASH",
    "WEBUI_ADMIN_PASSWORD",
    "WEBUI_PASSWORD_CHANGE_REQUIRED",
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


def is_placeholder_value(value: str) -> bool:
    clean = str(value or "").strip()
    return not clean or clean in PLACEHOLDER_VALUES or clean.lower().startswith("replace_with_")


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


def ensure_default_auth_config(env_path: Path) -> None:
    values = read_env(env_path)
    effective = {key: os.getenv(key, values.get(key, "")) for key in WEB_CONFIG_KEYS}
    updates: Dict[str, str] = {}

    if is_placeholder_value(effective.get("WEBUI_SECRET_KEY", "")):
        updates["WEBUI_SECRET_KEY"] = secrets.token_urlsafe(48)

    if is_placeholder_value(effective.get("WEBUI_ADMIN_USERNAME", "")):
        updates["WEBUI_ADMIN_USERNAME"] = DEFAULT_ADMIN_USERNAME

    password_hash = effective.get("WEBUI_ADMIN_PASSWORD_HASH", "")
    plain_password = effective.get("WEBUI_ADMIN_PASSWORD", "")
    seeded_default_password = False
    if not is_placeholder_value(plain_password):
        if is_placeholder_value(password_hash):
            updates["WEBUI_ADMIN_PASSWORD_HASH"] = auth.hash_password(plain_password)
        updates["WEBUI_ADMIN_PASSWORD"] = ""
        if plain_password == DEFAULT_ADMIN_PASSWORD:
            updates["WEBUI_PASSWORD_CHANGE_REQUIRED"] = "true"
            seeded_default_password = True
    elif is_placeholder_value(password_hash):
        updates["WEBUI_ADMIN_PASSWORD_HASH"] = auth.hash_password(DEFAULT_ADMIN_PASSWORD)
        updates["WEBUI_ADMIN_PASSWORD"] = ""
        updates["WEBUI_PASSWORD_CHANGE_REQUIRED"] = "true"
        seeded_default_password = True

    if is_placeholder_value(effective.get("WEBUI_COOKIE_SECURE", "")):
        updates["WEBUI_COOKIE_SECURE"] = "false"

    if is_placeholder_value(effective.get("WEBUI_SESSION_HOURS", "")):
        updates["WEBUI_SESSION_HOURS"] = "12"

    if is_placeholder_value(effective.get("WEBUI_PASSWORD_CHANGE_REQUIRED", "")):
        updates["WEBUI_PASSWORD_CHANGE_REQUIRED"] = "true" if seeded_default_password else "false"

    if updates:
        update_env(env_path, updates, WEB_CONFIG_KEYS)


def set_admin_password(env_path: Path, password: str, require_change: bool = False) -> None:
    update_env(
        env_path,
        {
            "WEBUI_ADMIN_PASSWORD_HASH": auth.hash_password(password),
            "WEBUI_ADMIN_PASSWORD": "",
            "WEBUI_PASSWORD_CHANGE_REQUIRED": "true" if require_change else "false",
        },
        WEB_CONFIG_KEYS,
    )


def _public_config_field(field: Dict[str, object], values: Dict[str, str]) -> Dict[str, object]:
    key = str(field["key"])
    value = values.get(key, "")
    public_field = dict(field)
    public_field["has_value"] = bool(value.strip()) and not is_placeholder_value(value)
    public_field["value"] = "" if field.get("secret") else value
    return public_field


def config_snapshot(env_path: Path) -> Dict[str, object]:
    ensure_default_auth_config(env_path)
    values = read_env(env_path)
    fields = [_public_config_field(field, values) for field in BOT_CONFIG_FIELDS]
    sections = []
    for section in CONFIG_SECTIONS:
        sections.append(
            {
                "key": section["key"],
                "title": section["title"],
                "description": section["description"],
                "fields": [_public_config_field(field, values) for field in section["fields"]],
            }
        )
    return {
        "fields": fields,
        "sections": sections,
        "ready": config_readiness(env_path),
        "auth": {
            "password_change_required": values.get("WEBUI_PASSWORD_CHANGE_REQUIRED", "").lower() == "true",
        },
    }


def config_readiness(env_path: Path) -> Dict[str, object]:
    ensure_default_auth_config(env_path)
    values = read_env(env_path)
    missing = []
    for field in BOT_CONFIG_FIELDS:
        if not field.get("required"):
            continue
        value = values.get(field["key"], "").strip()
        if is_placeholder_value(value):
            missing.append(field["key"])
    return {"ok": not missing, "missing": missing}


def web_auth_config(env_path: Path) -> Dict[str, str]:
    ensure_default_auth_config(env_path)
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
