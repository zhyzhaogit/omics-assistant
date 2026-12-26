from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import AuthenticatedUser


class FakeRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-capabilities", "workspace_path": workspace_path}


def test_fusion_capabilities_uses_executor_environment_report_without_leaking_internal_commands():
    def executor_environments():
        return {
            "languages": [
                {"id": "python", "available": True, "command": "/opt/conda/envs/biomni/bin/python"},
                {"id": "bash", "available": True, "command": "/usr/bin/bash"},
                {"id": "r", "available": False, "command": None},
            ],
            "max_output_bytes": 321,
            "python_package_install_available": True,
        }

    client = TestClient(
        create_app(
            runtime_client_factory=lambda: FakeRuntimeClient(),
            executor_environments_factory=executor_environments,
        )
    )

    response = client.get("/api/v1/capabilities")

    assert response.status_code == 200
    body = response.json()
    assert body["executor"]["browser_direct_access"] is False
    assert body["executor"]["languages"] == [
        {"id": "python", "available": True, "timeout_max_seconds": 60},
        {"id": "bash", "available": True, "timeout_max_seconds": 60},
        {"id": "r", "available": False, "timeout_max_seconds": 60, "reason": "Rscript not found"},
    ]
    assert body["limits"]["executor_output_max_bytes"] == 321
    assert body["executor"]["python_package_install_available"] is True
    assert "/opt/conda" not in response.text
    assert "/usr/bin/bash" not in response.text


def test_fusion_capabilities_falls_back_when_executor_environment_probe_fails():
    def executor_environments():
        raise OSError("executor unavailable http://executor:8010")

    client = TestClient(
        create_app(
            runtime_client_factory=lambda: FakeRuntimeClient(),
            executor_environments_factory=executor_environments,
        )
    )

    response = client.get("/api/v1/capabilities")

    assert response.status_code == 200
    assert "executor:8010" not in response.text
    assert response.json()["executor"]["python_package_install_available"] is False
    assert {language["id"] for language in response.json()["executor"]["languages"]} >= {"python", "bash", "r"}


def test_fusion_capabilities_reports_runtime_streaming_mode_from_environment(monkeypatch):
    monkeypatch.setenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", "true")
    monkeypatch.setenv("BIOMNI_LLM_MODEL", "gpt-5.5")
    monkeypatch.setenv("BIOMNI_SOURCE", "OpenAI")
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.get("/api/v1/capabilities")

    assert response.status_code == 200
    streaming = response.json()["runtime"]["streaming"]
    assert streaming == {
        "events": True,
        "token_delta": True,
        "mode": "token_delta",
        "provider": "OpenAI",
        "model_family": "gpt-5",
        "responses_api_required": True,
        "stop_sequences_supported": False,
    }


def test_fusion_capabilities_defaults_to_graph_step_streaming_when_token_streaming_is_disabled(monkeypatch):
    monkeypatch.delenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", raising=False)
    monkeypatch.setenv("BIOMNI_LLM_MODEL", "claude-3-5-sonnet-20241022")
    monkeypatch.setenv("BIOMNI_SOURCE", "Anthropic")
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    streaming = client.get("/api/v1/capabilities").json()["runtime"]["streaming"]

    assert streaming["events"] is True
    assert streaming["token_delta"] is False
    assert streaming["mode"] == "graph_step"
    assert streaming["provider"] == "Anthropic"
    assert streaming["model_family"] == "claude"


def test_fusion_capabilities_exposes_executor_profiles_without_internal_runner_urls():
    def executor_environments():
        return {
            "profiles": [
                {
                    "id": "python-general",
                    "language": "python",
                    "available": True,
                    "description": "General Python execution environment",
                    "packages": [],
                    "default": True,
                },
                {
                    "id": "r-base",
                    "language": "r",
                    "available": True,
                    "description": "Standalone base R execution environment",
                    "packages": ["base", "stats"],
                    "default": True,
                    "runner_url": "http://executor-r-base:8011",
                },
            ],
            "max_output_bytes": 321,
        }

    client = TestClient(
        create_app(
            runtime_client_factory=lambda: FakeRuntimeClient(),
            executor_environments_factory=executor_environments,
        )
    )

    response = client.get("/api/v1/capabilities")

    assert response.status_code == 200
    body = response.json()
    assert body["executor"]["profiles"] == [
        {
            "id": "python-general",
            "language": "python",
            "available": True,
            "description": "General Python execution environment",
            "packages": [],
            "default": True,
            "timeout_max_seconds": 60,
        },
        {
            "id": "r-base",
            "language": "r",
            "available": True,
            "description": "Standalone base R execution environment",
            "packages": ["base", "stats"],
            "default": True,
            "timeout_max_seconds": 60,
        },
    ]
    assert "executor-r-base:8011" not in response.text


def test_fusion_capabilities_marks_language_available_when_profile_runner_available():
    def executor_environments():
        return {
            "languages": [
                {"id": "python", "available": True, "command": "/python"},
                {"id": "bash", "available": True, "command": "/bash"},
                {"id": "r", "available": False, "command": None},
            ],
            "profiles": [
                {
                    "id": "r-base",
                    "language": "r",
                    "available": True,
                    "description": "Standalone base R",
                    "packages": [],
                },
            ],
        }

    client = TestClient(
        create_app(
            runtime_client_factory=lambda: FakeRuntimeClient(), executor_environments_factory=executor_environments
        )
    )

    languages = {
        language["id"]: language for language in client.get("/api/v1/capabilities").json()["executor"]["languages"]
    }

    assert languages["r"]["available"] is True
    assert "reason" not in languages["r"]


def test_fusion_capabilities_reports_runtime_model_budget_and_context_window(monkeypatch):
    for key in (
        "BIOMNI_LLM_MODEL",
        "BIOMNI_LLM",
        "LLM_MODEL",
        "BIOMNI_MAX_GENERATE_CALLS",
        "BIOMNI_MAX_STEPS",
        "BIOMNI_CONTEXT_WINDOW_TOKENS",
        "BIOMNI_SOURCE",
        "BIOMNI_CUSTOM_BASE_URL",
    ):
        monkeypatch.delenv(key, raising=False)

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    runtime = client.get("/api/v1/capabilities").json()["runtime"]
    assert runtime["model"] == "gpt-4o"
    assert runtime["max_steps"] == 50
    assert runtime["context_window_tokens"] == 128_000

    monkeypatch.setenv("BIOMNI_LLM_MODEL", "claude-sonnet-4-5")
    monkeypatch.setenv("BIOMNI_MAX_GENERATE_CALLS", "35")
    runtime = client.get("/api/v1/capabilities").json()["runtime"]
    assert runtime["model"] == "claude-sonnet-4-5"
    assert runtime["max_steps"] == 35
    assert runtime["context_window_tokens"] == 200_000

    monkeypatch.delenv("BIOMNI_LLM_MODEL", raising=False)
    monkeypatch.setenv("BIOMNI_LLM", "my-custom-omics-model")
    monkeypatch.setenv("BIOMNI_SOURCE", "Custom")
    monkeypatch.setenv("BIOMNI_MAX_GENERATE_CALLS", "invalid")
    monkeypatch.setenv("BIOMNI_MAX_STEPS", "12")
    runtime = client.get("/api/v1/capabilities").json()["runtime"]
    assert runtime["model"] == "my-custom-omics-model"
    assert runtime["max_steps"] == 12
    assert runtime["context_window_tokens"] is None

    monkeypatch.setenv("BIOMNI_CONTEXT_WINDOW_TOKENS", "65536")
    runtime = client.get("/api/v1/capabilities").json()["runtime"]
    assert runtime["context_window_tokens"] == 65536


def test_fusion_capabilities_exposes_read_only_mcp_servers_without_leaking_commands(monkeypatch):
    monkeypatch.delenv("BIOMNI_MCP_SERVERS", raising=False)
    monkeypatch.delenv("BIOMNI_MCP_CONFIG_PATH", raising=False)
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    assert client.get("/api/v1/capabilities").json()["mcp_servers"] == []

    monkeypatch.setenv(
        "BIOMNI_MCP_SERVERS",
        (
            '[{"name": "chembl-rdkit", "command": ["/opt/secret/python", "-m", "services.chem_mcp"], '
            '"allowed_tools": ["search_chembl", "screen_lipinski"], '
            '"description": "ChEMBL and RDKit tools"}]'
        ),
    )
    response = client.get("/api/v1/capabilities")
    assert response.status_code == 200
    assert response.json()["mcp_servers"] == [
        {
            "name": "chembl-rdkit",
            "status": "configured",
            "transport": "stdio",
            "tool_count": 2,
            "tools": ["search_chembl", "screen_lipinski"],
            "description": "ChEMBL and RDKit tools",
        }
    ]
    assert "/opt/secret/python" not in response.text
    assert "services.chem_mcp" not in response.text

    monkeypatch.setenv("BIOMNI_MCP_SERVERS", "{not-valid-json")
    assert client.get("/api/v1/capabilities").json()["mcp_servers"] == []


def test_fusion_capabilities_exposes_read_only_skills_catalog_and_handles_empty(tmp_path, monkeypatch):
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    empty_dir = tmp_path / "empty_skills"
    empty_dir.mkdir()
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(empty_dir))
    assert client.get("/api/v1/capabilities").json()["skills"] == {"count": 0, "items": []}

    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(tmp_path / "does-not-exist"))
    assert client.get("/api/v1/capabilities").json()["skills"] == {"count": 0, "items": []}

    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "README.md").write_text("# Should be skipped\n", encoding="utf-8")
    (skills_dir / "deseq2.md").write_text(
        "# DESeq2 Differential Expression\n\nCore DESeq2 workflow for count data.\n\n## Scope\nDetails.\n",
        encoding="utf-8",
    )
    (skills_dir / "annotation.md").write_text(
        "# Cell Type Annotation\n\n## Metadata\n\n**Short Description**: Best practices for cell type annotation.\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(skills_dir))

    response = client.get("/api/v1/capabilities")
    assert response.status_code == 200
    assert response.json()["skills"] == {
        "count": 2,
        "items": [
            {
                "name": "Cell Type Annotation",
                "description": "Best practices for cell type annotation.",
            },
            {
                "name": "DESeq2 Differential Expression",
                "description": "Core DESeq2 workflow for count data.",
            },
        ],
    }
    assert str(skills_dir) not in response.text


def test_capabilities_follow_current_user_and_keep_custom_skills_on_catalog_error(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(tmp_path))
    (tmp_path / "review.md").write_text("# Review\nCheck rows.")
    user = AuthenticatedUser(id="alice")
    monkeypatch.setattr("services.fusion_api.app.main.current_user_from_request", lambda request: user)
    with TestClient(create_app(executor_environments_factory=lambda: {})) as client:
        route = "/api/v1/skills"
        assert client.patch(f"{route}/builtin/review", json={"enabled": False}).status_code == 200
        for name, enabled in [("Local", True), ("Hidden", False)]:
            payload = {"name": name, "description": "Local check", "content": "Private body", "enabled": enabled}
            assert client.post(route, json=payload).status_code == 201
        assert client.get(route).json()["builtin_skills"][0]["enabled"] is False
        expected = {"count": 1, "items": [{"name": "Local", "description": "Local check"}]}
        response = client.get("/api/v1/capabilities")
        assert response.json()["skills"] == expected
        assert response.headers["cache-control"] == "private, no-store"
        user = AuthenticatedUser(id="bob")
        assert client.get("/api/v1/capabilities").json()["skills"] == {
            "count": 1,
            "items": [{"name": "Review", "description": "Check rows."}],
        }
        user = AuthenticatedUser(id="alice")
        (tmp_path / "catalog.json").write_text("{")
        assert client.get("/api/v1/capabilities").json()["skills"] == expected


def test_capabilities_distinguish_unrestricted_empty_and_named_mcp_allowlists(monkeypatch):
    monkeypatch.setenv(
        "BIOMNI_MCP_SERVERS",
        '[{"name":"open","command":["stub"]},{"name":"closed","command":["stub"],"allowed_tools":[]},'
        '{"name":"named","command":["stub"],"allowed_tools":["read"," read "]}]',
    )
    with TestClient(create_app(executor_environments_factory=lambda: {})) as client:
        unrestricted, empty, named = client.get("/api/v1/capabilities").json()["mcp_servers"]
    assert "tool_count" not in unrestricted and "tools" not in unrestricted
    assert empty["tool_count"] == 0 and empty["tools"] == []
    assert named["tool_count"] == 1 and named["tools"] == ["read"]


def test_fusion_capabilities_respects_executor_timeout_override(monkeypatch):
    monkeypatch.setenv("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "125")
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    body = client.get("/api/v1/capabilities").json()
    assert all(lang["timeout_max_seconds"] == 125 for lang in body["executor"]["languages"])
    assert all(prof["timeout_max_seconds"] == 125 for prof in body["executor"]["profiles"])
