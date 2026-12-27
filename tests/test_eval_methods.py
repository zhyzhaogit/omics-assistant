import hashlib

import pytest

from scripts.eval_domain import _check_execution
from scripts.eval_methods import method_hints


def _check(task, language, code, *, script=None, published_sha256=None):
    environment = {"python": "Python 3.11.0", "r": "/usr/bin/Rscript", "bash": "/bin/bash"}
    meta = {
        "action_id": "exec-1",
        "run_id": "run-1",
        "language": language,
        "environment": environment[language],
        "code_sha256": hashlib.sha256(code.encode()).hexdigest(),
    }
    events = [
        {"type": "execution_started", "metadata": meta, "content": code},
        {
            "type": "execution_completed",
            "metadata": {**meta, "ok": True, "exit_code": 0, "cancelled": False, "timed_out": False},
        },
        {"type": "final_answer", "content": "Done"},
        {"type": "done", "metadata": {"ok": True}},
    ]
    artifacts = []
    if script is not None:
        artifact = {"id": "script", "name": "fit.py", "sha256": hashlib.sha256(script).hexdigest()}
        artifacts.append(artifact)
        publication = {**artifact, "source_path": "out/fit.py", "sha256": published_sha256 or artifact["sha256"]}
        events.insert(2, {"type": "artifact_created", "metadata": publication})
    return _check_execution(
        task, [dict(event, run_id="run-1") for event in events], "session-1", artifacts, lambda _: script
    )


@pytest.mark.parametrize(
    ("task", "language", "code"),
    [
        ("de_analysis", "python", "if False: stats.ttest_ind(x,y)"),
        ("de_analysis", "python", "def ttest_ind(): pass"),
        ("de_analysis", "python", "def unused(): return stats.ttest_ind(x,y)"),
        ("de_analysis", "python", "unused = lambda: stats.ttest_ind(x,y)"),
        ("de_analysis", "python", "data = b'ttest_ind(x,y)'"),
        ("de_analysis", "python", """note = '''~batch + stats.ttest_ind(x,y)''' # t.test(x,y)"""),
        ("plot_artifact", "python", "if False: plt.scatter(x,y)"),
        ("plot_artifact", "python", "False and plt.scatter(x,y)"),
        ("plot_artifact", "python", "plt.scatter(x,y) if 0 else None"),
        ("rdkit_tanimoto_similarity", "python", "fingerprint=None"),
        ("scrna_qc", "r", 'print("colSums(x)") # colSums(x > 0)'),
        ("scrna_qc", "r", "if (FALSE) { colSums(x) }"),
        ("scrna_qc", "r", "unused <- function(x) { colSums(x) }"),
        ("ondemand_skill_retrieval", "python", "print('math.fsum(weights)')"),
        ("plot_artifact", "bash", "echo 'plt.scatter(x,y)'"),
        ("plot_artifact", "bash", "python -c 'plt.scatter(x,y)'; true"),
        ("plot_artifact", "bash", "python other.py <<'PY'\nplt.scatter(x,y)\nPY"),
        ("plot_artifact", "bash", "cat > test.py <<'PY'\nplt.scatter(x,y)\nPY\npython test.py || true"),
        ("plot_artifact", "bash", "python - <<'PY'\nif False: plt.scatter(x,y)\nPY"),
        ("plot_artifact", "bash", "cat > test.py <<'PY'\nplt.scatter(x,y)\nPY\npython other.py"),
        ("plot_artifact", "bash", "cat > test.py <<'PY'\nplt.scatter(x,y)\nPY\ncat test.py"),
        ("plot_artifact", "bash", "cat > test.py <<'PY'\nplt.scatter(x,y)\nPY\necho pass > test.py\npython test.py"),
    ],
)
def test_decoys_do_not_count_as_computation(task, language, code):
    result = _check(task, language, code)
    assert not result.ok
    assert result.detail == "no relevant completed computation"


@pytest.mark.parametrize(
    ("task", "language", "code"),
    [
        ("de_analysis", "python", "def test(): return stats.ttest_ind(x,y)\nprint(test())"),
        ("de_analysis", "python", "if False: pass\nelse: print(stats.ttest_ind(x,y))"),
        ("batch_adjusted_de", "python", "smf.ols('expr ~ C(batch) + treatment', df).fit()"),
        ("batch_adjusted_de", "r", "fit <- lm(expr ~ batch + treatment, data=df)"),
        ("survival_analysis", "python", "s *= Fraction(n-d,n)"),
        ("survival_analysis", "python", "s *= (1 - d/n)"),
        ("ondemand_skill_retrieval", "python", "estimate = math.fsum(w * v for w,v in pairs) / math.fsum(weights)"),
        (
            "survival_analysis",
            "bash",
            "cat > km.py <<'PY'\ndef main():\n    s *= Fraction(n-d,n)\nmain()\nPY\npython3 ./km.py",
        ),
        ("rdkit_tanimoto_similarity", "python", "DataStructs.BulkTanimotoSimilarity(fp, fps)"),
        ("scrna_qc", "r", "colSums(x)"),
        ("scrna_qc", "r", "Matrix::colSums(x > 0)"),
        ("scrna_qc", "r", "qc <- function(x) { colSums(x) }\nqc(x)"),
        ("plot_artifact", "bash", "python3 - <<'PY'\nplt.scatter(x,y)\nPY"),
        ("plot_artifact", "bash", """python -c 'plt.scatter(x,y, color="#333")'"""),
        ("plot_artifact", "bash", "python3 -c 'import matplotlib.pyplot as plt\nplt.scatter(x,y)'"),
    ],
)
def test_computation_hints(task, language, code):
    result = _check(task, language, code)
    assert result.ok, result.detail


@pytest.mark.parametrize(
    "code",
    [
        "python out/fit.py",
        "grep -n 'a.*=' lib.py | head -16; sed -i \"s/a;b/c/\" out/fit.py; python out/fit.py\n",
        "echo 'ready; go'\n/usr/bin/python3.11 './out/fit.py' input.csv",
        "python out/fit.py && cat result.csv && test -s result.csv",
        "test -s input.csv && python out/fit.py && test -s result.csv",
        "set -e\npython out/fit.py\npython - <<'PY'\nassert 1\nPY",
        "set -euo pipefail; python out/fit.py; ls -l result.csv",
    ],
)
def test_bash_successful_script_uses_published_source(code):
    script = b"def main(): smf.ols('expr ~ batch + treatment', df).fit()\nmain()"
    result = _check("batch_adjusted_de", "bash", code, script=script)
    assert result.ok, result.detail


def test_bash_archive_requires_matching_publication_hash():
    result = _check("plot_artifact", "bash", "python out/fit.py", script=b"plt.scatter(x,y)", published_sha256="0" * 64)
    assert not result.ok
    assert "artifact identity" in result.detail


@pytest.mark.parametrize(
    "code",
    [
        "echo python out/fit.py",
        "cat out/fit.py",
        "echo 'ready; python out/fit.py'",
        "echo ';' python out/fit.py",
        r"echo \; python out/fit.py",
        'echo "ready\npython out/fit.py\n"',
        "echo ready # ; python out/fit.py",
        "cat <<'END'\npython out/fit.py\nEND",
        "true || python out/fit.py",
        "false && python out/fit.py || true",
        "exit 0; python out/fit.py",
        "python out/fit.py; true",
        "python out/fit.py\necho done",
        "python out/fit.py | cat",
        "python out/fit.py && test -s result.csv; true",
        "test -s missing && python out/fit.py; ls",
        "set -e; test -s missing && python out/fit.py; ls",
        "set -e; python out/fit.py && test -s result.csv; true",
        "set -e; python out/fit.py | cat; ls",
        "set -e; set +e; python out/fit.py; ls",
        "echo 'set -e'; python out/fit.py; ls",
        "python out/fit.py; python other.py",
        "cd elsewhere; python out/fit.py",
        "python ../out/fit.py",
        "python other/fit.py",
        "python fit.py",
        "python other.py out/fit.py",
    ],
)
def test_bash_archive_requires_successful_invocation_at_same_path(code):
    result = _check("batch_adjusted_de", "bash", code, script=b"smf.ols('expr ~ batch + treatment', df).fit()")
    assert not result.ok
    assert result.detail == "no relevant completed computation"


@pytest.mark.parametrize(
    ("options", "checks"),
    [
        ("set -e\n", "\nls -l results.csv fit.py"),
        ("", " && cat results.csv && test -s fit.py"),
        ("set -eu\n", "\ncat results.csv\npython - <<'CHECK'\nassert 1\nCHECK"),
        (
            "set -eu\n",
            "\ncat results.csv\nawk -F, 'NR == 1 || $2 >= 5' results.csv\npython - <<'CHECK'\nassert 1\nCHECK",
        ),
        ("set -euo pipefail\n", "\npython - <<'CHECK'\nassert 1\nCHECK\nls -l results.csv"),
    ],
)
def test_generated_script_followed_by_validation(options, checks):
    body = "plt.scatter(x, y)\n"
    code = f"{options}cat > fit.py <<'PY'\n{body}PY\npython3 ./fit.py input.csv{checks}"
    assert "scatter(" in method_hints([("bash", code)], script_source={"fit.py": body}.get)
    for archive in [{}, {"other/fit.py": body}, {"fit.py": "print(1)\n"}]:
        assert "scatter(" not in method_hints([("bash", code)], script_source=archive.get)


@pytest.mark.parametrize(
    "checks", ["; ls -l fit.py", "\ncat result.csv", " && cat result.csv\nls", "; python --version"]
)
def test_exact_archive_cannot_prove_a_masked_exit_status(checks):
    body = "plt.scatter(x, y)\nraise RuntimeError()\n"
    code = f"cat > fit.py <<'PY'\n{body}PY\npython fit.py{checks}"
    assert "scatter(" not in method_hints([("bash", code)], script_source={"fit.py": body}.get)


@pytest.mark.parametrize("program", ["BEGIN {exit 0}", "NR==1 {print 1}", "NR==1; END {exit 0}"])
def test_arbitrary_awk_program_is_not_a_read_only_row_filter(program):
    body = "plt.scatter(x, y)\n"
    code = f"set -eu\ncat > fit.py <<'PY'\n{body}PY\npython fit.py\nawk -F, '{program}' results.csv"
    assert "scatter(" not in method_hints([("bash", code)], script_source={"fit.py": body}.get)


def test_python_validation_heredoc_contributes_only_executed_code():
    body = "print(1)\n"
    code = f"cat > fit.py <<'PY'\n{body}PY\npython fit.py\npython - <<'CHECK'\nassert sum(x)\nCHECK"
    archive = {"fit.py": body}
    assert "sum(" in method_hints([("bash", code)], script_source=archive.get)
    assert "sum(" not in method_hints([("bash", code + "\nls")], script_source=archive.get)


def test_errexit_generated_script_requires_exact_archive_and_success():
    body = "plt.scatter([1], [2])\n"
    prefix = f"set -eu\ncat > fit.py <<'PY'\n{body}PY\n"
    check = "\npython - <<'CHECK'\nassert sum([1, 2]) == 3\nCHECK"

    def hints(launch, archive):
        return method_hints([("bash", prefix + launch + check)], script_source=archive.get)

    archive = {"fit.py": body}
    result = hints("python fit.py", archive)
    assert "scatter(" in result and "sum(" in result
    for mismatch in [{}, {"out/fit.py": body}, {"fit.py": body.rstrip()}, {"fit.py": body + "\n"}]:
        assert "scatter(" not in hints("python fit.py", mismatch)
    for launch in [
        "python other/fit.py",
        "python fit.py | cat",
        "python fit.py || true",
        "python fit.py && true",
        "set +e\npython fit.py",
    ]:
        assert "scatter(" not in hints(launch, archive)


@pytest.mark.parametrize(
    ("script", "detail"),
    [
        (b"def unused(): smf.ols('expr ~ batch + treatment', df).fit()", "no relevant completed computation"),
        (b"smf.ols('expr ~ treatment', df).fit()", "no batch term or paired test"),
    ],
)
def test_bash_archive_requires_active_method_and_batch_term(script, detail):
    result = _check("batch_adjusted_de", "bash", "python out/fit.py", script=script)
    assert not result.ok
    assert result.detail == detail


@pytest.mark.parametrize(
    "steps",
    [
        [
            "script = Path('out/run.py'); script.write_text(code); subprocess.run([sys.executable, str(script)], check=True)"
        ],
        ["p = Path('out/run.py')", "p.write_text(code)", "subprocess.run([sys.executable, p], check=True)"],
        ["subprocess.run(\n [sys.executable, 'out/run.py', 'input.csv'],\n check=True, capture_output=True\n)"],
    ],
)
def test_python_script_uses_exact_archive_path(steps):
    archive = {"out/run.py": "def main(): plt.scatter(x, y)\nmain()", "run.py": "sum(x)"}
    hints = method_hints((("python", step) for step in steps), script_source=archive.get)
    assert "scatter(" in hints
    assert "sum(" not in hints


@pytest.mark.parametrize("interpreter", ["python", "python3", "python3.11"])
def test_checked_literal_python_interpreter(interpreter):
    code = f"subprocess.run(['{interpreter}', 'out/fit.py'], check=True)"
    script = b"plt.scatter([1], [2])"
    assert _check("plot_artifact", "python", code, script=script).ok
    assert not _check("plot_artifact", "python", code.replace("out/", "other/"), script=script).ok
    assert not _check("plot_artifact", "python", code, script=script, published_sha256="0" * 64).ok


_RUN = "script = Path('run.py')\nresult = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)"


@pytest.mark.parametrize("output", ["", "print(result.stdout)\nprint(result.stderr)\n"])
def test_python_checks_same_result_after_printing(output):
    code = f"{_RUN}\n{output}result.check_returncode()"
    assert "scatter(" in method_hints([("python", code)], script_source={"run.py": "plt.scatter([1], [2])"}.get)


@pytest.mark.parametrize(
    "check",
    [
        "",
        "other.check_returncode()",
        "if False: result.check_returncode()",
        "if flag: result.check_returncode()",
        "result = other\nresult.check_returncode()",
        "print(result := other)\nresult.check_returncode()",
        "try:\n    result.check_returncode()\nexcept Exception:\n    pass",
        "with suppress(Exception): result.check_returncode()",
    ],
)
def test_python_requires_unconditional_check_in_same_action(check):
    actions = [("python", f"{_RUN}\n{check}"), ("python", "result.check_returncode()")]
    assert "scatter(" not in method_hints(actions, script_source={"run.py": "plt.scatter([1], [2])"}.get)


@pytest.mark.parametrize(
    "code",
    [
        "Path('run.py').write_text('plt.scatter(x,y)')",
        "subprocess.run(['python-fake', 'run.py'], check=True)",
        "subprocess.run(['python -c', 'run.py'], check=True)",
        "subprocess.run(['python', '-c', 'run.py'], check=True)",
        "subprocess.run(['python', 'run.py'], shell=True, check=True)",
        "try:\n    subprocess.run(['python', 'run.py'], check=True)\nexcept Exception:\n    pass",
        "print(Path('run.py').read_text())",
        "subprocess.run(['cat', 'run.py'], check=True)",
        "subprocess.run([sys.executable, 'other.py', 'run.py'], check=True)",
        "subprocess.run([sys.executable, 'run.py'], check=False)",
        "subprocess.run([sys.executable, 'run.py'], check=True, cwd='elsewhere')",
        "if False: subprocess.run([sys.executable, 'run.py'], check=True)",
        "def unused(): subprocess.run([sys.executable, 'run.py'], check=True)\ninspect.getsource(unused)",
        "def unused(): subprocess.run([sys.executable, 'run.py'], check=True)\nprint(unused)",
        "# subprocess.run([sys.executable, 'run.py'], check=True)",
        """print("subprocess.run([sys.executable, 'run.py'], check=True)")""",
        "p=Path('run.py'); p=other(); subprocess.run([sys.executable,str(p)],check=True)",
        "subprocess.run([sys.executable, 'run.py'], check=True",
    ],
)
def test_python_script_requires_execution(code):
    assert "scatter(" not in method_hints([("python", code)], script_source={"run.py": "plt.scatter(x,y)"}.get)


@pytest.mark.parametrize("script", [None, "plt.scatter(", "if False: plt.scatter(x,y)", "print('plt.scatter(x,y)')"])
def test_python_archive_requires_active_code(script):
    action = ("python", "subprocess.run([sys.executable, 'run.py'], check=True)")
    assert "scatter(" not in method_hints([action], script_source={"run.py": script}.get)


def test_r_script_uses_archived_code_only():
    actions = [
        ("r", """writeLines(c('sum(x)', 'boxplot(x)'), 'r_arm_analysis.R')"""),
        ("r", "source('r_arm_analysis.R')"),
    ]
    archive = {"r_arm_analysis.R": "if (!interactive()) { aggregate(x); boxplot(x) }"}
    hints = method_hints(actions, script_source=archive.get)
    assert "aggregate(" in hints and "boxplot(" in hints
    assert "sum(" not in hints
    assert "boxplot(" not in method_hints(actions)


@pytest.mark.parametrize(
    "code",
    [
        "writeLines(c('aggregate(x)', 'boxplot(x)'), 'run.R')",
        "readLines('run.R')",
        "source('other/run.R')",
        "quote({ aggregate(x); boxplot(x); source('run.R') })",
        "if (interactive()) { if (TRUE) { aggregate(x) }; source('run.R') }",
        "if (FALSE) source('run.R')",
        "if (1 == 0) { aggregate(x); boxplot(x) }",
        "source(`run.R`)",
        "if (TRUE) { print(1) } else { source('run.R') }",
        "if (!interactive()) print(1) else source('run.R')",
        "while (FALSE) { source('run.R') }",
        "source('run.R'))",
        "'aggregate(x); boxplot(x)",
        "unused <- function() { source('run.R') }",
        """print("source('run.R')") # source('run.R')""",
    ],
)
def test_r_script_requires_execution(code):
    archive = {"run.R": "aggregate(x); boxplot(x)"}
    hints = method_hints([("r", code)], script_source=archive.get)
    assert "aggregate(" not in hints and "boxplot(" not in hints


def test_r_archive_checks_noninteractive_branch_and_quoted_code():
    archive = {"run.R": "quote({aggregate(x); boxplot(x)}); if (interactive()) { boxplot(x) } else { colSums(x) }"}
    hints = method_hints([("r", "source('run.R')")], script_source=archive.get)
    assert "colsums(" in hints
    assert "aggregate(" not in hints and "boxplot(" not in hints
