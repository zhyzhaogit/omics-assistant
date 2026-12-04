"""Small-scale Fault Injection Benchmark suite for unified Runner and DockerRunner.

Verifies:
1. Normal execution and provenance recording
2. Timeout fault injection and termination
3. OOM fault injection and container exit code 137 detection
4. Input corruption / read-only filesystem constraint
5. Tool failure and runner recovery path
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from biomni.runner import DockerRunner, JobSpec, LocalRunner, get_runner


@pytest.fixture
def docker_runner():
    runner = DockerRunner(default_image="local/biomni-executor:latest")
    if not runner.is_available():
        pytest.skip("Docker is not available in test environment")
    if not runner._get_image_id(runner.default_image):
        pytest.skip(f"Docker image {runner.default_image} is not present locally")
    return runner


@pytest.fixture
def local_runner():
    return LocalRunner()


def test_unified_runner_pluggability():
    """Verify runner registry provides expected backends and unified interface."""
    docker_r = get_runner("docker")
    local_r = get_runner("local")
    assert docker_r.backend_name == "docker"
    assert local_r.backend_name == "local"
    assert docker_r.is_available() is True
    assert local_r.is_available() is True


def test_docker_runner_normal_execution(docker_runner):
    """Verify normal Python script execution in Docker container with provenance."""
    spec = JobSpec(
        code="import math; print(f'PI={math.pi:.4f}')",
        language="python",
        timeout_seconds=30,
    )
    result = docker_runner.run(spec)
    assert result.success is True
    assert result.exit_code == 0
    assert "PI=3.1416" in result.stdout
    assert result.timed_out is False
    assert result.oom_killed is False
    assert result.provenance is not None
    assert result.provenance.runner_backend == "docker"
    assert result.provenance.exit_code == 0
    assert result.duration_seconds > 0


def test_fault_injection_timeout(docker_runner):
    """Fault injection: Script hangs/exceeds timeout_seconds.

    Verifies container is forcibly killed, timed_out=True, error_type='timeout'.
    """
    spec = JobSpec(
        code="import time; time.sleep(10)",
        language="python",
        timeout_seconds=2,
    )
    result = docker_runner.run(spec)
    assert result.success is False
    assert result.timed_out is True
    assert result.error_type == "timeout"
    assert "timeout" in (result.error_message or "").lower()


def test_fault_injection_oom(docker_runner):
    """Fault injection: Python script allocates memory exceeding container quota.

    Verifies kernel OOM / exit code 137 is caught, oom_killed=True, error_type='oom'.
    """
    # Allocate 100MB in a 32MB constrained container
    oom_code = """
import sys
# Allocate chunks until OOM occurs
chunks = []
for _ in range(500):
    chunks.append(b'X' * (1024 * 1024 * 2)) # 2MB per chunk
"""
    spec = JobSpec(
        code=oom_code,
        language="python",
        memory_limit="32m",
        timeout_seconds=20,
    )
    result = docker_runner.run(spec)
    assert result.success is False
    assert result.oom_killed is True
    assert result.error_type == "oom"


def test_fault_injection_readonly_input_violation(docker_runner):
    """Fault injection: Container attempts to write to a read-only input mount.

    Verifies input data integrity is strictly guarded by read-only mount (:ro).
    """
    with tempfile.TemporaryDirectory() as temp_input_dir:
        input_dir = Path(temp_input_dir)
        data_file = input_dir / "counts.tsv"
        data_file.write_text("gene\tsample1\nsample2\n", encoding="utf-8")

        # Container attempts to tamper with read-only input
        tamper_code = """
try:
    with open('/input_data/counts.tsv', 'w') as f:
        f.write('corrupted')
    print('TAMPER_SUCCEEDED')
except OSError as e:
    import sys
    sys.stderr.write(f'Read-only error: {e}\\n')
    sys.exit(30)
"""
        spec = JobSpec(
            code=tamper_code,
            language="python",
            input_mounts={str(input_dir): "/input_data"},
            timeout_seconds=15,
        )
        result = docker_runner.run(spec)
        assert result.success is False
        assert result.exit_code == 30
        assert "Read-only error" in result.stderr
        # Confirm host file was NOT modified
        assert "corrupted" not in data_file.read_text(encoding="utf-8")


def test_fault_injection_input_corrupted(docker_runner):
    """Fault injection: Script encounters malformed/corrupted data files.

    Verifies clean failure reporting with non-zero exit code and structured error.
    """
    with tempfile.TemporaryDirectory() as temp_dir:
        bad_file = Path(temp_dir) / "corrupted.csv"
        bad_file.write_text("not,a,valid\nmatrix\nwith,inconsistent,columns,and,garbage\n", encoding="utf-8")

        read_code = """
import pandas as pd
df = pd.read_csv('/workspace/corrupted.csv', sep=',')
# Inconsistent shape validation
if df.shape[1] < 5:
    raise ValueError(f'Corrupted matrix structure: only {df.shape[1]} columns detected')
"""
        spec = JobSpec(
            code=read_code,
            language="python",
            output_mounts={temp_dir: "/workspace"},
            workspace_dir="/workspace",
            timeout_seconds=15,
        )
        result = docker_runner.run(spec)
        assert result.success is False
        assert result.exit_code != 0
        assert result.error_type == "execution_error"
        assert "ParserError" in result.stderr or "Error tokenizing data" in result.stderr


def test_fault_injection_tool_failure_and_recovery(docker_runner):
    """Fault injection: A job fails with syntax/tool error, runner recovers on next job.

    Verifies that state isolation prevents container crash from corrupting the runner.
    """
    # 1. First job fails with syntax error / missing tool
    bad_spec = JobSpec(
        code="this is completely invalid python syntax !!",
        language="python",
        timeout_seconds=10,
    )
    bad_result = docker_runner.run(bad_spec)
    assert bad_result.success is False
    assert bad_result.exit_code != 0
    assert bad_result.error_type == "execution_error"

    # 2. Immediate subsequent job succeeds seamlessly (recovery path verified)
    good_spec = JobSpec(
        code="print('RECOVERED_SUCCESSFULLY')",
        language="python",
        timeout_seconds=15,
    )
    good_result = docker_runner.run(good_spec)
    assert good_result.success is True
    assert good_result.exit_code == 0
    assert "RECOVERED_SUCCESSFULLY" in good_result.stdout
