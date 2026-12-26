from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app


class DummyRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-sec", "workspace_path": workspace_path}


def _client(tmp_path: Path, *, dist_dir: Path | None = None) -> TestClient:
    kwargs: dict = {
        "runtime_client_factory": lambda: DummyRuntimeClient(),
        "workspace_root": str(tmp_path / "ws"),
    }
    if dist_dir is not None:
        kwargs["fusion_web_dist_path"] = str(dist_dir)
    return TestClient(create_app(**kwargs))


@pytest.mark.parametrize(
    ("filename", "spoofed_mime", "payload"),
    [
        ("evil.svg", "image/png", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'),
        ("evil.xml", "text/plain", b"<root><x/></root>"),
        ("evil.html", "text/plain", b"<script>alert(1)</script>"),
        ("evil.xhtml", "image/png", b"<html/>"),
    ],
)
def test_dangerous_extensions_forced_attachment_even_with_spoofed_mime(tmp_path, filename, spoofed_mime, payload):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-sec", "workspace_path": "sess-sec"})

    uploaded = client.post(
        "/api/v1/sessions/sess-sec/files/upload",
        params={"filename": filename},
        content=payload,
        headers={"Content-Type": spoofed_mime},
    )
    assert uploaded.status_code == 201
    file_id = uploaded.json()["id"]

    resp = client.get(f"/api/v1/sessions/sess-sec/files/{file_id}/content?inline=1")
    assert resp.status_code == 200
    assert resp.headers["content-disposition"].startswith("attachment")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in resp.headers["content-security-policy"]
    assert "default-src 'none'" in resp.headers["content-security-policy"]


def test_registered_svg_spoofed_mime_cannot_serve_inline(tmp_path):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-sec", "workspace_path": "sess-sec"})
    target = tmp_path / "ws/sess-sec/uploads/spoof.svg"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"<svg/>")

    reg = client.post(
        "/api/v1/sessions/sess-sec/files",
        json={"name": "spoof.svg", "path": "uploads/spoof.svg", "mime_type": "image/png", "size_bytes": 6},
    )
    assert reg.status_code == 200
    assert reg.json()["mime_type"] != "image/png"

    resp = client.get(f"/api/v1/sessions/sess-sec/files/{reg.json()['id']}/content?inline=1")
    assert resp.headers["content-disposition"].startswith("attachment")
    assert "sandbox" in resp.headers["content-security-policy"]


def test_inline_pdf_and_png_have_safe_csp_without_breaking_pdf_iframe(tmp_path):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-sec", "workspace_path": "sess-sec"})

    pdf = client.post(
        "/api/v1/sessions/sess-sec/files/upload",
        params={"filename": "figure.pdf"},
        content=b"%PDF-1.4\n%mock\n",
        headers={"Content-Type": "application/pdf"},
    ).json()
    pdf_resp = client.get(f"/api/v1/sessions/sess-sec/files/{pdf['id']}/content?inline=1")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-disposition"].startswith("inline")
    assert pdf_resp.headers["content-type"].startswith("application/pdf")
    assert pdf_resp.headers["x-content-type-options"] == "nosniff"
    assert pdf_resp.headers["x-frame-options"] == "SAMEORIGIN"
    assert "frame-ancestors 'self'" in pdf_resp.headers["content-security-policy"]
    assert "sandbox" not in pdf_resp.headers["content-security-policy"]

    png = client.post(
        "/api/v1/sessions/sess-sec/files/upload",
        params={"filename": "plot.png"},
        content=b"\x89PNG\r\n\x1a\n",
        headers={"Content-Type": "image/png"},
    ).json()
    png_resp = client.get(f"/api/v1/sessions/sess-sec/files/{png['id']}/content?inline=1")
    assert png_resp.status_code == 200
    assert png_resp.headers["content-disposition"].startswith("inline")
    assert png_resp.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in png_resp.headers["content-security-policy"]


def test_app_shell_head_security_headers_and_immutable_assets(tmp_path):
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id='root'></div>", encoding="utf-8")
    (assets / "index-abc123.js").write_text("console.log('ok')", encoding="utf-8")

    client = _client(tmp_path, dist_dir=dist)

    for method in ("GET", "HEAD"):
        resp = client.request(method, "/app")
        assert resp.status_code == 200
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "SAMEORIGIN"
        assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert "frame-ancestors 'self'" in resp.headers["content-security-policy"]

    assert client.head("/app/").status_code == 200
    asset = client.get("/app/assets/index-abc123.js")
    assert asset.status_code == 200
    assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_caddyfile_and_prod_tls_overlay_contracts():
    caddyfile = Path("deploy/Caddyfile").read_text(encoding="utf-8")
    assert 'X-Frame-Options "SAMEORIGIN"' in caddyfile
    assert 'X-Frame-Options "DENY"' not in caddyfile
    assert "Strict-Transport-Security" in caddyfile

    tls_compose = Path("deploy/compose.prod-tls.yml").read_text(encoding="utf-8")
    for svc in ("executor-r-base:", "executor:", "biomni-runtime:", "fusion-api:", "caddy:"):
        assert svc in tls_compose
    assert tls_compose.count("restart: unless-stopped") >= 5
    assert "ports: !reset []" in tls_compose
