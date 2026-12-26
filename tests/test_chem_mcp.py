import json
import sys
from unittest.mock import Mock

import pytest

from services.chem_mcp import (
    compute_druglikeness,
    compute_tanimoto_similarity,
    query_chembl_target_activities,
    query_pubchem_compound,
    render_molecules_grid,
    screen_compounds_druglikeness,
)
from services.mcp_registry import call_mcp_tool


def test_compute_druglikeness_and_invalid_smiles():
    aspirin = compute_druglikeness("CC(=O)OC1=CC=CC=C1C(=O)O", name="Aspirin")
    assert aspirin["valid"] is True
    assert aspirin["molecular_formula"] == "C9H8O4"
    assert aspirin["mw"] == pytest.approx(180.16, abs=0.1)
    assert aspirin["lipinski_violations"] == 0
    assert aspirin["lipinski_pass"] is True
    assert 0.0 < aspirin["qed"] <= 1.0

    bad = compute_druglikeness("NOT_A_VALID_SMILES_///", name="BrokenMol")
    assert bad["valid"] is False
    assert "Invalid SMILES" in bad["error"]


def test_screen_compounds_lipinski_and_render_grid(tmp_path):
    candidates = [
        {"name": "Gefitinib", "smiles": "COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1", "ic50_nm": 33.0},
        {
            "name": "HeavyPeptideLike",
            "smiles": "CCCCCCCCCCCCCCCCCCCCCCCCCC(=O)NC(CC(=O)O)C(=O)NC(Cc1ccccc1)C(=O)O",
            "ic50_nm": 12.0,
        },
        {"name": "BadEntry", "smiles": "BAD_SMILES", "ic50_nm": 5.0},
    ]
    screened = screen_compounds_druglikeness(candidates)
    assert screened[0]["name"] == "Gefitinib"
    assert screened[0]["passes_filter"] is True
    assert screened[1]["name"] == "HeavyPeptideLike"
    assert screened[1]["passes_filter"] is False
    assert screened[2]["valid"] is False

    out_png = render_molecules_grid(screened[:1], tmp_path / "hits.png")
    assert out_png.is_file()
    assert out_png.read_bytes().startswith(b"\x89PNG")


def test_tanimoto_similarity_ranks_salicylate_closest_to_aspirin():
    ranked = compute_tanimoto_similarity(
        "CC(=O)OC1=CC=CC=C1C(=O)O",
        {
            "SalicylicAcid": "O=C(O)c1ccccc1O",
            "Benzene": "c1ccccc1",
            "AspirinExact": "CC(=O)Oc1ccccc1C(=O)O",
        },
    )
    assert [row["name"] for row in ranked] == ["AspirinExact", "SalicylicAcid", "Benzene"]
    assert ranked[0]["tanimoto"] == 1.0
    assert ranked[1]["tanimoto"] > ranked[2]["tanimoto"]


def test_chembl_and_pubchem_queries_parse_and_annotate(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=None):
        resp = Mock()
        resp.raise_for_status = Mock()
        if "target/search.json" in url:
            resp.json.return_value = {
                "targets": [
                    {
                        "target_chembl_id": "CHEMBL203",
                        "pref_name": "Epidermal growth factor receptor",
                        "organism": "Homo sapiens",
                        "target_type": "SINGLE PROTEIN",
                    }
                ]
            }
        elif "activity.json" in url:
            resp.json.return_value = {
                "activities": [
                    {
                        "molecule_chembl_id": "CHEMBL939",
                        "molecule_pref_name": "GEFITINIB",
                        "canonical_smiles": "COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1",
                        "standard_type": "IC50",
                        "standard_relation": "=",
                        "standard_value": "33",
                        "pchembl_value": "7.48",
                        "assay_chembl_id": "CHEMBL615491",
                    }
                ]
            }
        elif "pubchem.ncbi.nlm.nih.gov" in url:
            resp.json.return_value = {
                "PropertyTable": {
                    "Properties": [
                        {
                            "CID": 2244,
                            "CanonicalSMILES": "CC(=O)OC1=CC=CC=C1C(=O)O",
                            "MolecularFormula": "C9H8O4",
                            "MolecularWeight": "180.16",
                            "IUPACName": "2-acetyloxybenzoic acid",
                        }
                    ]
                }
            }
        else:
            raise AssertionError(f"Unexpected URL: {url}")
        return resp

    monkeypatch.setattr("services.chem_mcp.requests.get", fake_get)
    chembl = query_chembl_target_activities("EGFR", limit=5)
    assert chembl["target_chembl_id"] == "CHEMBL203"
    assert len(chembl["activities"]) == 1
    assert chembl["activities"][0]["lipinski_pass"] is True

    pubchem = query_pubchem_compound("aspirin")
    assert pubchem["found"] is True
    assert pubchem["cid"] == 2244
    assert pubchem["rdkit"]["lipinski_pass"] is True


def test_chem_mcp_server_stdio_roundtrip(monkeypatch):
    monkeypatch.setenv(
        "BIOMNI_MCP_SERVERS",
        json.dumps(
            [
                {
                    "name": "chembl-rdkit",
                    "command": [sys.executable, "-m", "services.chem_mcp"],
                    "allowed_tools": ["evaluate_molecule_druglikeness", "screen_compounds_lipinski"],
                    "timeout_seconds": 20,
                }
            ]
        ),
    )
    out = call_mcp_tool(
        "chembl-rdkit",
        "evaluate_molecule_druglikeness",
        {"smiles": "CC(=O)OC1=CC=CC=C1C(=O)O", "name": "Aspirin"},
    )
    assert out["server"] == "chembl-rdkit"
    assert out["tool"] == "evaluate_molecule_druglikeness"
    structured = out["result"].get("structuredContent") or json.loads(out["result"]["content"][0]["text"])
    assert structured["valid"] is True
    assert structured["molecular_formula"] == "C9H8O4"
