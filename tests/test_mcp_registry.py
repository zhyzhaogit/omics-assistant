import pytest

from services.mcp_registry import (
    McpServerSpec,
    call_mcp_tool,
    describe_mcp_registry_for_prompt,
    list_registered_mcp_servers,
    load_mcp_registry_from_env,
    parse_mcp_servers_config,
)


def test_parse_mcp_servers_config_validates_and_normalizes_specs():
    raw = """
    {
      "servers": [
        {
          "name": "uniprot-public",
          "command": ["python3", "-m", "tooluniverse_mcp"],
          "allowed_tools": ["UniProt_get_function_by_accession"],
          "timeout_seconds": 45,
          "description": "Public protein annotation lookup"
        }
      ]
    }
    """
    registry = parse_mcp_servers_config(raw)

    assert set(registry) == {"uniprot-public"}
    spec = registry["uniprot-public"]
    assert isinstance(spec, McpServerSpec)
    assert spec.command == ("python3", "-m", "tooluniverse_mcp")
    assert spec.allows_tool("UniProt_get_function_by_accession") is True
    assert spec.allows_tool("arbitrary_shell") is False
    assert spec.timeout_seconds == 45.0
    assert spec.public_dict()["name"] == "uniprot-public"


@pytest.mark.parametrize(
    "bad_raw",
    [
        "{bad json",
        '{"servers": "not-a-list"}',
        '{"servers": [{"name": "../bad", "command": ["echo"]}]}',
        '{"servers": [{"name": "ok", "command": []}]}',
        '{"servers": [{"name": "ok", "command": ["echo"], "timeout_seconds": 9999}]}',
        '{"servers": [{"name": "dup", "command": ["a"]}, {"name": "dup", "command": ["b"]}]}',
    ],
)
def test_parse_mcp_servers_config_rejects_malformed_specs(bad_raw):
    with pytest.raises(ValueError):
        parse_mcp_servers_config(bad_raw)


def test_load_mcp_registry_from_env_supports_file_path(tmp_path, monkeypatch):
    cfg = tmp_path / "mcp.json"
    cfg.write_text('[{"name": "kegg", "command": ["python3", "kegg.py"]}]', encoding="utf-8")
    monkeypatch.delenv("BIOMNI_MCP_SERVERS", raising=False)
    monkeypatch.setenv("BIOMNI_MCP_CONFIG_PATH", str(cfg))

    registry = load_mcp_registry_from_env()

    assert set(registry) == {"kegg"}
    assert registry["kegg"].allows_tool("any_tool") is True


def test_prompt_distinguishes_unrestricted_and_empty_allowlists(monkeypatch):
    monkeypatch.setenv(
        "BIOMNI_MCP_SERVERS",
        '[{"name":"open","command":["stub"]},{"name":"closed","command":["stub"],"allowed_tools":[]}]',
    )
    prompt = describe_mcp_registry_for_prompt()
    assert "`open` (tools: any)" in prompt
    assert "`closed` (tools: none)" in prompt
    assert not load_mcp_registry_from_env()["closed"].allows_tool("read")


def test_mcp_runtime_helpers_list_describe_and_enforce_whitelist(monkeypatch):
    monkeypatch.delenv("BIOMNI_MCP_CONFIG_PATH", raising=False)
    monkeypatch.delenv("BIOMNI_MCP_SERVERS", raising=False)
    assert list_registered_mcp_servers() == []
    assert describe_mcp_registry_for_prompt() == ""

    monkeypatch.setenv(
        "BIOMNI_MCP_SERVERS",
        '[{"name": "ensembl", "command": ["python3", "-m", "ensembl_mcp"], "allowed_tools": ["lookup_gene"], "description": "Gene annotation"}]',
    )
    listed = list_registered_mcp_servers()
    assert len(listed) == 1
    assert listed[0]["name"] == "ensembl"

    prompt_note = describe_mcp_registry_for_prompt()
    assert "ensembl" in prompt_note
    assert "lookup_gene" in prompt_note
    assert "from services.mcp_registry import call_mcp_tool" in prompt_note

    with pytest.raises(KeyError, match="Unknown MCP server"):
        call_mcp_tool("missing", "lookup_gene")
    with pytest.raises(PermissionError, match="not allowed"):
        call_mcp_tool("ensembl", "forbidden_tool")
