from __future__ import annotations

from pathlib import Path

from fastapi.routing import APIRoute
from services.fusion_api.app.main import create_app

SECURITY_DIR = Path("docs/security")
THREAT_MODEL = SECURITY_DIR / "user-isolation-threat-model.md"
ROUTE_MATRIX = SECURITY_DIR / "auth-route-resource-matrix.md"
FRONTEND_SRC = Path("services/fusion_web/src")

AUTH_ENDPOINTS = {
    ("GET", "/api/v1/auth/config"),
    ("GET", "/api/v1/auth/session"),
    ("GET", "/api/v1/auth/me"),
    ("GET", "/api/v1/auth/csrf"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/logout-all"),
}

STATIC_OR_APP_SHELL_ROUTES = {
    ("GET", "/"),
    ("GET", "/app"),
    ("GET", "/app/{path:path}"),
    ("GET", "/login"),
    ("GET", "/login/{path:path}"),
    ("GET", "/favicon.ico"),
}


def _actual_api_routes() -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    all_routes = []
    for route in create_app().routes:
        if hasattr(route, "original_router") and hasattr(route.original_router, "routes"):
            all_routes.extend(route.original_router.routes)
        else:
            all_routes.append(route)
    for route in all_routes:
        if not isinstance(route, APIRoute):
            continue
        for method in route.methods or set():
            if method in {"HEAD", "OPTIONS"}:
                continue
            route_key = (method, route.path)
            if route_key not in STATIC_OR_APP_SHELL_ROUTES:
                routes.add(route_key)
    return routes


def _matrix_routes() -> dict[tuple[str, str], str]:
    text = ROUTE_MATRIX.read_text(encoding="utf-8")
    rows: dict[tuple[str, str], str] = {}
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip().strip("`") for cell in line.strip("|").split("|")]
        if len(cells) < 2 or cells[0].lower() in {"method", "---", ":---"}:
            continue
        rows[(cells[0].upper(), cells[1])] = line
    return rows


def test_user_isolation_threat_model_freezes_assets_and_security_invariants():
    assert THREAT_MODEL.is_file()
    text = THREAT_MODEL.read_text(encoding="utf-8")

    for asset in ["sessions", "messages", "files", "artifacts", "runs", "events", "replays", "workspace files"]:
        assert asset in text

    for invariant in [
        "server-side session cookies",
        "CSRF",
        "Cross-user resource access returns 404",
        "BIOMNI_AUTH_MODE=disabled",
        "No auth tokens in localStorage",
        "server-computed workspace path",
    ]:
        assert invariant in text


def test_route_resource_matrix_covers_current_api_routes_and_auth_contract():
    assert ROUTE_MATRIX.is_file()
    rows = _matrix_routes()

    missing_current_routes = _actual_api_routes() - set(rows)
    assert missing_current_routes == set()

    missing_auth_contract = AUTH_ENDPOINTS - set(rows)
    assert missing_auth_contract == set()

    for route_key in AUTH_ENDPOINTS:
        assert "public" in rows[route_key].lower() or "authenticated" in rows[route_key].lower()


def test_route_resource_matrix_marks_chat_routes_owner_scoped_and_mutations_csrf_protected():
    rows = _matrix_routes()

    for (method, path), row in rows.items():
        lower_row = row.lower()
        if path.startswith("/api/v1/") and not path.startswith(("/api/v1/auth/", "/api/v1/replays/")):
            assert "owner-scoped" in lower_row
        if method in {"POST", "PATCH", "PUT", "DELETE"} and path.startswith("/api/v1/"):
            assert "csrf" in lower_row


def test_auth_routes_are_exposed_by_application_route_list_once_phase_2_lands():
    assert AUTH_ENDPOINTS <= _actual_api_routes()


def test_login_route_is_served_by_react_shell_for_production_auth_refreshes(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>Omics Assistant Login Shell</title>", encoding="utf-8")
    app = create_app(fusion_web_dist_path=str(dist))
    paths = {
        route.path
        for route in app.routes
        if isinstance(route, APIRoute) and "GET" in (route.methods or set())
    }

    assert "/login" in paths
    assert "/login/{path:path}" in paths


def test_frontend_auth_contract_references_mode_csrf_credentials_and_no_localstorage_tokens():
    source = "\n".join(path.read_text(encoding="utf-8") for path in FRONTEND_SRC.rglob("*.ts*"))

    for token in [
        "authMode",
        "disabled",
        "local",
        "oidc-placeholder",
        "credentials: 'same-origin'",
        "X-CSRF-Token",
        "BroadcastChannel('biomni_auth')",
    ]:
        assert token in source

    assert "localStorage.setItem('auth" not in source
    assert "localStorage.setItem(\"auth" not in source


def test_authenticated_frontend_does_not_surface_running_demo_as_real_work():
    left_navigation = (FRONTEND_SRC / "components/sidebar/LeftNavigation.tsx").read_text(encoding="utf-8")
    store = (FRONTEND_SRC / "store/useOmicsStore.ts").read_text(encoding="utf-8")

    assert "fusion-deseq2-demo" not in left_navigation
    assert "DESeq2 reproducibility demo" not in left_navigation
    assert "messages: []" in store
    assert "traces: []" in store
    assert "planSteps: []" in store
    assert "artifacts: []" in store
