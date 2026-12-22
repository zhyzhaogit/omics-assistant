#!/usr/bin/env python3
"""Install skill *documents*, or audit an existing library; never execute assets.

    python scripts/install_skills.py SOURCE [DESTINATION] [--strict-references]
    python scripts/install_skills.py --audit .runtime/know_how

The default destination is .runtime/know_how. Scripts/references are checked at
the source, not copied or declared runnable. Different existing bytes are an
error: review updates in a separate destination before switching the mount.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
import tempfile
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.skill_catalog import CATALOG_NAME, audit_catalog, document_record, safe_file

HASH_SUFFIX_RE = re.compile(r"__[0-9a-f]{8}$")


def install(source_dir: Path, target_dir: Path, *, strict_references: bool = False) -> int:
    """Preflight the whole batch, then publish documents and the catalog last."""
    if source_dir.is_symlink() or not source_dir.is_dir():
        raise ValueError(f"Skills source is missing or a symlink: {source_dir}")
    if any(parent.is_symlink() for parent in (target_dir, *target_dir.parents)):
        raise ValueError("Skill destination must not contain symlinks")
    prepared: dict[str, tuple[bytes, dict]] = {}
    for directory in sorted(source_dir.iterdir()):
        if not (directory / "SKILL.md").exists():
            continue
        name = HASH_SUFFIX_RE.sub("", directory.name)
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name) or name.isupper():
            raise ValueError(f"Unsafe skill name: {name}")
        if name in prepared:
            raise ValueError(f"Duplicate normalized skill ID: {name}")
        document = safe_file(source_dir, f"{directory.name}/SKILL.md")
        data = document.read_bytes()
        record = document_record(directory, "SKILL.md", source_root=directory, data=data)
        if strict_references and any(not ref["source_present"] for ref in record["references"]):
            raise ValueError(f"Missing local skill reference: {name}")
        record.update(
            id=name, path=f"{name}.md", source={"path": str(document.absolute())}, provenance_status="recorded"
        )
        for reference in record["references"]:
            reference["installed_present"] = False
        destination = safe_file(target_dir, record["path"])
        if destination.exists() and destination.read_bytes() != data:
            raise ValueError(f"Skill destination conflict: {name}; review in a separate destination")
        prepared[name] = (data, record)
    if not prepared:
        raise ValueError(f"No SKILL.md found under: {source_dir}")
    payloads = {record["path"]: data for data, record in prepared.values()}
    target_dir.mkdir(parents=True, exist_ok=True)
    lock = target_dir / ".install.lock"
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    handle = os.fdopen(fd, "r+")
    created = []
    try:
        # Kernel-owned locks disappear on process exit, unlike sentinel locks.
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Read under the publication lock, not a stale pre-lock snapshot.
        existing = audit_catalog(target_dir)["documents"]
        merged = {record["id"]: record for record in existing}
        merged.update({name: record for name, (_, record) in prepared.items()})
        catalog = {
            "schema_version": 1,
            "installation_mode": "documents_only",
            "documents": [merged[name] for name in sorted(merged)],
        }
        payloads[CATALOG_NAME] = (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        with tempfile.TemporaryDirectory(prefix=".install-", dir=target_dir) as staging:
            for name, data in payloads.items():
                Path(staging, name).write_bytes(data)
            for name in payloads:
                destination = safe_file(target_dir, name)
                if name != CATALOG_NAME and destination.exists():
                    if destination.read_bytes() != payloads[name]:
                        raise ValueError(f"Skill destination conflict: {name}")
                    continue
                os.replace(Path(staging, name), destination)
                if name != CATALOG_NAME:
                    created.append(destination)
    except Exception:
        for path in created:
            path.unlink()
        raise
    finally:
        handle.close()
    return len(prepared)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path)
    parser.add_argument(
        "target", nargs="?", type=Path, default=Path(__file__).resolve().parent.parent / ".runtime/know_how"
    )
    parser.add_argument("--strict-references", action="store_true")
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    try:
        if args.audit:
            if args.source:
                parser.error("--audit does not accept a source")
            report = audit_catalog(args.audit)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            incomplete = any(not ref["installed_present"] for doc in report["documents"] for ref in doc["references"])
            return int(args.strict_references and incomplete)
        if args.source is None:
            parser.error("provide a source or --audit DIRECTORY")
        count = install(args.source, args.target, strict_references=args.strict_references)
        print(f"Installed {count} skill documents; scripts are not installed or approved for execution.")
        return 0
    except (OSError, ValueError) as exc:
        print(f"Skill library error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
