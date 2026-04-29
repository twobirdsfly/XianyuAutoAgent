import time
from pathlib import Path
from typing import Dict

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, memory_store
from .agent_runner import AgentRunner
from .config_store import (
    BOT_CONFIG_FIELDS,
    config_readiness,
    config_snapshot,
    ensure_runtime_dirs,
    list_prompts,
    read_prompt,
    update_env,
    web_auth_config,
    write_prompt,
)


WEBUI_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = WEBUI_DIR.parent
STATIC_DIR = WEBUI_DIR / "static"
ENV_PATH = WEBUI_DIR / ".env"
PROMPT_DIR = WEBUI_DIR / "prompts"
CHAT_DB_PATH = WEBUI_DIR / "data" / "chat_history.db"

ensure_runtime_dirs(WEBUI_DIR)

app = FastAPI(title="Xianyu AutoAgent WebUI", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
runner = AgentRunner(WEBUI_DIR, PROJECT_ROOT)
login_attempts: Dict[str, Dict[str, float]] = {}


class LoginPayload(BaseModel):
    username: str
    password: str


class ConfigPayload(BaseModel):
    values: Dict[str, str]


class PromptPayload(BaseModel):
    content: str


def _bool_env(value: str, default: bool = False) -> bool:
    if value == "":
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _session_seconds(config: Dict[str, str]) -> int:
    try:
        return max(1, int(float(config.get("WEBUI_SESSION_HOURS", "12")))) * 3600
    except ValueError:
        return 12 * 3600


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
    if exc.status_code == 401:
        return RedirectResponse("/login", status_code=303)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.get("/login")
def login_page(request: Request):
    config = _auth_config()
    token = request.cookies.get(auth.SESSION_COOKIE, "")
    if config.get("WEBUI_SECRET_KEY") and auth.decode_session_token(token, config["WEBUI_SECRET_KEY"]):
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

    token = auth.create_session_token(payload.username, config["WEBUI_SECRET_KEY"], _session_seconds(config))
    response.set_cookie(
        auth.SESSION_COOKIE,
        token,
        httponly=True,
        secure=_bool_env(config.get("WEBUI_COOKIE_SECURE", ""), False),
        samesite="lax",
        max_age=_session_seconds(config),
        path="/",
    )
    return {"ok": True}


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
    limit: int = 20,
    session: auth.SessionData = Depends(require_session),
):
    return {"conversations": memory_store.search_conversations(CHAT_DB_PATH, query, limit)}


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
