"""Release images use one service entry point and a bounded application tree."""

from pathlib import Path

import pytest


@pytest.mark.parametrize("role", ["runtime", "fusion-api", "executor", "executor-r-base"])
def test_shadow_images_load_current_source_without_reinstalling_the_legacy_project(role):
    recipe = Path(f"docker/Dockerfile.{role}").read_text()
    assert "COPY omics_assistant /opt/biomni-src/omics_assistant" in recipe
    assert "PYTHONPATH=/opt/biomni-src" in recipe
    assert "pip install" not in recipe
    assert "COPY biomni" not in recipe


@pytest.mark.parametrize(
    ("role", "service"),
    [
        ("runtime", "agent_runtime"),
        ("fusion-api", "fusion_api"),
        ("executor", "executor"),
        ("executor-r-base", "executor"),
        ("executor-r-omics", "executor"),
        ("egress-proxy", "egress_proxy"),
    ],
)
def test_standalone_service_has_a_bounded_build_context(role, service):
    recipe = Path(f"docker/standalone/Dockerfile.{role}").read_text()
    runtime_layer = recipe.rsplit("FROM ", 1)[-1]
    assert f"COPY services/{service} ./services/{service}" in runtime_layer
    assert f"services.{service}.app" in runtime_layer
    assert "COPY LICENSE NOTICE" in runtime_layer
    assert "COPY services " not in runtime_layer
    assert "COPY biomni" not in recipe
    for other in {"agent_runtime", "fusion_api", "executor", "egress_proxy"} - {service}:
        assert f"COPY services/{other} " not in runtime_layer
    if service == "executor":
        assert "omics_assistant/version.py" in runtime_layer
        assert "COPY omics_assistant " not in runtime_layer
        if role == "executor":
            assert "omics_assistant/data_access" in runtime_layer
            assert "services/chem_mcp.py" in runtime_layer
    elif service != "egress_proxy":
        assert "COPY omics_assistant " in runtime_layer
        assert "services/skill_catalog.py" in runtime_layer
