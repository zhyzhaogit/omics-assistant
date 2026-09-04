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


def test_runtime_dockerfile_copies_agent_modules_imported_by_runtime_adapter():
    dockerfile = Path("docker/Dockerfile.runtime").read_text()

    assert "COPY biomni/llm.py" in dockerfile
    assert "COPY biomni/llm_config.py" in dockerfile

    for module in (
        "a1",
        "conversation_report",
        "events",
        "execution_blocks",
        "execution_observation",
        "execution_runner",
        "executor_client",
        "failure_tracker",
        "gradio_rendering",
        "plan_tools",
        "prompt_resources",
        "response_parser",
        "retrieval_policy",
        "retrieval_resources",
        "runtime_adapter",
        "runtime_factory",
        "runtime_client",
    ):
        assert f"COPY biomni/agent/{module}.py" in dockerfile


def test_fusion_api_dockerfile_copies_agent_modules_imported_by_runtime_adapter():
    dockerfile = Path("docker/Dockerfile.fusion-api").read_text()

    for module in (
        "events",
        "execution_blocks",
        "execution_runner",
        "executor_client",
        "failure_tracker",
        "gradio_rendering",
        "plan_tools",
        "prompt_resources",
        "response_parser",
        "retrieval_policy",
        "retrieval_resources",
        "runtime_adapter",
        "runtime_factory",
        "runtime_client",
    ):
        assert f"COPY biomni/agent/{module}.py" in dockerfile
