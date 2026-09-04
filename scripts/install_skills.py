#!/usr/bin/env python3
"""Install an official Biomni skills package into the know-how library.

Each skill directory (<name>__<hash>/ with a SKILL.md) is flattened into a
single <name>.md know-how document. At runtime the agent's prompt-based
retrieval selects the relevant skills per task and injects their full content
into the system prompt, mirroring the official Skill system.

Usage:
    python3 scripts/install_skills.py /path/to/biomni-skills [target_dir]

Defaults to /media/zzy/WinToUSB/biomni-next/.runtime/know_how, which the
development stack mounts read-only and exposes via BIOMNI_KNOW_HOW_DIR.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

HASH_SUFFIX_RE = re.compile(r"__[0-9a-f]{8}$")


def install(source_dir: Path, target_dir: Path) -> int:
    if not source_dir.is_dir():
        raise SystemExit(f"skills source not found: {source_dir}")
    skill_dirs = sorted(path for path in source_dir.iterdir() if (path / "SKILL.md").is_file())
    if not skill_dirs:
        raise SystemExit(f"no SKILL.md found under: {source_dir}")

    target_dir.mkdir(parents=True, exist_ok=True)
    installed = 0
    for skill_dir in skill_dirs:
        name = HASH_SUFFIX_RE.sub("", skill_dir.name)
        if not name:
            continue
        shutil.copyfile(skill_dir / "SKILL.md", target_dir / f"{name}.md")
        installed += 1

    stale = {
        path
        for path in target_dir.glob("*.md")
        if HASH_SUFFIX_RE.sub("", path.stem) not in {HASH_SUFFIX_RE.sub("", d.name) for d in skill_dirs}
    }
    for path in stale:
        path.unlink()
        print(f"removed stale: {path.name}")
    return installed


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    source = Path(sys.argv[1]).resolve()
    repo_root = Path(__file__).resolve().parent.parent
    target = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else repo_root / ".runtime" / "know_how"
    count = install(source, target)
    print(f"installed {count} skills into {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
