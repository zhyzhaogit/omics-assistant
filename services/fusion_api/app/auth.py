from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import time
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

from services.fusion_api.app.main_models import AuthenticatedUser

SESSION_COOKIE_NAME = "biomni_session"
CSRF_COOKIE_NAME = "biomni_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
_SUPPORTED_AUTH_MODES = {"disabled", "local", "oidc-placeholder"}
_DEFAULT_DISABLED_USER = {
    "id": "user-local-dev",
    "email": "local-dev@biomni.invalid",
    "username": "local-dev",
    "display_name": "Local Biomni User",
}
_GENERIC_CREDENTIAL_ERROR = "Invalid username or password"
_LOGIN_FAILURE_LIMIT = 5
_LOGIN_RETRY_AFTER_SECONDS = 60
_PASSWORD_ITERATIONS = 100_000
_PASSWORD_MIN_LENGTH = 8


def _hash_password(password: str) -> str:
    salt = os.urandom(32)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PASSWORD_ITERATIONS)
    return base64.b64encode(salt + key).decode()


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        decoded = base64.b64decode(stored_hash.encode())
        salt = decoded[:32]
        stored_key = decoded[32:]
        key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PASSWORD_ITERATIONS)
        return hmac.compare_digest(key, stored_key)
    except Exception:
        return False


def _validate_password_strength(password: str) -> str | None:
    if len(password) < _PASSWORD_MIN_LENGTH:
        return f"Password must be at least {_PASSWORD_MIN_LENGTH} characters"
    if password == password.lower() or password == password.upper():
        return "Password must contain both uppercase and lowercase letters"
    if not any(c.isdigit() for c in password):
        return "Password must contain at least one digit"
    return None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=_PASSWORD_MIN_LENGTH)
    display_name: str = Field(min_length=1, max_length=128)


@dataclass(slots=True)
class LocalAuthUser:
    id: str
    username: str
    email: str
    display_name: str
    password: str

    def public_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "email": self.email,
            "username": self.username,
            "display_name": self.display_name,
        }


def install_auth_routes(app: FastAPI) -> None:
    app.state.auth_sessions = {}
    app.state.auth_csrf_tokens = set()
    app.state.auth_login_failures = {}
    router = APIRouter(prefix="/auth", tags=["auth"])

    @router.get("/config")
    def auth_config() -> dict[str, Any]:
        mode = _auth_mode()
        return {
            "mode": mode,
            "csrf_required": mode != "disabled",
            "oidc_login_url": _oidc_login_url() if mode == "oidc-placeholder" else None,
            "registration_enabled": _registration_enabled(),
        }

    @router.get("/me")
    def auth_me(request: Request) -> dict[str, Any]:
        mode = _auth_mode()
        if mode == "disabled":
            return {"authenticated": True, "mode": mode, "user": dict(_DEFAULT_DISABLED_USER)}
        session_id = request.cookies.get(SESSION_COOKIE_NAME)
        user = app.state.auth_sessions.get(session_id or "")
        if user is None:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return {"authenticated": True, "mode": mode, "user": user}

    @router.get("/session")
    def auth_session(request: Request) -> dict[str, Any]:
        mode = _auth_mode()
        if mode == "disabled":
            return {"authenticated": True, "mode": mode, "user": dict(_DEFAULT_DISABLED_USER)}
        session_id = request.cookies.get(SESSION_COOKIE_NAME)
        user = app.state.auth_sessions.get(session_id or "")
        if user is None:
            return {"authenticated": False, "mode": mode, "user": None}
        return {"authenticated": True, "mode": mode, "user": user}

    @router.get("/csrf")
    def csrf(response: Response) -> dict[str, str]:
        # Cap CSRF token set to prevent unbounded growth
        if len(app.state.auth_csrf_tokens) > 1000:
            app.state.auth_csrf_tokens.clear()
        token = uuid4().hex
        app.state.auth_csrf_tokens.add(token)
        response.set_cookie(
            CSRF_COOKIE_NAME,
            token,
            httponly=False,
            samesite="lax",
        )
        return {"csrf_token": token}

    @router.post("/login")
    def login(payload: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        mode = _auth_mode()
        _require_csrf(app, request, mode)
        if mode == "disabled":
            return {"authenticated": True, "mode": mode, "user": dict(_DEFAULT_DISABLED_USER)}
        if mode == "oidc-placeholder":
            raise HTTPException(status_code=501, detail="OIDC login is not configured")

        retry_after = _retry_after_seconds(app, payload.username)
        if retry_after is not None:
            raise _rate_limited(retry_after)

        # Try database-backed user first
        storage = getattr(app.state, "storage", None)
        db_user = None
        if storage is not None:
            db_user = storage.get_user_by_username(payload.username)

        if db_user is not None:
            if not _verify_password(payload.password, db_user["password_hash"]):
                _record_login_failure(app, payload.username)
                raise HTTPException(status_code=401, detail=_GENERIC_CREDENTIAL_ERROR)
            _clear_login_failures(app, payload.username)
            user_dict = {
                "id": db_user["id"],
                "email": db_user.get("email", ""),
                "username": db_user["username"],
                "display_name": db_user.get("display_name", db_user["username"]),
            }
        else:
            # Fall back to env-var single user
            user = _local_user()
            if not _credentials_match(user, payload):
                _record_login_failure(app, payload.username)
                raise HTTPException(status_code=401, detail=_GENERIC_CREDENTIAL_ERROR)
            _clear_login_failures(app, payload.username)
            user_dict = user.public_dict()

        storage = getattr(app.state, "storage", None)
        if storage is None:
            raise HTTPException(status_code=500, detail="Storage not available")
        storage.ensure_default_project(user_dict["id"])

        session_id = uuid4().hex
        app.state.auth_sessions[session_id] = user_dict
        response.set_cookie(
            SESSION_COOKIE_NAME,
            session_id,
            httponly=True,
            samesite="lax",
        )
        return {"authenticated": True, "mode": mode, "user": user_dict}

    @router.post("/register")
    def register(payload: RegisterRequest, request: Request, response: Response) -> dict[str, Any]:
        mode = _auth_mode()
        _require_csrf(app, request, mode)
        if mode != "local":
            raise HTTPException(status_code=404, detail="Registration not available")
        if not _registration_enabled():
            raise HTTPException(status_code=403, detail="Registration is disabled")

        password_error = _validate_password_strength(payload.password)
        if password_error:
            raise HTTPException(status_code=422, detail=password_error)

        storage = getattr(app.state, "storage", None)
        if storage is None:
            raise HTTPException(status_code=500, detail="Storage not available")

        existing = storage.get_user_by_username(payload.username)
        if existing is not None:
            # Generic message to prevent user enumeration
            raise HTTPException(status_code=409, detail="Username already taken")

        user_id = f"user-{uuid4().hex[:12]}"
        password_hash = _hash_password(payload.password)
        storage.create_user(
            user_id=user_id,
            username=payload.username,
            email=f"{payload.username}@biomni.local",
            display_name=payload.display_name,
            password_hash=password_hash,
        )
        storage.ensure_default_project(user_id)

        # Audit log
        _client_ip = request.client.host if request.client else None
        storage.record_audit(user_id, "register", "user", user_id, ip_address=_client_ip)

        session_id = uuid4().hex
        user_dict = {
            "id": user_id,
            "email": f"{payload.username}@biomni.local",
            "username": payload.username,
            "display_name": payload.display_name,
        }
        app.state.auth_sessions[session_id] = user_dict
        response.set_cookie(
            SESSION_COOKIE_NAME,
            session_id,
            httponly=True,
            samesite="lax",
        )
        return {"authenticated": True, "mode": mode, "user": user_dict}

    @router.post("/logout", status_code=204)
    def logout(request: Request, response: Response) -> Response:
        mode = _auth_mode()
        _require_csrf(app, request, mode)
        session_id = request.cookies.get(SESSION_COOKIE_NAME)
        if session_id:
            app.state.auth_sessions.pop(session_id, None)
        response.delete_cookie(SESSION_COOKIE_NAME, httponly=True, samesite="lax")
        response.status_code = 204
        return response

    @router.post("/logout-all", status_code=204)
    def logout_all(request: Request, response: Response) -> Response:
        mode = _auth_mode()
        _require_csrf(app, request, mode)
        app.state.auth_sessions.clear()
        response.delete_cookie(SESSION_COOKIE_NAME, httponly=True, samesite="lax")
        response.status_code = 204
        return response

    app.include_router(router)


def _auth_mode() -> str:
    mode = os.environ.get("BIOMNI_AUTH_MODE", "disabled").strip().lower()
    if mode not in _SUPPORTED_AUTH_MODES:
        raise HTTPException(status_code=500, detail=f"Unsupported auth mode: {mode}")
    return mode


def _oidc_login_url() -> str:
    return os.environ.get("BIOMNI_OIDC_LOGIN_URL", "/auth/oidc/login")


def _registration_enabled() -> bool:
    return os.environ.get("BIOMNI_ALLOW_REGISTER", "").strip().lower() in {"1", "true", "yes", "on"}


def _require_csrf(app: FastAPI, request: Request, mode: str) -> None:
    if mode == "disabled":
        return
    header_token = request.headers.get(CSRF_HEADER_NAME)
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    if (
        not header_token
        or not cookie_token
        or not hmac.compare_digest(header_token, cookie_token)
        or header_token not in app.state.auth_csrf_tokens
    ):
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid")


def _local_user() -> LocalAuthUser:
    username = os.environ.get("BIOMNI_LOCAL_USERNAME", "biomni")
    email = os.environ.get("BIOMNI_LOCAL_EMAIL", username if "@" in username else f"{username}@biomni.invalid")
    display_name = os.environ.get("BIOMNI_LOCAL_DISPLAY_NAME", username)
    password = os.environ.get("BIOMNI_LOCAL_PASSWORD", "biomni")
    return LocalAuthUser(
        id=os.environ.get("BIOMNI_LOCAL_USER_ID", f"user-local-{_safe_user_id_fragment(username)}"),
        username=username,
        email=email,
        display_name=display_name,
        password=password,
    )


def _safe_user_id_fragment(value: str) -> str:
    fragment = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip().lower()).strip("-")
    return fragment or "user"


def _credentials_match(user: LocalAuthUser, payload: LoginRequest) -> bool:
    identifier_matches = hmac.compare_digest(payload.username, user.username) or hmac.compare_digest(payload.username, user.email)
    password_matches = hmac.compare_digest(payload.password, user.password)
    return identifier_matches and password_matches


def _login_failure_key(username: str) -> str:
    return username.strip().lower()


def _retry_after_seconds(app: FastAPI, username: str) -> int | None:
    failure = app.state.auth_login_failures.get(_login_failure_key(username))
    if not failure:
        return None
    locked_until = failure.get("locked_until", 0.0)
    now = time.monotonic()
    if locked_until <= now:
        return None
    return max(1, int(locked_until - now))


def _record_login_failure(app: FastAPI, username: str) -> None:
    key = _login_failure_key(username)
    failure = app.state.auth_login_failures.setdefault(key, {"count": 0, "locked_until": 0.0})
    failure["count"] += 1
    if failure["count"] >= _LOGIN_FAILURE_LIMIT:
        failure["locked_until"] = time.monotonic() + _LOGIN_RETRY_AFTER_SECONDS


def _clear_login_failures(app: FastAPI, username: str) -> None:
    app.state.auth_login_failures.pop(_login_failure_key(username), None)


def _rate_limited(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="Too many login attempts",
        headers={"Retry-After": str(retry_after)},
    )


def current_user_from_request(request: Request) -> AuthenticatedUser:
    mode = _auth_mode()
    if mode == "disabled":
        return AuthenticatedUser(**dict(_DEFAULT_DISABLED_USER))
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    user = request.app.state.auth_sessions.get(session_id or "")
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return AuthenticatedUser(
        id=user["id"],
        email=user.get("email"),
        username=user.get("username"),
        display_name=user.get("display_name"),
    )


def require_current_user(request: Request) -> AuthenticatedUser:
    return current_user_from_request(request)


def require_csrf_token(request: Request) -> None:
    _require_csrf(request.app, request, _auth_mode())
