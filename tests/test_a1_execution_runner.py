from biomni.agent.execution_blocks import A1ExecutionBlock
from biomni.agent.execution_runner import run_a1_execution_block


def test_execution_runner_routes_by_language_and_runs_python_hooks():
    calls = []

    def run_with_timeout(fn, args, *, timeout):
        return fn(*args)

    def before_python():
        calls.append(("before_python",))

    def python_runner(code):
        calls.append(("python", code))
        return "py-ok"

    def r_runner(code):
        calls.append(("r", code))
        return "r-ok"

    def bash_runner(code):
        calls.append(("bash", code))
        return "bash-ok"

    py = run_a1_execution_block(
        A1ExecutionBlock(language="python", code="print(1)", raw_code="print(1)"),
        timeout_seconds=7,
        run_with_timeout_fn=run_with_timeout,
        python_runner=python_runner,
        r_runner=r_runner,
        bash_runner=bash_runner,
        before_python=before_python,
    )
    r = run_a1_execution_block(
        A1ExecutionBlock(language="r", code="print(pi)", raw_code="#!R\nprint(pi)"),
        timeout_seconds=7,
        run_with_timeout_fn=run_with_timeout,
        python_runner=python_runner,
        r_runner=r_runner,
        bash_runner=bash_runner,
        before_python=before_python,
    )
    bash = run_a1_execution_block(
        A1ExecutionBlock(language="bash", code="echo ok", raw_code="#!BASH\necho ok"),
        timeout_seconds=7,
        run_with_timeout_fn=run_with_timeout,
        python_runner=python_runner,
        r_runner=r_runner,
        bash_runner=bash_runner,
        before_python=before_python,
    )

    assert py == "py-ok"
    assert r == "r-ok"
    assert bash == "bash-ok"
    assert calls == [
        ("before_python",),
        ("python", "print(1)"),
        ("r", "print(pi)"),
        ("bash", "echo ok"),
    ]


def test_execution_runner_truncates_long_output_for_context_budget():
    def run_with_timeout(fn, args, *, timeout):
        return "x" * 10005

    result = run_a1_execution_block(
        A1ExecutionBlock(language="python", code="print('x')", raw_code="print('x')"),
        timeout_seconds=7,
        run_with_timeout_fn=run_with_timeout,
        python_runner=lambda code: "unused",
        r_runner=lambda code: "unused",
        bash_runner=lambda code: "unused",
    )

    assert result.startswith("The output is too long to be added to context")
    assert len(result.rsplit("\n", 1)[-1]) == 10000
