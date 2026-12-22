"""RDKit cheminformatics and ChEMBL/PubChem MCP tool server.

Exposes target-to-compound retrieval, Lipinski/QED/TPSA filtering, Morgan
Tanimoto similarity ranking, and 2D structure grid rendering both as reusable
Python functions inside the isolated executor and as a stdio FastMCP server
registered via ``services/mcp_registry.py``.
"""

from __future__ import annotations

import os
import time
import urllib.parse
from pathlib import Path
from typing import Any

import requests

_CHEMBL_BASE = "https://www.ebi.ac.uk/chembl/api/data"
_PUBCHEM_BASE = "https://pubchem.ncbi.nlm.nih.gov/rest/pug"
_REQUEST_HEADERS = {"Accept": "application/json", "User-Agent": "OmicsAssistant-ChemMCP/1.0"}
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_RETRY_BACKOFF_SECONDS = (0.5, 1.5)
_MAX_RETRY_AFTER_SECONDS = 5.0


def _parse_retry_after(response: requests.Response) -> float | None:
    raw = (response.headers or {}).get("Retry-After")
    if raw is None:
        return None
    try:
        seconds = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if seconds != seconds or seconds < 0:
        return None
    return min(seconds, _MAX_RETRY_AFTER_SECONDS)


def _get_with_retry(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
    max_retries: int = 2,
) -> requests.Response:
    """GET with bounded exponential backoff on transient errors and HTTP 429/5xx."""
    attempts = max(0, int(max_retries)) + 1
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            response = requests.get(url, params=params, headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            last_error = exc
            if attempt >= attempts - 1:
                raise
            time.sleep(_RETRY_BACKOFF_SECONDS[min(attempt, len(_RETRY_BACKOFF_SECONDS) - 1)])
            continue
        status_code = getattr(response, "status_code", 200)
        if isinstance(status_code, int) and status_code in _RETRYABLE_STATUS_CODES and attempt < attempts - 1:
            delay = _parse_retry_after(response)
            if delay is None:
                delay = _RETRY_BACKOFF_SECONDS[min(attempt, len(_RETRY_BACKOFF_SECONDS) - 1)]
            close = getattr(response, "close", None)
            if callable(close):
                close()
            time.sleep(delay)
            continue
        response.raise_for_status()
        return response
    assert last_error is not None
    raise last_error


def _rdkit():
    from rdkit import Chem, DataStructs
    from rdkit.Chem import QED, AllChem, Crippen, Descriptors, Lipinski, rdMolDescriptors

    return Chem, DataStructs, AllChem, Crippen, Descriptors, Lipinski, QED, rdMolDescriptors


def _parse_optional_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed == parsed else None


def compute_druglikeness(smiles: str, name: str | None = None) -> dict[str, Any]:
    """Compute physicochemical descriptors and Lipinski/QED properties for a SMILES string."""
    Chem, _ds, _all, Crippen, Descriptors, Lipinski, QED, rdMolDescriptors = _rdkit()
    raw_smiles = str(smiles or "").strip()
    if not raw_smiles:
        return {"name": name, "smiles": smiles, "valid": False, "error": "Empty SMILES string"}

    mol = Chem.MolFromSmiles(raw_smiles)
    if mol is None:
        return {"name": name, "smiles": raw_smiles, "valid": False, "error": f"Invalid SMILES: {raw_smiles}"}

    mw = round(float(Descriptors.MolWt(mol)), 2)
    clogp = round(float(Crippen.MolLogP(mol)), 3)
    hbd = int(Lipinski.NumHDonors(mol))
    hba = int(Lipinski.NumHAcceptors(mol))
    tpsa = round(float(rdMolDescriptors.CalcTPSA(mol)), 2)
    rot_bonds = int(Lipinski.NumRotatableBonds(mol))
    qed_score = round(float(QED.qed(mol)), 3)
    violations = int(mw > 500.0) + int(clogp > 5.0) + int(hbd > 5) + int(hba > 10)

    return {
        "name": name,
        "smiles": raw_smiles,
        "canonical_smiles": Chem.MolToSmiles(mol),
        "molecular_formula": rdMolDescriptors.CalcMolFormula(mol),
        "valid": True,
        "mw": mw,
        "clogp": clogp,
        "hbd": hbd,
        "hba": hba,
        "tpsa": tpsa,
        "rotatable_bonds": rot_bonds,
        "qed": qed_score,
        "lipinski_violations": violations,
        "lipinski_pass": violations <= 1,
    }


def render_molecule_2d_svg(smiles: str, *, width: int = 380, height: int = 260) -> str | None:
    """Render a clean RDKit 2D chemical structure SVG for a valid SMILES string."""
    from rdkit import Chem
    from rdkit.Chem import rdDepictor
    from rdkit.Chem.Draw import rdMolDraw2D

    raw = str(smiles or "").strip()
    if not raw:
        return None
    mol = Chem.MolFromSmiles(raw)
    if mol is None:
        return None
    rdDepictor.Compute2DCoords(mol)
    drawer = rdMolDraw2D.MolDraw2DSVG(int(width), int(height))
    opts = drawer.drawOptions()
    opts.clearBackground = False
    opts.padding = 0.08
    drawer.DrawMolecule(mol)
    drawer.FinishDrawing()
    return drawer.GetDrawingText()


def inspect_molecule(
    smiles: str,
    name: str | None = None,
    *,
    width: int = 380,
    height: int = 260,
) -> dict[str, Any]:
    """Validate SMILES, compute Lipinski/QED descriptors, and render 2D SVG."""
    metrics = compute_druglikeness(smiles, name=name)
    if not metrics.get("valid"):
        return {**metrics, "svg": None}
    svg = render_molecule_2d_svg(metrics["canonical_smiles"], width=width, height=height)
    return {**metrics, "svg": svg}


def screen_compounds_druglikeness(
    compounds: list[dict[str, Any]],
    *,
    max_lipinski_violations: int = 1,
    max_mw: float = 500.0,
    max_tpsa: float = 140.0,
) -> list[dict[str, Any]]:
    """Evaluate RDKit descriptors and rank candidate compounds against medicinal chemistry filters."""
    results: list[dict[str, Any]] = []
    for index, entry in enumerate(compounds):
        if not isinstance(entry, dict):
            continue
        label = str(
            entry.get("name") or entry.get("compound_id") or entry.get("molecule_chembl_id") or f"mol_{index + 1}"
        )
        metrics = compute_druglikeness(str(entry.get("smiles") or entry.get("canonical_smiles") or ""), name=label)
        potency = _parse_optional_float(entry.get("ic50_nm") or entry.get("standard_value"))
        passes = bool(
            metrics["valid"]
            and metrics["lipinski_violations"] <= max_lipinski_violations
            and metrics["mw"] <= max_mw
            and metrics["tpsa"] <= max_tpsa
        )
        merged = {**entry, **metrics, "passes_filter": passes}
        if potency is not None:
            merged["potency_nm"] = potency
        results.append(merged)

    results.sort(
        key=lambda row: (
            not row["passes_filter"],
            not row["valid"],
            row.get("potency_nm") if row.get("potency_nm") is not None else float("inf"),
            -(row.get("qed") or 0.0),
        )
    )
    return results


def _morgan_fingerprint(mol: Any, radius: int, n_bits: int) -> Any:
    Chem, _ds, AllChem, *_rest = _rdkit()
    try:
        from rdkit.Chem import rdFingerprintGenerator

        generator = rdFingerprintGenerator.GetMorganGenerator(radius=radius, fpSize=n_bits)
        return generator.GetFingerprint(mol)
    except Exception:
        return AllChem.GetMorganFingerprintAsBitVect(mol, radius, nBits=n_bits)


def compute_tanimoto_similarity(
    query_smiles: str,
    candidates: list[dict[str, str]] | dict[str, str],
    *,
    radius: int = 2,
    n_bits: int = 2048,
) -> list[dict[str, Any]]:
    """Rank candidate molecules by Morgan fingerprint Tanimoto similarity to ``query_smiles``."""
    Chem, DataStructs, *_rest = _rdkit()
    query_mol = Chem.MolFromSmiles(str(query_smiles or "").strip())
    if query_mol is None:
        raise ValueError(f"Invalid query SMILES: {query_smiles!r}")
    query_fp = _morgan_fingerprint(query_mol, radius, n_bits)

    items = (
        [{"name": str(k), "smiles": str(v)} for k, v in candidates.items()]
        if isinstance(candidates, dict)
        else [dict(item) for item in candidates]
    )
    ranked: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        label = str(item.get("name") or item.get("compound_id") or f"mol_{idx + 1}")
        smi = str(item.get("smiles") or "").strip()
        mol = Chem.MolFromSmiles(smi) if smi else None
        if mol is None:
            ranked.append({"name": label, "smiles": smi, "valid": False, "tanimoto": None})
            continue
        sim = round(float(DataStructs.TanimotoSimilarity(query_fp, _morgan_fingerprint(mol, radius, n_bits))), 4)
        ranked.append(
            {
                "name": label,
                "smiles": smi,
                "canonical_smiles": Chem.MolToSmiles(mol),
                "valid": True,
                "tanimoto": sim,
            }
        )

    ranked.sort(key=lambda row: (not row["valid"], -(row["tanimoto"] if row["tanimoto"] is not None else -1.0)))
    return ranked


def render_molecules_grid(
    compounds: list[dict[str, Any]],
    output_path: str | Path,
    *,
    mols_per_row: int = 3,
    sub_img_size: tuple[int, int] = (340, 260),
) -> Path:
    """Render valid candidate molecules as a labeled 2D PNG grid image."""
    from rdkit.Chem import Draw

    Chem, _ds, _all, _crip, _desc, _lip, _qed, _rdm = _rdkit()
    mols = []
    legends = []
    for idx, item in enumerate(compounds):
        smi = str(item.get("canonical_smiles") or item.get("smiles") or "").strip()
        mol = Chem.MolFromSmiles(smi) if smi else None
        if mol is None:
            continue
        label = str(item.get("name") or item.get("compound_id") or item.get("molecule_chembl_id") or f"Mol {idx + 1}")
        qed_val = item.get("qed")
        potency = item.get("ic50_nm") or item.get("standard_value") or item.get("potency_nm")
        legend_parts = [label]
        if potency is not None:
            legend_parts.append(f"IC50={potency}nM")
        if qed_val is not None:
            legend_parts.append(f"QED={qed_val}")
        mols.append(mol)
        legends.append(" | ".join(legend_parts))

    if not mols:
        raise ValueError("No valid SMILES provided to render_molecules_grid")

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    image = Draw.MolsToGridImage(
        mols,
        molsPerRow=max(1, mols_per_row),
        subImgSize=sub_img_size,
        legends=legends,
    )
    image.save(destination)
    return destination


def query_chembl_target_activities(
    target_gene: str,
    *,
    limit: int = 20,
    organism: str = "Homo sapiens",
    timeout_seconds: float = 20.0,
) -> dict[str, Any]:
    """Query EBI ChEMBL for target bioactivities and annotate hits with RDKit descriptors."""
    clean_gene = str(target_gene or "").strip()
    if not clean_gene:
        raise ValueError("target_gene must be a non-empty gene or protein target symbol")
    bounded_limit = max(1, min(int(limit), 50))

    search_resp = _get_with_retry(
        f"{_CHEMBL_BASE}/target/search.json",
        params={"q": clean_gene, "limit": 10},
        headers=_REQUEST_HEADERS,
        timeout=timeout_seconds,
    )
    targets = search_resp.json().get("targets") or []
    if not targets:
        return {"source": "ChEMBL", "query": clean_gene, "target_chembl_id": None, "activities": []}

    preferred = next(
        (
            t
            for t in targets
            if str(t.get("organism") or "").lower() == organism.lower() and t.get("target_type") == "SINGLE PROTEIN"
        ),
        next((t for t in targets if str(t.get("organism") or "").lower() == organism.lower()), targets[0]),
    )
    target_id = preferred.get("target_chembl_id")
    if not target_id:
        return {"source": "ChEMBL", "query": clean_gene, "target_chembl_id": None, "activities": []}

    act_resp = _get_with_retry(
        f"{_CHEMBL_BASE}/activity.json",
        params={
            "target_chembl_id": target_id,
            "standard_type__in": "IC50,Ki,Kd,EC50",
            "standard_units": "nM",
            "limit": bounded_limit * 2,
        },
        headers=_REQUEST_HEADERS,
        timeout=timeout_seconds,
    )

    seen_smiles: set[str] = set()
    candidates: list[dict[str, Any]] = []
    for row in act_resp.json().get("activities") or []:
        smi = str(row.get("canonical_smiles") or "").strip()
        if not smi or smi in seen_smiles:
            continue
        seen_smiles.add(smi)
        val = _parse_optional_float(row.get("standard_value"))
        if val is None or val <= 0:
            continue
        candidates.append(
            {
                "molecule_chembl_id": row.get("molecule_chembl_id"),
                "name": row.get("molecule_pref_name") or row.get("molecule_chembl_id"),
                "smiles": smi,
                "standard_type": row.get("standard_type"),
                "standard_relation": row.get("standard_relation"),
                "ic50_nm": round(val, 2),
                "pchembl_value": _parse_optional_float(row.get("pchembl_value")),
                "assay_chembl_id": row.get("assay_chembl_id"),
            }
        )
        if len(candidates) >= bounded_limit:
            break

    screened = screen_compounds_druglikeness(candidates)
    return {
        "source": "ChEMBL",
        "query": clean_gene,
        "target_chembl_id": target_id,
        "pref_name": preferred.get("pref_name"),
        "organism": preferred.get("organism"),
        "activities": screened,
    }


def query_pubchem_compound(query: str, *, timeout_seconds: float = 15.0) -> dict[str, Any]:
    """Look up a compound in NCBI PubChem by name or integer CID and add RDKit descriptors."""
    clean = str(query or "").strip()
    if not clean:
        raise ValueError("query must be a non-empty compound name or PubChem CID")

    props = "CanonicalSMILES,ConnectivitySMILES,IsomericSMILES,MolecularFormula,MolecularWeight,IUPACName"
    if clean.isdigit():
        url = f"{_PUBCHEM_BASE}/compound/cid/{clean}/property/{props}/JSON"
    else:
        url = f"{_PUBCHEM_BASE}/compound/name/{urllib.parse.quote(clean, safe='')}/property/{props}/JSON"

    resp = _get_with_retry(url, headers=_REQUEST_HEADERS, timeout=timeout_seconds)
    rows = (resp.json().get("PropertyTable") or {}).get("Properties") or []
    if not rows:
        return {"source": "PubChem", "query": clean, "found": False}

    record = rows[0]
    smiles = record.get("CanonicalSMILES") or record.get("IsomericSMILES") or record.get("ConnectivitySMILES") or ""
    rdkit_metrics = compute_druglikeness(smiles, name=clean)
    return {
        "source": "PubChem",
        "query": clean,
        "found": True,
        "cid": record.get("CID"),
        "iupac_name": record.get("IUPACName"),
        "pubchem_formula": record.get("MolecularFormula"),
        "pubchem_mw": _parse_optional_float(record.get("MolecularWeight")),
        "rdkit": rdkit_metrics,
    }


def build_chem_mcp_server():
    """Build a FastMCP stdio server exposing RDKit and ChEMBL/PubChem tools."""
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("omics-chembl-rdkit")

    @server.tool()
    def search_chembl_target_compounds(
        target_gene: str,
        limit: int = 20,
        organism: str = "Homo sapiens",
    ) -> dict[str, Any]:
        """Search ChEMBL for active compounds against a target gene/protein and score Lipinski/QED via RDKit."""
        return query_chembl_target_activities(target_gene, limit=limit, organism=organism)

    @server.tool()
    def lookup_pubchem_compound(query: str) -> dict[str, Any]:
        """Look up a molecule in PubChem by name or CID and compute RDKit physicochemical descriptors."""
        return query_pubchem_compound(query)

    @server.tool()
    def evaluate_molecule_druglikeness(smiles: str, name: str | None = None) -> dict[str, Any]:
        """Calculate MW, cLogP, HBD, HBA, TPSA, QED, and Lipinski rule-of-five pass status from SMILES."""
        return compute_druglikeness(smiles, name=name)

    @server.tool()
    def render_smiles_2d(smiles: str, name: str | None = None) -> dict[str, Any]:
        """Validate SMILES, compute Lipinski/QED descriptors, and render a 2D SVG depiction."""
        return inspect_molecule(smiles, name=name)

    @server.tool()
    def screen_compounds_lipinski(
        compounds: list[dict[str, Any]],
        max_lipinski_violations: int = 1,
        max_mw: float = 500.0,
        max_tpsa: float = 140.0,
    ) -> list[dict[str, Any]]:
        """Filter and rank candidate compounds by Lipinski rules, MW, TPSA, potency, and QED."""
        return screen_compounds_druglikeness(
            compounds,
            max_lipinski_violations=max_lipinski_violations,
            max_mw=max_mw,
            max_tpsa=max_tpsa,
        )

    @server.tool()
    def rank_similar_molecules(query_smiles: str, candidates: dict[str, str]) -> list[dict[str, Any]]:
        """Rank candidate SMILES by Morgan fingerprint Tanimoto similarity against query_smiles."""
        return compute_tanimoto_similarity(query_smiles, candidates)

    return server


if __name__ == "__main__":
    if os.environ.get("MPLBACKEND", "").strip() == "":
        os.environ["MPLBACKEND"] = "Agg"
    build_chem_mcp_server().run()
