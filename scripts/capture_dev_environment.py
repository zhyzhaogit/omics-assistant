#!/usr/bin/env python3
"""Record running development image IDs and package versions, without credentials.

This operator-side command uses Docker locally. No Docker socket is exposed to
the runtime. It inspects only three fixed services and executes read-only probes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

SERVICES = {"biomni-runtime": "biomni_runtime", "executor": "executor", "executor-r-base": "executor_r_base"}
PYTHON = "/opt/conda/envs/biomni/bin/python"
PROBE = r"""
import importlib.metadata, json, pathlib, shutil, subprocess, sys
python = dict(sorted((dist.metadata['Name'], dist.version) for dist in importlib.metadata.distributions() if dist.metadata['Name']))
conda = {}
for file in sorted(pathlib.Path(sys.prefix, 'conda-meta').glob('*.json')):
    record = json.loads(file.read_text())
    conda[record['name']] = {'version': record['version'], 'build': record.get('build')}
r = None
if shutil.which('Rscript'):
    code = r'cat(as.character(getRversion()), "\n"); p <- installed.packages(); write.table(p[,c("Package","Version")], row.names=FALSE, col.names=FALSE, quote=FALSE, sep="\t")'
    try:
        result = subprocess.run(['Rscript', '--vanilla', '-e', code], capture_output=True, text=True, timeout=60)
        lines = result.stdout.splitlines()
        if result.returncode == 0 and lines:
            r = {'status': 'reported', 'version': lines[0].strip(), 'packages': dict(line.split('\t', 1) for line in lines[1:] if '\t' in line)}
        else:
            r = {'status': 'probe_failed', 'exit_code': result.returncode}
    except (OSError, subprocess.TimeoutExpired):
        r = {'status': 'probe_failed'}
print(json.dumps({'python_version': sys.version.split()[0], 'packages': {'python': python, 'conda': conda, 'r': r}}, sort_keys=True))
"""


def command(args: list[str]) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=120).stdout.strip()


def capture(compose_file: Path, project_name: str | None = None) -> dict:
    compose = ["docker", "compose", "-f", str(compose_file)]
    if project_name:
        compose.extend(["-p", project_name])
    services = {}
    for service, key in SERVICES.items():
        ids = command([*compose, "ps", "-q", service]).splitlines()
        if len(ids) != 1 or not ids[0]:
            raise ValueError(f"Expected exactly one running {service} container")
        identity = json.loads(command(["docker", "inspect", "--format", "{{json .Image}}", ids[0]]))
        if not isinstance(identity, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", identity):
            raise ValueError(f"Missing resolved image ID: {service}")
        image_name = json.loads(command(["docker", "inspect", "--format", "{{json .Config.Image}}", ids[0]]))
        inventory = json.loads(
            command(["docker", "exec", "-e", "PYTHONDONTWRITEBYTECODE=1", ids[0], PYTHON, "-c", PROBE])
        )
        packages = inventory["packages"]
        services[key] = {
            "image": image_name,
            "digest": identity,
            "identity_kind": "image_id",
            "python": inventory["python_version"],
            "packages": packages,
            "packages_sha256": hashlib.sha256(
                json.dumps(packages, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
        }
        r = packages.get("r")
        if isinstance(r, dict) and r.get("status") == "reported":
            services[key]["r"] = r["version"]
    return {"schema_version": 1, "captured_at": datetime.now(UTC).isoformat(), "services": services}


def write_inventory(path: Path, inventory: dict) -> None:
    if path.is_symlink():
        raise ValueError("Inventory destination must not be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, staging = tempfile.mkstemp(prefix=".environment-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(inventory, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(staging, path)
    finally:
        Path(staging).unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose-file", type=Path, default=Path("deploy/compose.dev.yml"))
    parser.add_argument("--project-name")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        inventory = capture(args.compose_file, args.project_name)
        write_inventory(args.output, inventory)
    except (OSError, ValueError, subprocess.SubprocessError):
        # Do not print subprocess output: Docker errors may include private paths.
        parser.exit(1, "Environment capture failed; check the selected running development stack.\n")
    print(f"Recorded image IDs and package inventories for {len(inventory['services'])} services.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
