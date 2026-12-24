"""Deterministic demo cohort generators for executable research protocols."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def seed_demo_cohort(protocol_id: str, workspace: Path) -> list[tuple[str, bytes]]:
    """Generate deterministic, realistic benchmark inputs in uploads/ when demo mode is selected."""
    uploads = workspace / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    written: list[tuple[str, bytes]] = []

    if protocol_id == "dual_engine_consensus_deg":
        samples = ["ctrl_1", "ctrl_2", "ctrl_3", "ctrl_4", "trt_1", "trt_2", "trt_3", "trt_4"]
        genes_spec = [
            ("FKBP5", [120, 135, 118, 128, 980, 1040, 950, 1010]),
            ("TSC22D3", [210, 195, 225, 205, 1120, 1180, 1090, 1150]),
            ("PER1", [160, 172, 155, 168, 790, 820, 760, 810]),
            ("SLC7A11", [410, 390, 430, 405, 95, 88, 104, 92]),
            ("IL6", [320, 345, 310, 330, 62, 58, 70, 64]),
            ("CXCL8", [510, 490, 530, 505, 110, 102, 118, 108]),
        ]
        for idx in range(1, 25):
            base = 250 + (idx * 13) % 300
            genes_spec.append((f"GENE_{idx:03d}", [base + ((idx + j) % 17) - 8 for j in range(8)]))
        counts_lines = ["gene," + ",".join(samples)]
        for gname, vals in genes_spec:
            counts_lines.append(gname + "," + ",".join(str(v) for v in vals))
        counts_bytes = ("\n".join(counts_lines) + "\n").encode("utf-8")

        meta_lines = ["sample_id,condition,donor_id,batch"]
        for i, s in enumerate(samples):
            cond = "control" if i < 4 else "treated"
            donor = f"D{(i % 4) + 1}"
            batch = "B1" if i % 2 == 0 else "B2"
            meta_lines.append(f"{s},{cond},{donor},{batch}")
        meta_bytes = ("\n".join(meta_lines) + "\n").encode("utf-8")

        for fname, raw in (("counts_matrix.csv", counts_bytes), ("sample_metadata.csv", meta_bytes)):
            (uploads / fname).write_bytes(raw)
            written.append((f"uploads/{fname}", raw))

    elif protocol_id == "scanpy_scrna_qc_annotation":
        cells = [f"cell_{i:03d}" for i in range(48)]
        genes = [
            "MT-CO1",
            "MT-ND4",
            "IFI27",
            "ISG15",
            "MX1",
            "OAS1",
            "S100A8",
            "S100A9",
            "CD3D",
            "IL7R",
            "MS4A1",
            "NKG7",
            "ACTB",
            "GAPDH",
            "B2M",
            "RPL13",
            "EEF1A1",
            "TMSB4X",
        ]
        obs_lines = ["cell_id,condition,donor_id,pct_counts_mt,predicted_doublet,cell_lineage"]
        mat_rows: dict[str, list[int]] = {g: [] for g in genes}
        for idx, cid in enumerate(cells):
            is_stim = idx >= 24
            cond = "stimulated" if is_stim else "control"
            donor = f"D{(idx % 3) + 1}" if not is_stim else f"D{(idx % 3) + 4}"
            mt_pct = 26.5 if idx in {3, 27} else round(3.2 + (idx % 7) * 1.1, 2)
            is_dbl = "True" if idx in {11} else "False"
            lineage = "T_cell" if idx % 2 == 0 else "Monocyte"
            obs_lines.append(f"{cid},{cond},{donor},{mt_pct},{is_dbl},{lineage}")
            for g in genes:
                if g.startswith("MT-"):
                    val = 45 if idx in {3, 27} else 4 + (idx % 3)
                elif g in {"IFI27", "ISG15", "MX1", "OAS1"}:
                    val = (38 + (idx % 9)) if is_stim else (3 + (idx % 4))
                elif g in {"S100A8", "S100A9"}:
                    val = (24 + (idx % 5)) if not is_stim else (6 + (idx % 3))
                else:
                    val = 15 + ((idx + len(g)) % 8)
                mat_rows[g].append(val)

        mat_lines = ["gene," + ",".join(cells)]
        for g in genes:
            mat_lines.append(g + "," + ",".join(str(v) for v in mat_rows[g]))

        for fname, raw in (
            ("scrna_umi_counts.csv", ("\n".join(mat_lines) + "\n").encode("utf-8")),
            ("scrna_cell_obs.csv", ("\n".join(obs_lines) + "\n").encode("utf-8")),
        ):
            (uploads / fname).write_bytes(raw)
            written.append((f"uploads/{fname}", raw))

    elif protocol_id == "clinical_survival_cox_km":
        lines = ["patient_id,os_months,os_event,treatment_arm,age,stage_numeric,biomarker_z"]
        for i in range(60):
            is_combo = i % 2 == 0
            arm = "Targeted_Combo" if is_combo else "Standard_Chemo"
            age = 48 + ((i * 7) % 28)
            stage = 2 + (i % 3)
            bm = round(((i % 11) - 5) * 0.35, 2)
            base_time = (24.0 if is_combo else 11.5) - 2.1 * (stage - 2) + (i % 9) * 1.8
            os_m = round(max(1.5, base_time), 1)
            event = 0 if (is_combo and i % 3 == 0) or (not is_combo and i % 5 == 0) else 1
            lines.append(f"PT_{i + 1:03d},{os_m},{event},{arm},{age},{stage},{bm}")
        raw = ("\n".join(lines) + "\n").encode("utf-8")
        (uploads / "clinical_cohort.csv").write_bytes(raw)
        written.append(("uploads/clinical_cohort.csv", raw))

    elif protocol_id == "target_chembl_rdkit_screening":
        lines = [
            "compound_id,name,smiles,ic50_nm,target_gene",
            "CHEMBL3353410,Osimertinib,COc1cc(N(C)CCN(C)C)c(NC(=O)C=C)cc1Nc2nccc(n2)c3cn(C)c4ccccc34,1.8,EGFR",
            "CHEMBL939,Gefitinib,COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN4CCOCC4,12.5,EGFR",
            "CHEMBL553,Erlotinib,COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC,2.6,EGFR",
            "CHEMBL1173655,Afatinib,CN(C)C/C=C/C(=O)Nc1cc2c(Nc3ccc(F)c(Cl)c3)ncnc2cc1O[C@H]4CCOC4,0.9,EGFR",
            "CHEMBL24828,Lapatinib,CS(=O)(=O)CCNCc1ccc(-c2ccc3ncnc(Nc4ccc(OCc5cccc(F)c5)c(Cl)c4)c3c2)o1,10.8,EGFR",
            "CHEMBL384467,Dexamethasone,C[C@@H]1C[C@H]2[C@@H]3CCC4=CC(=O)C=C[C@]4(C)[C@@]3(F)[C@@H](O)C[C@]2(C)[C@@]1(O)C(=O)CO,4.2,NR3C1",
            "CHEMBL2110732,Erastin,CCOc1ccccc1-n2c(=O)c3ccccc3n(CCN4CCN(C(=O)Cc5ccc(Cl)cc5)CC4)c2=O,140.0,SLC7A11",
        ]
        raw = ("\n".join(lines) + "\n").encode("utf-8")
        (uploads / "candidate_molecules.csv").write_bytes(raw)
        written.append(("uploads/candidate_molecules.csv", raw))

    return written
