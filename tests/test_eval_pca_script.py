import pytest

from scripts.eval_methods import method_hints

_PATH = "pca_results/run_pca.py"
_SOURCE = "if __name__ == '__main__': np.linalg.svd(centered)\n"
_RUN = "subprocess.run([sys.executable, str(script)], check=True)"
_CODE = f"""from pathlib import Path
out = Path('pca_results'); out.mkdir(exist_ok=False)
script = out / 'run_pca.py'
script.write_text('''if __name__ == '__main__': np.linalg.svd(X)
'''.replace('X', 'centered'))
import subprocess, sys
{_RUN}
print(list(out.iterdir()))
"""


def _has_svd(code, archive, *previous):
    actions = [("python", action) for action in (*previous, code)]
    return "np.linalg.svd(" in method_hints(actions, script_source=archive.get)


def test_generated_subprocess_checks_the_replaced_source_and_main_guard():
    preview = "import csv\nwith open('input.csv') as f: rows = list(csv.reader(f))\nprint(*rows[:5])\n"
    assert _has_svd(_CODE, {_PATH: _SOURCE}, preview)
    assert _has_svd(preview + _CODE, {_PATH: _SOURCE})
    assert not _has_svd(_CODE.replace("__main__", "never"), {_PATH: _SOURCE.replace("__main__", "never")})
    for archive in [{}, {"run_pca.py": _SOURCE}, {_PATH: _SOURCE.rstrip()}, {_PATH: _SOURCE.replace("centered", "X")}]:
        assert not _has_svd(_CODE, archive)


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("from pathlib import Path", "from other import Path"),
        ("exist_ok=False", "exist_ok=unknown()"),
        ("out.mkdir", "other.mkdir"),
        ("'pca_results'", "get_directory()"),
        ("out /", "other /"),
        ("'run_pca.py'", "get_name()"),
        ("script.write_text", "other.write_text"),
        ("'centered'))", "'centered'), encoding='utf-16')"),
        ("'centered'", "dynamic()"),
        ("'X', 'centered'", "'X', 'centered', 1"),
        ("import subprocess, sys", "import other as subprocess, sys"),
        ("import subprocess, sys", "import subprocess, other as sys"),
        ("import subprocess, sys", "import subprocess, sys\nsubprocess.run = print"),
        ("import subprocess, sys", "script.write_text('pass')\nimport subprocess, sys"),
        ("str(script)", "str(other)"),
        ("sys.executable", "'cat'"),
        ("check=True", "check=False"),
        ("check=True", "check=True, cwd='other'"),
        (_RUN, "if False: " + _RUN),
        (_RUN, "try: " + _RUN + "\nexcept Exception: pass"),
        (_RUN, ""),
    ],
)
def test_generated_subprocess_requires_direct_checked_execution(original, replacement):
    assert not _has_svd(_CODE.replace(original, replacement), {_PATH: _SOURCE})


@pytest.mark.parametrize("leaf", ["/run_pca.py", "../run_pca.py", "other/run_pca.py"])
def test_generated_script_requires_a_literal_child_filename(leaf):
    assert not _has_svd(_CODE.replace("run_pca.py", leaf), {f"pca_results/{leaf}": _SOURCE, leaf: _SOURCE})


@pytest.mark.parametrize("root", [".", "/tmp", "a/../b", "-c", "out//dir"])
def test_generated_script_requires_a_relative_directory(root):
    assert not _has_svd(_CODE.replace("pca_results", root), {f"{root}/run_pca.py": _SOURCE})


@pytest.mark.parametrize(
    "shadow",
    [
        "import subprocess; subprocess.run = print",
        "import sys; sys.executable = 'echo'",
        "import subprocess as sp; sp.run = print",
        "import subprocess; sp = subprocess; sp.run = print",
        "import sys; setattr(sys, 'executable', 'echo')",
        "import sys; sys.modules['subprocess'] = fake",
        "str = lambda path: 'other.py'",
    ],
)
def test_generated_subprocess_rejects_earlier_shadowing(shadow):
    assert not _has_svd(_CODE, {_PATH: _SOURCE}, shadow)
    assert not _has_svd(shadow + "\n" + _CODE, {_PATH: _SOURCE})


def test_literal_launch_cannot_bypass_generated_source_check():
    code = _CODE.replace("str(script)", repr(_PATH))
    assert not _has_svd(code, {_PATH: _SOURCE + "# changed\n"})
    assert not _has_svd(code.replace("'centered'", "dynamic()"), {_PATH: _SOURCE})
    direct = _CODE.replace("out / 'run_pca.py'", f"Path({_PATH!r})")
    assert not _has_svd(direct, {_PATH: _SOURCE + "# changed\n"})


def test_unrelated_text_output_preserves_checked_archive_launch():
    launch = _RUN.replace("str(script)", repr(_PATH))
    note = "out.mkdir(exist_ok=False)\nnote = out / 'log.txt'\nnote.write_text('a'.replace('a', 'b'))\n"
    assert _has_svd(note + launch, {_PATH: _SOURCE})


def test_generated_runpy_requires_matching_path_and_main():
    code = _CODE.replace("import subprocess, sys", "import runpy").replace(
        _RUN, "runpy.run_path(str(script), run_name='__main__')"
    )
    assert _has_svd(code, {_PATH: _SOURCE})
    assert not _has_svd(code.replace("str(script)", "str(other)"), {_PATH: _SOURCE})
    assert not _has_svd(code.replace("run_name='__main__'", "run_name='other'"), {_PATH: _SOURCE})


def test_captured_process_must_propagate_nonzero_status():
    code = f"""from pathlib import Path
import sys, platform
out = Path('pca_results')
out.mkdir(exist_ok=True)
script = out / 'run_pca.py'
script.write_text({_SOURCE!r})
import subprocess
res = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
print(res.stdout)
if res.returncode != 0:
    print(res.stderr)
    raise SystemExit(res.returncode)
"""
    assert _has_svd(code, {_PATH: _SOURCE})
    for invalid in (
        code.replace("!= 0", "== 0"),
        code.replace("raise SystemExit(res.returncode)", "raise SystemExit(0)"),
        code.replace("if res.returncode", "res = other\nif res.returncode"),
        code.replace("raise SystemExit(res.returncode)", "pass"),
        code.replace("print(res.stdout)", "SystemExit = other"),
    ):
        assert not _has_svd(invalid, {_PATH: _SOURCE})
