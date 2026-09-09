"""Docker-based containerized execution runner with resource limits and isolation."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from biomni.runner.base import Runner
from biomni.runner.models import ExecutionProvenance, JobResult, JobSpec


class DockerRunner(Runner):
    """Executes jobs in isolated Docker containers with strict resource controls."""

    def __init__(
        self,
        docker_binary: str = "docker",
        default_image: str = "local/biomni-executor:latest",
    ) -> None:
        self.docker_binary = docker_binary
        self.default_image = default_image

    @property
    def backend_name(self) -> str:
        return "docker"

    def is_available(self) -> bool:
        """Verify docker binary exists and docker daemon is reachable."""
        if not shutil.which(self.docker_binary):
            return False
        try:
            res = subprocess.run(
                [self.docker_binary, "info"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            return res.returncode == 0
        except Exception:
            return False

    def _inspect_container(self, container_name: str) -> dict[str, Any]:
        """Inspect container state (e.g. exit code, OOMKilled)."""
        try:
            res = subprocess.run(
                [self.docker_binary, "inspect", "--format", "{{json .State}}", container_name],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                import json
                return json.loads(res.stdout.strip())
        except Exception:
            pass
        return {}

    def _get_image_id(self, image_name: str) -> str | None:
        """Get the specific image ID/digest for reproducibility provenance."""
        try:
            res = subprocess.run(
                [self.docker_binary, "image", "inspect", "--format", "{{.Id}}", image_name],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                return res.stdout.strip()
        except Exception:
            pass
        return None

    def run(self, spec: JobSpec) -> JobResult:
        """Execute the JobSpec inside a dedicated container."""
        self.validate_spec(spec)
        container_name = f"biomni-{spec.job_id}"
        image = spec.image or self.default_image

        # Base docker arguments
        cmd = [self.docker_binary, "run", "--name", container_name]

        # Network isolation (default off for strict air-gap reproducibility)
        if not spec.network_enabled:
            cmd.extend(["--network", "none"])

        # Resource limits
        if spec.cpu_limit is not None:
            cmd.extend(["--cpus", str(spec.cpu_limit)])
        if spec.memory_limit is not None:
            cmd.extend(["--memory", spec.memory_limit])

        # User mapping (prevent files written from being root-owned on host)
        user_spec = spec.user
        if not user_spec and hasattr(os, "getuid"):
            user_spec = f"{os.getuid()}:{os.getgid()}"
        if user_spec:
            cmd.extend(["--user", user_spec])

        # Borrow host unittest stdlib if image is local/biomni-* and missing it
        if "biomni" in image:
            for host_unittest in ["/usr/lib/python3.12/unittest", "/usr/lib/python3.11/unittest"]:
                if Path(host_unittest).is_dir():
                    cmd.extend(["-v", f"{host_unittest}:/opt/conda/envs/biomni/lib/python3.11/site-packages/unittest:ro"])
                    break

        # Read-only input mounts
        for host_path, container_path in spec.input_mounts.items():
            abs_host = str(Path(host_path).resolve())
            cmd.extend(["-v", f"{abs_host}:{container_path}:ro"])

        # Writable output mounts
        for host_path, container_path in spec.output_mounts.items():
            abs_host = str(Path(host_path).resolve())
            Path(abs_host).mkdir(parents=True, exist_ok=True)
            cmd.extend(["-v", f"{abs_host}:{container_path}:rw"])

        # Working directory
        if spec.workspace_dir:
            cmd.extend(["-w", str(spec.workspace_dir)])

        # Environment variables
        for k, v in spec.env.items():
            cmd.extend(["-e", f"{k}={v}"])

        # Image
        cmd.append(image)

        # Command / Script execution
        if spec.command:
            cmd.extend(spec.command)
        else:
            if spec.language.lower() in ("python", "py"):
                # Check for python path in image
                py_cmd = "python3"
                if "executor" in image:
                    py_cmd = "/opt/conda/envs/biomni/bin/python"
                cmd.extend([py_cmd, "-c", spec.code])
            elif spec.language.lower() in ("r", "rscript"):
                cmd.extend(["Rscript", "-e", spec.code])
            elif spec.language.lower() in ("bash", "sh"):
                shell = "/bin/bash" if "alpine" not in image else "/bin/sh"
                cmd.extend([shell, "-c", spec.code])
            else:
                cmd.extend(["sh", "-c", spec.code])

        started_at = datetime.now(timezone.utc).isoformat()
        t0 = time.monotonic()
        timed_out = False
        oom_killed = False
        error_type = None
        error_message = None
        stdout = ""
        stderr = ""
        exit_code = -1

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                stdout, stderr = proc.communicate(timeout=spec.timeout_seconds)
                exit_code = proc.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                error_type = "timeout"
                error_message = f"Job exceeded timeout of {spec.timeout_seconds}s and was killed."
                # Force kill the container
                subprocess.run(
                    [self.docker_binary, "kill", container_name],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                try:
                    stdout, stderr = proc.communicate(timeout=5)
                except Exception:
                    proc.kill()
                exit_code = 124

            # Inspect state before removal
            state = self._inspect_container(container_name)
            if state.get("OOMKilled") is True:
                oom_killed = True
                error_type = "oom"
                error_message = f"Job was killed by OOM killer (memory limit: {spec.memory_limit})."
            elif exit_code == 137 and not timed_out:
                # Docker exit code 137 typically means SIGKILL or OOM
                oom_killed = True
                error_type = "oom"
                error_message = f"Job process received SIGKILL/OOM (memory limit: {spec.memory_limit})."
            elif exit_code != 0 and not timed_out:
                error_type = "execution_error"
                error_message = stderr.strip().splitlines()[-1] if stderr.strip() else f"Command exited with code {exit_code}"

        except Exception as exc:
            error_type = "runner_error"
            error_message = str(exc)
            exit_code = 1
        finally:
            # Clean up container
            subprocess.run(
                [self.docker_binary, "rm", "-f", container_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )

        duration = round(time.monotonic() - t0, 3)
        finished_at = datetime.now(timezone.utc).isoformat()
        image_id = self._get_image_id(image)

        provenance = ExecutionProvenance(
            runner_backend=self.backend_name,
            image=image,
            image_id=image_id,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=duration,
            exit_code=exit_code,
            host_info={"network_isolated": not spec.network_enabled},
        )

        return JobResult(
            job_id=spec.job_id,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            oom_killed=oom_killed,
            duration_seconds=duration,
            provenance=provenance,
            error_type=error_type,
            error_message=error_message,
        )
