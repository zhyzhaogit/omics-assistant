"""The development images must not borrow another interpreter's stdlib."""

from pathlib import Path

import pytest
import yaml


@pytest.mark.parametrize("service", ["executor", "executor-r-base", "biomni-runtime"])
def test_dev_execution_images_build_repaired_layers_without_host_stdlib(service):
    compose = yaml.safe_load(Path("deploy/compose.dev.yml").read_text())
    config = compose["services"][service]
    parent = "runtime" if service == "biomni-runtime" else service
    assert config["image"] == f"local/biomni-{parent}:stdlib-py31113-v1"
    assert config["build"] == {
        "context": "..",
        "dockerfile": "docker/Dockerfile.python-stdlib",
        "args": {"BASE_IMAGE": f"local/biomni-{parent}:latest"},
    }
    assert config["restart"] == "no"
    assert config["pull_policy"] == "never"
    assert all("unittest" not in str(volume) for volume in config["volumes"])
    assert all(
        not volume.get("source", "").startswith("/usr/lib/python")
        for volume in config["volumes"]
        if isinstance(volume, dict)
    )
    data = next(volume for volume in config["volumes"] if isinstance(volume, dict) and volume["target"] == "/app/data")
    assert data["read_only"] is True
    assert "BIOMNI_KNOW_HOW_DIR" not in config["environment"]
    for source, target in (
        ("../omics_assistant", "/opt/biomni-next/omics_assistant"),
        ("../services", "/opt/biomni-next/services"),
    ):
        assert {"type": "bind", "source": source, "target": target, "read_only": True} in config["volumes"]
    assert {"type": "bind", "source": "../.runtime/workspace", "target": "/app/workspace"} in config["volumes"]


def test_stdlib_repair_keeps_fusion_assets_and_legacy_image_tags_separate():
    compose = yaml.safe_load(Path("deploy/compose.dev.yml").read_text())
    config = compose["services"]["fusion-api"]
    assert config["image"] == "local/biomni-fusion-api:latest"
    assert {
        "type": "bind",
        "source": "../services/fusion_web/dist",
        "target": "/opt/biomni-src/services/fusion_web/dist",
        "read_only": True,
    } in config["volumes"]
    legacy = Path("docker-compose.fusion.yml").read_text()
    assert "stdlib-py31113-v1" not in legacy


def test_stdlib_recipe_reinstalls_the_exact_existing_python_without_dependency_updates():
    recipe = Path("docker/Dockerfile.python-stdlib").read_text()
    assert "ARG BASE_IMAGE" in recipe
    assert "FROM ${BASE_IMAGE}" in recipe
    assert "python-3.11.13-h9e4cc4f_0_cpython.conda" in recipe
    assert "9979a7d4621049388892489267139f1aa629b10c26601ba5dce96afc2b1551d4" in recipe
    assert recipe.index("sha256sum -c") < recipe.index("conda install")
    assert "--offline --no-deps --force-reinstall" in recipe
    assert "--prefix /opt/conda/envs/biomni" in recipe
    assert "conda-meta/python-3.11.13-h9e4cc4f_0_cpython.json" in recipe
    assert "unittest.mock" in recipe
    assert "statsmodels.api" in recipe
    assert "pydeseq2.dds" in recipe
    assert "/usr/lib/python" not in recipe


@pytest.mark.parametrize("service", ["executor", "executor-r-base", "biomni-runtime", "fusion-api"])
@pytest.mark.parametrize("compose_file", ["deploy/compose.dev.yml", "docker-compose.fusion.yml"])
def test_dev_services_disable_process_memory_dumps(service, compose_file):
    compose = yaml.safe_load(Path(compose_file).read_text())
    assert compose["services"][service]["ulimits"]["core"] == {"soft": 0, "hard": 0}
