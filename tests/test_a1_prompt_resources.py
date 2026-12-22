from biomni.agent.prompt_resources import (
    format_custom_data_resources,
    format_custom_software_resources,
    format_custom_tool_resources,
    format_default_data_lake_resources,
    format_default_library_resources,
    format_know_how_documents,
    format_prompt_item_with_description,
    partition_default_prompt_resources,
)


def test_format_prompt_item_with_description_handles_empty_existing_and_short_descriptions():
    assert format_prompt_item_with_description("file.csv", "") == "file.csv: Data lake item: file.csv"
    assert format_prompt_item_with_description("file.csv: existing", "ignored") == "file.csv: existing"
    assert format_prompt_item_with_description("scanpy", "single-cell toolkit") == "scanpy: single-cell toolkit"


def test_format_prompt_item_with_description_wraps_long_descriptions():
    description = " ".join(["word"] * 25)

    formatted = format_prompt_item_with_description("dataset", description, max_line_length=24)

    assert formatted.startswith("dataset:\n  ")
    assert "\n  " in formatted
    assert all(len(line.strip()) <= 24 for line in formatted.splitlines()[1:])


def test_partition_default_prompt_resources_filters_custom_names_from_mixed_items():
    resources = ["default.csv", "custom.csv", {"name": "custom_dict.csv"}, {"name": "default_dict.csv"}]
    custom_resources = ["custom.csv", {"name": "custom_dict.csv"}]

    assert partition_default_prompt_resources(resources, custom_resources) == [
        "default.csv",
        {"name": "default_dict.csv"},
    ]


def test_format_default_data_lake_resources_preserves_existing_and_uses_descriptions():
    resources = ["rna.csv", "already: described", {"name": "meta.tsv"}]
    descriptions = {"rna.csv": "RNA counts", "meta.tsv": "metadata"}

    assert format_default_data_lake_resources(resources, descriptions) == [
        "rna.csv: RNA counts",
        "already: described",
        "meta.tsv: metadata",
    ]


def test_format_default_library_resources_preserves_comma_formatted_string_list():
    assert format_default_library_resources(["scanpy, seurat"], {"scanpy": "single cell"}) == ["scanpy, seurat"]
    assert format_default_library_resources(["scanpy", {"name": "seurat"}], {"scanpy": "single cell"}) == [
        "scanpy: single cell",
        "seurat: Software library: seurat",
    ]


def test_format_custom_resources_and_know_how_match_a1_prompt_semantics():
    assert format_custom_tool_resources(
        [
            {"name": "align", "description": "align reads", "module": "omics"},
            "plain_tool",
        ]
    ) == ["🔧 align (from omics): align reads", "🔧 plain_tool"]
    assert format_custom_data_resources([{"name": "cohort", "description": "patient table"}, "raw.csv"], {}) == [
        "📊 cohort: patient table",
        "📊 raw.csv: Custom data: raw.csv",
    ]
    assert format_custom_software_resources([{"name": "DESeq2", "description": "bulk RNA"}, "scanpy"], {}) == [
        "⚙️ DESeq2: bulk RNA",
        "⚙️ scanpy: Custom software: scanpy",
    ]
    assert format_know_how_documents([{"name": "QC", "content": "keep raw counts"}, "ignore me"]) == [
        "📚 QC:\nkeep raw counts"
    ]


def test_build_priority_custom_resources_section_is_empty_without_custom_resources():
    from biomni.agent.prompt_resources import build_priority_custom_resources_section

    assert build_priority_custom_resources_section([], [], [], []) == ""


def test_build_priority_custom_resources_section_orders_know_how_tools_data_and_software():
    from biomni.agent.prompt_resources import build_priority_custom_resources_section

    section = build_priority_custom_resources_section(
        know_how_docs=["📚 QC:\ncontent"],
        custom_tools=["🔧 align (from omics): align reads"],
        custom_data=["📊 cohort: patient table"],
        custom_software=["⚙️ DESeq2: bulk RNA"],
    )

    assert "PRIORITY CUSTOM RESOURCES" in section
    assert section.index("📚 KNOW-HOW DOCUMENTS") < section.index("🔧 CUSTOM TOOLS")
    assert section.index("🔧 CUSTOM TOOLS") < section.index("📊 CUSTOM DATA")
    assert section.index("📊 CUSTOM DATA") < section.index("⚙️ CUSTOM SOFTWARE")
    assert "📚 QC:\ncontent" in section
    assert "🔧 align (from omics): align reads" in section
    assert section.rstrip().endswith("===============================")


def test_prompt_resource_introductions_differ_for_initial_and_retrieval_prompts():
    from biomni.agent.prompt_resources import get_prompt_resource_introductions

    initial = get_prompt_resource_introductions(is_retrieval=False)
    retrieval = get_prompt_resource_introductions(is_retrieval=True)

    assert initial.import_instruction == ""
    assert "import the function location" in initial.function_intro
    assert "most relevant functions" in retrieval.function_intro
    assert "MUST first import" in retrieval.import_instruction


def test_build_priority_custom_resources_section_escapes_format_braces_in_dynamic_content():
    from biomni.agent.prompt_resources import build_priority_custom_resources_section

    section = build_priority_custom_resources_section(
        know_how_docs=["📚 Guide:\nFiles use {TAXID} tokens"],
        custom_tools=[],
        custom_data=[],
        custom_software=[],
    )

    assert "{TAXID}" in section.format()


def test_build_configure_prompt_inputs_merges_default_and_custom_resources():
    from biomni.agent.prompt_resources import (
        build_configure_custom_data,
        build_configure_custom_software,
        build_configure_custom_tools,
        build_configure_data_lake_items,
        build_configure_know_how_docs,
        build_configure_library_items,
    )

    assert build_configure_data_lake_items(
        ["counts.csv"],
        {"counts.csv": "counts table"},
        {"custom.csv": {"description": "custom cohort"}},
    ) == [
        {"name": "counts.csv", "description": "counts table"},
        {"name": "custom.csv", "description": "custom cohort"},
    ]
    assert build_configure_library_items(["scanpy"], {"DESeq2": {"description": "bulk RNA"}}) == [
        "scanpy",
        "DESeq2",
    ]
    assert build_configure_custom_tools({"align": {"description": "align reads", "module": "omics"}}) == [
        {"name": "align", "description": "align reads", "module": "omics"}
    ]
    assert build_configure_custom_data({"custom.csv": {"description": "custom cohort"}}) == [
        {"name": "custom.csv", "description": "custom cohort"}
    ]
    assert build_configure_custom_software({"DESeq2": {"description": "bulk RNA"}}) == [
        {"name": "DESeq2", "description": "bulk RNA"}
    ]
    docs = {
        "qc": {
            "id": "qc",
            "name": "QC",
            "description": "quality",
            "content_without_metadata": "use raw counts",
            "metadata": {"source": "local"},
        }
    }
    assert build_configure_know_how_docs(docs) == [
        {
            "id": "qc",
            "name": "QC",
            "description": "quality",
            "content": "use raw counts",
            "metadata": {"source": "local"},
        }
    ]
