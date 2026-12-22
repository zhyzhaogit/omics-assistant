"""Retrieval resource normalization helpers for Biomni A1."""

from __future__ import annotations

import glob
import os
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

DEFAULT_TOOL_MODULE = "biomni.tool.scRNA_tools"


def _find_module_for_tool(tool_name: str, module2api: dict[str, list[dict[str, Any]]] | None) -> str | None:
    for module_name, apis in (module2api or {}).items():
        for api in apis:
            if api.get("name") == tool_name:
                return module_name
    return None


def build_retrieval_tool_descriptions(
    tools: list[Any],
    module2api: dict[str, list[dict[str, Any]]] | None,
    *,
    default_module: str = DEFAULT_TOOL_MODULE,
) -> dict[str, list[dict[str, Any]]]:
    """Group selected retrieval tools by module for A1 system prompt generation."""
    tool_desc: dict[str, list[dict[str, Any]]] = {}
    for tool in tools:
        if isinstance(tool, dict):
            module_name = tool.get("module") or _find_module_for_tool(str(tool.get("name")), module2api)
            if not module_name:
                module_name = default_module
            tool["module"] = module_name
            tool_dict = tool
        else:
            tool_name = getattr(tool, "name", str(tool))
            module_name = getattr(tool, "module_name", None) or _find_module_for_tool(tool_name, module2api)
            if not module_name:
                module_name = default_module
            tool.module_name = module_name
            tool_dict = {
                "name": tool_name,
                "description": getattr(tool, "description", ""),
                "parameters": getattr(tool, "parameters", {}),
                "module": module_name,
            }

        tool_desc.setdefault(module_name, []).append(tool_dict)
    return tool_desc


def selected_resource_names_from_retrieval(
    selected_resources: dict[str, list[Any]],
    *,
    know_how_loader: Any,
    log: Callable[[str], None] = print,
) -> dict[str, list[Any]]:
    """Normalize retriever output into names/full documents for A1 prompts."""
    selected_resources_names: dict[str, list[Any]] = {
        "tools": selected_resources["tools"],
        "data_lake": [],
        "libraries": [lib["name"] if isinstance(lib, dict) else lib for lib in selected_resources["libraries"]],
        "know_how": [],
    }

    for item in selected_resources["data_lake"]:
        if isinstance(item, dict):
            selected_resources_names["data_lake"].append(item["name"])
        elif isinstance(item, str) and ": " in item:
            selected_resources_names["data_lake"].append(item.split(": ")[0])
        else:
            selected_resources_names["data_lake"].append(item)

    if "know_how" in selected_resources and selected_resources["know_how"]:
        log("\n📚 Know-How Documents Retrieved:")
        for item in selected_resources["know_how"]:
            if not isinstance(item, dict):
                continue
            doc_id = item["id"]
            doc = know_how_loader.get_document_by_id(doc_id)
            if doc:
                log(f"  ✓ {doc['name']}")
                selected_resources_names["know_how"].append(
                    {
                        "id": doc["id"],
                        "name": doc["name"],
                        "description": doc["description"],
                        "content": doc["content_without_metadata"],
                        "metadata": doc["metadata"],
                    }
                )
    else:
        log("\n📚 Know-How: None retrieved for this query")

    return selected_resources_names


def build_retrieval_resource_inventory(
    *,
    tool_registry: Any | None,
    biomni_data_path: str,
    data_lake_dict: dict[str, str],
    library_content_dict: dict[str, str],
    know_how_loader: Any,
    custom_data: dict[str, dict[str, Any]] | None = None,
    custom_software: dict[str, dict[str, Any]] | None = None,
) -> dict[str, list[Any]]:
    """Build the resource inventory passed to A1's prompt-based retriever."""
    all_tools = tool_registry.tools if tool_registry is not None and hasattr(tool_registry, "tools") else []
    all_tools = [
        t for t in all_tools if getattr(t, "name", t.get("name") if isinstance(t, dict) else "") != "run_python_repl"
    ]

    data_lake_path = os.path.join(biomni_data_path, "data_lake")
    data_lake_items = [os.path.basename(path) for path in glob.glob(os.path.join(data_lake_path, "*"))]
    data_lake_descriptions = [
        {"name": item, "description": data_lake_dict.get(item, f"Data lake item: {item}")} for item in data_lake_items
    ]
    if custom_data:
        for name, info in custom_data.items():
            data_lake_descriptions.append({"name": name, "description": info["description"]})

    library_descriptions = [
        {"name": lib_name, "description": lib_desc} for lib_name, lib_desc in library_content_dict.items()
    ]
    if custom_software:
        for name, info in custom_software.items():
            if not any(lib["name"] == name for lib in library_descriptions):
                library_descriptions.append({"name": name, "description": info["description"]})

    return {
        "tools": all_tools,
        "data_lake": data_lake_descriptions,
        "libraries": library_descriptions,
        "know_how": know_how_loader.get_document_summaries(),
    }
