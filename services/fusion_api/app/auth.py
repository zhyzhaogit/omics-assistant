from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

from services.fusion_api.app.main_models import AuthenticatedUser, UserSessionRecord

SESSION_COOKIE_NAME = "biomni_session"
CSRF_COOKIE_NAME = "biomni_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
_SUPPORTED_AUTH_MODES = {"disabled", "local", "oidc-placeholder"}
_DEFAULT_DISABLED_USER = {
    "id": "user-local-dev",
    "email": "local-dev@biomni.invalid",
    "username": "local-dev",
    "display_name": "Local Omics Assistant User",
}
_GENERIC_CREDENTIAL_ERROR = "Invalid username or password"
_LOGIN_FAILURE_LIMIT = 5
_LOGIN_RETRY_AFTER_SECONDS = 60
_PASSWORD_ITERATIONS = 100_000
_PASSWORD_MIN_LENGTH = 8
_DEFAULT_SESSION_TTL_SECONDS = 7 * 24 * 60 * 60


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
    app.state.auth_csrf_tokens = OrderedDict()
    app.state.auth_login_failures = {}
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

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
        user = _authenticated_user(app, request)
        if user is None:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return {"authenticated": True, "mode": mode, "user": user}

    @router.get("/session")
    def auth_session(request: Request) -> dict[str, Any]:
        mode = _auth_mode()
        if mode == "disabled":
            return {"authenticated": True, "mode": mode, "user": dict(_DEFAULT_DISABLED_USER)}
        user = _authenticated_user(app, request)
        if user is None:
            return {"authenticated": False, "mode": mode, "user": None}
        return {"authenticated": True, "mode": mode, "user": user}

    @router.get("/csrf")
    def csrf(request: Request, response: Response) -> dict[str, str]:
        # Cap CSRF token cache with FIFO eviction to preserve recent logins
        while len(app.state.auth_csrf_tokens) >= 1000:
            app.state.auth_csrf_tokens.popitem(last=False)
        token = uuid4().hex
        app.state.auth_csrf_tokens[token] = None
        session_token = request.cookies.get(SESSION_COOKIE_NAME)
        if session_token:
            _storage(app).update_user_session_csrf(_hash_token(session_token), _hash_token(token))
        response.set_cookie(
            CSRF_COOKIE_NAME,
            token,
            httponly=False,
            samesite="lax",
            secure=_cookie_secure(),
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

        storage = getattr(app.state, "storage", None)
        if storage is None:
            raise HTTPException(status_code=500, detail="Storage not available")
        local_user = _local_user()
        if _local_identifier_matches(local_user, payload.username):
            if not _credential_matches(payload.password, local_user.password):
                _record_login_failure(app, payload.username)
                raise HTTPException(status_code=401, detail=_GENERIC_CREDENTIAL_ERROR)
            _clear_login_failures(app, payload.username)
            user_dict = local_user.public_dict()
            if not storage.upsert_user(
                user_id=local_user.id,
                username=local_user.username,
                email=local_user.email,
                display_name=local_user.display_name,
                password_hash=_hash_password(local_user.password),
            ):
                raise HTTPException(status_code=500, detail="Local auth user conflicts with an existing account")
        elif (db_user := storage.get_user_by_username(payload.username)) is not None:
            if not _verify_password(payload.password, db_user["password_hash"]):
                _record_login_failure(app, payload.username)
                raise HTTPException(status_code=401, detail=_GENERIC_CREDENTIAL_ERROR)
            _clear_login_failures(app, payload.username)
            user_dict = {
                "id": db_user["id"],
                "email": db_user.get("email") or None,
                "username": db_user["username"],
                "display_name": db_user.get("display_name", db_user["username"]),
            }
        else:
            _record_login_failure(app, payload.username)
            raise HTTPException(status_code=401, detail=_GENERIC_CREDENTIAL_ERROR)

        storage.ensure_default_project(user_dict["id"])

        _start_auth_session(app, request, response, user_dict)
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
        created = storage.create_user(
            user_id=user_id,
            username=payload.username,
            email=None,
            display_name=payload.display_name,
            password_hash=password_hash,
        )
        if not created:
            raise HTTPException(status_code=409, detail="Username already taken")
        storage.ensure_default_project(user_id)

        # Audit log
        _client_ip = request.client.host if request.client else None
        storage.record_audit(user_id, "register", "user", user_id, ip_address=_client_ip)

        user_dict = {
            "id": user_id,
            "email": None,
            "username": payload.username,
            "display_name": payload.display_name,
        }
        _start_auth_session(app, request, response, user_dict)
        return {"authenticated": True, "mode": mode, "user": user_dict}

    @router.post("/logout", status_code=204)
    def logout(request: Request, response: Response) -> Response:
        mode = _auth_mode()
        _require_csrf(app, request, mode)
        session_id = request.cookies.get(SESSION_COOKIE_NAME)
        if session_id:
            _storage(app).revoke_user_session(_hash_token(session_id))
        response.delete_cookie(SESSION_COOKIE_NAME, httponly=True, samesite="lax", secure=_cookie_secure())
        response.status_code = 204
        return response

    @router.post("/logout-all", status_code=204)
    def logout_all(request: Request, response: Response) -> Response:
        mode = _auth_mode()
        _require_csrf(app, request, mode)
        user = current_user_from_request(request)
        _storage(app).revoke_user_sessions_for_user(user.id)
        response.delete_cookie(SESSION_COOKIE_NAME, httponly=True, samesite="lax", secure=_cookie_secure())
        response.status_code = 204
        return response

    app.include_router(router)


def _storage(app: FastAPI) -> Any:
    storage = getattr(app.state, "storage", None)
    if storage is None:
        raise HTTPException(status_code=500, detail="Storage not available")
    return storage


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _session_ttl_seconds() -> int:
    raw = os.environ.get("BIOMNI_AUTH_SESSION_TTL_SECONDS", str(_DEFAULT_SESSION_TTL_SECONDS))
    try:
        ttl = int(raw)
    except ValueError:
        ttl = _DEFAULT_SESSION_TTL_SECONDS
    return max(60, ttl)


def _cookie_secure() -> bool:
    return os.environ.get("BIOMNI_COOKIE_SECURE", "").strip().lower() in {"1", "true", "yes", "on"}


def _start_auth_session(
    app: FastAPI,
    request: Request,
    response: Response,
    user: dict[str, str],
) -> None:
    raw_session_token = secrets.token_urlsafe(32)
    csrf_token = request.cookies.get(CSRF_COOKIE_NAME, "")
    now = datetime.now(UTC)
    ttl_seconds = _session_ttl_seconds()
    _storage(app).save_user_session(
        UserSessionRecord(
            id=_hash_token(raw_session_token),
            user_id=user["id"],
            csrf_token_hash=_hash_token(csrf_token),
            created_at=now.isoformat(),
            last_seen_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=ttl_seconds)).isoformat(),
            user_agent=request.headers.get("user-agent"),
            ip_prefix=request.client.host if request.client else None,
        )
    )
    response.set_cookie(
        SESSION_COOKIE_NAME,
        raw_session_token,
        max_age=ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(),
    )


def _authenticated_user(app: FastAPI, request: Request) -> dict[str, str | None] | None:
    raw_session_token = request.cookies.get(SESSION_COOKIE_NAME)
    if not raw_session_token:
        return None
    session = _storage(app).get_user_session(_hash_token(raw_session_token))
    if session is None:
        return None
    db_user = _storage(app).get_user_by_id(session.user_id)
    if db_user is not None:
        return {
            "id": db_user["id"],
            "email": db_user.get("email") or None,
            "username": db_user.get("username", ""),
            "display_name": db_user.get("display_name", "") or db_user.get("username", ""),
        }
    local_user = _local_user()
    return local_user.public_dict() if local_user.id == session.user_id else None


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
    tokens_match = bool(header_token and cookie_token and hmac.compare_digest(header_token, cookie_token))
    transient_valid = bool(header_token and header_token in app.state.auth_csrf_tokens)
    persistent_valid = False
    raw_session_token = request.cookies.get(SESSION_COOKIE_NAME)
    if header_token and raw_session_token:
        session = _storage(app).get_user_session(_hash_token(raw_session_token))
        persistent_valid = bool(session and hmac.compare_digest(session.csrf_token_hash, _hash_token(header_token)))
    if not tokens_match or not (transient_valid or persistent_valid):
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid")


def _local_user() -> LocalAuthUser:
    username = os.environ.get("BIOMNI_LOCAL_USERNAME", "biomni")
    email = os.environ.get("BIOMNI_LOCAL_EMAIL", username if "@" in username else f"{username}@biomni.invalid")
    display_name = os.environ.get("BIOMNI_LOCAL_DISPLAY_NAME", username)
    password = os.environ.get("BIOMNI_LOCAL_PASSWORD")
    if not password:
        raise HTTPException(status_code=500, detail="Local auth password is not configured")
    return LocalAuthUser(
        id=os.environ.get("BIOMNI_LOCAL_USER_ID", f"user-local-{_safe_user_id_fragment(username)}"),
        username=username,
        email=email,
        display_name=display_name,
        password=password,
    )


def _safe_user_id_fragment(value: str) -> str:
    fragment = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip().lower()).strip("-") or "user"
    if value.isascii():
        return fragment
    # Uppercase U keeps these IDs distinct from lowercased ASCII account names.
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"{fragment}-U-{digest}"


def _credential_matches(supplied: str, expected: str) -> bool:
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def _local_identifier_matches(user: LocalAuthUser, identifier: str) -> bool:
    return _credential_matches(identifier, user.username) or _credential_matches(identifier, user.email)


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
    user = _authenticated_user(request.app, request)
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
