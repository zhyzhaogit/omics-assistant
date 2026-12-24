from pathlib import Path


def test_shadow_dockerfiles_install_biomni_without_network_build_isolation():
    for path in (
        Path("docker/Dockerfile.runtime"),
        Path("docker/Dockerfile.fusion-api"),
        Path("docker/Dockerfile.executor"),
        Path("docker/Dockerfile.executor-r-base"),
    ):
        dockerfile = path.read_text()
        assert "pip install --no-build-isolation -e /opt/biomni-src" in dockerfile, path


def test_runtime_dockerfile_copies_native_runtime_agent_modules():
    dockerfile = Path("docker/Dockerfile.runtime").read_text()

    assert "COPY biomni/llm.py" in dockerfile
    assert "COPY biomni/llm_config.py" in dockerfile
    assert "COPY biomni/model_profiles.py" in dockerfile

    for module in (
        "__init__",
        "context_budget",
        "events",
        "executor_client",
        "failure_tracker",
        "plan_approval",
        "runtime_factory",
        "runtime_client",
    ):
        assert f"COPY biomni/agent/{module}.py" in dockerfile

    for removed in (
        "a1",
        "gradio_rendering",
        "plan_tools",
        "response_parser",
        "retrieval_resources",
        "runtime_adapter",
    ):
        assert f"COPY biomni/agent/{removed}.py" not in dockerfile


def test_fusion_api_dockerfile_copies_shared_agent_modules():
    dockerfile = Path("docker/Dockerfile.fusion-api").read_text()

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

    for removed in (
        "a1",
        "gradio_rendering",
        "plan_tools",
        "response_parser",
        "retrieval_resources",
        "runtime_adapter",
    ):
        assert f"COPY biomni/agent/{removed}.py" not in dockerfile
