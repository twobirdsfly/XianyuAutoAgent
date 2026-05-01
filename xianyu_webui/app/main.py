import time
import os
import uuid
from pathlib import Path
from typing import Dict, List

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, memory_store, product_store, rule_store
from .agent_runner import AgentRunner
from .config_store import (
    BOT_CONFIG_FIELDS,
    DEFAULT_ADMIN_PASSWORD,
    config_readiness,
    config_snapshot,
    ensure_runtime_dirs,
    list_prompts,
    read_env,
    read_prompt,
    set_admin_password,
    update_env,
    web_auth_config,
    write_prompt,
)


WEBUI_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = WEBUI_DIR.parent
STATIC_DIR = WEBUI_DIR / "static"
UPLOAD_DIR = STATIC_DIR / "uploads"
ENV_PATH = WEBUI_DIR / ".env"
PROMPT_DIR = WEBUI_DIR / "prompts"
CHAT_DB_PATH = WEBUI_DIR / "data" / "chat_history.db"
KEYWORD_RULES_PATH = WEBUI_DIR / "data" / "keyword_rules.json"
PRODUCT_PROFILES_PATH = WEBUI_DIR / "data" / "product_profiles.json"

ensure_runtime_dirs(WEBUI_DIR)

app = FastAPI(title="Xianyu AutoAgent WebUI", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
runner = AgentRunner(WEBUI_DIR, PROJECT_ROOT)
login_attempts: Dict[str, Dict[str, float]] = {}


class LoginPayload(BaseModel):
    username: str
    password: str


class ChangePasswordPayload(BaseModel):
    current_password: str
    new_password: str


class ConfigPayload(BaseModel):
    values: Dict[str, str]


class PromptPayload(BaseModel):
    content: str


class ConversationModePayload(BaseModel):
    mode: str


class SendMessagePayload(BaseModel):
    command_type: str = "text"
    content: str = ""
    image_url: str = ""
    image_width: int = 800
    image_height: int = 600


class KeywordRulesPayload(BaseModel):
    rules: List[Dict[str, object]]


class ProductProfilePayload(BaseModel):
    profile: Dict[str, object]


MAX_IMAGE_UPLOAD_BYTES = 8 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


def _bool_env(value: str, default: bool = False) -> bool:
    if value == "":
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _detect_image_type(content: bytes) -> str:
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _image_dimensions(content: bytes, image_type: str) -> Dict[str, int]:
    try:
        if image_type == "image/png" and len(content) >= 24:
            return {
                "width": int.from_bytes(content[16:20], "big"),
                "height": int.from_bytes(content[20:24], "big"),
            }
        if image_type == "image/gif" and len(content) >= 10:
            return {
                "width": int.from_bytes(content[6:8], "little"),
                "height": int.from_bytes(content[8:10], "little"),
            }
        if image_type == "image/webp" and len(content) >= 30:
            if content[12:16] == b"VP8X":
                return {
                    "width": int.from_bytes(content[24:27], "little") + 1,
                    "height": int.from_bytes(content[27:30], "little") + 1,
                }
        if image_type == "image/jpeg":
            index = 2
            while index + 9 < len(content):
                if content[index] != 0xFF:
                    index += 1
                    continue
                marker = content[index + 1]
                index += 2
                if marker in {0xD8, 0xD9}:
                    continue
                if index + 2 > len(content):
                    break
                block_length = int.from_bytes(content[index:index + 2], "big")
                if marker in {
                    0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                    0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
                } and index + 7 < len(content):
                    return {
                        "height": int.from_bytes(content[index + 3:index + 5], "big"),
                        "width": int.from_bytes(content[index + 5:index + 7], "big"),
                    }
                index += block_length
    except Exception:
        pass
    return {"width": 800, "height": 600}


def _session_seconds(config: Dict[str, str]) -> int:
    try:
        return max(1, int(float(config.get("WEBUI_SESSION_HOURS", "12")))) * 3600
    except ValueError:
        return 12 * 3600


def _password_change_required(config: Dict[str, str], session: auth.SessionData | None = None) -> bool:
    config_requires_change = _bool_env(config.get("WEBUI_PASSWORD_CHANGE_REQUIRED", ""), False)
    session_requires_change = bool(session and session.password_change_required)
    return config_requires_change or session_requires_change


def _set_session_cookie(
    response: Response,
    username: str,
    config: Dict[str, str],
    password_change_required: bool,
) -> None:
    token = auth.create_session_token(
        username,
        config["WEBUI_SECRET_KEY"],
        _session_seconds(config),
        password_change_required=password_change_required,
    )
    response.set_cookie(
        auth.SESSION_COOKIE,
        token,
        httponly=True,
        secure=_bool_env(config.get("WEBUI_COOKIE_SECURE", ""), False),
        samesite="lax",
        max_age=_session_seconds(config),
        path="/",
    )


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"


def _check_login_limit(request: Request) -> None:
    key = _client_key(request)
    record = login_attempts.get(key)
    now = time.time()
    if not record:
        return
    if record.get("locked_until", 0) > now:
        raise HTTPException(status_code=429, detail="登录失败次数过多，请稍后再试")


def _record_login_result(request: Request, ok: bool) -> None:
    key = _client_key(request)
    if ok:
        login_attempts.pop(key, None)
        return
    now = time.time()
    record = login_attempts.setdefault(key, {"count": 0, "locked_until": 0})
    record["count"] += 1
    if record["count"] >= 5:
        record["locked_until"] = now + min(900, 30 * (record["count"] - 4))


def _auth_config() -> Dict[str, str]:
    return web_auth_config(ENV_PATH)


def _require_auth_config(config: Dict[str, str]) -> None:
    if not config.get("WEBUI_SECRET_KEY"):
        raise HTTPException(status_code=503, detail="WebUI 未配置 WEBUI_SECRET_KEY")
    if not config.get("WEBUI_ADMIN_USERNAME"):
        raise HTTPException(status_code=503, detail="WebUI 未配置 WEBUI_ADMIN_USERNAME")
    if not (config.get("WEBUI_ADMIN_PASSWORD_HASH") or config.get("WEBUI_ADMIN_PASSWORD")):
        raise HTTPException(status_code=503, detail="WebUI 未配置管理员密码")


def require_session(request: Request) -> auth.SessionData:
    config = _auth_config()
    _require_auth_config(config)
    token = request.cookies.get(auth.SESSION_COOKIE, "")
    session = auth.decode_session_token(token, config["WEBUI_SECRET_KEY"])
    if not session:
        raise HTTPException(status_code=401, detail="未登录或登录已过期")
    if _password_change_required(config, session) and request.url.path not in {
        "/api/session",
        "/api/password",
        "/api/logout",
    }:
        raise HTTPException(status_code=403, detail="必须先修改默认密码后才能继续使用")
    return session


def require_csrf(request: Request, session: auth.SessionData = Depends(require_session)) -> auth.SessionData:
    config = _auth_config()
    csrf_token = request.headers.get(auth.CSRF_HEADER, "")
    if not auth.verify_csrf_token(session, config["WEBUI_SECRET_KEY"], csrf_token):
        raise HTTPException(status_code=403, detail="CSRF 校验失败")
    return session


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    if request.url.path.startswith("/api/"):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    if exc.status_code in {401, 403}:
        return RedirectResponse("/login", status_code=303)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.get("/login")
def login_page(request: Request):
    config = _auth_config()
    token = request.cookies.get(auth.SESSION_COOKIE, "")
    session = auth.decode_session_token(token, config["WEBUI_SECRET_KEY"]) if config.get("WEBUI_SECRET_KEY") else None
    if session and not _password_change_required(config, session):
        return RedirectResponse("/", status_code=303)
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/")
def index_page(session: auth.SessionData = Depends(require_session)):
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/login")
def login(payload: LoginPayload, request: Request, response: Response):
    config = _auth_config()
    _require_auth_config(config)
    _check_login_limit(request)
    username_ok = payload.username == config["WEBUI_ADMIN_USERNAME"]
    password_ok = auth.verify_admin_password(
        payload.password,
        config.get("WEBUI_ADMIN_PASSWORD_HASH", ""),
        config.get("WEBUI_ADMIN_PASSWORD", ""),
    )
    ok = username_ok and password_ok
    _record_login_result(request, ok)
    if not ok:
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    password_change_required = _password_change_required(config)
    _set_session_cookie(response, payload.username, config, password_change_required)
    return {"ok": True, "password_change_required": password_change_required}


@app.post("/api/password")
def change_password(
    payload: ChangePasswordPayload,
    response: Response,
    session: auth.SessionData = Depends(require_csrf),
):
    config = _auth_config()
    current_ok = auth.verify_admin_password(
        payload.current_password,
        config.get("WEBUI_ADMIN_PASSWORD_HASH", ""),
        config.get("WEBUI_ADMIN_PASSWORD", ""),
    )
    if not current_ok:
        raise HTTPException(status_code=400, detail="当前密码不正确")

    new_password = payload.new_password or ""
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="新密码至少需要 8 个字符")
    if new_password == DEFAULT_ADMIN_PASSWORD:
        raise HTTPException(status_code=400, detail="新密码不能继续使用默认密码")
    if new_password == payload.current_password:
        raise HTTPException(status_code=400, detail="新密码不能与当前密码相同")

    set_admin_password(ENV_PATH, new_password, require_change=False)
    next_config = _auth_config()
    _set_session_cookie(response, session.username, next_config, password_change_required=False)
    return {"ok": True, "password_change_required": False}


@app.post("/api/logout")
def logout(response: Response, session: auth.SessionData = Depends(require_csrf)):
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/session")
def session_info(session: auth.SessionData = Depends(require_session)):
    config = _auth_config()
    return {
        "username": session.username,
        "expires_at": session.expires_at,
        "csrf_token": auth.create_csrf_token(session, config["WEBUI_SECRET_KEY"]),
        "password_change_required": _password_change_required(config, session),
    }


@app.get("/api/status")
def status(session: auth.SessionData = Depends(require_session)):
    readiness = config_readiness(ENV_PATH)
    return {
        "agent": runner.status(),
        "runtime": {
            "env_exists": ENV_PATH.exists(),
            "data_dir": str(WEBUI_DIR / "data"),
            "prompt_dir": str(PROMPT_DIR),
            "project_root": str(PROJECT_ROOT),
        },
        "config": readiness,
    }


@app.get("/api/config")
def get_config(session: auth.SessionData = Depends(require_session)):
    return config_snapshot(ENV_PATH)


@app.put("/api/config")
def save_config(payload: ConfigPayload, session: auth.SessionData = Depends(require_csrf)):
    existing = config_snapshot(ENV_PATH)
    secret_keys = {field["key"] for field in BOT_CONFIG_FIELDS if field.get("secret")}
    updates = {}
    for field in BOT_CONFIG_FIELDS:
        key = field["key"]
        if key not in payload.values:
            continue
        value = payload.values[key]
        if key in secret_keys and value == "":
            continue
        updates[key] = value
    update_env(ENV_PATH, updates, [field["key"] for field in BOT_CONFIG_FIELDS])
    return {"ok": True, "before": existing["ready"], "after": config_readiness(ENV_PATH)}


@app.get("/api/prompts")
def prompts(session: auth.SessionData = Depends(require_session)):
    return {"prompts": list_prompts(PROMPT_DIR)}


@app.get("/api/prompts/{name}")
def prompt_detail(name: str, session: auth.SessionData = Depends(require_session)):
    try:
        return read_prompt(PROMPT_DIR, name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/keyword-rules")
def keyword_rules(session: auth.SessionData = Depends(require_session)):
    return {"rules": rule_store.list_rules(KEYWORD_RULES_PATH)}


@app.put("/api/keyword-rules")
def keyword_rules_save(
    payload: KeywordRulesPayload,
    session: auth.SessionData = Depends(require_csrf),
):
    return {"ok": True, "rules": rule_store.save_rules(KEYWORD_RULES_PATH, payload.rules)}


@app.get("/api/products/catalog")
def products_catalog(
    limit: int = 200,
    session: auth.SessionData = Depends(require_session),
):
    return {"products": product_store.list_product_catalog(CHAT_DB_PATH, PRODUCT_PROFILES_PATH, limit)}


@app.get("/api/product-profiles")
def product_profiles(session: auth.SessionData = Depends(require_session)):
    return {"profiles": product_store.list_profiles(PRODUCT_PROFILES_PATH)}


@app.get("/api/product-profiles/draft")
def product_profile_draft(
    item_id: str = "",
    title: str = "",
    session: auth.SessionData = Depends(require_session),
):
    if item_id and not title:
        for product in product_store.list_product_catalog(CHAT_DB_PATH, PRODUCT_PROFILES_PATH, limit=500):
            if product.get("item_id") == item_id:
                title = str(product.get("title") or "")
                break
    return {"profile": product_store.draft_profile(item_id=item_id, title=title)}


@app.put("/api/product-profiles")
def product_profile_save(
    payload: ProductProfilePayload,
    session: auth.SessionData = Depends(require_csrf),
):
    try:
        return {"ok": True, "profile": product_store.upsert_profile(PRODUCT_PROFILES_PATH, payload.profile)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/product-profiles/{item_id}")
def product_profile_delete(
    item_id: str,
    session: auth.SessionData = Depends(require_csrf),
):
    deleted = product_store.delete_profile(PRODUCT_PROFILES_PATH, item_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="未找到该商品配置")
    return {"ok": True}


@app.post("/api/uploads/images")
async def upload_image(
    file: UploadFile = File(...),
    session: auth.SessionData = Depends(require_csrf),
):
    content = await file.read(MAX_IMAGE_UPLOAD_BYTES + 1)
    if len(content) > MAX_IMAGE_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="图片不能超过 8MB")

    image_type = _detect_image_type(content)
    if image_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="仅支持 jpg、png、gif、webp 图片")

    extension = ALLOWED_IMAGE_TYPES[image_type]
    filename = f"{uuid.uuid4().hex}{extension}"
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / filename
    with path.open("xb") as f:
        f.write(content)

    dimensions = _image_dimensions(content, image_type)
    url = f"/static/uploads/{filename}"
    public_base = os.getenv("WEBUI_PUBLIC_BASE_URL", read_env(ENV_PATH).get("WEBUI_PUBLIC_BASE_URL", "")).rstrip("/")
    return {
        "ok": True,
        "filename": filename,
        "url": url,
        "public_url": f"{public_base}{url}" if public_base else "",
        "content_type": image_type,
        "width": dimensions["width"],
        "height": dimensions["height"],
    }


@app.put("/api/prompts/{name}")
def prompt_save(name: str, payload: PromptPayload, session: auth.SessionData = Depends(require_csrf)):
    try:
        write_prompt(PROMPT_DIR, name, payload.content)
        return {"ok": True}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/agent/start")
def start_agent(session: auth.SessionData = Depends(require_csrf)):
    readiness = config_readiness(ENV_PATH)
    if not readiness["ok"]:
        raise HTTPException(status_code=400, detail=f"配置未完成: {', '.join(readiness['missing'])}")
    return runner.start()


@app.post("/api/agent/stop")
def stop_agent(session: auth.SessionData = Depends(require_csrf)):
    return runner.stop()


@app.post("/api/agent/restart")
def restart_agent(session: auth.SessionData = Depends(require_csrf)):
    readiness = config_readiness(ENV_PATH)
    if not readiness["ok"]:
        raise HTTPException(status_code=400, detail=f"配置未完成: {', '.join(readiness['missing'])}")
    return runner.restart()


@app.get("/api/logs")
def logs(lines: int = 200, session: auth.SessionData = Depends(require_session)):
    return runner.tail_logs(lines)


@app.get("/api/memory/conversations")
def memory_conversations(
    query: str = "",
    limit: int = 50,
    session: auth.SessionData = Depends(require_session),
):
    if query.strip():
        conversations = memory_store.search_conversations(CHAT_DB_PATH, query, limit)
    else:
        conversations = memory_store.list_memory_conversations(CHAT_DB_PATH, limit)
    return {"conversations": conversations}


@app.get("/api/chat/conversations")
def chat_conversations(
    limit: int = 50,
    session: auth.SessionData = Depends(require_session),
):
    return {"conversations": memory_store.list_recent_conversations(CHAT_DB_PATH, limit)}


@app.get("/api/chat/conversations/{chat_id}")
def chat_conversation_detail(
    chat_id: str,
    session: auth.SessionData = Depends(require_session),
):
    detail = memory_store.get_conversation_detail(CHAT_DB_PATH, chat_id, message_limit=120)
    if not detail:
        raise HTTPException(status_code=404, detail="未找到该会话")
    return detail


@app.put("/api/chat/conversations/{chat_id}/mode")
def chat_conversation_mode(
    chat_id: str,
    payload: ConversationModePayload,
    session: auth.SessionData = Depends(require_csrf),
):
    result = memory_store.set_conversation_mode(
        CHAT_DB_PATH,
        chat_id,
        payload.mode,
        operator=session.username,
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["detail"])
    return result


@app.post("/api/chat/conversations/{chat_id}/send")
def chat_conversation_send(
    chat_id: str,
    payload: SendMessagePayload,
    session: auth.SessionData = Depends(require_csrf),
):
    detail = memory_store.get_conversation_detail(CHAT_DB_PATH, chat_id, message_limit=1)
    if not detail:
        raise HTTPException(status_code=404, detail="未找到该会话")
    summary = detail["summary"]
    result = memory_store.enqueue_outbound_command(
        CHAT_DB_PATH,
        chat_id=chat_id,
        to_user_id=summary.get("buyer_user_id", ""),
        item_id=summary.get("latest_item_id", ""),
        command_type=payload.command_type,
        content=payload.content,
        image_url=payload.image_url,
        image_width=payload.image_width,
        image_height=payload.image_height,
        operator=session.username,
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["detail"])

    memory_store.set_conversation_mode(
        CHAT_DB_PATH,
        chat_id,
        "manual",
        operator=session.username,
    )
    return result


@app.get("/api/memory/conversations/{chat_id}")
def memory_conversation_detail(
    chat_id: str,
    session: auth.SessionData = Depends(require_session),
):
    detail = memory_store.get_conversation_detail(CHAT_DB_PATH, chat_id)
    if not detail:
        raise HTTPException(status_code=404, detail="未找到该会话记忆")
    return detail


@app.delete("/api/memory/conversations/{chat_id}")
def memory_conversation_delete(
    chat_id: str,
    session: auth.SessionData = Depends(require_csrf),
):
    result = memory_store.delete_conversation_memory(CHAT_DB_PATH, chat_id, operator=session.username)
    if not result["found"]:
        raise HTTPException(status_code=404, detail="未找到该会话记忆")
    return {"ok": True, **result}


@app.get("/api/memory/audit")
def memory_audit(
    limit: int = 20,
    session: auth.SessionData = Depends(require_session),
):
    return {"events": memory_store.list_audit_events(CHAT_DB_PATH, limit)}
