"""Build or verify the release catalog from the reviewed coverage table and guide bytes."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in {None, ""}:
    sys.path.insert(0, str(ROOT))

from services.skill_catalog import CATALOG_NAME, DEFAULT_SKILL_DIR, audit_catalog, guide_fields, safe_file

COVERAGE = ROOT / "docs/skill-coverage.tsv"
# v2.1.1 (e6ef5eef): 90 SKILL.md parent names and two standalone Markdown stems.
HISTORICAL_IDS_SHA256 = "8f2886055de1b6b11d614c89cc3269915781a723cf619b75a6ed6a5e58a6bbeb"
ARCHIVED = {"sgRNA_design_guide"}
# Resources have a separate review boundary. Never ship a directory wholesale.
REFERENCES = {"survival-analysis-clinical": ["references/risk-table.md"]}


def reviewed_guides(coverage: Path = COVERAGE) -> dict[str, dict]:
    result = {}
    previous = set()
    with coverage.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            old_id, skill_id = row["previous_id"], row["id"]
            if old_id:
                if old_id in previous:
                    raise ValueError(f"Duplicate historical skill: {old_id}")
                previous.add(old_id)
            if old_id in ARCHIVED:
                if row["publication"] != "archive" or skill_id or row["scope"] != "archive":
                    raise ValueError(f"Unexpected publication of archived skill: {old_id}")
                continue
            if (
                row["publication"] != "included"
                or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", skill_id)
                or skill_id in result
                or row["scope"] not in {"analysis", "review", "reference", "platform"}
            ):
                raise ValueError(f"Unapproved or duplicate skill: {skill_id}")
            result[skill_id] = row
    if hashlib.sha256("\n".join(sorted(previous)).encode()).hexdigest() != HISTORICAL_IDS_SHA256:
        raise ValueError("Expected one disposition for each of the 92 historical IDs from v2.1.1")
    return result


def build_catalog(root: Path = DEFAULT_SKILL_DIR, coverage: Path = COVERAGE) -> dict:
    reviewed = reviewed_guides(coverage)
    catalog = audit_catalog(root, include_content=True)
    records = []
    for doc in catalog["documents"]:
        sid = doc["id"]
        row = reviewed.get(sid)
        if row is None or doc["path"] != f"{row['category']}/{sid}/SKILL.md":
            raise ValueError(f"Unlisted skill or wrong category: {doc['path']}")
        header, sep, body = doc["content"].removeprefix("---\n").partition("\n---\n")
        fields = guide_fields(doc["content"])
        if (
            not sep
            or f"name: {sid}" not in header.splitlines()
            or "provenance: Omics Assistant original" not in header.splitlines()
            or doc["license"]["declaration"] != "Apache-2.0"
            or fields.get("scope") != row["scope"]
            or not fields.get("requirements")
            or not fields.get("aliases")
            or not re.fullmatch(r"\d+\.\d+\.\d+", fields.get("version", ""))
            or fields.get("test_status") != "offline-catalog-tested"
            or not body.strip()
            or len(body.strip()) > 32000
        ):
            raise ValueError(f"Verify identity, scope, length and attribution for {sid}")
        expected = REFERENCES.get(sid, [])
        if (
            doc["scripts"]
            or doc["assets"]
            or doc["references_files"] != expected
            or sorted(ref["path"] for ref in doc["references"]) != expected
        ):
            raise ValueError(f"Unapproved or missing resource in {sid}")
        item = {
            "id": sid,
            "path": doc["path"],
            "sha256": doc["sha256"],
            "source": {
                "author": "Omics Assistant",
                "origin": "original",
                "version": fields["version"],
                "test_status": fields["test_status"],
            },
        }
        if expected:
            bundle = safe_file(root, doc["bundle_dir"])
            item["references"] = [
                {
                    "path": path,
                    "source_present": True,
                    "sha256": hashlib.sha256(safe_file(bundle, path).read_bytes()).hexdigest(),
                }
                for path in expected
            ]
        records.append(item)
    missing = reviewed.keys() - {doc["id"] for doc in records}
    if missing:
        raise ValueError(f"Missing reviewed guides: {sorted(missing)}")
    return {"schema_version": 1, "installation_mode": "bundles_and_documents", "documents": records}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Reject stale catalog entries without writing")
    args = parser.parse_args()
    expected = build_catalog()
    path = DEFAULT_SKILL_DIR / CATALOG_NAME
    if args.check:
        if json.loads(path.read_text(encoding="utf-8")) != expected:
            raise SystemExit("Stale skill catalog. Inspect changes and run scripts/build_skill_catalog.py")
    else:
        path.write_text(json.dumps(expected, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")
    print(f"Verified {len(expected['documents'])} first-party skill documents.")


if __name__ == "__main__":
    main()
