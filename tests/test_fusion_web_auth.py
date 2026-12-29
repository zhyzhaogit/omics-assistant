from __future__ import annotations

from pathlib import Path

FRONTEND = Path("services/fusion_web/src")
API_MAIN = Path("services/fusion_api/app/main.py")


def read_frontend_sources() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in FRONTEND.rglob("*.ts*"))


def read_frontend(path: str) -> str:
    return (FRONTEND / path).read_text(encoding="utf-8")


def read_api_sources() -> str:
    api_dir = FRONTEND / "api"
    return "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted(api_dir.glob("*.ts"))
        if not p.name.endswith(".test.ts") and p.name != "schema.generated.ts"
    )


def read_store_sources() -> str:
    store_dir = FRONTEND / "store"
    files = [
        store_dir / "storeHelpers.ts",
        store_dir / "useOmicsStore.ts",
        *sorted((store_dir / "slices").glob("*.ts")),
    ]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def test_frontend_auth_mode_routing_contract_is_explicit():
    source = read_frontend_sources()

    for token in [
        "/api/v1/auth/config",
        "/api/v1/auth/me",
        "authMode",
        "disabled",
        "local",
        "oidc-placeholder",
        "/login",
        "next",
    ]:
        assert token in source

    assert "external next" in source or "same-origin" in source or "validateNext" in source


def test_login_form_security_ux_contract_is_represented():
    source = read_frontend_sources()

    for token in [
        'autoComplete="username"',
        "'current-password'",
        "'new-password'",
        "Invalid username or password",
        "用户名或密码无效",
        "429",
        "Retry-After",
    ]:
        assert token in source

    assert "disabled" in source
    assert "countdown" in source or "retryAfter" in source


def test_registration_applies_the_returned_authenticated_user():
    provider = read_frontend("components/auth/AuthProvider.tsx")

    assert "register: (username: string, password: string, displayName: string) => Promise<void>" in provider
    assert "const me = await registerUser(username, password, displayName)" in provider
    assert "applyMe(me)" in provider
    assert "await register(username, password, displayName || username)" in provider


def test_frontend_authenticated_fetch_wrapper_contract_is_represented():
    client = read_api_sources()
    source = read_frontend_sources()

    for token in [
        "credentials: 'same-origin'",
        "X-CSRF-Token",
        "/api/v1/auth/csrf",
        "authenticatedFetch",
    ]:
        assert token in source

    assert "authenticatedFetch" in client
    assert "localStorage.setItem('auth" not in source
    assert 'localStorage.setItem("auth' not in source
    assert "localStorage.setItem('token" not in source
    assert 'localStorage.setItem("token' not in source


def test_logout_broadcast_and_user_scoped_localstorage_contract_is_represented():
    source = read_frontend_sources()

    for token in [
        "BroadcastChannel('biomni_auth')",
        "/api/v1/auth/logout",
        "logout",
        "userId",
        "localStorage",
    ]:
        assert token in source

    assert "biomni.fusion.activeSessionId" not in source
    assert "biomni.fusion.activeProjectId" not in source
    assert "biomni.fusion.locale" not in source
    assert "userScoped" in source or "storageNamespace" in source or "localStorageKeyForUser" in source


def test_phase_three_endpoint_authorization_retrofit_is_active_in_fusion_api_main():
    api_sources = "\n".join(
        p.read_text(encoding="utf-8") for p in [API_MAIN, *sorted((API_MAIN.parent / "routers").glob("*.py"))]
    )

    required_phase_three_markers = [
        "current_user_from_request",
        "require_csrf_token",
        "list_sessions_for_user(",
        "get_session_for_user(",
        "delete_session_for_user(",
        "owner_user_id",
    ]

    for marker in required_phase_three_markers:
        assert marker in api_sources


def test_session_expiration_modal_contract_is_represented():
    source = read_frontend_sources()

    for token in [
        "sessionExpired",
        "Session expired",
        "会话已过期",
        "biomni:auth-expired",
        "retryAuth",
    ]:
        assert token in source

    provider = read_frontend("components/auth/AuthProvider.tsx")
    assert "biomni:auth-expired" in provider
    assert "setSessionExpired(true)" in provider


def test_phase_six_stream_auth_expiry_preserves_draft_and_aborts_on_logout():
    client = read_api_sources()
    store = read_store_sources()
    provider = read_frontend("components/auth/AuthProvider.tsx")

    assert "AbortController" in client
    assert "disconnectActiveFusionStream" in client
    assert "signal" in client
    assert "streamSseResponse<ApiAgentEvent>(response, onEvent, streamSignal)" in client
    assert "disconnectActiveFusionStream()" in provider
    assert "error instanceof AuthExpiredError" in store or "error.name === 'AuthExpiredError'" in store
    assert "composerDraft: get().composerDraft || trimmed" in store
    assert "ui.uiPrefsUserId === uiPrefsUserId" in store
    assert "!input.composerDraft" in store
    assert "!input.pendingMessageFiles.length" in store
    assert "!input.artifactAnchors.length" in store
    restore = store.split("canRestoreInput && {", 1)[1].split("}", 1)[0]
    assert "...previousInput" in restore
    assert "previousInput.pendingMessageFiles" in restore


def test_phase_six_auth_restored_event_and_durable_resume_contract_are_represented():
    provider = read_frontend("components/auth/AuthProvider.tsx")
    store = read_store_sources()
    client = read_api_sources()

    assert "biomni:auth-restored" in provider
    assert "biomni:auth-restored" in store
    assert "listEvents(sessionId, run.id, afterSequence, 1000)" in store
    assert "next_after_sequence" in store
    assert "active_run" in client


def test_phase_six_artifact_preview_auth_and_missing_file_errors_are_distinct():
    client = read_api_sources()
    store = read_store_sources()

    assert "ApiStatusError" in client
    assert "status: number" in client
    assert "Retry-After" in client
    assert "Preview requires login." in store
    assert "Artifact file missing." in store
    assert "Artifact not found." in store
    assert "Preview rate limited." in store
