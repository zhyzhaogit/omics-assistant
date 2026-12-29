import pytest

from omics_assistant.agent.executor_client import ExecutorClient


def test_executor_client_cancel_run_returns_downstream_confirmation():
    calls = []

    def transport(method, url, *, json=None):
        calls.append((method, url, json))
        return {
            "run_id": "run-1",
            "accepted": True,
            "terminated": True,
            "cancelled": True,
            "namespace_reset": True,
        }

    client = ExecutorClient("http://executor:8010", transport=transport)
    assert client.cancel_run("run-1") == {
        "accepted": True,
        "terminated": True,
        "namespace_reset": True,
    }
    assert calls == [("POST", "http://executor:8010/runs/run-1/cancel", {})]


def test_executor_client_posts_execute_request_and_returns_result():
    calls = []

    def transport(method, url, *, json=None):
        calls.append((method, url, json))
        return {"language": "python", "stdout": "4\n", "stderr": "", "exit_code": 0, "timed_out": False}

    client = ExecutorClient("http://executor:8010", transport=transport)

    result = client.execute(language="python", code="print(2+2)", workspace_path="/work/sess", timeout_seconds=5)

    assert calls == [
        (
            "POST",
            "http://executor:8010/execute",
            {"language": "python", "code": "print(2+2)", "workspace_path": "/work/sess", "timeout_seconds": 5},
        )
    ]
    assert result.language == "python"
    assert result.stdout == "4\n"
    assert result.stderr == ""
    assert result.exit_code == 0
    assert result.timed_out is False
    assert result.ok is True


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ({"exit_code": 0, "ok": False}, False),
        ({"exit_code": 0, "ok": True}, True),
        ({"exit_code": 1, "ok": True}, False),
        ({"exit_code": 0, "timed_out": True, "ok": True}, False),
        ({"exit_code": 0, "cancelled": True, "ok": True}, False),
        ({"exit_code": 1}, False),
        ({"exit_code": 0, "timed_out": True}, False),
        ({"exit_code": 0, "cancelled": True}, False),
    ],
)
def test_execute_requires_consistent_success(response, expected):
    client = ExecutorClient("http://executor.invalid", transport=lambda *args, **kwargs: response)
    result = client.execute(language="python", code="pass", workspace_path="/work", timeout_seconds=5)
    assert result.ok is expected
    assert result.reported_ok is response.get("ok")
    assert result.exit_code == response["exit_code"]


@pytest.mark.parametrize("ok", [None, 0, 1, "false"])
def test_execute_rejects_non_boolean_ok(ok):
    client = ExecutorClient("http://executor.invalid", transport=lambda *args, **kwargs: {"exit_code": 0, "ok": ok})
    with pytest.raises(ValueError, match="Invalid ok"):
        client.execute(language="python", code="pass", workspace_path="/work", timeout_seconds=5)


@pytest.mark.parametrize("field", ["run_id", "session_id"])
@pytest.mark.parametrize("nested", [False, True])
def test_execute_rejects_conflicting_identity(field, nested):
    identity = {"run_id": "run-1", "session_id": "sess-1"}
    response = {"exit_code": 0, **identity, "metadata": identity}
    target = response["metadata"] if nested else response
    target[field] = "other"
    client = ExecutorClient("http://executor.invalid", transport=lambda *args, **kwargs: response)
    with pytest.raises(ValueError, match=field):
        client.execute(
            language="python",
            code="pass",
            workspace_path="/work",
            timeout_seconds=5,
            run_id="run-1",
            session_key="sess-1",
        )


def test_executor_client_exposes_output_truncation_flags():
    def transport(method, url, *, json=None):
        return {
            "language": "python",
            "stdout": "x\n[truncated]\n",
            "stderr": "",
            "exit_code": 0,
            "timed_out": False,
            "stdout_truncated": True,
            "stderr_truncated": False,
        }

    client = ExecutorClient("http://executor:8010", transport=transport)

    result = client.execute(language="python", code="print('x')", workspace_path="/work/sess", timeout_seconds=5)

    assert result.stdout_truncated is True
    assert result.stderr_truncated is False


def test_executor_client_lists_language_environments():
    calls = []

    def transport(method, url, *, json=None):
        calls.append((method, url, json))
        return {
            "languages": [
                {"id": "python", "available": True, "command": "/usr/bin/python"},
                {"id": "bash", "available": True, "command": "/bin/bash"},
                {"id": "r", "available": False, "command": None},
            ],
            "max_output_bytes": 1000,
        }

    client = ExecutorClient("http://executor:8010", transport=transport)

    environments = client.list_environments()

    assert calls == [("GET", "http://executor:8010/environments", None)]
    assert environments["max_output_bytes"] == 1000
    assert environments["languages"][0]["id"] == "python"
    assert environments["languages"][2]["available"] is False


def test_executor_client_sends_profile_id_and_returns_profile_result():
    calls = []

    def transport(method, url, *, json=None):
        calls.append((method, url, json))
        return {
            "language": "r",
            "profile_id": "r-base",
            "stdout": "3.14\n",
            "stderr": "",
            "exit_code": 0,
            "timed_out": False,
        }

    client = ExecutorClient("http://executor:8010", transport=transport)

    result = client.execute(
        language="r",
        profile_id="r-base",
        code="print(pi)",
        workspace_path="sess-r",
        timeout_seconds=5,
    )

    assert calls == [
        (
            "POST",
            "http://executor:8010/execute",
            {
                "language": "r",
                "profile_id": "r-base",
                "code": "print(pi)",
                "workspace_path": "sess-r",
                "timeout_seconds": 5,
            },
        )
    ]
    assert result.profile_id == "r-base"
    assert result.stdout == "3.14\n"


def test_executor_client_lists_execution_profiles():
    calls = []

    def transport(method, url, *, json=None):
        calls.append((method, url, json))
        return {
            "profiles": [
                {"id": "python-general", "language": "python", "available": True},
                {"id": "r-base", "language": "r", "available": False, "reason": "Rscript not found"},
            ],
            "max_output_bytes": 1000,
        }

    client = ExecutorClient("http://executor:8010", transport=transport)

    profiles = client.list_profiles()

    assert calls == [("GET", "http://executor:8010/profiles", None)]
    assert profiles["profiles"][0]["id"] == "python-general"
    assert profiles["profiles"][1]["reason"] == "Rscript not found"
