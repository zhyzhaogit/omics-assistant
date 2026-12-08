"""Bundled example datasets for one-click session onboarding."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True, slots=True)
class ExampleDatasetFile:
    name: str
    mime_type: str
    content: bytes


@dataclass(frozen=True, slots=True)
class ExampleDatasetSpec:
    example_id: str
    relative_dir: str
    filenames: tuple[str, ...]
    suggested_prompt: str


_RNA_SEQ_MINI_FALLBACK: dict[str, bytes] = {
    "counts.csv": (
        b"gene,ctrl_1,ctrl_2,ctrl_3,treat_1,treat_2,treat_3\n"
        b"ISG15,120,135,112,980,1040,955\n"
        b"MX1,88,94,82,760,810,735\n"
        b"IFIT1,64,71,59,620,645,590\n"
        b"OAS1,105,118,98,840,890,805\n"
        b"STAT1,210,228,198,920,965,890\n"
        b"CXCL10,42,48,39,510,540,485\n"
        b"IRF7,95,102,89,470,495,452\n"
        b"RSAD2,31,36,28,430,455,412\n"
        b"COL1A1,1150,1220,1090,260,245,275\n"
        b"FN1,890,940,860,215,205,228\n"
        b"ACTA2,640,680,610,170,162,184\n"
        b"TGFB1,420,445,398,145,138,152\n"
        b"GAPDH,4820,4950,4710,4890,4980,4760\n"
        b"ACTB,6120,6250,5980,6180,6210,6040\n"
        b"RPL13A,3410,3520,3340,3460,3490,3380\n"
        b"B2M,2850,2920,2790,2880,2940,2810\n"
        b"HPRT1,510,528,496,515,532,502\n"
        b"TBP,390,405,378,395,410,382\n"
        b"UBC,1940,1990,1890,1960,2010,1910\n"
        b"PPIA,2210,2280,2150,2240,2290,2180\n"
    ),
    "metadata.csv": (
        b"sample,condition,batch\n"
        b"ctrl_1,control,B1\n"
        b"ctrl_2,control,B2\n"
        b"ctrl_3,control,B3\n"
        b"treat_1,treated,B1\n"
        b"treat_2,treated,B2\n"
        b"treat_3,treated,B3\n"
    ),
}

_FALLBACK_CONTENT: dict[str, dict[str, bytes]] = {
    "rna_seq_mini": _RNA_SEQ_MINI_FALLBACK,
}

EXAMPLE_DATASETS: dict[str, ExampleDatasetSpec] = {
    "rna_seq_mini": ExampleDatasetSpec(
        example_id="rna_seq_mini",
        relative_dir="rna_seq_mini",
        filenames=("counts.csv", "metadata.csv"),
        suggested_prompt=(
            "基于已载入的 counts.csv（uploads/counts.csv）和 metadata.csv（uploads/metadata.csv）"
            "执行 bulk RNA-seq 差异表达分析（比较 treated vs control，评估 batch 批次效应），"
            "输出含 FDR 校正结果的汇总表（de_results.csv）、绘制火山图，并总结显著上调与下调的关键基因。"
        ),
    ),
}


def _candidate_example_dirs(relative_dir: str) -> list[Path]:
    candidates: list[Path] = []
    env_root = os.environ.get("BIOMNI_EXAMPLES_ROOT", "").strip()
    if env_root:
        candidates.append(Path(env_root) / relative_dir)
    candidates.append(_REPO_ROOT / "examples" / relative_dir)
    candidates.append(Path("/opt/biomni-src/examples") / relative_dir)
    return candidates


def resolve_example_dataset(example_id: str) -> tuple[ExampleDatasetSpec, list[ExampleDatasetFile]] | None:
    """Resolve an example dataset's specification and raw file payloads."""
    spec = EXAMPLE_DATASETS.get(example_id.strip())
    if spec is None:
        return None

    source_dir = next((path for path in _candidate_example_dirs(spec.relative_dir) if path.is_dir()), None)
    fallback_map = _FALLBACK_CONTENT.get(spec.example_id, {})

    files: list[ExampleDatasetFile] = []
    for filename in spec.filenames:
        content: bytes | None = None
        if source_dir is not None:
            candidate_file = source_dir / filename
            if candidate_file.is_file():
                content = candidate_file.read_bytes()
        if content is None:
            content = fallback_map.get(filename)
        if content is None:
            raise FileNotFoundError(f"Bundled example file missing: {spec.example_id}/{filename}")
        mime_type = "text/csv" if filename.lower().endswith(".csv") else "application/octet-stream"
        files.append(ExampleDatasetFile(name=filename, mime_type=mime_type, content=content))

    return spec, files
