from pathlib import Path


def test_legacy_react_documents_external_data_lake_bootstrap():
    source = Path("biomni/agent/react.py").read_text(encoding="utf-8")

    assert "TODO: Download the data" not in source
    assert "Data lake bootstrap is external" in source
