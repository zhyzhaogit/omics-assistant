"""Helpers for parsing A1 legacy execution blocks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal


ExecutionLanguage = Literal["python", "r", "bash"]

_EXECUTE_RE = re.compile(r"<execute>(.*?)</execute>", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class A1ExecutionBlock:
    language: ExecutionLanguage
    code: str
    raw_code: str


def extract_a1_execution_block(message: str) -> A1ExecutionBlock | None:
    """Extract A1's executable code and classify the target runtime."""
    if not message:
        return None
    normalized_message = message
    if re.search(r"<execute>", normalized_message, re.IGNORECASE) and not re.search(
        r"</execute>", normalized_message, re.IGNORECASE
    ):
        normalized_message += "</execute>"

    match = _EXECUTE_RE.search(normalized_message)
    if not match:
        return None

    raw_code = match.group(1)
    code = raw_code.strip()
    if code.startswith("#!R") or code.startswith("# R code") or code.startswith("# R script"):
        return A1ExecutionBlock(
            language="r",
            code=re.sub(r"^#!R|^# R code|^# R script", "", code, count=1).strip(),
            raw_code=raw_code,
        )
    if code.startswith("#!CLI"):
        cli_command = re.sub(r"^#!CLI", "", code, count=1).strip()
        return A1ExecutionBlock(
            language="bash",
            code=cli_command.replace("\n", " "),
            raw_code=raw_code,
        )
    if code.startswith("#!BASH") or code.startswith("# Bash script"):
        return A1ExecutionBlock(
            language="bash",
            code=re.sub(r"^#!BASH|^# Bash script", "", code, count=1).strip(),
            raw_code=raw_code,
        )
    return A1ExecutionBlock(language="python", code=code, raw_code=raw_code)

