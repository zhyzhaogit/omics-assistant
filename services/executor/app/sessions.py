"""Session-scoped persistent Python execution for the executor service.

Model code iterates across multiple <execute> rounds (load data, transform,
plot) and expects variables to survive between rounds. Subprocess execution
is stateless, so python code carrying a ``session_key`` executes in-process
inside a per-session namespace — the same pattern as the runtime's legacy
persistent REPL, but inside the executor service, which holds no credentials.

The chdir around each execution is process-global; concurrent sessions may
interleave it. Acceptable for the single-operator development stack; the
subprocess-per-session sandbox is the production-grade follow-up.
"""

from __future__ import annotations

import io
import os
import sys
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

os.environ.setdefault("MPLBACKEND", "Agg")

MAX_SESSIONS = 32


class _Session:
    def __init__(self) -> None:
        self.namespace: dict[str, Any] = {"__name__": "__biomni_session__"}
        self.lock = threading.Lock()


_sessions: "OrderedDict[str, _Session]" = OrderedDict()
_registry_lock = threading.Lock()


def _acquire(session_key: str) -> _Session:
    with _registry_lock:
        session = _sessions.get(session_key)
        if session is None:
            session = _Session()
            if len(_sessions) >= MAX_SESSIONS:
                _sessions.popitem(last=False)
            _sessions[session_key] = session
        else:
            _sessions.move_to_end(session_key)
        return session


def execute_in_session(
    session_key: str,
    code: str,
    workspace: Path,
    timeout_seconds: int,
    output_limit: int,
    truncate,
) -> dict[str, Any]:
    """Execute ``code`` in the session's persistent namespace.

    ``truncate`` is the host module's output truncation helper. Returns fields
    matching ``ExecuteResponse``.
    """

    session = _acquire(session_key)
    with session.lock:
        previous_cwd = os.getcwd()
        os.chdir(workspace)
        buffer = io.StringIO()
        outcome: dict[str, Any] = {}

        def run() -> None:
            try:
                try:
                    exec(code, session.namespace)  # noqa: S102 - this service exists to run model code
                    outcome["exit_code"] = 0
                except Exception as exc:  # noqa: BLE001 - report the error to the model
                    outcome["exit_code"] = 1
                    outcome["stderr_extra"] = f"{type(exc).__name__}: {exc}"
            finally:
                outcome["stdout"] = buffer.getvalue()
                sys.stdout = sys.__stdout__

        saved_stdout = sys.stdout
        sys.stdout = buffer
        worker = threading.Thread(target=run, daemon=True)
        try:
            worker.start()
            worker.join(timeout_seconds)
            timed_out = worker.is_alive()
        finally:
            sys.stdout = saved_stdout
            os.chdir(previous_cwd)

        if timed_out:
            stdout = outcome.get("stdout", "")
            stderr = f"Execution timed out after {timeout_seconds} second(s)."
            stdout, stdout_truncated = truncate(stdout, output_limit)
            stderr, stderr_truncated = truncate(stderr, output_limit)
            return {
                "language": "python",
                "profile_id": "python-general",
                "stdout": stdout,
                "stderr": stderr,
                "exit_code": -1,
                "timed_out": True,
                "stdout_truncated": stdout_truncated,
                "stderr_truncated": stderr_truncated,
            }

        stdout = outcome.get("stdout", "")
        stderr = outcome.get("stderr_extra", "")
        if stderr and not stderr.endswith("\n"):
            stderr += "\n"
        stdout, stdout_truncated = truncate(stdout, output_limit)
        stderr, stderr_truncated = truncate(stderr, output_limit)
        return {
            "language": "python",
            "profile_id": "python-general",
            "stdout": stdout,
            "stderr": stderr,
            "exit_code": outcome.get("exit_code", 1),
            "timed_out": False,
            "stdout_truncated": stdout_truncated,
            "stderr_truncated": stderr_truncated,
        }
