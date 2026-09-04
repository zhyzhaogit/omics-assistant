from pathlib import Path

from services.fusion_api.app.docker_space_audit import (
    DockerContainer,
    DockerImage,
    DockerSpaceAudit,
    classify_cleanup_candidates,
)


def test_docker_space_audit_classifies_safe_cache_and_unused_candidates_without_running_images():
    audit = classify_cleanup_candidates(
        images=[
            DockerImage(repository="local/biomni-runtime", tag="latest", image_id="runtime", size="18.8GB"),
            DockerImage(repository="cbioportal/biomni", tag="latest", image_id="old-biomni", size="18.7GB"),
            DockerImage(repository="lobehub/lobehub", tag="latest", image_id="lobe", size="1.99GB"),
        ],
        containers=[
            DockerContainer(name="biomni-runtime-shadow", image="local/biomni-runtime:latest", status="Up 7 hours"),
            DockerContainer(name="lobehub", image="lobehub/lobehub:latest", status="Exited (137) 3 days ago"),
        ],
        build_cache_reclaimable="7.8GB",
    )

    assert audit.build_cache_reclaimable == "7.8GB"
    assert audit.keep_images == ["local/biomni-runtime:latest"]
    assert audit.stopped_containers == ["lobehub"]
    assert audit.unused_images == ["cbioportal/biomni:latest"]
    assert "local/biomni-runtime:latest" not in audit.unused_images
    assert audit.safe_first_commands == ["docker builder prune -af", "docker image prune -f"]
    assert "docker volume prune" not in "\n".join(audit.safe_first_commands)


def test_docker_space_audit_renders_confirmation_required_report():
    audit = DockerSpaceAudit(
        build_cache_reclaimable="7.8GB",
        keep_images=["local/biomni-runtime:latest"],
        stopped_containers=["lobehub"],
        unused_images=["cbioportal/biomni:latest"],
        safe_first_commands=["docker builder prune -af", "docker image prune -f"],
    )

    report = audit.to_markdown()

    assert "No deletion has been performed" in report
    assert "Requires confirmation" in report
    assert "local/biomni-runtime:latest" in report
    assert "cbioportal/biomni:latest" in report
    assert "docker builder prune -af" in report


def test_shadow_runbook_documents_non_destructive_docker_audit_command():
    runbook = Path('docs/fusion-shadow-runbook.md').read_text(encoding='utf-8')

    assert 'python3 -m services.fusion_api.app.docker_space_audit' in runbook
    assert 'No deletion has been performed' in runbook
    assert 'Requires confirmation' in runbook
