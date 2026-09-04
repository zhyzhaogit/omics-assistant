from pathlib import Path


def _fusion_compose_path() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "docker-compose.fusion.yml"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("docker-compose.fusion.yml")


def test_executor_dockerfile_exposes_executor_service_on_8010():
    dockerfile = Path("docker/Dockerfile.executor").read_text()

    assert "FROM local/biomni-dev:latest" in dockerfile
    assert "COPY services /opt/biomni-src/services" in dockerfile
    assert "EXPOSE 8010" in dockerfile
    assert "services.executor.app.main:app" in dockerfile
    assert '"--port", "8010"' in dockerfile


def test_root_fusion_compose_defines_executor_shadow_service_and_runtime_env():
    compose = _fusion_compose_path().read_text()

    assert "executor:" in compose
    assert "container_name: biomni-executor-shadow" in compose
    assert "dockerfile: docker/Dockerfile.executor" in compose
    assert "local/biomni-executor:latest" in compose
    assert "BIOMNI_WORKSPACE_ROOT: /app/workspace" in compose
    assert '"127.0.0.1:8010:8010"' in compose
    assert "BIOMNI_EXECUTOR_URL: http://executor:8010" in compose
    assert "BIOMNI_EXECUTOR_TIMEOUT_SECONDS: 60" in compose


def test_r_base_executor_dockerfile_is_standalone_runner_image():
    dockerfile = Path("docker/Dockerfile.executor-r-base").read_text()

    assert "FROM local/biomni-dev:latest" in dockerfile
    assert "DEBIAN_FRONTEND=noninteractive" in dockerfile
    assert "TZ=Etc/UTC" in dockerfile
    assert "apt-get" in dockerfile
    assert "r-base-core" in dockerfile
    assert "BIOMNI_EXECUTOR_PROFILE_ID=r-base" in dockerfile
    assert "EXPOSE 8011" in dockerfile
    assert '"--port", "8011"' in dockerfile


def test_root_fusion_compose_defines_r_base_executor_runner():
    compose = _fusion_compose_path().read_text()

    assert "executor-r-base:" in compose
    assert "container_name: biomni-executor-r-base-shadow" in compose
    assert "dockerfile: docker/Dockerfile.executor-r-base" in compose
    assert "local/biomni-executor-r-base:latest" in compose
    assert '"127.0.0.1:8011:8011"' in compose
    assert "BIOMNI_EXECUTOR_PROFILE_R_BASE_URL: http://executor-r-base:8011" in compose
    assert "executor-r-base:" in compose and "condition: service_healthy" in compose
