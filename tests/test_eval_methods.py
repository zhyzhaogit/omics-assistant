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
        ("plot_artifact", "python", "if 1 == 2: plt.scatter(x,y)"),
        ("plot_artifact", "python", "if __name__ == 'never': plt.scatter(x,y)"),
        ("plot_artifact", "python", "if __name__ == '__main__': plt.scatter(x,y)"),
        ("plot_artifact", "python", "while 3 < 2: plt.scatter(x,y)"),
        ("plot_artifact", "python", "plt.scatter(x,y) if not (1 <= 2 < 3) else None"),
        ("plot_artifact", "python", "1 != 2 or plt.scatter(x,y)"),
        ("plot_artifact", "python", "if flag and 1 == 2: plt.scatter(x,y)"),
        ("plot_artifact", "python", "result = 2 < 1 < plt.scatter(x,y)"),
        ("plot_artifact", "python", "def helper():\n    return\n    plt.scatter(x,y)\nhelper()"),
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
        ("plot_artifact", "bash", "python3 - <<'PY'\nif __name__ == '__main__': plt.scatter(x,y)\nPY"),
        ("plot_artifact", "python", "if 2 < 1: pass\nelse: plt.scatter(x,y)"),
        ("plot_artifact", "python", "if flag: plt.scatter(x,y)"),
        ("plot_artifact", "python", "if plt.scatter(x,y) and False: pass"),
        ("plot_artifact", "python", "try: plt.scatter(x,y)\nexcept Exception: raise"),
        ("plot_artifact", "python", "try: pass\nexcept Exception: pass\nfinally: plt.scatter(x,y)"),
        ("plot_artifact", "python", "if '__biomni_session__' == __name__: plt.scatter(x,y)"),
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


def test_logged_generated_script_requires_the_actual_published_file_and_status():
    body = "plt.scatter(x, y)\n"
    prefix = f"cat > fit.py <<'PY'\n{body}PY\n"
    archive = {"fit.py": body}

    def hints(command, files=archive):
        return method_hints([("bash", prefix + command)], script_source=files.get)

    launch = "python3 ./fit.py > fit.log 2>&1"
    assert "scatter(" in hints(launch)
    assert "scatter(" in hints("python fit.py input.csv >run.log\n")
    for mismatch in [{}, {"fit.py": body.rstrip()}, {"other.py": body}]:
        assert "scatter(" not in hints(launch, mismatch)
    for suffix in [" || true", " | cat", "; true", "\nls", " && true", " > fit.py"]:
        assert "scatter(" not in hints(launch + suffix)
    for target in ["fit.py", "$LOGFILE", "out/../fit.log", "other.csv", "$(echo fit.log)"]:
        assert "scatter(" not in hints(f"python fit.py > {target} 2>&1")
    for command in ["python other.py > fit.log", "cat fit.py > fit.log", "python fit.py | cat > fit.log"]:
        assert "scatter(" not in hints(command)
    unquoted = prefix.replace("'PY'", "PY") + launch
    assert "scatter(" not in method_hints([("bash", unquoted)], script_source=archive.get)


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
        ("set -eu\npwd\n", ""),
        ("set -e\n", "\npwd\nls -l results.csv"),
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


def test_generated_script_in_subdirectory_requires_matching_archive_and_launch():
    body = "values = sum(data)\n"
    code = f"mkdir -p results\ncat > results/fit.py <<'PY'\n{body}PY\npython results/fit.py"
    archive = {"results/fit.py": body}
    assert "sum(" in method_hints([("bash", code)], script_source=archive.get)
    for invalid in (
        code.replace("mkdir -p results", "mkdir -p elsewhere"),
        code.replace("python results", "python elsewhere"),
        code.replace("sum(data)", "sum(other)"),
        code + "\ntrue",
    ):
        assert "sum(" not in method_hints([("bash", invalid)], script_source=archive.get)


def test_receipt_distinguishes_unrecognized_method_from_unexecuted_code():
    unknown = _check("group_stats", "python", "result = custom_statistic(data)")
    assert unknown.receipt_verified and not unknown.ok
    verified = _check("group_stats", "python", "result = data.mean()")
    assert verified.receipt_verified and verified.ok
    missing = _check_execution("group_stats", [{"type": "done", "run_id": "run-1"}], "session-1", [])
    assert not missing.receipt_verified and not missing.ok


def test_noclobber_writer_requires_checked_subshell_and_matching_archive():
    body = "values = sum(data)\n"
    code = f"set -eu\n(set -C; cat > fit.py <<'PY'\n{body}PY\n)\npython fit.py"
    archive = {"fit.py": body}
    assert "sum(" in method_hints([("bash", code)], script_source=archive.get)
    assert "sum(" not in method_hints([("bash", code)], script_source={"fit.py": "pass\n"}.get)
    for invalid in (
        code.removeprefix("set -eu\n"),
        code.replace("PY\n)", "PY\ntrue)"),
        code.replace("python fit.py", "python other.py"),
        code.replace(")\n", ") || true\n"),
    ):
        assert "sum(" not in method_hints([("bash", invalid)], script_source=archive.get)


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


_BODY = "plt.scatter([1], [2])\n"


def test_archive_after_execution_requires_identical_literal_and_verified_header():
    prefix = f"from pathlib import Path\nimport csv, sys\nscript = {_BODY!r}\n"
    launch = "exec(compile(script, 'out/fit.py', 'exec'))\n"
    writer = "Path('out/fit.py').write_text(script)"
    annotated = writer.replace("script", "'# Python ' + sys.version.split()[0] + '; stdlib\\n' + script")
    archived = "# Python 3.11.1; stdlib\n" + _BODY

    def accepts(code, content=archived):
        return _check("plot_artifact", "python", code, script=content.encode()).ok

    assert accepts(prefix + launch + writer, _BODY)
    assert accepts(prefix + launch + annotated)
    for content in (
        _BODY,
        archived + " ",
        archived.replace("stdlib", "other"),
        "# Python 3.11.1; stdlib\npass\n" + _BODY,
    ):
        assert not accepts(prefix + launch + annotated, content)
    for code in (
        prefix + launch.replace("fit.py", "other.py") + annotated,
        prefix + launch + annotated.replace("sys.version.split()[0]", "version()"),
        prefix + launch + annotated.replace(" + script", " + other"),
        prefix + "if flag: " + launch + annotated,
        prefix + "exec = fake\n" + launch + annotated,
        prefix + launch + annotated + "\n" + writer,
        prefix + "script = make_script()\n" + launch + annotated,
    ):
        assert not accepts(code)


_PATH = "Path('out/fit.py')"
_WRITE = f"{_PATH}.write_text(textwrap.dedent(script))"
_COMPILE = "compile(textwrap.dedent(script), 'out/fit.py', 'exec')"
_EXEC = f"exec({_COMPILE})"
_READ = _EXEC.replace("textwrap.dedent(script)", f"{_PATH}.read_text()")
_PREFIX = f'from pathlib import Path; import textwrap; script = r"""    {_BODY}"""\n'
_MAIN = (
    f"script_path = {_PATH}; script = {_BODY!r}; script_path.write_text(script); "
    "import other; print('version', other.__version__); "
    "exec(compile(script, str(script_path), 'exec'), {'__name__': '__main__'})"
)


@pytest.mark.parametrize(
    "code",
    [
        f"{_PREFIX}{_WRITE}; {_EXEC}",
        f"{_PREFIX}{_PATH}.write_text(textwrap.dedent(script), encoding='utf-8'); {_EXEC}",
        f"{_PREFIX}{_WRITE}; " + _READ.replace("read_text()", "read_text(encoding='UTF-8')"),
        f'from pathlib import Path; {_PATH}.write_text(r"""{_BODY}"""); {_READ}',
        _MAIN,
        "from pathlib import Path; import pandas as pd; " + _MAIN.replace("'version'", "'Library version:'"),
    ],
)
def test_python_compiled_script_requires_exact_publication(code):
    def check(script, **kwargs):
        return _check("plot_artifact", "python", code, script=script, **kwargs).ok

    assert check(_BODY.encode())
    assert not check(None)
    assert not check(_BODY.rstrip().encode())
    assert not check(_BODY.encode(), published_sha256="0" * 64)
    assert not check(b" " + _BODY.encode())
    assert not check(b"\xef\xbb\xbf" + _BODY.encode())


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("'__main__'", "dynamic()"),
        ("'__main__'", "'__main__', 'other': 1"),
        ("'__name__'", "'other'"),
        ("str(script_path)", "str(other_path)"),
        ("import other", "script_path = Path('out/fit.py')"),
        ("import other", "import other as compile"),
        ("other.__version__", "other.run()"),
        ("other.__version__", "another.__version__"),
        ("'version'", "get_version()"),
        ("script_path =", "import other as exec; script_path ="),
    ],
)
def test_python_compiled_script_rejects_unverified_main(original, replacement):
    code = _MAIN.replace(original, replacement)
    assert not _check("plot_artifact", "python", code, script=_BODY.encode()).ok


@pytest.mark.parametrize(
    "steps",
    [
        _EXEC,
        _WRITE,
        f"{_WRITE}\n{_COMPILE}",
        f"{_WRITE}\nprint({_COMPILE})",
        f"{_WRITE}\ndef unused(): {_EXEC}",
        f"{_WRITE}\nif flag: {_EXEC}",
        f"{_WRITE}\ntry: {_READ}\nexcept Exception: pass",
        f"{_WRITE}\nwith suppress(Exception): {_EXEC}",
        f"{_WRITE}\n{_EXEC.replace('out/', 'other/')}",
        f"{_WRITE}\n{_READ.replace('out/', 'other/', 1)}",
        f"{_WRITE}\n{_EXEC.replace('textwrap.dedent(script)', 'dynamic()')}",
        f"{_WRITE}\nexec(compile('pass', 'out/fit.py', 'exec'))",
        f"{_WRITE}\n{_EXEC.replace('textwrap.dedent(script)', 'script')}",
        f"{_PATH}.write_text(dynamic())\n{_READ}",
        f"{_PATH}.write_text(textwrap.dedent(script), encoding='utf-16')\n{_READ}",
        f"{_PATH}.write_text(textwrap.dedent(script), encoding=codec)\n{_READ}",
        f"{_PATH}.write_text(textwrap.dedent(script), encoding='utf-8', errors='ignore')\n{_READ}",
        f"{_WRITE}\n" + _READ.replace("read_text()", "read_text(**options)"),
        f"{_WRITE}\nscript = 'pass'\n{_EXEC}",
        f"script = dynamic()\n{_WRITE}\n{_READ}",
        f"exec = print\n{_WRITE}\n{_EXEC}",
        f"def compile(*args): return 'pass'\n{_WRITE}\n{_READ}",
        f"from other import Path\n{_WRITE}\n{_READ}",
    ],
)
def test_python_compiled_script_requires_direct_verified_execution(steps):
    assert not _check("plot_artifact", "python", _PREFIX + steps, script=_BODY.encode()).ok


@pytest.mark.parametrize("shadow", ["exec = print", "def compile(*args): return 'pass'", "from other import exec"])
def test_python_compiled_script_rejects_previous_shadowing(shadow):
    actions = [("python", shadow), ("python", f"{_PREFIX}{_WRITE}; {_EXEC}")]
    assert "scatter(" not in method_hints(actions, script_source={"out/fit.py": _BODY}.get)


@pytest.mark.parametrize(
    "body",
    [
        "print('plt.scatter(x,y)')",
        "def unused(): plt.scatter(x,y)",
        "if 1 == 2: plt.scatter(x,y)",
        "if __name__ == '__main__': plt.scatter(x,y)",
        "try: plt.scatter(x,y)\nexcept Exception: pass",
        "with contextlib.suppress(Exception): plt.scatter(x,y)",
    ],
)
def test_python_compiled_script_requires_active_method(body):
    code = f"from pathlib import Path; {_PATH}.write_text({body!r}); {_READ}"
    assert not _check("plot_artifact", "python", code, script=body.encode()).ok


@pytest.mark.parametrize("guard, expected", [("__main__", True), ("never", False)])
def test_python_script_explicit_main_guard(guard, expected):
    body = f"if __name__ == {guard!r}: plt.scatter([1], [2])  # 图\n"
    prefix = f"from pathlib import Path\np = {_PATH}\np.write_text({body!r}, encoding='utf-8')\n"
    for run in (
        "exec(compile(p.read_text(encoding='utf-8'), str(p), 'exec'), {'__name__': '__main__'})",
        "import runpy\nrunpy.run_path(str(p), run_name='__main__')",
        "subprocess.run([sys.executable, 'out/fit.py'], check=True)",
    ):
        assert _check("plot_artifact", "python", prefix + run, script=body.encode()).ok is expected


def test_runpy_script_argv_must_identify_the_written_file():
    code = (
        f"from pathlib import Path\nimport sys, runpy\np={_PATH}\np.write_text({_BODY!r})\n"
        "sys.argv = [str(p)]\nrunpy.run_path(str(p), run_name='__main__')"
    )
    assert _check("plot_artifact", "python", code, script=_BODY.encode()).ok
    for variant in (
        code.replace("sys, ", ""),
        code.replace(", runpy", ""),
        code.replace("sys.argv", "sys.executable"),
        code.replace("[str(p)]", "[str(other)]"),
        code.replace("[str(p)]", "[str(p), 'extra']"),
        code + "\np.write_text('changed')",
    ):
        assert not _check("plot_artifact", "python", variant, script=_BODY.encode()).ok


def test_runpy_repair_requires_consistent_archived_edit_and_launch():
    code = (
        f"from pathlib import Path\nimport runpy\np={_PATH}\n"
        "s=p.read_text().replace('bad_call', 'scatter')\np.write_text(s)\n"
        "runpy.run_path(str(p), run_name='__main__')"
    )
    assert _check("plot_artifact", "python", code, script=_BODY.encode()).ok
    for variant in (
        code.replace("bad_call", "plt"),
        code.replace("scatter", "missing"),
        code.replace("p.read_text()", "Path('other.py').read_text()"),
        code.replace("write_text(s)", "write_text(other)"),
        code.replace("str(p)", "'other.py'"),
        code + "\np.write_text('changed')",
    ):
        assert not _check("plot_artifact", "python", variant, script=_BODY.encode()).ok


def test_runpy_requires_a_direct_successful_run_of_the_archived_script():
    code = (
        "from pathlib import Path\nimport matplotlib\nmatplotlib.use('Agg')\n"
        f"script = {_PATH}\nscript.write_text({_BODY!r})\n"
        "import runpy\nrunpy.run_path(str(script), run_name='__main__')"
    )
    assert _check("plot_artifact", "python", code, script=_BODY.encode()).ok
    preview = code + "\nprint(Path('results.csv').read_text())"
    assert _check("plot_artifact", "python", preview, script=_BODY.encode()).ok
    early_import = "import runpy\n" + code.replace("import runpy\n", "")
    assert _check("plot_artifact", "python", early_import, script=_BODY.encode()).ok
    actions = [("python", "import runpy; runpy.run_path = print"), ("python", code)]
    preview = [("python", "import csv, sys, runpy"), ("python", code)]
    assert "scatter(" in method_hints(preview, script_source={"out/fit.py": _BODY}.get)
    assert "scatter(" not in method_hints(actions, script_source={"out/fit.py": _BODY}.get)
    assert not _check("plot_artifact", "python", code, script=b"# changed\n" + _BODY.encode()).ok
    for variant in (
        code.replace("str(script)", "'other.py'"),
        code.replace("__main__", "disabled"),
        code.replace("runpy.run_path", "if False: runpy.run_path"),
        code.replace("import runpy", "import other as runpy"),
        code.replace("import runpy", ""),
        code.replace("import matplotlib", ""),
        code.replace("str(script)", "str(other)"),
        code.replace("str(script)", "str(get_path())"),
        code.replace("import runpy", "import runpy\nrunpy.run_path = print"),
        code.replace("import runpy", "import runpy\nscript = Path('other.py')"),
        code.replace("runpy.run_path", "try:\n    runpy.run_path") + "\nexcept Exception: pass",
        code.replace("matplotlib.use('Agg')", "matplotlib.use(dynamic())"),
    ):
        assert not _check("plot_artifact", "python", variant, script=_BODY.encode()).ok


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


@pytest.mark.parametrize("option", ["", ", local = TRUE", ",local=FALSE"])
def test_r_script_uses_archived_code_only(option):
    actions = [
        ("r", """writeLines(c('sum(x)', 'boxplot(x)'), 'r_arm_analysis.R')"""),
        ("r", f"source('r_arm_analysis.R'{option})"),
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
        "source('run.R', local = unknown())",
        "if (FALSE) source('run.R', local = TRUE)",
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


def test_archive_version_comments_in_both_execution_orders():
    prefix = f"from pathlib import Path\nimport sys\nscript = {_BODY!r}\n"
    launch = "exec(compile(script, 'out/fit.py', 'exec'))"
    after = (
        "Path('out/fit.py').write_text('# Python ' + __import__('sys').version.split()[0] + '\\n# notes\\n' + script)"
    )
    before = "Path('out/fit.py').write_text(f'# Python {sys.version.split()[0]}; lib {lib.__version__}\\n' + script)"
    preview = "src = Path('uploads/data.csv')\nwith src.open() as f:\n    rows = list(f)\n"
    for code, header in [
        (prefix + launch + "\n" + after, "# Python 3.11.9\n# notes\n"),
        (preview + prefix + "import lib\n" + before + "\n" + launch, "# Python 3.11.9; lib 2.1.0\n"),
    ]:
        archive = (header + _BODY).encode()
        assert _check("plot_artifact", "python", code, script=archive).ok
        assert not _check("plot_artifact", "python", code.replace("exec(", "if flag: exec("), script=archive).ok
        assert not _check("plot_artifact", "python", code, script=archive + b"pass").ok
        assert not _check("plot_artifact", "python", code, script=archive.replace(b"3.11.9", b"other")).ok
    injected = after.replace("# notes", "pass")
    assert not _check(
        "plot_artifact",
        "python",
        prefix + launch + "\n" + injected,
        script=("# Python 3.11.9\npass\n" + _BODY).encode(),
    ).ok


@pytest.mark.parametrize("loader", ["runpy", "exec"])
def test_namespace_requires_exact_script_and_explicit_unshadowed_main(loader):
    body = "def main(argv):\n    return sum(argv)\n"

    def launch(source):
        if loader == "runpy":
            return "import runpy\nns = runpy.run_path('out/fit.py')\n"
        return f"script = {source!r}\nns = {{'__name__': 'demo'}}\nexec(compile(script, 'out/fit.py', 'exec'), ns)\n"

    def verified(code, source=body):
        return _check("group_stats", "python", code, script=source.encode()).ok

    call = "ns['main']([])"
    prefix = launch(body)
    assert verified(prefix + call)
    assert not verified("raise SystemExit(0)\n" + prefix + call)
    assert verified(prefix + "output = Path('out.csv')\n" + call)
    assert not verified(prefix + call.replace("ns", "other"))
    assert not verified(prefix.replace("out/fit.py", "fit.py") + call)
    for step in ("", "ns['main']", "if flag: " + call, "ns = other\n" + call, "ns['main'] = fake\n" + call):
        assert not verified(prefix + step)
    for other in (
        body + "main = print",
        body + "from other import main",
        body + "globals()['main'] = print",
        body + "match print:\n    case main: pass",
        body.replace("return", "yield"),
        "@skip\n" + body,
    ):
        assert not verified(launch(other) + call, other)
    if loader == "exec":
        assert not verified(prefix + call, body + "# changed\n")
    else:
        assert not verified(prefix.replace("import runpy", "import fake as runpy") + call)
        assert not verified(prefix + call + "\np.write_text(other)")
        assert not verified("p.write_text(other)\n" + prefix + call)


@pytest.mark.parametrize(
    "script",
    [
        "raise SystemExit(0)\nsum([])",
        "import sys\nsys.exit(0)\nsum([])",
        "def main():\n    if True: return\n    return sum([])\nmain()",
        "def main():\n    return sum([])\nmain = print\nmain()",
    ],
)
def test_run_path_skips_unreachable_or_rebound_methods(script):
    code = "import runpy\nrunpy.run_path('out/fit.py')"
    assert not _check("group_stats", "python", code, script=script.encode()).ok


def test_run_path_preserves_module_name_and_requires_a_matching_archive():
    load = "import runpy\nrunpy.run_path('out/fit.py')"
    explicit = load[:-1] + ", run_name='__main__')"
    guarded = b"if __name__ == '__main__':\n    plt.scatter(x, y)\n"
    assert _check("plot_artifact", "python", load, script=_BODY.encode()).ok
    assert not _check("plot_artifact", "python", load, script=guarded).ok
    assert _check("plot_artifact", "python", explicit, script=guarded).ok
    assert not _check("plot_artifact", "python", explicit.replace("out/", ""), script=guarded).ok
    assert not _check("plot_artifact", "python", explicit + "\np.write_text(other)", script=guarded).ok


def test_standalone_noclobber_requires_errexit_and_matching_archive():
    command = "set -eu\nmkdir -p out\nset -C\ncat > out/fit.py <<'PY'\n" + _BODY + "PY\npython out/fit.py"
    assert _check("plot_artifact", "bash", command, script=_BODY.encode()).ok
    assert not _check("plot_artifact", "bash", command, script=b"pass\n").ok
    assert not _check("plot_artifact", "bash", command.removeprefix("set -eu\n"), script=_BODY.encode()).ok


def test_shell_report_preserves_requirement_for_successful_script():
    script = "plt.scatter(x, y)\n"
    writer = f"mkdir -p out\ncat > out/fit.py <<'PY'\n{script}PY\n"
    launch = "python out/fit.py"
    report = "python -c 'import sys; print(sys.version)' > out/environment.txt\n"

    def grade(code):
        return _check("plot_artifact", "bash", code, script=script.encode())

    masked = grade(writer + launch + "\n" + report)
    assert not masked.ok and masked.receipt_verified
    assert "mask exit status of out/fit.py" in masked.detail
    assert grade("set -e\n" + writer + launch + "\n" + report).ok
    assert grade(writer + launch + " && " + report).ok
    assert not grade(writer + launch + " || " + report).ok
    assert not grade(writer + launch + "\n" + report + "true").ok
    assert not grade(writer + launch + "\n" + report.replace("print(sys.version)", "plt.scatter(x,y)")).ok
    probe = "python -c 'import matplotlib; print(matplotlib.__version__)'\n"
    assert grade("set -e\n" + probe + writer + launch).ok
    assert not grade(probe + writer + launch + "\n" + report).ok


def test_verified_version_rewrite_after_launch_and_preview_exit():
    code = (
        "from pathlib import Path\nsrc = Path('uploads/data.csv')\nwith src.open() as f:\n    rows = list(f)\n"
        f"script = {_BODY!r}\nPath('out/fit.py').write_text(script)\n"
        "exec(compile(script, 'out/fit.py', 'exec'))\n"
        "Path('out/fit.py').write_text(f'# Python {platform.python_version()}\\n' + script)"
    )
    archive = ("# Python 3.11.1\n" + _BODY).encode()
    assert _check("plot_artifact", "python", code, script=archive).ok
    for changed in ("raise SystemExit(0)", "sys.exit()", "exec(other)"):
        assert not _check("plot_artifact", "python", code.replace("rows = list(f)", changed), script=archive).ok


def test_shell_literal_line_edit_must_match_final_invocation_and_archived_bytes():
    code = (
        "cat > fit.py <<'PY'\nassert valid\nplt.scatter(x,y)\nPY\n"
        "sed -i '/assert valid/c\\assert valid.all()' fit.py\n"
        "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python fit.py"
    )
    archive = {"fit.py": "assert valid.all()\nplt.scatter(x,y)\n"}

    def recognizes(source):
        return "scatter(" in method_hints([("bash", source)], script_source=archive.get)

    assert recognizes(code)
    for variant in (
        code.replace("valid.all()", "other"),
        code.replace("python fit.py", "python other.py"),
        code.replace("OMP_NUM_THREADS", "PYTHONPATH"),
        code + "; true",
    ):
        assert not recognizes(variant)
