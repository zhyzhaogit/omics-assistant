from pathlib import Path


def _fusion_compose_path() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "docker-compose.fusion.yml"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("docker-compose.fusion.yml")


def test_fusion_api_dockerfile_exposes_shadow_api_on_8002():
    dockerfile = Path("docker/Dockerfile.fusion-api").read_text()

    assert "FROM local/biomni-dev:latest" in dockerfile
    assert "COPY services /opt/biomni-src/services" in dockerfile
    assert "COPY biomni/llm.py" in dockerfile
    assert "COPY biomni/llm_config.py" in dockerfile
    for module in (
        "__init__",
        "context_budget",
        "events",
        "executor_client",
        "failure_tracker",
        "orchestrator",
        "plan_approval",
        "runtime_factory",
        "runtime_client",
    ):
        assert f"COPY biomni/agent/{module}.py" in dockerfile
    assert "EXPOSE 8002" in dockerfile
    assert "services.fusion_api.app.main:app" in dockerfile
    assert '"--port", "8002"' in dockerfile


def test_root_fusion_compose_defines_fusion_api_shadow_service():
    compose = _fusion_compose_path().read_text()

    assert "fusion-api:" in compose
    assert "container_name: biomni-fusion-api-shadow" in compose
    assert "dockerfile: docker/Dockerfile.fusion-api" in compose
    assert "local/biomni-fusion-api:latest" in compose
    assert "BIOMNI_RUNTIME_URL: http://biomni-runtime:8001" in compose
    assert "BIOMNI_RUNTIME_STREAM_TIMEOUT_SECONDS: 1200" in compose
    assert "BIOMNI_FUSION_RUNTIME_MAX_SECONDS: 1200" in compose
    assert '"127.0.0.1:8002:8002"' in compose
    assert "biomni-runtime:" in compose
    assert "depends_on:" in compose
