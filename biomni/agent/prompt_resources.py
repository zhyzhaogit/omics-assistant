"""System-prompt resource formatting helpers for Biomni A1."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

ResourceItem = str | Mapping[str, Any]


@dataclass(frozen=True)
class PromptResourceIntroductions:
    function_intro: str
    data_lake_intro: str
    library_intro: str
    import_instruction: str


def format_prompt_item_with_description(name: str, description: str | None, *, max_line_length: int = 80) -> str:
    """Format a resource name/description pair for A1 system prompts."""
    if not description:
        description = f"Data lake item: {name}"
    if isinstance(name, str) and ": " in name:
        return name
    if len(description) <= max_line_length:
        return f"{name}: {description}"

    wrapped_desc: list[str] = []
    current_line = ""
    for word in description.split():
        if len(current_line) + len(word) + 1 <= max_line_length:
            current_line = f"{current_line} {word}" if current_line else word
        else:
            wrapped_desc.append(current_line)
            current_line = word
    if current_line:
        wrapped_desc.append(current_line)
    return f"{name}:\n  " + "\n  ".join(wrapped_desc)


def _resource_name(item: ResourceItem) -> str:
    if isinstance(item, Mapping):
        return str(item.get("name", ""))
    return str(item)


def _resource_name_set(items: Sequence[ResourceItem] | None) -> set[str]:
    if not items:
        return set()
    return {_resource_name(item) for item in items}


def partition_default_prompt_resources(
    resources: Sequence[ResourceItem],
    custom_resources: Sequence[ResourceItem] | None,
) -> list[ResourceItem]:
    """Return prompt resources that are not shadowed by user-selected custom resources."""
    custom_names = _resource_name_set(custom_resources)
    return [item for item in resources if _resource_name(item) not in custom_names]


def format_default_data_lake_resources(
    resources: Sequence[ResourceItem],
    descriptions: Mapping[str, str],
) -> list[str]:
    """Format non-custom data lake resources for the A1 system prompt."""
    formatted: list[str] = []
    for item in resources:
        if isinstance(item, str) and ": " in item:
            formatted.append(item)
            continue
        name = _resource_name(item)
        description = descriptions.get(name, f"Data lake item: {name}")
        formatted.append(format_prompt_item_with_description(name, description))
    return formatted


def format_default_library_resources(
    resources: Sequence[ResourceItem],
    descriptions: Mapping[str, str],
) -> list[str]:
    """Format non-custom software/library resources for the A1 system prompt."""
    if all(isinstance(item, str) for item in resources):
        if resources and "," in str(resources[0]):
            return [str(item) for item in resources]

    formatted: list[str] = []
    for item in resources:
        name = _resource_name(item)
        description = descriptions.get(name, f"Software library: {name}")
        formatted.append(format_prompt_item_with_description(name, description))
    return formatted


def format_custom_tool_resources(custom_tools: Sequence[ResourceItem] | None) -> list[str]:
    """Format custom tool highlights for the A1 system prompt."""
    formatted: list[str] = []
    for tool in custom_tools or []:
        if isinstance(tool, Mapping):
            name = tool.get("name", "Unknown")
            desc = tool.get("description", "")
            module = tool.get("module", "custom_tools")
            formatted.append(f"🔧 {name} (from {module}): {desc}")
        else:
            formatted.append(f"🔧 {str(tool)}")
    return formatted


def format_custom_data_resources(
    custom_data: Sequence[ResourceItem] | None,
    descriptions: Mapping[str, str],
) -> list[str]:
    """Format custom data highlights for the A1 system prompt."""
    formatted: list[str] = []
    for item in custom_data or []:
        if isinstance(item, Mapping):
            name = str(item.get("name", "Unknown"))
            desc = item.get("description", "")
        else:
            name = str(item)
            desc = descriptions.get(name, f"Custom data: {name}")
        formatted.append(f"📊 {format_prompt_item_with_description(name, desc)}")
    return formatted


def format_custom_software_resources(
    custom_software: Sequence[ResourceItem] | None,
    descriptions: Mapping[str, str],
) -> list[str]:
    """Format custom software highlights for the A1 system prompt."""
    formatted: list[str] = []
    for item in custom_software or []:
        if isinstance(item, Mapping):
            name = str(item.get("name", "Unknown"))
            desc = item.get("description", "")
        else:
            name = str(item)
            desc = descriptions.get(name, f"Custom software: {name}")
        formatted.append(f"⚙️ {format_prompt_item_with_description(name, desc)}")
    return formatted


def format_know_how_documents(know_how_docs: Sequence[ResourceItem] | None) -> list[str]:
    """Format know-how documents with full content for the A1 system prompt."""
    formatted: list[str] = []
    for doc in know_how_docs or []:
        if isinstance(doc, Mapping):
            name = doc.get("name", "Unknown")
            content = str(doc.get("content", ""))
            skill_dir = doc.get("skill_dir")
            if isinstance(skill_dir, str) and skill_dir and skill_dir not in content:
                content = f"> Skill bundle root (read-only): `{skill_dir}`\n\n{content}"
            formatted.append(f"📚 {name}:\n{content}")
    return formatted


def _escape_format_braces(text: str) -> str:
    return text.replace("{", "{{").replace("}", "}}")


def build_priority_custom_resources_section(
    know_how_docs: Sequence[str],
    custom_tools: Sequence[str],
    custom_data: Sequence[str],
    custom_software: Sequence[str],
) -> str:
    """Build the highlighted custom-resource prompt section."""
    if not any([know_how_docs, custom_tools, custom_data, custom_software]):
        return ""

    section = """

PRIORITY CUSTOM RESOURCES
===============================
IMPORTANT: The following custom resources have been specifically added for your use.
    PRIORITIZE using these resources as they are directly relevant to your task.
    Always consider these FIRST and in the meantime using default resources.

"""

    if know_how_docs:
        know_how_text = "\n\n".join(_escape_format_braces(item) for item in know_how_docs)
        section += f"""
📚 KNOW-HOW DOCUMENTS (BEST PRACTICES & PROTOCOLS - ALREADY LOADED):
{know_how_text}

IMPORTANT: These documents are ALREADY AVAILABLE in your context. You do NOT need to
retrieve them or "review" them as a separate step. You can DIRECTLY reference and use
the information from these documents to answer questions, provide protocols, suggest
parameters, and offer troubleshooting guidance.

These documents contain expert knowledge, protocols, and troubleshooting guidance.
Reference them directly for experimental design, methodology, and problem-solving.

"""

    if custom_tools:
        custom_tools_text = "\n".join(_escape_format_braces(item) for item in custom_tools)
        section += f"""
🔧 CUSTOM TOOLS (USE THESE FIRST):
{custom_tools_text}

"""

    if custom_data:
        custom_data_text = "\n".join(_escape_format_braces(item) for item in custom_data)
        section += f"""
📊 CUSTOM DATA (PRIORITIZE THESE DATASETS):
{custom_data_text}

"""

    if custom_software:
        custom_software_text = "\n".join(_escape_format_braces(item) for item in custom_software)
        section += f"""
⚙️ CUSTOM SOFTWARE (USE THESE LIBRARIES):
{custom_software_text}

"""

    section += """===============================
"""
    return section


def get_prompt_resource_introductions(*, is_retrieval: bool) -> PromptResourceIntroductions:
    """Return environment resource intro text for initial vs retrieval prompts."""
    if is_retrieval:
        return PromptResourceIntroductions(
            function_intro="Based on your query, I've identified the following most relevant functions that you can use in your code:",
            data_lake_intro="Based on your query, I've identified the following most relevant datasets:",
            library_intro="Based on your query, I've identified the following most relevant libraries that you can use:",
            import_instruction="IMPORTANT: When using any function, you MUST first import it from its module. For example:\nfrom [module_name] import [function_name]",
        )
    return PromptResourceIntroductions(
        function_intro="In your code, you will need to import the function location using the following dictionary of functions:",
        data_lake_intro="You can write code to understand the data, process and utilize it for the task. Here is the list of datasets:",
        library_intro="The environment supports a list of libraries that can be directly used. Do not forget the import statement:",
        import_instruction="",
    )


def build_configure_data_lake_items(
    data_lake_items: Sequence[str],
    descriptions: Mapping[str, str],
    custom_data: Mapping[str, Mapping[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Build data lake prompt items for initial A1 configuration."""
    items = [
        {"name": item, "description": descriptions.get(item, f"Data lake item: {item}")} for item in data_lake_items
    ]
    for name, info in (custom_data or {}).items():
        items.append({"name": name, "description": info["description"]})
    return items


def build_configure_library_items(
    library_names: Sequence[str],
    custom_software: Mapping[str, Mapping[str, Any]] | None,
) -> list[str]:
    """Build library prompt items for initial A1 configuration without duplicates."""
    items = list(library_names)
    for name in custom_software or {}:
        if name not in items:
            items.append(name)
    return items


def build_configure_custom_tools(custom_tools: Mapping[str, Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Build custom tool descriptors for initial A1 configuration."""
    return [
        {"name": name, "description": info["description"], "module": info["module"]}
        for name, info in (custom_tools or {}).items()
    ]


def build_configure_custom_data(custom_data: Mapping[str, Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Build custom data descriptors for initial A1 configuration."""
    return [{"name": name, "description": info["description"]} for name, info in (custom_data or {}).items()]


def build_configure_custom_software(
    custom_software: Mapping[str, Mapping[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Build custom software descriptors for initial A1 configuration."""
    return [{"name": name, "description": info["description"]} for name, info in (custom_software or {}).items()]


def build_configure_know_how_docs(documents: Mapping[str, Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Build know-how descriptors for initial A1 configuration."""
    items: list[dict[str, Any]] = []
    for doc in (documents or {}).values():
        entry: dict[str, Any] = {
            "id": doc["id"],
            "name": doc["name"],
            "description": doc["description"],
            "content": doc["content_without_metadata"],
            "metadata": doc["metadata"],
        }
        if doc.get("skill_dir"):
            entry["skill_dir"] = doc["skill_dir"]
        items.append(entry)
    return items
