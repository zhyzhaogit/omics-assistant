# Omics Assistant licensing and data sources

## Software and attribution

The [v3 package metadata](pyproject.toml) names Omics Assistant contributors and declares [Apache-2.0](LICENSE). The original import (`fc2bd2f`) records the [Biomni](https://github.com/snap-stanford/Biomni) package author as the Biomni Team (`kexinh@cs.stanford.edu`). The [NOTICE](NOTICE) preserves that credit. The [branding history](docs/product-rebrand-2026-10-19.md) documents the change of product name and the identifiers retained in existing workspaces.

For redistribution, see [section 4 of LICENSE](LICENSE#L89). Include the license, mark modified files prominently, retain applicable copyright, patent, trademark and attribution notices in the source, and carry forward applicable NOTICE attributions.

## Source history

The table traces v3 modules to the earlier workbench at `d1763d1`. Paths in the first column are relative to `omics_assistant/`. The commit IDs identify changes in this repository. Git records `zhiyongzhao` as the author of the import and the workbench commits listed here.

| v3 module | Source and changes |
| --- | --- |
| `llm.py`, `llm_config.py` | Biomni's `biomni/llm.py` contains provider selection and chat client construction. The imported workbench already had a separate `biomni/llm_config.py`. Commit `610a519` added reasoning metadata handling. v3 adapts these modules for the standalone runtime. |
| `model_profiles.py` | The workbench added server-managed model profiles in `biomni/model_profiles.py` (`6dce430`). |
| `agent/` | The imported workbench's `biomni/agent/` included `events.py`, `orchestrator.py`, `failure_tracker.py`, `runtime_client.py`, `executor_client.py` and `runtime_factory.py`. Later work added `plan_approval.py` (`d4d2107`) and `context_budget.py` (`e0f14de`). |
| `governance/`, `critic/` | BioMesh introduced `biomni/governance/` and `biomni/critic/` for evidence, claims, validation and scientific review (`7f5ec20`). |
| `memory/` | The workbench added governed scientific memory in `biomni/memory/` (`2c0a976`). |
| `report/` | The workbench added report generation and sign-off in `biomni/report/` (`38511ae`) and the HTML exporter (`649d15b`). v3 updates the review record and its digest. |
| `data_access/cbioportal.py` | Biomni's `biomni/tool/database.py` provided `query_cbioportal`. The workbench added page-size, timeout and retry limits (`06522f1`). The v3 client accepts selected GET and POST read paths, disables redirects and retains the result keys. |

Biomni snapshots `v0.0.8`, `400c1f3` and `7748868` contain `biomni/llm.py` and `biomni/tool/database.py`. The separate `llm_config.py` and `model_profiles.py` files, the eight Fusion agent files above and the `governance/`, `critic/`, `memory/` and `report/` directories are absent at the corresponding paths in all three snapshots. The import commit records who brought those sources into this repository. Authorship before the import remains unverified for workbench files already present at `fc2bd2f`.

## What belongs in the v3 distribution

| Material | Scope |
| --- | --- |
| Python archives | The [release checks](scripts/verify_distribution.py) require the `omics_assistant` package, service modules and protocol scripts. They compare `LICENSE` and `NOTICE` byte for byte with the repository copies in the source archive root and the wheel's `.dist-info/licenses/` directory. |
| First-party document skills | Each guide in the [catalog](omics_assistant/skills/library/catalog.json) declares Apache-2.0. The catalog records Omics Assistant as author, `original` as origin, a per-guide version, SHA-256 digests for documents and approved resources, and the scope of catalog testing. Guides cite the underlying methods. The [historical mapping](docs/skill-coverage.tsv) identifies renamed, narrower and archived entries. |
| Historical assets | The old `tutorials/` examples and `figs/biomni_logo.png` match Biomni snapshot `7748868`. The v3 release checks exclude them, the legacy `biomni/` tree including its skill library, `biomni_env/`, the former `biomni_runtime` package, data lake directories, workspace files and SQLite databases. |
| Standalone images | The [Dockerfiles](docker/standalone) copy `LICENSE` and `NOTICE` into each service image. The [build context exclusions](.dockerignore) cover the old source, tutorials, figures and local data. Review runtime dependencies and base images under their own terms. |

## Web dependencies and fonts

The [Vite build](services/fusion_web/vite.config.ts) writes `services/fusion_web/dist/assets/THIRD_PARTY_NOTICES.txt`. Keep this file with the built web assets. The release checks require it whenever an archive includes the web app. The [notice test](services/fusion_web/notices.test.mjs) checks license texts against installed packages and font names against built assets.

| Bundled material | Entries in the generated notices |
| --- | --- |
| Inter, JetBrains Mono and Newsreader | The three `@fontsource` packages include the respective project authors' credits and SIL Open Font License 1.1 (OFL-1.1). |
| KaTeX fonts | OFL-1.1, Design Science, Inc. and Khan Academy credits, and reserved font names for the bundled families. |
| KaTeX JavaScript, React, React DOM and Tailwind CSS | MIT. The build also includes MIT notices crediting Junyoung Choi for `remark-math` and `rehype-katex`. |
| `highlight.js` and `lucide-react` | BSD-3-Clause for `highlight.js`. The Lucide ISC notice also credits Cole Bemis for portions from Feather (MIT). |

## Data, uploads, and external services

The standalone workbench uses uploaded files without automatically fetching the external Biomni data lake. The dataset table and `commercial_mode` example in the historical `license_info.md` at `d1763d1` describe the earlier project. Permissions for hosting, sharing and commercial use depend on the terms for each dataset.

For each additional dataset or skill, identify the source, version, applicable terms, and required attribution. Check access, local hosting, sharing, and commercial use for the specific material and intended use. Treat missing terms as unresolved. The same review applies to data retrieved through external tools and to model-provider terms for submitted content.

Before sharing a replay or dossier, inspect the included reports, files and run metadata. The [protocol dossier exporter](services/fusion_api/app/run_evidence.py) can include copies of uploaded files under `inputs/`. Check redistribution rights for those inputs separately.
