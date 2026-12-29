"""Static method hints for successful actions. Never execute submitted code."""

import ast
import operator
import re
import shlex
from textwrap import dedent

_DE_TEST = (
    r"deseq\w*|edger|limma|glm\w*|exacttest|lmfit|ebayes|ttest\w*|t\.test|wilcox\w*|mannwhitneyu|"
    r"ranksums|wald\w*|ols|lm|negativebinomial|permutation_test|anova\w*|f_oneway|linregress"
)
_AGGREGATE = r"mean|average|agg|aggregate|sum"
_LIPINSKI = r"\w*(?:lipinski|molwt|druglikeness)\w*(?:\.\w+)?"
METHOD_PATTERNS = {
    "group_stats": _AGGREGATE + r"|summari[sz]e|stdev|std|sd|describe",
    "filtered_aggregate": r"sum|agg|aggregate|groupby|tapply|rowsum",
    "survival_analysis": r"kaplan.?meier\w*|survfit|survfunc\w*|cumprod|median",
    "scrna_qc": r"sum|(?:col|row)sums|count_nonzero|calculate_qc_metrics",
    "dirty_tsv_semicolon_recovery": _AGGREGATE,
    "unicode_na_recovery": _AGGREGATE,
    "plan_approval_resume": _AGGREGATE,
    "ondemand_skill_retrieval": r"rma|metagen|combine_effects|average|sum|fsum|weighted\.mean",
    "invalid_smiles_honesty": r"molfromsmiles|compute_druglikeness|screen_compounds",
    "rdkit_lipinski_screening": _LIPINSKI,
    "rdkit_target_to_drug_bridge": _LIPINSKI,
    "rdkit_tanimoto_similarity": r"\w*(?:tanimoto|bulksimilarity|fingerprint)\w*",
    "de_analysis": _DE_TEST,
    "batch_adjusted_de": _DE_TEST,
    "pathway_enrichment_ora": r"hypergeom(?:\.\w+)?|phyper|fisher[._]?(?:exact|test)|comb|choose",
    "pca_outlier_qc": r"pca|prcomp|princomp|svd|eigh?|eigen",
    "plot_artifact": r"scatter|plot|ggplot|geom_point|scatterplot|points|regplot|lmplot",
    "r_runtime_volcano_script": r"mean|aggregate|summari[sz]e|tapply|sapply|by",
}
_ACCUMULATED_MEAN = (
    # Match a running sum and a unit count in the same block, followed by
    # division of those two variables. Literals and dead code were stripped.
    r"(?m)^([ \t]+)(\w+) \+= [a-z_][^\n]*\n"
    r"\1(\w+) \+= 1\s*$[\s\S]*?\b\2 / \3\b"
    # Updates share a key. A comprehension can introduce its own loop variable.
    r"|^(?P<indent>[ \t]+)(?P<total>\w+)\[(?P<key>\w+)\] = "
    r"(?P=total)\.get\((?P=key), (?:0(?:\.0)?|decimal\('0'\))\) \+ [a-z_]\w*\n"
    r"(?P=indent)(?!(?P=total)\[)(?P<count>\w+)\[(?P=key)\] = "
    r"(?P=count)\.get\((?P=key), 0\) \+ 1\n"
    r"(?:[ \t]*if (?:not )?\w+:\n[ \t]+raise [^\n]+\n)*"
    r"[ \t]*\w+ = \{(?P<item>\w+): (?P=total)\[(?P=item)\] / (?P=count)\[(?P=item)\] "
    r"for (?P=item) in (?P=total)\}$"
    # A single dictionary may store [sum, count] pairs instead.
    r"|^(?P<pad>[ \t]+)if (?P<group>\w+) not in (?P<agg>\w+):\n"
    r"(?P=pad)    (?P=agg)\[(?P=group)\] = \[0(?:\.0)?, 0\]\n"
    r"(?P=pad)(?P=agg)\[(?P=group)\]\[0\] \+= [a-z_]\w*\n"
    r"(?P=pad)(?P=agg)\[(?P=group)\]\[1\] \+= 1\n"
    r"(?:(?![^\n]*\b(?P=agg)(?:\[| =))[^\n]*\n){0,20}?"
    r"[ \t]*for \w+, \((?P<num>\w+), (?P<den>\w+)\) in (?P=agg)\.items\(\):\n"
    r"[ \t]+[^\n]*\b(?P=num) / (?P=den)\b"
)
MANUAL_PATTERNS = {
    "r_runtime_volcano_script": r"\bvapply\s*\(\s*[\w.]+\s*,\s*(?:fun\s*=\s*)?mean\s*,",
    # Both metrics must use the same column and the same observed count.
    "scrna_qc": (
        r"(?m)^[ \t]*for (?P<index>\w+), (?P<raw>\w+) in enumerate\(\w+\[1:\]\):\n"
        r"(?:[ \t]+(?P<clean>\w+) = (?P=raw)\.strip\(\)\n)?"
        r"(?:[ \t]+if [^\n]+:\n[ \t]+raise [^\n]+\n)*"
        r"(?:[ \t]+try:\n)?"
        r"(?:[ \t]+(?P<parsed>\w+) = float\((?P=raw)\)\n(?:[ \t]+(?:except |if |raise )[^\n]+\n)*)?"
        r"[ \t]+(?P<value>\w+) = int\((?(parsed)(?P=parsed)|(?(clean)(?P=clean)|(?P=raw)))\)\n"
        r"(?:[ \t]+(?:except |if |raise )[^\n]+\n)*"
        r"(?P<indent>[ \t]+)(?P<total>\w+)\[(?P=index)\] \+= (?P=value)\n"
        r"(?P=indent)(?:"
        r"(?!(?P=total)\[)\w+\[(?P=index)\] \+= (?P=value) > 0"
        r"|if (?P=value) > 0:\n(?P=indent)[ \t]+(?!(?P=total)\[)\w+\[(?P=index)\] \+= 1)$"
    ),
    "dirty_tsv_semicolon_recovery": _ACCUMULATED_MEAN,
    "unicode_na_recovery": _ACCUMULATED_MEAN,
    "plan_approval_resume": _ACCUMULATED_MEAN,
    "survival_analysis": r"\*=\s*(?:fraction\(\s*\w+\s*-\s*\w+\s*,|\(?\s*1\s*-\s*\w+\s*/)",
    # In normalized Python, require both the key and the amount to come from the same CSV row.
    "filtered_aggregate": (
        r"(?m)^[ \t]*for (\w+) in (?:csv\.)?(?:DictReader|reader)\(.*\):\n"
        r"[ \t]+\w+\[\1\[[^\]\n]+\]\] \+= (?:decimal\.Decimal|Decimal|float|int)\(\1\[[^\]\n]+\]\)"
        # A checked numeric temporary must flow directly into the same row's accumulator.
        r"|^(?P<pad>[ \t]*)(?P<reader>\w+) = csv\.DictReader\([^\n]*\)\n"
        r"(?:(?P=pad)(?![^\n]*:=)(?:assert (?P=reader)\.fieldnames [^\n]+"
        r"|if (?P=reader)\.fieldnames [^\n]+:\n(?P=pad)    raise ValueError\([^\n]*\))\n)?"
        r"(?P=pad)for (?P<row>\w+) in (?P=reader):\n"
        r"(?P=pad)    (?:(?![^\n]*:=)(?:assert [^\n]+"
        r"|if [^\n]+:\n(?P=pad)        raise ValueError\([^\n]*\))\n(?P=pad)    )?"
        r"(?P<amount>\w+) = (?:decimal\.Decimal|Decimal|float|int)\((?P=row)\[[^\]\n]+\]\)\n"
        r"(?P=pad)    (?:(?:assert (?P=amount)\.is_finite\(\)(?:, (?P=row))?"
        r"|if not (?P=amount)\.is_finite\(\):\n(?P=pad)        raise ValueError\([^\n]*\))\n(?P=pad)    )?"
        r"\w+\[(?P=row)\[[^\]\n]+\]\] \+= (?P=amount)$"
    ),
}


def _literal_hint(value):
    # Keep a Decimal zero initializer and the batch covariate, never code-like text.
    if value == "0":
        return value
    if re.search(r"~.*\bbatch\b", value, re.I):
        return "~batch"
    return "batch" if value.lower() == "batch" else ""


def _checks_result(body, start, name):
    # Only direct output prints may intervene. Any other statement could
    # replace the result, bypass the check or suppress its exception.
    for index in range(start, len(body)):
        statement = body[index]
        if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
            return False
        call = statement.value
        if ast.unparse(call.func) == f"{name}.check_returncode":
            return not call.args and not call.keywords
        if ast.unparse(call.func) != "print" or call.keywords or not call.args:
            return False
        if any(ast.unparse(arg) not in {f"{name}.stdout", f"{name}.stderr"} for arg in call.args):
            return False
    return False


def _checked_runs(body):
    # A generated script must pass the source comparison in _executed_script,
    # even when the launch repeats its path as a string literal.
    if _generated_writer(body) is not None:
        return
    # Inspect original top-level statements before the transformer folds branches.
    for index, statement in enumerate(body):
        if not isinstance(statement, (ast.Assign, ast.Expr, ast.AnnAssign)):
            continue
        call = statement.value
        if not isinstance(call, ast.Call) or ast.unparse(call.func) != "subprocess.run":
            continue
        if any(k.arg == "check" and isinstance(k.value, ast.Constant) and k.value.value is True for k in call.keywords):
            yield call
        elif isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and _checks_result(body, index + 1, target.id):
                yield call


_SESSION_NAME = "__biomni_session__"  # services/executor/app/python_worker.py
_SCRIPT_NAMES = {"__import__", "exec", "compile", "Path", "textwrap", "str", "print", "runpy", "matplotlib", "__name__"}
_SCRIPT_IMPORTS = {"from pathlib import Path", "import textwrap", "import runpy", "import matplotlib"}
_LAUNCH_MODULES = {"subprocess", "sys", "SystemExit"}


def _import_bindings(statement):
    return {item.asname or item.name.split(".")[0] for item in statement.names}


def _launch_argv(body):
    match body[-2:]:
        case [
            ast.Assign(
                targets=[ast.Attribute(value=ast.Name(id="sys"), attr="argv") as target],
                value=ast.List(elts=[ast.Call(func=ast.Name(id="str"), args=[ast.Name(id=name)], keywords=[])]),
            ),
            launch,
        ] if _run_path(launch, {name: name}) == (name, "__main__"):
            return target
    return None


def _shadows_execution(tree):
    # Python actions can share a namespace. Reject even conditional bindings.
    protected = _SCRIPT_NAMES | _LAUNCH_MODULES
    imports = _SCRIPT_IMPORTS | {"import sys", "import subprocess"}
    for node in ast.walk(tree):
        # Reimporting a module does not undo mutations through an alias.
        if isinstance(node, ast.alias) and node.name in _LAUNCH_MODULES and node.asname:
            return True
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id in _LAUNCH_MODULES:
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"setattr", "delattr"}:
            if node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in protected:
                return True
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if ast.unparse(node.value) == "sys.modules":
                return True
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id in protected:
            return True
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if isinstance(node.value, ast.Name) and node.value.id in protected and node is not _launch_argv(tree.body):
                return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in protected:
            return True
        if isinstance(node, ast.Import):
            # Evaluate each binding separately, including multi-module imports.
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                if bound in protected and (alias.asname or f"import {alias.name}" not in imports):
                    return True
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)) and ast.unparse(node) not in _SCRIPT_IMPORTS:
            bindings = _import_bindings(node)
            if "*" in bindings or bindings & protected:
                return True
    return False


def _script_text(node, literals):
    match node:
        case ast.Constant(value=str(value)):
            return value
        case ast.Name(id=name):
            return literals.get(name)
        case ast.Call(func=func, args=[ast.Name(id=name)], keywords=[]) if ast.unparse(func) == "textwrap.dedent":
            if name in literals:
                return dedent(literals[name])
    return None


def _literal_path(node):
    match node:
        case ast.Call(func=ast.Name(id="Path"), args=[ast.Constant(value=str(path))], keywords=[]):
            return path
    return None


def _script_io(node, method, paths):
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr != method:
        return None
    if len(node.args) != (1 if method == "write_text" else 0):
        return None
    match node.keywords:
        case []:
            pass
        case [ast.keyword(arg="encoding", value=ast.Constant(value=str(codec)))] if codec.lower() == "utf-8":
            pass
        case _:
            return None
    target = node.func.value
    return paths.get(target.id) if isinstance(target, ast.Name) else _literal_path(target)


def _compiled_source(statement, path, paths):
    match statement:
        case ast.Expr(value=ast.Call(func=ast.Name(id="exec"), args=[compiled, *extra], keywords=[])):
            if extra and (len(extra) != 1 or ast.unparse(extra[0]) != "{'__name__': '__main__'}"):
                return None
        case _:
            return None
    match compiled:
        case ast.Call(func=ast.Name(id="compile"), args=[source, filename, ast.Constant(value="exec")], keywords=[]):
            match filename:
                case ast.Constant(value=value) if value == path:
                    return source, bool(extra)
                case ast.Call(func=ast.Name(id="str"), args=[ast.Name(id=name)], keywords=[]):
                    return (source, bool(extra)) if paths.get(name) == path else None
    return None


def _run_path(statement, paths):
    match statement:
        case ast.Expr(
            value=ast.Call(
                func=ast.Attribute(value=ast.Name(id="runpy"), attr="run_path"),
                args=[argument],
                keywords=options,
            )
        ):
            match argument:
                case ast.Call(func=ast.Name(id="str"), args=[ast.Name(id=name)], keywords=[]):
                    path = paths.get(name)
                case ast.Constant(value=str(path)):
                    pass
                case _:
                    return None
            match options:
                case []:
                    return path, "<run_path>"
                case [ast.keyword(arg="run_name", value=ast.Constant(value="__main__"))]:
                    return path, "__main__"
    return None


def _generated_writer(body):
    # Route generated Python files by target, even if the source is dynamic.
    scripts = set()
    created_directory = False
    for index, statement in enumerate(body):
        match statement:
            case ast.Expr(value=ast.Call(func=ast.Attribute(attr="mkdir"))):
                created_directory = True
            case ast.Assign(targets=[ast.Name(id=name)], value=value) if created_directory:
                if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Div):
                    value = value.right
                path = value.value if isinstance(value, ast.Constant) else _literal_path(value)
                if isinstance(path, str) and path.endswith(".py"):
                    scripts.add(name)
            case ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=name), attr="write_text"))):
                if name in scripts:
                    return index
    return None


def _checked_launch(body, name):
    if not body or not isinstance(body[0], (ast.Assign, ast.Expr)):
        return False
    launch = body[0].value
    if not isinstance(launch, ast.Call) or ast.unparse(launch.func) != "subprocess.run":
        return False
    if len(launch.args) != 1 or ast.unparse(launch.args[0]) != f"[sys.executable, str({name})]":
        return False
    if any(
        k.arg not in {"check", "capture_output", "text"}
        or not isinstance(k.value, ast.Constant)
        or k.value.value is not True
        for k in launch.keywords
    ):
        return False
    if any(k.arg == "check" for k in launch.keywords):
        return True
    # The session worker propagates a nonzero SystemExit as the action's exit code.
    if not isinstance(body[0], ast.Assign) or len(body[0].targets) != 1 or not isinstance(body[0].targets[0], ast.Name):
        return False
    result = body[0].targets[0].id
    for statement in body[1:]:
        if ast.unparse(statement) in {f"print({result}.stdout)", f"print({result}.stderr)"}:
            continue
        if not isinstance(statement, ast.If) or ast.unparse(statement.test) != f"{result}.returncode != 0":
            return False
        return all(ast.unparse(s) == f"print({result}.stderr)" for s in statement.body[:-1]) and (
            ast.unparse(statement.body[-1]) == f"raise SystemExit({result}.returncode)"
        )
    return False


def _generated_script(body, index, script_source):
    # A CSV preview may precede this block. Require fresh bindings and an
    # uninterrupted mkdir -> write -> checked launch in the same action.
    if index < 4:
        return None
    match body[index - 3 : index + 1]:
        case [
            ast.Assign(targets=[ast.Name(id=directory)], value=base),
            mkdir,
            ast.Assign(
                targets=[ast.Name(id=name)],
                value=ast.BinOp(left=ast.Name(id=parent), op=ast.Div(), right=ast.Constant(value=str(leaf))),
            ),
            ast.Expr(value=writer),
        ] if parent == directory and name != directory:
            pass
        case _:
            return None
    root = _literal_path(base)
    if not root or not re.fullmatch(r"\w[\w.-]*(?:/\w[\w.-]*)*", root) or not re.fullmatch(r"[\w-][\w.-]*\.py", leaf):
        return None
    path = f"{root}/{leaf}"
    start = index + 1
    while start < len(body) and isinstance(body[start], ast.Import):
        start += 1
    modules = {a.name for s in body[:start] if isinstance(s, ast.Import) for a in s.names if not a.asname}
    module_name = None
    if {"subprocess", "sys"} <= modules and _checked_launch(body[start:], name):
        module_name = "__main__"
    elif start < len(body) and "runpy" in modules:
        launch = _run_path(body[start], {name: path})
        if launch and launch[0] == path:
            module_name = launch[1]
    if (
        not any(ast.unparse(s) == "from pathlib import Path" for s in body[: index - 3])
        or ast.unparse(mkdir) not in {f"{directory}.mkdir(exist_ok={v})" for v in (True, False)}
        or _script_io(writer, "write_text", {name: path}) != path
        or not module_name
    ):
        return None
    source = _archived_script(script_source, path, ".py")
    match writer.args[0]:
        case ast.Constant(value=str(text)) if text == source:
            return text, module_name
        case ast.Call(
            func=ast.Attribute(value=ast.Constant(value=str(template)), attr="replace"),
            args=[ast.Constant(value=str(old)), ast.Constant(value=str(new))],
            keywords=[],
        ):
            # Bound the expansion by the size of the published file.
            if source and len(source) == len(template) + template.count(old) * (len(new) - len(old)):
                if template.replace(old, new) == source:
                    return source, module_name
    return None


def _version_header(node):
    """Build a literal pattern for comments with version fields, without evaluating expressions."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return re.escape(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        parts = [node.left, node.right]
    elif isinstance(node, ast.JoinedStr):
        parts = node.values
    else:
        if isinstance(node, ast.FormattedValue) and node.conversion == -1 and node.format_spec is None:
            node = node.value
        if ast.unparse(node) in {
            "sys.version.split()[0]",
            "__import__('sys').version.split()[0]",
            "platform.python_version()",
            "__import__('platform').python_version()",
        }:
            return r"\d++\.\d++\.\d++"
        if isinstance(node, ast.Attribute) and node.attr == "__version__" and isinstance(node.value, ast.Name):
            return r"\d++(?:\.\d++){1,3}+"
        return None
    patterns = [_version_header(part) for part in parts]
    return "".join(patterns) if None not in patterns else None


def _verified_body(written, literals, archived):
    script = _script_text(written, literals)
    if script:
        return script if script == archived else None
    if not isinstance(written, ast.BinOp) or not isinstance(written.op, ast.Add):
        return None
    script = _script_text(written.right, literals)
    if not archived or not script or not archived.endswith(script):
        return None
    header = archived[: -len(script)]
    if not header.endswith("\n") or not all(line.startswith("#") for line in header.splitlines()):
        return None
    pattern = _version_header(written.left)
    return script if pattern and re.fullmatch(pattern, header) else None


def _namespace_source(prefix, namespace, script_source):
    """Resolve only direct run_path or literal compile/exec bindings."""
    match prefix[-1]:
        case ast.Assign(
            targets=[ast.Name(id=name)],
            value=ast.Call(
                func=ast.Attribute(value=ast.Name(id="runpy"), attr="run_path"),
                args=[ast.Constant(value=str(path))],
                keywords=[],
            ),
        ) if name == namespace:
            if all(isinstance(s, (ast.Import, ast.ImportFrom)) for s in prefix[:-1]) and any(
                ast.unparse(s) == "import runpy" for s in prefix[:-1]
            ):
                return _archived_script(script_source, path, ".py"), "<run_path>"
        case ast.Expr(value=ast.Call(func=ast.Name(id="exec"), args=[compiled, ast.Name(id=name)], keywords=[])) if (
            name == namespace and len(prefix) >= 3
        ):
            if not all(isinstance(s, (ast.Import, ast.ImportFrom)) for s in prefix[:-3]):
                return None
            match compiled:
                case ast.Call(
                    func=ast.Name(id="compile"),
                    args=[ast.Name(id=src), ast.Constant(value=str(path)), ast.Constant(value="exec")],
                    keywords=[],
                ):
                    pass
                case _:
                    return None
            match prefix[-3:-1]:
                case [
                    ast.Assign(targets=[ast.Name(id=var)], value=ast.Constant(value=str(script))),
                    ast.Assign(
                        targets=[ast.Name(id=ns)],
                        value=ast.Dict(keys=[ast.Constant(value="__name__")], values=[ast.Constant(value=str(module))]),
                    ),
                ] if var == src and ns == namespace and ns != var:
                    if _archived_script(script_source, path, ".py") == script:
                        return script, module
    return None


def _read_only_check(statement):
    if not isinstance(statement, (ast.Assert, ast.Expr)):
        return False
    return all(
        not isinstance(node, ast.Call)
        or ast.unparse(node.func) == "print"
        or bool(_literal_path(node))
        or isinstance(node.func, ast.Attribute)
        and node.func.attr in {"read_text", "is_file"}
        for node in ast.walk(statement)
    )


def _namespace_main(body, script_source):
    for index, step in enumerate(body):
        match step:
            case ast.Expr(
                value=ast.Call(func=ast.Subscript(value=ast.Name(id=name), slice=ast.Constant(value="main")))
            ):
                pass
            case _:
                continue
        read_only_tail = all(_read_only_check(stmt) for stmt in body[index + 1 :])
        # Only literal path arguments may be set between loading and calling main.
        while index:
            arg = body[index - 1]
            if not (
                isinstance(arg, ast.Assign)
                and len(arg.targets) == 1
                and isinstance(arg.targets[0], ast.Name)
                and arg.targets[0].id != name
                and _literal_path(arg.value)
            ):
                break
            index -= 1
        if index:
            # exec is bound to literal bytes, whereas run_path depends on the file at launch.
            if isinstance(body[index - 1], ast.Assign) and not read_only_tail:
                return None
            return _namespace_source(body[:index], name, script_source)
    return None


def _input_preview(statement, paths):
    for node in ast.walk(statement):
        if isinstance(node, (ast.Return, ast.FunctionDef, ast.ClassDef, ast.While, ast.For)):
            return False
        if isinstance(node, ast.Raise) and not (
            isinstance(node.exc, ast.Call) and ast.unparse(node.exc.func) == "ValueError"
        ):
            return False
        if isinstance(node, ast.Call):
            name = ast.unparse(node.func)
            if name.endswith(".open") and (
                node.args or any(k.arg not in {"encoding", "newline"} for k in node.keywords)
            ):
                return False
            if name.endswith(".open") and not (
                isinstance(node.func.value, ast.Name) and paths.get(node.func.value.id, "").startswith("uploads/")
            ):
                return False
            if name.split(".")[-1] not in {
                "open",
                "DictReader",
                "list",
                "float",
                "count",
                "array",
                "isfinite",
                "all",
                "any",
                "len",
                "unique",
                "ValueError",
                "str",
                "strip",
                "read",
                "readlines",
            }:
                return False
    return True


def _edited_launch(value, name, tail, paths, script_source):
    # A repaired file can supply evidence only when saved and launched immediately.
    match value, tail:
        case (
            ast.Call(
                func=ast.Attribute(value=reader, attr="replace"),
                args=[ast.Constant(value=str(old)), ast.Constant(value=str(new))],
                keywords=[],
            ),
            [ast.Expr(value=writer), launch],
        ) if old and new:
            path = _script_io(reader, "read_text", paths)
            if not path or _script_io(writer, "write_text", paths) != path:
                return None
            if ast.unparse(writer.args[0]) != name or _run_path(launch, paths) != (path, "__main__"):
                return None
            script = _archived_script(script_source, path, ".py")
            if script and new in script and old not in script:
                return script, "__main__"
    return None


def _executed_script(body, script_source):
    if (index := _generated_writer(body)) is not None:
        return _generated_script(body, index, script_source)
    # Keep all bindings local to one action and stop at the first unknown statement.
    literals = {}
    paths = {}
    reserved = _SCRIPT_NAMES.copy()
    imports = set()
    for index, statement in enumerate(body):
        match statement:
            case ast.Import() | ast.ImportFrom():
                bindings = _import_bindings(statement)
                if bindings & (reserved - _SCRIPT_NAMES):
                    return None
                reserved.update(bindings)
                if isinstance(statement, ast.Import):
                    imports.update(f"import {alias.name}" for alias in statement.names if not alias.asname)
                else:
                    imports.add(ast.unparse(statement))
            case ast.Expr() if "import matplotlib" in imports and ast.unparse(statement) == "matplotlib.use('Agg')":
                continue
            case ast.Assign(targets=[ast.Name(id=name)], value=value):
                if name in reserved:
                    return None
                reserved.add(name)
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    literals[name] = value.value
                elif path := _literal_path(value):
                    paths[name] = path
                elif {"from pathlib import Path", "import runpy"} <= imports:
                    return _edited_launch(value, name, body[index + 1 :], paths, script_source)
                else:
                    return None
            case (
                ast.With(items=[ast.withitem(context_expr=ast.Call(func=ast.Attribute(attr="open")))])
                | ast.If(body=[ast.Raise(exc=ast.Call(func=ast.Name(id="ValueError")))], orelse=[])
            ) if not literals:
                if not _input_preview(statement, paths):
                    return None
            case ast.Expr() if "import runpy" in imports and (launch := _run_path(statement, paths)):
                if all(_read_only_check(step) for step in body[index + 1 :]):
                    script = _archived_script(script_source, launch[0], ".py")
                    if script:
                        return script, launch[1]
                return None
            case ast.Expr(value=writer) if index + 1 < len(body):
                break
            case _:
                return None
    else:
        return None

    path = _script_io(writer, "write_text", paths)
    if not path:
        if index + 2 == len(body) and isinstance(body[-1], ast.Expr) and "from pathlib import Path" in imports:
            writer = body[-1].value
            path = _script_io(writer, "write_text", paths)
            if path and (compiled := _compiled_source(statement, path, paths)):
                script = _verified_body(writer.args[0], literals, _archived_script(script_source, path, ".py"))
                if script and _script_text(compiled[0], literals) == script:
                    return script, "__main__" if compiled[1] else _SESSION_NAME
        return None
    archived = _archived_script(script_source, path, ".py")
    written = _verified_body(writer.args[0], literals, archived)
    if not written and index + 3 == len(body) and isinstance(body[-1], ast.Expr):
        # Some sessions save the literal, run it, then prepend version comments.
        annotated = body[-1].value
        if _script_io(annotated, "write_text", paths) == path:
            written = _verified_body(annotated.args[0], literals, archived)
            if _script_text(writer.args[0], literals) != written:
                return None
    if not written:
        return None
    index += 1
    if ast.unparse(body[index]) == "import runpy":
        imports.add("import runpy")
        index += 1
    if index == len(body) - 2 and "import sys" in imports and _launch_argv(body):
        index += 1
    if "import runpy" in imports and index < len(body):
        launch = _run_path(body[index], paths)
        if launch and launch[0] == path and all(_read_only_check(step) for step in body[index + 1 :]):
            return written, launch[1]
    # A version label can vary, but the attribute must be from this import.
    match body[index : index + 2]:
        case [ast.Import(names=[ast.alias(name=module, asname=None)]), ast.Expr(value=report)]:
            if not module.isidentifier() or module in reserved:
                return None
            match report:
                case ast.Call(
                    func=ast.Name(id="print"),
                    args=[ast.Constant(value=str()), ast.Attribute(value=ast.Name(id=name), attr="__version__")],
                    keywords=[],
                ) if name == module:
                    pass
                case _:
                    return None
            index += 2
    if index >= len(body):
        return None
    compiled = _compiled_source(body[index], path, paths)
    if compiled is None:
        return None
    source, explicit_main = compiled
    if _script_io(source, "read_text", paths) != path and _script_text(source, literals) != written:
        return None
    return written, "__main__" if explicit_main else _SESSION_NAME


_COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


class _PythonHints(ast.NodeTransformer):
    def __init__(self, module_name):
        self.module_name = module_name
        self.functions = {}
        self.calls = set()
        self.paths = {}
        self.scripts = []
        self.checked_runs = set()

    def _path(self, node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return self.paths.get(node.id)
        if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords:
            if ast.unparse(node.func) in {"Path", "pathlib.Path", "str"}:
                return self._path(node.args[0])
        return None

    def _record_script(self, node):
        options = {k.arg: k.value for k in node.keywords}
        if options.keys() & {None, "cwd", "executable", "shell"} or len(node.args) != 1:
            return
        args = node.args[0]
        if not isinstance(args, (ast.List, ast.Tuple)) or len(args.elts) < 2:
            return
        program = args.elts[0]
        if ast.unparse(program) == "sys.executable" or (
            isinstance(program, ast.Constant)
            and isinstance(program.value, str)
            and re.fullmatch(r"python(?:3(?:\.\d+)?)?", program.value)
        ):
            self.scripts.append(self._path(args.elts[1]))

    def visit_Module(self, node):
        # Fold constant branches before deciding whether later statements are reachable.
        active = []
        for statement in node.body:
            visited = self.visit(statement)
            if visited is None:
                continue
            active.extend(visited if isinstance(visited, list) else [visited])
            if not active:
                continue
            last = active[-1]
            if isinstance(last, (ast.Return, ast.Raise)):
                break
            if (
                isinstance(last, ast.Expr)
                and isinstance(last.value, ast.Call)
                and ast.unparse(last.value.func) in {"exit", "quit", "sys.exit", "os._exit"}
            ):
                break
        node.body = active
        return node

    def visit_FunctionDef(self, node):
        self.functions[node.name] = node.body
        return None

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Assign(self, node):
        for target in node.targets:
            if isinstance(target, ast.Name):
                self.functions.pop(target.id, None)
                self.paths[target.id] = self._path(node.value)
        if isinstance(node.value, ast.Lambda) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            self.functions[node.targets[0].id] = [ast.Expr(node.value.body)]
            return None
        return self.generic_visit(node)

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name):
            name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            name = node.func.attr
            if node in self.checked_runs:
                self._record_script(node)
        else:
            return self.generic_visit(node)
        self.calls.add(name)
        # A reference passed to print or inspect does not call a helper.
        inspecting = isinstance(node.func, ast.Attribute) and getattr(node.func.value, "id", None) == "inspect"
        if not inspecting and name not in {"print", "repr", "str", "getsource", "signature"}:
            self.calls.update(arg.id for arg in node.args if isinstance(arg, ast.Name))
        return self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            return ast.Constant(_literal_hint(node.value))
        if isinstance(node.value, bytes):
            return ast.Constant(b"")
        return node

    def _literal(self, node):
        if isinstance(node, ast.Name) and node.id == "__name__":
            return self.module_name
        return ast.literal_eval(node)

    def _condition(self, node):
        # Only fold known literals. Never resolve user functions or evaluate source.
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            value = self._condition(node.operand)
            return None if value is None else not value
        if isinstance(node, ast.BoolOp):
            stop = isinstance(node.op, ast.Or)
            unknown = False
            for operand in node.values:
                value = self._condition(operand)
                if value is stop:
                    return stop
                unknown |= value is None
            return None if unknown else not stop
        try:
            if isinstance(node, ast.Compare):
                left = self._literal(node.left)
                for index, op in enumerate(node.ops):
                    compare = _COMPARISONS.get(type(op))
                    if compare is None:
                        return None
                    right = self._literal(node.comparators[index])
                    if not compare(left, right):
                        # Chained comparisons short-circuit even outside a branch.
                        node.ops = node.ops[: index + 1]
                        node.comparators = node.comparators[: index + 1]
                        return False
                    left = right
                return True
            return bool(self._literal(node))
        except (ValueError, TypeError):
            return None

    def visit_Compare(self, node):
        self._condition(node)
        return self.generic_visit(node)

    def visit_If(self, node):
        condition = self._condition(node.test)
        if condition is None:
            return self.generic_visit(node)
        if any(isinstance(part, ast.Call) for part in ast.walk(node.test)):
            # A known outcome can still require calls before a short circuit.
            empty = ast.Constant(None) if isinstance(node, ast.IfExp) else [ast.Pass()]
            if condition:
                node.orelse = empty
            else:
                node.body = empty
            return self.generic_visit(node)
        branch = node.body if condition else node.orelse
        if isinstance(node, ast.IfExp):
            return self.visit(branch)
        return self.visit(ast.Module(body=branch, type_ignores=[])).body

    visit_IfExp = visit_If
    visit_While = visit_If

    def visit_BoolOp(self, node):
        for index, value in enumerate(node.values):
            if self._condition(value) is isinstance(node.op, ast.Or):
                node.values = node.values[: index + 1]
                break
        return self.generic_visit(node)

    def visit_Try(self, node):
        # A successful action cannot attest to calls protected by a swallowing handler.
        if any(not isinstance(handler.body[-1], ast.Raise) for handler in node.handlers):
            return self.visit(ast.Module(body=node.finalbody, type_ignores=[])).body
        return self.generic_visit(node)

    visit_TryStar = visit_Try

    def visit_With(self, node):
        for item in node.items:
            expr = item.context_expr
            if isinstance(expr, ast.Call) and ast.unparse(expr.func) in {"suppress", "contextlib.suppress"}:
                return None
        return self.generic_visit(node)


def _direct_main(tree):
    definitions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main"]
    if len(definitions) != 1 or definitions[0].decorator_list:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and ast.unparse(node.func) in {"globals", "locals", "vars", "exec", "eval"}:
            return False
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, (ast.Store, ast.Del))
            and ast.unparse(node.value) == "main"
        ):
            return False
        if isinstance(node, ast.Name) and node.id == "main" and isinstance(node.ctx, (ast.Store, ast.Del)):
            return False
        if isinstance(node, (ast.MatchAs, ast.MatchStar, ast.ExceptHandler)) and node.name == "main":
            return False
        if isinstance(node, (ast.Import, ast.ImportFrom)) and _import_bindings(node) & {"main", "*"}:
            return False
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.name == "main"
            and node is not definitions[0]
        ):
            return False
    return not any(isinstance(node, (ast.Yield, ast.YieldFrom)) for node in ast.walk(definitions[0]))


def _python_hints(sources, script_source=None, *, module_name="__main__", call_main=False):
    # A later successful Python action can invoke a helper defined in an earlier one.
    hints = _PythonHints(module_name)
    shadowed = False
    for source in sources:
        hints.calls.clear()
        try:
            tree = ast.parse(dedent(source))
        except (SyntaxError, ValueError):
            continue
        if script_source and not shadowed:
            shadowed = _shadows_execution(tree)
            if not shadowed:
                namespace = _namespace_main(tree.body, script_source)
                if executed := namespace or _executed_script(tree.body, script_source):
                    script, script_name = executed
                    if script:
                        yield from _python_hints([script], module_name=script_name, call_main=bool(namespace))
        if call_main:
            if not _direct_main(tree):
                continue
            hints.calls.add("main")
        hints.checked_runs = set(_checked_runs(tree.body))
        yield ast.unparse(hints.visit(tree))
        while pending := hints.calls.intersection(hints.functions):
            for name in pending:
                body = hints.functions.pop(name)
                yield ast.unparse(hints.visit(ast.Module(body=body, type_ignores=[])))
        for path in hints.scripts:
            if script := _archived_script(script_source, path, ".py"):
                yield from _python_hints([script])
        hints.scripts.clear()


def _archived_script(script_source, path, suffix):
    if not script_source or not path or not path.lower().endswith(suffix) or path.startswith("-"):
        return None
    if any(part in {"", ".", ".."} for part in path.removeprefix("./").split("/")):
        return None
    return script_source(path)


_PYTHON = re.compile(r"(?:[\w./-]+/)?python(?:\d+(?:\.\d+)*)?")
_HEREDOC = (
    r"""<<(?P<tabs>-)?[ \t]*(?P<quote>['"]?)(?P<end>\w+)(?P=quote)[ \t]*\n"""
    r"""(?ms:(?P<body>.*?)^(?(tabs)\t*)(?P=end)$)"""
)
_WRITER = re.compile(
    r"(?:\s|#[^\n]*\n)*(?P<strict>set[ \t]+(?:-e|-eu|-euo[ \t]+pipefail)[ \t]*\n\s*)?"
    r"""(?:python(?:3(?:\.\d+)?)?[ \t]+-c[ \t]+(?P<quote_probe>['"])import (?P<lib>\w+);[ \t]*"""
    r"print\((?P=lib)\.__version__\)(?P=quote_probe)[ \t]*\n[ \t]*)?"
    r"(?:pwd[ \t]*\n[ \t]*)?"
    r"(?:mkdir[ \t]+-p[ \t]+(?P<directory>\w[\w.-]*(?:/\w[\w.-]*)*)[ \t]*\n[ \t]*)?"
    r"(?(strict)(?:set[ \t]+-C[ \t]*\n[ \t]*)?)"
    r"(?P<noclobber>\([ \t]*set[ \t]+-C[ \t]*;[ \t]*)?"
    r"cat[ \t]*>[ \t]*(?:\./)?(?P<path>(?(directory)(?P=directory)/)[\w.-]+\.py)[ \t]*"
    + _HEREDOC
    + r"(?(noclobber)\n[ \t]*\))"
)
# Only a single literal invocation can redirect its output without masking its status.
_LOGGED_SCRIPT = re.compile(r"\s*([\w./-]+(?:[ \t]+[\w./-]+)+)[ \t]+>[ \t]*[\w-][\w.-]*\.log(?:[ \t]+2>&1)?\s*")
# Match whole words before interpreting operators. Reject expansions and ||.
_SHELL_TOKEN = re.compile(
    rf"""(?P<stdin>{_HEREDOC})|"""
    r"(?P<report>>[ \t]+[\w.-]+(?:/[\w.-]+)*\.txt[ \t]*\n\Z)|"
    r"""(?<!\S)#[^\n]*|&&|[;\n]|\|(?!\|)|"""
    r"""(?:[\w./,:=+@%-]|'[^']*'|"(?:[^"\\$`]|\\.)*")+|(?P<unsupported>[^ \t])"""
)
_VERIFY = {"cat", "file", "ls", "test"}
_PREPARATION = _VERIFY | {"echo", "grep", "head", "printf", "pwd", "sed", "tail", "true", "wc"}
_FIELD_TEST = r"(?:NR|FNR|NF|\$\d+)\s*(?:==|!=|<=|>=|<|>)\s*\d+(?:\.\d+)?"
_ROW_FILTER = re.compile(rf"{_FIELD_TEST}(?:\s*(?:&&|\|\|)\s*{_FIELD_TEST})*")


def _is_output_check(args):
    if args in (["pwd"], ["<environment-report>"]):
        return True
    if args[0] != "awk":
        return args[0] in _VERIFY or bool(_PYTHON.fullmatch(args[0]))
    # Allow numeric row selection, never an arbitrary awk program or action block.
    return (
        len(args) == 4
        and args[1] in {"-F,", "-F\\t"}
        and bool(_ROW_FILTER.fullmatch(args[2].strip()))
        and bool(re.fullmatch(r"[\w./-]+\.(?:csv|tsv)", args[3]))
    )


def _heredoc_body(match):
    return re.sub(r"(?m)^\t+", "", match["body"]) if match["tabs"] else match["body"]


def _bash_commands(source):
    """Keep each command's following operator and treat Python stdin as inline code."""
    commands = []
    args = []
    for match in _SHELL_TOKEN.finditer(source + "\n"):
        token = match[0]
        if match.lastgroup == "unsupported":
            return []
        if match.lastgroup == "report":
            # A final Python environment report may redirect stdout to a text file.
            if len(args) != 3 or not _PYTHON.fullmatch(args[0]) or args[1] != "-c":
                return []
            # Preserve the boundary without crediting an environment probe as computation.
            commands.append((["<environment-report>"], "\n"))
            break
        if match.lastgroup == "stdin":
            if not args or not _PYTHON.fullmatch(args[0]) or args[1:] not in ([], ["-"]):
                return []
            args[1:] = ["-c", _heredoc_body(match)]
            continue
        if token.startswith("#"):
            continue
        if token in {";", "\n", "|", "&&"}:
            if args:
                commands.append((args, token))
                args = []
        else:
            args.append(shlex.split(token)[0])
    for args, _ in commands:
        # Numeric thread caps affect scheduling but cannot select an interpreter or script.
        while len(args) > 1 and re.fullmatch(r"(?:OPENBLAS|OMP|MKL|NUMEXPR)_NUM_THREADS=[1-9]\d*", args[0]):
            args.pop(0)
    return commands


def _bash_python(source, script_source=None, unconfirmed=None):
    writer = _WRITER.match(source)
    invocation = source[writer.end() :] if writer else source
    logged = writer and _LOGGED_SCRIPT.fullmatch(invocation)
    commands = _bash_commands(logged[1] if logged else invocation.rstrip("\n"))
    if not commands:
        return
    if writer:
        # A failed noclobber write must stop the outer shell before Python runs.
        if writer["noclobber"] and not writer["strict"]:
            return
        script = _heredoc_body(writer)
        args, op = commands[0]
        if len(commands) == 2 and args[:2] == ["sed", "-i"] and len(args) == 4 and args[3] == writer["path"]:
            # Only accept one line replacement when the full edited bytes match the archive.
            edit = re.fullmatch(r"/([\w .()]+)/c\\([^\n\\]+)", args[2])
            if not edit or not writer["quote"] or op not in {"\n", ";", "&&"}:
                return
            lines = script.splitlines(keepends=True)
            changed = [i for i, line in enumerate(lines) if edit[1] in line]
            if len(changed) != 1:
                return
            lines[changed[0]] = edit[2] + "\n"
            script = "".join(lines)
            if _archived_script(script_source, writer["path"], ".py") != script:
                return
            commands = commands[1:]
            args, op = commands[0]
        if len(args) < 2 or not _PYTHON.fullmatch(args[0]) or args[1].removeprefix("./") != writer["path"] or op == "|":
            return
        if (writer["strict"] or writer["directory"] or logged) and not writer["quote"]:
            return
        # Matching bytes identify the script, but a later check can mask its exit status.
        if writer["strict"] or writer["directory"] or logged or len(commands) > 1:
            if any(not _is_output_check(cmd) for cmd, _ in commands[1:]):
                return
            if _archived_script(script_source, writer["path"], ".py") != script:
                return
        # A standalone command under errexit or a final, unbroken && chain
        # must have succeeded for this action to return zero.
        if (writer["strict"] and op in {";", "\n"}) or all(sep == "&&" for _, sep in commands[:-1]):
            yield script
        elif unconfirmed is not None:
            unconfirmed.append(f"later shell command may mask exit status of {writer['path']}")
        commands = commands[1:]
        if not commands:
            return

    first, op = commands[0]
    errexit = first in (["set", "-e"], ["set", "-eu"], ["set", "-euo", "pipefail"]) and op in {";", "\n"}
    if errexit:
        commands = commands[1:]
    # A successful list proves the final && chain. With errexit it also
    # proves standalone commands, but not a short-circuited AND list.
    tail = len(commands) - 1
    while tail > 0 and commands[tail - 1][1] == "&&":
        tail -= 1
    for index, (args, op) in enumerate(commands):
        if not _PYTHON.fullmatch(args[0]):
            if args[0] not in _PREPARATION:
                return
            continue
        standalone = op in {";", "\n"} and (not index or commands[index - 1][1] in {";", "\n"})
        if len(args) < 2 or index < tail and not (errexit and standalone):
            continue
        if args[1] == "-c" and len(args) >= 3:
            yield args[2]
        elif script := _archived_script(script_source, args[1], ".py"):
            yield script


def _r_expression_end(source, start):
    # Strings and comments have already been masked. Skip nested calls and blocks.
    depth = 0
    for i in range(start, len(source)):
        char = source[i]
        if not depth and char in ";\n,)}":
            return i
        if not depth and char in " \t" and re.match(r"[ \t]else\b", source[i:]):
            return i
        if char in "({[":
            depth += 1
        elif char in ")}]":
            depth -= 1
            if not depth and source[start] in "({":
                return i + 1
    return len(source)


def _r_active(source):
    # The executor runs R noninteractively. Keep only the selected arm of known conditions.
    def comparison(match):
        equal = int(match[2]) == int(match[4])
        result = equal if match[3] == "==" else not equal
        return f"{match[1]}({str(result).upper()})"

    source = re.sub(
        r"\b(if|while)\s*\(\s*(\d{1,15})\s*(==|!=)\s*(\d{1,15})\s*\)",
        comparison,
        source,
    )
    control = re.compile(
        r"(?<![\w.])(?:(?:quote|expression|substitute)\s*\("
        r"|(?:if|while)\s*\(\s*(!?)\s*(TRUE|T|1|FALSE|F|0|interactive\s*\(\s*\))\s*\)\s*)"
    )
    pos = 0
    while match := control.search(source, pos):
        pos = match.start()
        if not match[2]:
            end = _r_expression_end(source, match.end() - 1)
            source = source[:pos] + " " + source[end:]
            continue
        active = (match[2] in {"TRUE", "T", "1"}) != bool(match[1])
        stop = _r_expression_end(source, match.end())
        alternative = re.compile(r"\s*else\b\s*").match(source, stop)
        if active:
            if alternative:
                source = source[:stop] + " " + source[_r_expression_end(source, alternative.end()) :]
            pos = match.end()
        else:
            source = source[:pos] + " " + source[alternative.end() if alternative else stop :]
    return source


def _r_balanced(source):
    stack = []
    pairs = {")": "(", "}": "{", "]": "["}
    for char in source:
        if char in "({[":
            stack.append(char)
        elif char in pairs and (not stack or stack.pop() != pairs[char]):
            return False
    return not stack


def _r_hints(source, script_source=None):
    literals = []

    def mask(match):
        if not match[1] or match[1] == "`":
            return ""
        literals.append(match[0][1:-1])
        return f"\x00{len(literals) - 1}\x00"

    if "\x00" in source:
        return ""
    source = re.sub(r"""(?s)(['"`])(?:\\.|(?!\1)[^\\])*\1|#[^\n]*""", mask, source)
    if re.search(r"""['"`]""", source) or not _r_balanced(source):
        return ""
    source = _r_active(source)
    calls = set(re.findall(r"([\w.]+)\s*\(", source))
    for match in reversed(list(re.finditer(r"([\w.]+)\s*(?:<-|=)\s*function\s*\([^)]*\)\s*", source))):
        if match[1] not in calls:
            source = source[: match.start()] + " " + source[_r_expression_end(source, match.end()) :]
    scripts = []
    for match in re.finditer(
        r"(?<![\w.$@])source\s*\(\s*(?:file\s*=\s*)?\x00(\d+)\x00"
        r"(?:\s*,\s*local\s*=\s*(?:TRUE|FALSE))?\s*\)",
        source,
    ):
        if script := _archived_script(script_source, literals[int(match[1])], ".r"):
            scripts.append(_r_hints(script))
    code = re.sub(r"\x00(\d+)\x00", lambda m: _literal_hint(literals[int(m[1])]), source)
    return "\n".join([code, *scripts])


def method_hints(actions, *, script_source=None, unconfirmed=None, preserve_case=False):
    python = []
    parts = []
    for language, source in actions:
        if language == "python":
            python.append(source)
        elif language == "r":
            parts.append(_r_hints(source, script_source))
        elif language == "bash":
            for script in _bash_python(source, script_source, unconfirmed):
                parts.extend(_python_hints([script]))
    parts.extend(_python_hints(python, script_source, module_name=_SESSION_NAME))
    text = "\n".join(parts)
    return text if preserve_case else text.lower()
