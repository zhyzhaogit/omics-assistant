"""Local subprocess-based execution runner implementing the unified Runner interface."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Any

from biomni.runner.base import Runner
from biomni.runner.models import ExecutionProvenance, JobResult, JobSpec


class LocalRunner(Runner):
    """Executes jobs locally via subprocess using host runtime."""

    @property
    def backend_name(self) -> str:
        return "local"

    def is_available(self) -> bool:
        return True

    def run(self, spec: JobSpec) -> JobResult:
        self.validate_spec(spec)
        started_at = datetime.now(timezone.utc).isoformat()
        t0 = time.monotonic()

        env = dict(os.environ)
        env.update(spec.env)

        if spec.command:
            cmd = spec.command
        elif spec.language.lower() in ("python", "py"):
            cmd = [sys.executable, "-c", spec.code]
        elif spec.language.lower() in ("bash", "sh"):
            cmd = ["/bin/bash", "-c", spec.code]
        else:
            cmd = ["sh", "-c", spec.code]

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
                cwd=str(spec.workspace_dir) if spec.workspace_dir else None,
                env=env,
                text=True,
            )
            try:
                stdout, stderr = proc.communicate(timeout=spec.timeout_seconds)
                exit_code = proc.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                error_type = "timeout"
                error_message = f"Job exceeded timeout of {spec.timeout_seconds}s"
                proc.kill()
                stdout, stderr = proc.communicate()
                exit_code = 124

            if exit_code != 0 and not timed_out:
                error_type = "execution_error"
                error_message = stderr.strip().splitlines()[-1] if stderr.strip() else f"Process exited with code {exit_code}"

        except Exception as exc:
            error_type = "runner_error"
            error_message = str(exc)
            exit_code = 1

        duration = round(time.monotonic() - t0, 3)
        finished_at = datetime.now(timezone.utc).isoformat()

        provenance = ExecutionProvenance(
            runner_backend=self.backend_name,
            image=None,
            image_id=None,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=duration,
            exit_code=exit_code,
            host_info={"python_executable": sys.executable},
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
