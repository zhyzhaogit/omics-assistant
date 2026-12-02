import pytest
from services.mcp_registry import McpServerSpec, load_mcp_registry_from_env, parse_mcp_servers_config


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
