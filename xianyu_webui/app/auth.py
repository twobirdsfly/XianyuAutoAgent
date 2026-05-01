import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Optional


SESSION_COOKIE = "xianyu_webui_session"
CSRF_HEADER = "x-csrf-token"


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def hash_password(password: str, iterations: int = 260000) -> str:
    salt = secrets.token_urlsafe(18)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${_b64_encode(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, expected = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            int(iterations),
        )
        return hmac.compare_digest(_b64_encode(digest), expected)
    except Exception:
        return False


def sign_value(secret_key: str, value: str) -> str:
    digest = hmac.new(secret_key.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).digest()
    return _b64_encode(digest)


@dataclass(frozen=True)
class SessionData:
    username: str
    nonce: str
    expires_at: int
    password_change_required: bool = False


def create_session_token(
    username: str,
    secret_key: str,
    lifetime_seconds: int,
    password_change_required: bool = False,
) -> str:
    payload = {
        "sub": username,
        "nonce": secrets.token_urlsafe(24),
        "exp": int(time.time()) + lifetime_seconds,
        "pwd": 1 if password_change_required else 0,
    }
    raw = _b64_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{raw}.{sign_value(secret_key, raw)}"


def decode_session_token(token: str, secret_key: str) -> Optional[SessionData]:
    try:
        raw, signature = token.split(".", 1)
        if not hmac.compare_digest(sign_value(secret_key, raw), signature):
            return None
        payload = json.loads(_b64_decode(raw).decode("utf-8"))
        expires_at = int(payload["exp"])
        if expires_at < int(time.time()):
            return None
        return SessionData(
            username=str(payload["sub"]),
            nonce=str(payload["nonce"]),
            expires_at=expires_at,
            password_change_required=bool(payload.get("pwd", False)),
        )
    except Exception:
        return None


def create_csrf_token(session: SessionData, secret_key: str) -> str:
    return sign_value(secret_key, f"csrf:{session.username}:{session.nonce}:{session.expires_at}")


def verify_csrf_token(session: SessionData, secret_key: str, token: str) -> bool:
    expected = create_csrf_token(session, secret_key)
    return hmac.compare_digest(expected, token or "")


def verify_admin_password(password: str, password_hash: str, plain_password: str = "") -> bool:
    if password_hash:
        return verify_password(password, password_hash)
    if plain_password:
        return hmac.compare_digest(password, plain_password)
    return False

