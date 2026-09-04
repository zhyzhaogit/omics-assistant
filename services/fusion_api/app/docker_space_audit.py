from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class DockerImage:
    repository: str
    tag: str
    image_id: str
    size: str

    @property
    def ref(self) -> str:
        return f"{self.repository}:{self.tag}"


@dataclass(frozen=True, slots=True)
class DockerContainer:
    name: str
    image: str
    status: str

    @property
    def running(self) -> bool:
        return self.status.startswith("Up ")


@dataclass(frozen=True, slots=True)
class DockerSpaceAudit:
    build_cache_reclaimable: str
    keep_images: list[str]
    stopped_containers: list[str]
    unused_images: list[str]
    safe_first_commands: list[str]

    def to_markdown(self) -> str:
        lines = [
            "# Docker space audit",
            "",
            "No deletion has been performed. Requires confirmation before removing containers or images.",
            "",
            f"- Build cache reclaimable: `{self.build_cache_reclaimable}`",
            "",
            "## Keep because currently running",
            *[f"- `{image}`" for image in self.keep_images],
            "",
            "## Stopped containers that may be removable after confirmation",
            *[f"- `{container}`" for container in self.stopped_containers],
            "",
            "## Unused images that may be removable after confirmation",
            *[f"- `{image}`" for image in self.unused_images],
            "",
            "## Safe first commands",
            *[f"- `{command}`" for command in self.safe_first_commands],
        ]
        return "\n".join(lines).rstrip() + "\n"


def classify_cleanup_candidates(
    *,
    images: list[DockerImage],
    containers: list[DockerContainer],
    build_cache_reclaimable: str,
) -> DockerSpaceAudit:
    running_images = {container.image for container in containers if container.running}
    all_container_images = {container.image for container in containers}
    keep_images = sorted(running_images)
    stopped_containers = sorted(container.name for container in containers if not container.running)
    unused_images = sorted(image.ref for image in images if image.ref not in all_container_images)
    return DockerSpaceAudit(
        build_cache_reclaimable=build_cache_reclaimable,
        keep_images=keep_images,
        stopped_containers=stopped_containers,
        unused_images=unused_images,
        safe_first_commands=["docker builder prune -af", "docker image prune -f"],
    )


def collect_docker_space_audit() -> DockerSpaceAudit:
    return classify_cleanup_candidates(
        images=_collect_images(),
        containers=_collect_containers(),
        build_cache_reclaimable=_collect_build_cache_reclaimable(),
    )


def _collect_images() -> list[DockerImage]:
    output = _docker(["images", "--format", "{{json .}}"])
    images: list[DockerImage] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        images.append(
            DockerImage(
                repository=str(record.get("Repository", "")),
                tag=str(record.get("Tag", "")),
                image_id=str(record.get("ID", "")),
                size=str(record.get("Size", "")),
            )
        )
    return images


def _collect_containers() -> list[DockerContainer]:
    output = _docker(["ps", "-a", "--format", "{{json .}}"])
    containers: list[DockerContainer] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        containers.append(
            DockerContainer(
                name=str(record.get("Names", "")),
                image=str(record.get("Image", "")),
                status=str(record.get("Status", "")),
            )
        )
    return containers


def _collect_build_cache_reclaimable() -> str:
    output = _docker(["system", "df", "--format", "{{json .}}"])
    for line in output.splitlines():
        if not line.strip():
            continue
        record: dict[str, Any] = json.loads(line)
        if record.get("Type") == "Build Cache":
            return str(record.get("Reclaimable", "unknown"))
    return "unknown"


def _docker(args: list[str]) -> str:
    return subprocess.check_output(["docker", *args], text=True, stderr=subprocess.STDOUT)


def main() -> int:
    parser = argparse.ArgumentParser(description="Print a non-destructive Docker space cleanup audit.")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown.")
    args = parser.parse_args()
    audit = collect_docker_space_audit()
    if args.json:
        print(json.dumps(audit.__dict__, indent=2))
    else:
        print(audit.to_markdown(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
