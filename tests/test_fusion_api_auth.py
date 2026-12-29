import pytest
from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app


class AuthRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}


def _client(monkeypatch, *, mode: str = "disabled") -> TestClient:
    monkeypatch.setenv("BIOMNI_AUTH_MODE", mode)
    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", "researcher")
    monkeypatch.setenv("BIOMNI_LOCAL_EMAIL", "researcher@example.org")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "correct horse battery staple")
    return TestClient(create_app(runtime_client_factory=lambda: AuthRuntimeClient()))


def _csrf(client: TestClient) -> str:
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.json()["csrf_token"]


def test_auth_config_reports_disabled_local_and_oidc_modes(monkeypatch):
    disabled = _client(monkeypatch, mode="disabled").get("/api/v1/auth/config")
    assert disabled.status_code == 200
    assert disabled.json() == {
        "mode": "disabled",
        "csrf_required": False,
        "oidc_login_url": None,
        "registration_enabled": False,
    }

    local = _client(monkeypatch, mode="local").get("/api/v1/auth/config")
    assert local.status_code == 200
    assert local.json() == {
        "mode": "local",
        "csrf_required": True,
        "oidc_login_url": None,
        "registration_enabled": False,
    }

    oidc = _client(monkeypatch, mode="oidc-placeholder").get("/api/v1/auth/config")
    assert oidc.status_code == 200
    assert oidc.json() == {
        "mode": "oidc-placeholder",
        "csrf_required": True,
        "oidc_login_url": "/auth/oidc/login",
        "registration_enabled": False,
    }


def test_auth_me_returns_dummy_user_in_disabled_mode(monkeypatch):
    client = _client(monkeypatch, mode="disabled")

    response = client.get("/api/v1/auth/me")

    assert response.status_code == 200
    assert response.json() == {
        "authenticated": True,
        "mode": "disabled",
        "user": {
            "id": "user-local-dev",
            "email": "local-dev@biomni.invalid",
            "username": "local-dev",
            "display_name": "Local Omics Assistant User",
        },
    }


def test_auth_session_is_public_and_silent_for_login_route_guards(monkeypatch):
    client = _client(monkeypatch, mode="local")

    anonymous = client.get("/api/v1/auth/session")
    assert anonymous.status_code == 200
    assert anonymous.json() == {"authenticated": False, "mode": "local", "user": None}

    csrf_token = _csrf(client)
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "researcher", "password": "correct horse battery staple"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert login.status_code == 200

    authenticated = client.get("/api/v1/auth/session")
    assert authenticated.status_code == 200
    assert authenticated.json()["authenticated"] is True
    assert authenticated.json()["user"]["username"] == "researcher"


def test_local_auth_never_falls_back_to_a_known_password(monkeypatch):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", "researcher")
    monkeypatch.delenv("BIOMNI_LOCAL_PASSWORD", raising=False)
    client = TestClient(create_app(runtime_client_factory=lambda: AuthRuntimeClient()))

    csrf_token = _csrf(client)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "researcher", "password": "biomni"},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "Local auth password is not configured"
    assert response.json()["error"]["code"] == "internal_error"


def test_local_login_requires_csrf_and_uses_generic_credential_failures(monkeypatch):
    client = _client(monkeypatch, mode="local")

    missing_csrf = client.post("/api/v1/auth/login", json={"username": "researcher", "password": "wrong"})
    assert missing_csrf.status_code == 403

    csrf_token = _csrf(client)
    missing_user = client.post(
        "/api/v1/auth/login",
        json={"username": "missing", "password": "wrong"},
        headers={"X-CSRF-Token": csrf_token},
    )
    wrong_password = client.post(
        "/api/v1/auth/login",
        json={"username": "researcher", "password": "wrong"},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert missing_user.status_code == 401
    assert wrong_password.status_code == 401
    assert missing_user.json() == wrong_password.json()
    assert missing_user.json()["detail"] == "Invalid username or password"


@pytest.mark.parametrize("account", ["local", "local_email", "registered"])
def test_unicode_login_requires_csrf_and_exact_credentials(monkeypatch, account):
    client = _client(monkeypatch, mode="local")
    username = "研究员+é"
    email = "研究员+é@example.org"
    password = " A9é研究🔬! "
    headers = {"X-CSRF-Token": _csrf(client)}
    if account == "registered":
        monkeypatch.setenv("BIOMNI_ALLOW_REGISTER", "true")
        registration = client.post(
            "/api/v1/auth/register",
            json={"username": username, "password": password, "display_name": "研究员"},
            headers=headers,
        )
        assert registration.status_code == 200
        assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
        headers = {"X-CSRF-Token": _csrf(client)}
    else:
        monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", username)
        monkeypatch.setenv("BIOMNI_LOCAL_EMAIL", email)
        monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", password)

    identifier = email if account == "local_email" else username
    credentials = {"username": identifier, "password": password}
    url = "/api/v1/auth/login"
    assert client.post(url, json=credentials).status_code == 403
    assert client.post(url, json=credentials, headers={"X-CSRF-Token": "invalid"}).status_code == 403

    for invalid in (
        {"username": identifier.replace("é", "e\u0301")},
        {"password": password.replace("é", "e\u0301")},
        {"password": password.strip()},
    ):
        rejected = client.post(url, json={**credentials, **invalid}, headers=headers)
        assert rejected.status_code == 401
        assert rejected.json()["detail"] == "Invalid username or password"
    assert client.get("/api/v1/auth/me").status_code == 401

    login = client.post(url, json=credentials, headers=headers)
    assert login.status_code == 200
    assert client.get("/api/v1/auth/me").json()["user"]["username"] == username


def _login_local_account(client, monkeypatch, username):
    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", username)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "correct horse battery staple"},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert response.status_code == 200
    return response.json()["user"]["id"]


def test_unicode_local_accounts_keep_separate_sessions_and_projects(monkeypatch):
    first = _client(monkeypatch, mode="local")
    second = TestClient(first.app)
    monkeypatch.delenv("BIOMNI_LOCAL_USER_ID", raising=False)
    monkeypatch.delenv("BIOMNI_LOCAL_EMAIL", raising=False)

    first_id = _login_local_account(first, monkeypatch, "张三")
    first_projects = first.get("/api/v1/projects").json()["projects"]
    second_id = _login_local_account(second, monkeypatch, "李四")
    second_projects = second.get("/api/v1/projects").json()["projects"]
    assert len(first_projects) == len(second_projects) == 1
    assert first_projects[0]["id"] != second_projects[0]["id"]
    assert first_id != second_id
    assert first.get("/api/v1/auth/me").json()["user"]["username"] == "张三"
    assert _login_local_account(first, monkeypatch, "张三") == first_id
    assert first.get("/api/v1/projects").json()["projects"][0]["id"] == first_projects[0]["id"]
    assert second.get("/api/v1/auth/me").json()["user"]["username"] == "李四"


@pytest.mark.parametrize(
    ("username", "override", "expected"),
    [("Omics.Dev+Lab", None, "user-local-omics.dev-lab"), ("研究员", "custom-owner", "custom-owner")],
)
def test_local_login_preserves_ascii_and_explicit_ids(monkeypatch, username, override, expected):
    client = _client(monkeypatch, mode="local")
    if override is None:
        monkeypatch.delenv("BIOMNI_LOCAL_USER_ID", raising=False)
    else:
        monkeypatch.setenv("BIOMNI_LOCAL_USER_ID", override)
    assert _login_local_account(client, monkeypatch, username) == expected


def test_local_login_rate_limit_returns_retry_after(monkeypatch):
    client = _client(monkeypatch, mode="local")
    csrf_token = _csrf(client)

    responses = [
        client.post(
            "/api/v1/auth/login",
            json={"username": "researcher", "password": "wrong"},
            headers={"X-CSRF-Token": csrf_token},
        )
        for _ in range(6)
    ]

    assert [response.status_code for response in responses[:5]] == [401, 401, 401, 401, 401]
    assert responses[-1].status_code == 429
    assert responses[-1].headers["Retry-After"].isdigit()
    assert responses[-1].json()["detail"] == "Too many login attempts"
    assert responses[-1].json()["error"]["code"] == "rate_limited"


def test_local_login_sets_httponly_samesite_cookie_and_me_uses_session(monkeypatch):
    client = _client(monkeypatch, mode="local")
    csrf_token = _csrf(client)

    response = client.post(
        "/api/v1/auth/login",
        json={"username": "researcher", "password": "correct horse battery staple"},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 200
    assert response.json()["user"]["username"] == "researcher"
    set_cookie = response.headers["set-cookie"]
    assert "biomni_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    assert client.get("/api/v1/auth/me").json()["user"]["email"] == "researcher@example.org"


def test_logout_requires_csrf_revokes_session_and_clears_cookie(monkeypatch):
    client = _client(monkeypatch, mode="local")
    csrf_token = _csrf(client)
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "researcher", "password": "correct horse battery staple"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert login.status_code == 200

    rejected = client.post("/api/v1/auth/logout")
    assert rejected.status_code == 403

    logout = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_token})
    assert logout.status_code == 204
    set_cookie = logout.headers["set-cookie"]
    assert "biomni_session=" in set_cookie
    assert "Max-Age=0" in set_cookie
    assert client.get("/api/v1/auth/me").status_code == 401
