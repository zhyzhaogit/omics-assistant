from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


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
        {"id": "python", "available": True, "timeout_max_seconds": 3600},
        {"id": "bash", "available": True, "timeout_max_seconds": 3600},
        {"id": "r", "available": False, "timeout_max_seconds": 3600, "reason": "Rscript not found"},
    ]
    assert body["limits"]["executor_output_max_bytes"] == 321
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
            "timeout_max_seconds": 3600,
        },
        {
            "id": "r-base",
            "language": "r",
            "available": True,
            "description": "Standalone base R execution environment",
            "packages": ["base", "stats"],
            "default": True,
            "timeout_max_seconds": 3600,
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
                {"id": "r-base", "language": "r", "available": True, "description": "Standalone base R", "packages": []},
            ],
        }

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient(), executor_environments_factory=executor_environments))

    languages = {language["id"]: language for language in client.get("/api/v1/capabilities").json()["executor"]["languages"]}

    assert languages["r"]["available"] is True
    assert "reason" not in languages["r"]
