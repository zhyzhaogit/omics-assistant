"""Loader for know-how documents."""

import glob
import os
from pathlib import Path


def _format_category_label(raw: str) -> str:
    return " ".join(part.capitalize() for part in raw.replace("_", "-").split("-") if part)


def _list_bundle_subfiles(bundle_dir: Path, subdir: str) -> list[str]:
    target = bundle_dir / subdir
    if not target.is_dir() or target.is_symlink():
        return []
    files: list[str] = []
    for item in sorted(target.rglob("*")):
        if item.is_symlink() or not item.is_file():
            continue
        if any(part.startswith(".") or part == "__pycache__" for part in item.relative_to(bundle_dir).parts):
            continue
        files.append(item.relative_to(bundle_dir).as_posix())
    return files


class KnowHowLoader:
    """Load and manage know-how documents for the agent."""

    def __init__(self, know_how_dir: str | None = None):
        """Initialize the know-how loader.

        Args:
            know_how_dir: Directory containing know-how documents.
                         If None, uses the default know_how directory.

        """
        if know_how_dir is None:
            # BIOMNI_KNOW_HOW_DIR points at an installed skill library
            # (see scripts/install_skills.py); fall back to package docs.
            current_dir = Path(__file__).parent
            know_how_dir = os.getenv("BIOMNI_KNOW_HOW_DIR") or str(current_dir)

        self.know_how_dir = know_how_dir
        self.documents = {}
        self._load_documents()

    def _load_documents(self):
        """Load markdown documents and directory-bundle skills (**/SKILL.md) from know_how_dir."""
        root = Path(self.know_how_dir)
        if not root.is_dir():
            return

        # 1. Top-level standalone *.md documents
        pattern = os.path.join(self.know_how_dir, "*.md")
        for filepath in sorted(glob.glob(pattern)):
            filename = os.path.basename(filepath)
            filename_without_ext = os.path.splitext(filename)[0]

            # Skip README, QUICK_START, and other meta documentation (all caps filenames)
            if filename.upper() in ["README.MD", "QUICK_START.MD"] or filename_without_ext.isupper():
                continue

            with open(filepath, encoding="utf-8", errors="replace") as f:
                content = f.read()

            title, description, metadata = self._extract_metadata(content, filename)
            if "short_description" in metadata and metadata["short_description"]:
                description = metadata["short_description"]

            doc_id = filename_without_ext
            self.documents[doc_id] = {
                "id": doc_id,
                "name": title,
                "description": description,
                "content": content,
                "content_without_metadata": self._strip_metadata(content),
                "filepath": filepath,
                "metadata": metadata,
            }

        # 2. Nested directory-bundle skills (e.g. library/<category>/<skill_id>/SKILL.md)
        for skill_md in sorted(root.rglob("SKILL.md")):
            if skill_md.is_symlink() or not skill_md.is_file():
                continue
            rel_parts = skill_md.relative_to(root).parts
            if any(part.startswith(".") or part == "__pycache__" for part in rel_parts):
                continue
            bundle_dir = skill_md.parent
            doc_id = bundle_dir.name
            if not doc_id or doc_id in self.documents:
                continue

            content = skill_md.read_text(encoding="utf-8", errors="replace")
            title, description, metadata = self._extract_metadata(content, f"{doc_id}.md")
            if "short_description" in metadata and metadata["short_description"]:
                description = metadata["short_description"]

            scripts = _list_bundle_subfiles(bundle_dir, "scripts")
            references = _list_bundle_subfiles(bundle_dir, "references")
            assets = _list_bundle_subfiles(bundle_dir, "assets")
            resolved_dir = str(bundle_dir.resolve())
            rel_bundle_parts = bundle_dir.relative_to(root).parts
            category = _format_category_label(rel_bundle_parts[-2]) if len(rel_bundle_parts) >= 2 else None

            stripped = self._strip_metadata(content)
            if scripts or references or assets:
                counts: list[str] = []
                if scripts:
                    counts.append(f"{len(scripts)} script(s)")
                if references:
                    counts.append(f"{len(references)} reference(s)")
                if assets:
                    counts.append(f"{len(assets)} asset(s)")
                bundle_header = (
                    f"> Skill bundle root (read-only): `{resolved_dir}`\n"
                    f"> Bundled files: {', '.join(counts)}. "
                    f"Resolve relative `scripts/`, `references/`, and `assets/` paths against `{resolved_dir}`."
                )
                stripped = f"{bundle_header}\n\n{stripped}"

            self.documents[doc_id] = {
                "id": doc_id,
                "name": title,
                "description": description,
                "content": content,
                "content_without_metadata": stripped,
                "filepath": str(skill_md),
                "skill_dir": resolved_dir,
                "category": category,
                "scripts": scripts,
                "references": references,
                "assets": assets,
                "metadata": metadata,
            }

    def _extract_metadata(self, content: str, filename: str) -> tuple[str, str, dict]:
        """Extract title, description, and metadata from markdown content.

        Args:
            content: Markdown content
            filename: Filename (used as fallback for title)

        Returns:
            Tuple of (title, description, metadata_dict)

        """
        lines = content.split("\n")

        # Extract title (first h1)
        title = None
        for line in lines:
            if line.startswith("# "):
                title = line[2:].strip()
                break

        if title is None:
            # Fallback to filename
            title = filename.replace("_", " ").replace(".md", "").title()

        # Extract metadata section
        metadata = {}
        in_metadata = False
        current_field = None

        for _i, line in enumerate(lines):
            if line.startswith("## Metadata"):
                in_metadata = True
                continue
            elif in_metadata:
                if line.startswith("##") and "Metadata" not in line:
                    # End of metadata section
                    break
                elif line.startswith("**") and "**:" in line:
                    # New metadata field (e.g., **Authors**:)
                    field_match = line.split("**")[1]
                    current_field = field_match.lower().replace(" ", "_")
                    # Get the value after the colon if it exists on the same line
                    colon_idx = line.find("**:")
                    if colon_idx != -1:
                        value_part = line[colon_idx + 3 :].strip()
                        if value_part:
                            metadata[current_field] = value_part
                        else:
                            metadata[current_field] = ""
                elif current_field and line.strip() and not line.startswith("---"):
                    # Continuation of current field
                    if current_field not in metadata:
                        metadata[current_field] = ""
                    if line.startswith("- "):
                        # List item
                        if metadata[current_field]:
                            metadata[current_field] += ", " + line[2:].strip()
                        else:
                            metadata[current_field] = line[2:].strip()
                    elif not line.startswith("```"):
                        # Regular text
                        if metadata[current_field]:
                            metadata[current_field] += " " + line.strip()
                        else:
                            metadata[current_field] = line.strip()

        # Extract description (content under ## Overview or first paragraph)
        description = ""
        in_overview = False
        overview_lines = []

        for _i, line in enumerate(lines):
            if line.startswith("## Overview"):
                in_overview = True
                continue
            elif in_overview:
                if line.startswith("##"):
                    # End of overview section
                    break
                elif line.strip():
                    overview_lines.append(line.strip())

        if overview_lines:
            description = " ".join(overview_lines)
        else:
            # Fallback: get first non-empty paragraph after title
            found_title = False
            for line in lines:
                if line.startswith("# "):
                    found_title = True
                    continue
                if found_title and line.strip() and not line.startswith("#"):
                    description = line.strip()
                    break

        # Limit description length
        if len(description) > 200:
            description = description[:197] + "..."

        return title, description, metadata

    def _strip_metadata(self, content: str) -> str:
        """Strip the metadata section from document content.

        Args:
            content: Full document content with metadata

        Returns:
            Content without metadata section

        """
        lines = content.split("\n")
        result_lines = []
        in_metadata = False
        skip_until_separator = False
        found_first_h1 = False

        for line in lines:
            # Track first H1 (title)
            if line.startswith("# ") and not found_first_h1:
                result_lines.append(line)
                found_first_h1 = True
                continue

            # Detect metadata section start
            if line.startswith("## Metadata"):
                in_metadata = True
                continue

            # Skip separator lines before and after metadata
            if line.strip() == "---":
                if not in_metadata:
                    # This might be the separator before metadata
                    skip_until_separator = True
                    continue
                else:
                    # This is the separator after metadata
                    in_metadata = False
                    skip_until_separator = False
                    continue

            # Skip lines in metadata section
            if in_metadata or skip_until_separator:
                # Check if we hit another H2 (end of metadata)
                if line.startswith("##") and "Metadata" not in line:
                    in_metadata = False
                    skip_until_separator = False
                    result_lines.append(line)
                continue

            # Keep all other lines
            result_lines.append(line)

        # Join and clean up extra blank lines
        result = "\n".join(result_lines)

        # Remove excessive blank lines (more than 2 consecutive)
        while "\n\n\n\n" in result:
            result = result.replace("\n\n\n\n", "\n\n\n")

        return result.strip()

    def get_all_documents(self) -> list[dict]:
        """Get all know-how documents as a list.

        Returns:
            List of document dictionaries with keys: id, name, description, content

        """
        return list(self.documents.values())

    def get_document_by_id(self, doc_id: str) -> dict | None:
        """Get a specific know-how document by ID.

        Args:
            doc_id: Document identifier

        Returns:
            Document dictionary or None if not found

        """
        return self.documents.get(doc_id)

    def get_document_summaries(self) -> list[dict]:
        """Get summaries of all documents (without full content).

        Returns:
            List of document summaries with keys: id, name, description

        """
        return [
            {"id": doc["id"], "name": doc["name"], "description": doc["description"]} for doc in self.documents.values()
        ]

    def add_custom_document(self, doc_id: str, name: str, description: str, content: str, metadata: dict | None = None):
        """Add a custom know-how document programmatically.

        Args:
            doc_id: Unique identifier for the document
            name: Document title
            description: Brief description
            content: Full document content
            metadata: Optional metadata dictionary (authors, license, etc.)

        """
        if metadata is None:
            metadata = {}

        self.documents[doc_id] = {
            "id": doc_id,
            "name": name,
            "description": description,
            "content": content,
            "filepath": None,
            "metadata": metadata,
        }

    def get_document_metadata(self, doc_id: str) -> dict | None:
        """Get metadata for a specific document.

        Args:
            doc_id: Document identifier

        Returns:
            Metadata dictionary or None if not found

        """
        doc = self.documents.get(doc_id)
        return doc.get("metadata", {}) if doc else None

    def print_document_info(self, doc_id: str):
        """Print formatted information about a document including metadata.

        Args:
            doc_id: Document identifier

        """
        doc = self.documents.get(doc_id)
        if not doc:
            print(f"Document '{doc_id}' not found")
            return

        print("=" * 70)
        print(f"📚 {doc['name']}")
        print("=" * 70)
        print(f"\nDescription: {doc['description']}")

        metadata = doc.get("metadata", {})
        if metadata:
            print("\n" + "-" * 70)
            print("METADATA")
            print("-" * 70)

            # Display key metadata fields
            if "authors" in metadata:
                print(f"Authors: {metadata['authors']}")
            if "affiliations" in metadata:
                print(f"Affiliations: {metadata['affiliations']}")
            if "version" in metadata:
                print(f"Version: {metadata['version']}")
            if "last_updated" in metadata:
                print(f"Last Updated: {metadata['last_updated']}")
            if "license" in metadata:
                print(f"License: {metadata['license']}")
            if "commercial_use" in metadata:
                print(f"Commercial Use: {metadata['commercial_use']}")
            if "status" in metadata:
                print(f"Status: {metadata['status']}")

        print("=" * 70)

    def remove_document(self, doc_id: str):
        """Remove a know-how document.

        Args:
            doc_id: Document identifier

        """
        if doc_id in self.documents:
            del self.documents[doc_id]

    def reload(self):
        """Reload all documents from disk."""
        self.documents = {}
        self._load_documents()
