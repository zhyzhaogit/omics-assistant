"""Collect one response per synthetic case. Generated source is never run here."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

from scripts import eval_domain
from scripts.benchmark_cases import Case, cases

INSTRUCTIONS = {
    "direct": "Return only the requested CSV contents, including the header. Do not use tools.",
    "python": (
        "Return only Python source using the standard library. Read the named inputs in the current directory "
        "and write the requested CSV file there."
    ),
}

# Use the same configured model client as the workbench without exporting credentials.
INVOKE = """
import json, os, sys, time
from langchain_core.messages import HumanMessage
from services.agent_runtime.app.native_agent.adapter import _default_llm_factory
model = _default_llm_factory()
started = time.monotonic()
reply = model.invoke([HumanMessage(content=sys.stdin.read())])
print(json.dumps(dict(model=os.environ["BIOMNI_LLM_MODEL"], temperature=float(os.getenv("BIOMNI_TEMPERATURE","0.2")),
    seconds=time.monotonic()-started, content=reply.text, usage=reply.usage_metadata)))
"""


def model_prompt(case: Case, arm: str) -> str:
    files = "\n".join(f"{name}\n{data.decode()}" for name, data in case.files.items())
    return f"{case.prompt}\n{INSTRUCTIONS[arm]}\n\n{files}"


def workbench(case: Case, url: str) -> dict:
    content = b""

    def grade(artifacts, fetch, answer, truth):
        nonlocal content
        matches = [a for a in artifacts if a["name"] == case.output]
        if len(matches) == 1:
            content = fetch(matches[0])
        return [eval_domain.Check("csv", case.grade(content))]

    task = {
        "name": case.name,
        "prompt": case.prompt,
        "bundle": lambda: ([(name, data, "text/csv") for name, data in case.files.items()], None),
        "grader": grade,
    }
    result = eval_domain.run_task_live(task, url, 600)
    return {
        "content": content.decode(errors="replace"),
        "checks": {check.name: check.ok for check in result.checks},
        "seconds": result.duration_s,
        "calls": result.generate_calls,
        "tools": result.tool_calls,
        "usage": {key: getattr(result, key) for key in ("input_tokens", "output_tokens", "total_tokens")},
        "complete": result.token_usage_complete,
        "input_sha256": result.input_sha256,
    }


def collect(case: Case, arm: str, target: str) -> dict:
    if arm in INSTRUCTIONS:
        response = subprocess.run(
            ["docker", "exec", "-i", target, "python", "-c", INVOKE],
            input=model_prompt(case, arm),
            text=True,
            capture_output=True,
            timeout=600,
            check=True,
        )
        row = json.loads(response.stdout)
        row["input_sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in case.files.items()}
    else:
        row = workbench(case, target)
    row["prompt_sha256"] = hashlib.sha256(case.prompt.encode()).hexdigest()
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=[*INSTRUCTIONS, "base", "candidate"])
    parser.add_argument("target", help="Model container for direct/python, Fusion URL for base/candidate")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    folder = args.directory / args.arm
    folder.mkdir(parents=True, exist_ok=True)
    for case in cases():
        path = folder / f"{case.name}.json"
        if path.exists():
            continue
        row = collect(case, args.arm, args.target)
        with NamedTemporaryFile(mode="w", dir=folder) as output:
            json.dump(row, output)
            output.flush()
            path.hardlink_to(output.name)
        print(case.name, round(row["seconds"], 1), row.get("checks"), flush=True)


if __name__ == "__main__":
    main()
