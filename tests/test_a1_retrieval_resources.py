from biomni.agent.retrieval_resources import selected_resource_names_from_retrieval


class FakeKnowHowLoader:
    def __init__(self):
        self.docs = {
            "doc-1": {
                "id": "doc-1",
                "name": "Protocol A",
                "description": "desc",
                "content_without_metadata": "steps",
                "metadata": {"source": "unit"},
            }
        }

    def get_document_by_id(self, doc_id):
        return self.docs.get(doc_id)


def test_selected_resource_names_normalizes_data_lake_libraries_and_know_how():
    messages = []

    selected = selected_resource_names_from_retrieval(
        {
            "tools": [{"name": "tool_a"}],
            "data_lake": [
                {"name": "matrix.csv", "description": "counts"},
                "already_named: with description",
                "plain.txt",
            ],
            "libraries": [{"name": "scanpy"}, "pandas"],
            "know_how": [{"id": "doc-1"}, {"id": "missing"}],
        },
        know_how_loader=FakeKnowHowLoader(),
        log=messages.append,
    )

    assert selected == {
        "tools": [{"name": "tool_a"}],
        "data_lake": ["matrix.csv", "already_named", "plain.txt"],
        "libraries": ["scanpy", "pandas"],
        "know_how": [
            {
                "id": "doc-1",
                "name": "Protocol A",
                "description": "desc",
                "content": "steps",
                "metadata": {"source": "unit"},
            }
        ],
    }
    assert any("Protocol A" in message for message in messages)


def test_selected_resource_names_handles_empty_know_how():
    messages = []

    selected = selected_resource_names_from_retrieval(
        {"tools": [], "data_lake": [], "libraries": [], "know_how": []},
        know_how_loader=FakeKnowHowLoader(),
        log=messages.append,
    )

    assert selected == {"tools": [], "data_lake": [], "libraries": [], "know_how": []}
    assert messages == ["\n📚 Know-How: None retrieved for this query"]


class FakeToolRegistry:
    tools = [{"name": "tool_a"}]


class FakeKnowHowSummaries:
    def get_document_summaries(self):
        return [{"id": "doc-1", "name": "Protocol"}]


def test_build_retrieval_resource_inventory_includes_defaults_and_custom_items(tmp_path):
    from biomni.agent.retrieval_resources import build_retrieval_resource_inventory

    data_lake = tmp_path / "data_lake"
    data_lake.mkdir()
    (data_lake / "matrix.csv").write_text("gene,count\n", encoding="utf-8")

    resources = build_retrieval_resource_inventory(
        tool_registry=FakeToolRegistry(),
        biomni_data_path=str(tmp_path),
        data_lake_dict={"matrix.csv": "expression matrix"},
        library_content_dict={"scanpy": "single-cell analysis"},
        know_how_loader=FakeKnowHowSummaries(),
        custom_data={"custom.tsv": {"description": "custom table"}},
        custom_software={"custom_pkg": {"description": "custom package"}},
    )

    assert resources == {
        "tools": [{"name": "tool_a"}],
        "data_lake": [
            {"name": "matrix.csv", "description": "expression matrix"},
            {"name": "custom.tsv", "description": "custom table"},
        ],
        "libraries": [
            {"name": "scanpy", "description": "single-cell analysis"},
            {"name": "custom_pkg", "description": "custom package"},
        ],
        "know_how": [{"id": "doc-1", "name": "Protocol"}],
    }


def test_build_retrieval_tool_descriptions_adds_modules_for_dicts_and_objects():
    from types import SimpleNamespace

    from biomni.agent.retrieval_resources import build_retrieval_tool_descriptions

    object_tool = SimpleNamespace(name="obj_tool", description="object desc", parameters={"x": "int"})
    dict_tool = {"name": "dict_tool", "description": "dict desc"}
    missing_tool = {"name": "missing_tool"}

    tool_desc = build_retrieval_tool_descriptions(
        [dict_tool, object_tool, missing_tool],
        module2api={
            "biomni.tool.rna": [{"name": "dict_tool"}],
            "biomni.tool.obj": [{"name": "obj_tool"}],
        },
    )

    assert dict_tool["module"] == "biomni.tool.rna"
    assert object_tool.module_name == "biomni.tool.obj"
    assert missing_tool["module"] == "biomni.tool.scRNA_tools"
    assert tool_desc == {
        "biomni.tool.rna": [{"name": "dict_tool", "description": "dict desc", "module": "biomni.tool.rna"}],
        "biomni.tool.obj": [
            {"name": "obj_tool", "description": "object desc", "parameters": {"x": "int"}, "module": "biomni.tool.obj"}
        ],
        "biomni.tool.scRNA_tools": [{"name": "missing_tool", "module": "biomni.tool.scRNA_tools"}],
    }
